import asyncio
import html
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any, Optional
from urllib.parse import parse_qs, quote, urlparse

import httpx
from fastapi import FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)

NETMIRROR_BASE = os.environ.get("NETMIRROR_BASE", "https://net79.cc").rstrip("/")

_proxy = (
    os.environ.get("HTTP_PROXY")
    or os.environ.get("http_proxy")
    or os.environ.get("HTTPS_PROXY")
    or os.environ.get("https_proxy")
    or None
)

_verify = os.environ.get("SSL_CA_BUNDLE") or True

DEFAULT_PROXY_HOSTS = {
    "hakunaymatata.com",
    "aoneroom.com",
    "net79.cc",
    "net78.cc",
    "netmirror.vip",
    "netmirrors.vip",
}

_proxy_hosts = DEFAULT_PROXY_HOSTS | {
    h.strip().lower()
    for h in os.environ.get("PROXY_ALLOWED_HOSTS", "").split(",")
    if h.strip()
}

GENRES = {
    "action": 28,
    "adventure": 12,
    "animation": 16,
    "comedy": 35,
    "crime": 80,
    "documentary": 99,
    "drama": 18,
    "family": 10751,
    "fantasy": 14,
    "history": 36,
    "horror": 27,
    "music": 10402,
    "mystery": 9648,
    "romance": 10749,
    "science fiction": 878,
    "sci-fi": 878,
    "scifi": 878,
    "tv movie": 10770,
    "thriller": 53,
    "war": 10752,
    "western": 37,
    "anime": 16,
}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

EXPLORE_CATEGORIES: dict[str, str] = {
    "all": "All titles",
    "movie": "Movies",
    "tv": "Series",
    "english": "English",
    "hindi": "Hindi",
    "hindi-dubbed": "Hindi Dubbed",
    "japanese": "Japanese",
    "kannada": "Kannada",
    "korean": "Korean",
    "malayalam": "Malayalam",
    "tamil": "Tamil",
    "tamil-dubbed": "Tamil Dubbed",
    "telugu": "Telugu",
    "telugu-dubbed": "Telugu Dubbed",
}


def _new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(connect=8.0, read=60.0, write=10.0, pool=5.0),
        limits=httpx.Limits(
            max_connections=50,
            max_keepalive_connections=25,
            keepalive_expiry=30,
        ),
        follow_redirects=True,
        trust_env=False,
        proxy=_proxy,
        verify=_verify,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
        },
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.client = _new_client()
    app.state.client_loop = asyncio.get_running_loop()
    yield
    await app.state.client.aclose()


app = FastAPI(
    title="NetMirror API",
    description=(
        "Catalog, search, metadata and playable stream resolver for movies and series. "
        "Deployable on Vercel."
    ),
    version="6.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "HEAD", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Length",
        "Content-Range",
        "Accept-Ranges",
        "Content-Type",
        "Content-Disposition",
    ],
)


class ApiError(Exception):
    def __init__(self, status_code: int, reason: str, extra: Optional[dict] = None):
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason
        self.extra = extra or {}


@app.exception_handler(ApiError)
async def api_error_handler(_request: Request, exc: ApiError):
    body: dict[str, Any] = {"ok": False, "reason": exc.reason}
    body.update(exc.extra)
    return JSONResponse(body, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    errors = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err.get("loc", []) if x not in ("query", "path"))
        errors.append({"field": loc, "message": err.get("msg")})
    return JSONResponse(
        {"ok": False, "reason": "Invalid request parameters", "errors": errors},
        status_code=422,
    )


def _get_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = getattr(app.state, "client", None)
    if (
        client is not None
        and not client.is_closed
        and getattr(app.state, "client_loop", None) is loop
    ):
        return client
    client = _new_client()
    app.state.client = client
    app.state.client_loop = loop
    return client


def _base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
    )
    return f"{proto}://{host}".rstrip("/")


def _proxy_path(url: str) -> str:
    return f"/proxy?url={quote(url, safe='')}"


def _watch_url(
    request: Request,
    tmdb_id: Optional[int],
    subject_id: Optional[str],
    media_type: str,
    season: Optional[int],
    episode: Optional[int],
    language: Optional[str],
    quality: Optional[str],
) -> str:
    params: dict[str, str] = {"type": media_type}
    if tmdb_id is not None:
        params["tmdbId"] = str(tmdb_id)
    if subject_id:
        params["subjectId"] = str(subject_id)
    if media_type == "tv" and season is not None and episode is not None:
        params["season"] = str(season)
        params["episode"] = str(episode)
    if language:
        params["lang"] = language
    if quality:
        params["quality"] = str(quality)
    query = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in params.items())
    return f"{_base_url(request)}/watch?{query}"


def _to_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _absolute_upstream(url: str) -> str:
    if not url:
        return ""
    if url.startswith("/"):
        return NETMIRROR_BASE + url
    return url


def _host_allowed(host: Optional[str]) -> bool:
    if not host:
        return False
    host = host.lower().rstrip(".")
    for allowed in _proxy_hosts:
        if host == allowed or host.endswith("." + allowed):
            return True
    return False


async def _upstream_json(
    client: httpx.AsyncClient,
    path: str,
    params: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    query = None
    if params:
        query = {k: v for k, v in params.items() if v is not None and v != ""}

    try:
        response = await client.get(f"{NETMIRROR_BASE}{path}", params=query)
    except httpx.TimeoutException:
        raise ApiError(504, "Upstream request timed out")
    except httpx.RequestError as exc:
        raise ApiError(502, f"Network error: {str(exc)[:150]}")

    if response.status_code >= 400:
        if response.status_code == 404:
            raise ApiError(404, "Upstream resource not found")
        if response.status_code == 429:
            raise ApiError(429, "Upstream rate limited the request, try again shortly")
        raise ApiError(502, f"Upstream HTTP {response.status_code}")

    try:
        data = response.json()
    except ValueError:
        raise ApiError(502, f"Upstream returned invalid JSON (HTTP {response.status_code})")

    if not isinstance(data, dict):
        raise ApiError(502, "Unexpected upstream response format")

    return data


def _normalize_variants(data: dict[str, Any]) -> list[dict[str, Any]]:
    variants = []
    for item in data.get("variants") or []:
        if not isinstance(item, dict):
            continue
        subject_id = item.get("dubSubjectId") or item.get("subjectId")
        language = (
            item.get("language")
            or item.get("lanName")
            or item.get("corner")
            or item.get("title")
            or "Default"
        )
        detail_path = item.get("detailPath") or item.get("dp") or ""
        normalized = dict(item)
        normalized.update(
            {
                "subjectId": subject_id,
                "dubSubjectId": subject_id,
                "language": language,
                "detailPath": detail_path,
            }
        )
        variants.append(normalized)
    return variants


def _pick_variant(
    variants: list[dict[str, Any]],
    language: Optional[str],
) -> Optional[dict[str, Any]]:
    if not variants:
        return None

    if language:
        wanted = language.strip().lower()
        for variant in variants:
            if (variant.get("language") or "").lower() == wanted:
                return variant
        for variant in variants:
            if wanted in (variant.get("language") or "").lower():
                return variant
        raise ApiError(
            404,
            f"Language '{language}' is not available for this title",
            {"availableLanguages": [v.get("language") for v in variants]},
        )

    for preferred in ("default", "original audio", "original", "english"):
        for variant in variants:
            if (variant.get("language") or "").lower() == preferred:
                return variant
    return variants[0]


def _normalize_streams(
    data: dict[str, Any],
    base_url: str,
    extra_qualities: Optional[list[dict[str, Any]]] = None,
) -> list[dict[str, Any]]:
    streams: list[dict[str, Any]] = []
    seen: set[tuple[str, Optional[int]]] = set()

    def add(raw: dict[str, Any]) -> None:
        url = raw.get("url")
        if not url or not isinstance(url, str):
            return
        resolution = _to_int(raw.get("resolution") or raw.get("res"))
        base_path = urlparse(url).path or url
        key = (base_path, resolution)
        if key in seen:
            return
        seen.add(key)
        path = _proxy_path(url)
        item: dict[str, Any] = {
            "resolution": resolution,
            "size": _to_int(raw.get("size")),
            "codec": raw.get("codec"),
            "id": raw.get("id"),
            "url": url,
            "proxyUrl": base_url + path,
            "proxyPath": path,
        }
        streams.append(item)

    for stream in data.get("streams") or []:
        if isinstance(stream, dict):
            add(stream)

    if data.get("mp4"):
        add({"url": data["mp4"], "resolution": data.get("resolution")})

    for quality in extra_qualities or []:
        if isinstance(quality, dict) and quality.get("url"):
            add(quality)

    streams.sort(key=lambda s: s.get("resolution") or 0, reverse=True)
    return streams


def _normalize_captions(data: dict[str, Any], base_url: str) -> list[dict[str, Any]]:
    captions = []
    for item in data.get("captions") or []:
        if not isinstance(item, dict):
            continue
        raw_url = item.get("url")
        if not raw_url:
            continue
        url = _absolute_upstream(raw_url)
        path = _proxy_path(url)
        captions.append(
            {
                "lang": item.get("lan") or item.get("lang") or item.get("language"),
                "name": item.get("lanName") or item.get("name") or item.get("lang"),
                "url": url,
                "proxyUrl": base_url + path,
                "proxyPath": path,
            }
        )
    return captions


def _normalize_dubs(data: dict[str, Any]) -> list[dict[str, Any]]:
    dubs = []
    for item in data.get("dubs") or []:
        if not isinstance(item, dict):
            continue
        dubs.append(
            {
                "subjectId": item.get("subjectId"),
                "language": item.get("lanName") or item.get("language") or item.get("title"),
                "detailPath": item.get("detailPath") or item.get("dp") or "",
                "original": bool(item.get("original")),
            }
        )
    return dubs


def _select_stream(
    streams: list[dict[str, Any]],
    quality: Optional[str],
) -> Optional[dict[str, Any]]:
    if not streams:
        return None
    if not quality or str(quality).strip().lower() in ("auto", "best", "max", "highest"):
        return streams[0]
    target = _to_int(str(quality).lower().replace("p", ""))
    if not target:
        return streams[0]
    for stream in streams:
        if stream.get("resolution") == target:
            return stream
    lower = [s for s in streams if (s.get("resolution") or 0) <= target]
    if lower:
        return max(lower, key=lambda s: s.get("resolution") or 0)
    return min(streams, key=lambda s: s.get("resolution") or 0)


def _parse_explore_page(
    markup: str, category: str, page: int
) -> tuple[list[dict[str, Any]], Optional[int], Optional[int]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    for chunk in markup.split('<a href="/native/')[1:]:
        href_end = chunk.find('"')
        if href_end == -1:
            continue
        href = "/native/" + chunk[:href_end]
        path = _absolute_upstream(href)
        parsed = urlparse(path)
        parts = [p for p in parsed.path.split("/") if p]
        subject_id = parts[1] if len(parts) > 1 else None
        if not subject_id or subject_id in seen:
            continue
        seen.add(subject_id)
        tail = chunk[href_end:]

        detail_path = ""
        title = ""
        try:
            query = parse_qs(parsed.query)
            detail_path = (query.get("dp") or [""])[0]
            title = (query.get("t") or [""])[0].replace("+", " ")
        except Exception:
            pass

        poster_match = re.search(r'<img[^>]+src="([^"]+)"', tail)
        poster = html.unescape(poster_match.group(1)) if poster_match else None

        name_match = re.search(
            r'line-clamp-2[^>]*>([^<]+)</div>', tail
        )
        if name_match:
            title = html.unescape(name_match.group(1)).strip()

        meta_match = re.search(
            r'<span>(\d{4})</span>\s*<span[^>]*>([^<]+)</span>', tail
        )
        year = meta_match.group(1) if meta_match else None
        media_type = meta_match.group(2).strip() if meta_match else None
        if media_type:
            lowered = media_type.lower()
            if "series" in lowered:
                media_type = "tv"
            elif "movie" in lowered:
                media_type = "movie"

        items.append(
            {
                "subjectId": subject_id,
                "detailPath": detail_path,
                "title": title or None,
                "year": year,
                "type": media_type,
                "poster": poster,
                "source": "native",
            }
        )

    total_titles = None
    count_match = re.search(r"([\d,]+)\s+titles", markup)
    if count_match:
        total_titles = _to_int(count_match.group(1).replace(",", ""))

    page_match = re.search(r"Page\s+\d+\s+of\s+(\d+)", markup)
    total_pages = _to_int(page_match.group(1)) if page_match else None

    return items, total_pages, total_titles


async def _fetch_proxy_token(
    client: httpx.AsyncClient,
    subject_id: Optional[str],
    detail_path: Optional[str],
) -> Optional[str]:
    if not subject_id:
        return None
    page_url = f"{NETMIRROR_BASE}/native/{quote(str(subject_id), safe='')}"
    params = {"dp": detail_path} if detail_path else None
    try:
        response = await client.get(page_url, params=params)
    except httpx.HTTPError:
        return None
    if response.status_code >= 400:
        return None
    token_match = re.search(r'data-px="([^"]*)"', response.text)
    if not token_match:
        return None
    token = html.unescape(token_match.group(1)).strip()
    if not token:
        return None
    if not token.startswith("&"):
        token = "&" + token.lstrip("&")
    return token


def _build_upstream_proxy(token: Optional[str], media_url: str) -> Optional[str]:
    if not token or not media_url:
        return None
    return (
        f"{NETMIRROR_BASE}/api/proxy/video?url="
        f"{quote(media_url, safe='')}{token}"
    )


@app.get("/health")
async def health():
    return {"ok": True, "service": "netmirror-api", "version": app.version}


@app.get("/")
async def root(
    tmdbId: Optional[int] = Query(None, gt=0),
    type: str = Query("movie", pattern="^(movie|tv)$"),
    subjectId: Optional[str] = Query(None, min_length=1),
    season: Optional[int] = Query(None, ge=1),
    episode: Optional[int] = Query(None, ge=1),
    lang: Optional[str] = Query(None),
    language: Optional[str] = Query(None),
):
    if tmdbId is None and subjectId is None:
        return {
            "ok": True,
            "name": "NetMirror API",
            "version": app.version,
            "guide": "docs/api.md",
            "swagger": "/docs",
            "endpoints": {
                "health": "/health",
                "search": "/search?q=avatar",
                "discover": "/discover?type=movie&sort=popularity&page=1",
                "trending": "/trending?window=week",
                "home": "/home",
                "hero": "/hero",
                "tabs": "/tabs",
                "curated": "/curated/trending",
                "explore": "/explore/hindi?page=1",
                "exploreCategories": "/explore/categories",
                "title": "/title/movie/597",
                "season": "/season/tv/1396/1",
                "variants": "/variants?tmdbId=597&type=movie",
                "streamable": "/streamable?items=movie:27205,tv:1396",
                "stream": "/stream?tmdbId=597&type=movie&quality=1080",
                "watch": "/watch?tmdbId=597&type=movie",
                "proxy": "/proxy?url=https://...",
            },
        }

    if tmdbId is not None:
        if subjectId:
            raise ApiError(400, "Use either tmdbId or subjectId, not both")
        if season is not None or episode is not None:
            raise ApiError(400, "Season and episode are only used with subjectId")
        client = _get_client()
        data = await _upstream_json(client, f"/api/variants-tmdb/{type}/{tmdbId}")
        variants = _normalize_variants(data)
        return {
            "ok": True,
            "tmdbId": tmdbId,
            "type": type,
            "title": data.get("title"),
            "defaultSubjectId": data.get("defaultSubjectId")
            or (variants[0]["subjectId"] if variants else None),
            "defaultDetailPath": data.get("defaultDetailPath")
            or (variants[0]["detailPath"] if variants else None),
            "totalVariants": len(variants),
            "variants": variants,
        }

    if type == "tv":
        if season is None or episode is None:
            raise ApiError(400, "TV requires season and episode")
    elif season is not None or episode is not None:
        raise ApiError(400, "Season and episode are only valid for TV")

    client = _get_client()
    params: dict[str, Any] = {"subjectId": subjectId}
    if type == "tv":
        params["se"] = season
        params["ep"] = episode
    data = await _upstream_json(client, "/api/download-info", params)

    qualities = []
    for q in data.get("qualities") or []:
        if not isinstance(q, dict):
            continue
        url = _absolute_upstream(q.get("url") or "")
        qualities.append(
            {
                "res": q.get("res"),
                "size": q.get("size"),
                "url": url,
                "proxyPath": _proxy_path(url) if url else None,
                "raw": q.get("raw") or "",
            }
        )
    qualities.sort(
        key=lambda x: _to_int(str(x.get("res") or "0").lower().replace("p", "")) or 0,
        reverse=True,
    )
    return {
        "ok": bool(qualities),
        "subjectId": subjectId,
        "type": type,
        "season": season if type == "tv" else None,
        "episode": episode if type == "tv" else None,
        "totalQualities": len(qualities),
        "qualities": qualities,
    }


@app.get("/variants")
async def variants(
    tmdbId: int = Query(..., gt=0),
    type: str = Query("movie", pattern="^(movie|tv)$"),
):
    client = _get_client()
    data = await _upstream_json(client, f"/api/variants-tmdb/{type}/{tmdbId}")
    items = _normalize_variants(data)
    return {
        "ok": True,
        "tmdbId": tmdbId,
        "type": type,
        "title": data.get("title"),
        "defaultSubjectId": data.get("defaultSubjectId")
        or (items[0]["subjectId"] if items else None),
        "defaultDetailPath": data.get("defaultDetailPath")
        or (items[0]["detailPath"] if items else None),
        "totalVariants": len(items),
        "variants": items,
    }


app.add_api_route("/resolve", variants, methods=["GET"])


@app.get("/search")
async def search(
    q: Optional[str] = Query(None, description="Search text"),
    query: Optional[str] = Query(None, description="Alias for q"),
    page: int = Query(1, ge=1),
):
    term = (q or query or "").strip()
    if not term:
        raise ApiError(400, "Provide a search query using q")
    client = _get_client()
    data = await _upstream_json(
        client, "/api/catalog/search-hybrid", {"q": term, "page": page}
    )
    return data


@app.get("/discover")
async def discover(
    type: str = Query("movie", pattern="^(movie|tv)$"),
    page: int = Query(1, ge=1),
    sort: Optional[str] = Query(None, pattern="^(popularity|release|rating)$"),
    genre: Optional[str] = Query(None, description="Genre name or TMDB genre id"),
    year_from: Optional[int] = Query(None, ge=1900),
    year_to: Optional[int] = Query(None, ge=1900),
    country: Optional[str] = Query(None, min_length=2, max_length=8),
    region: Optional[str] = Query(None, min_length=2, max_length=8),
    platform: Optional[str] = Query(None, min_length=1, max_length=40),
):
    params: dict[str, Any] = {"type": type, "page": page}
    if sort:
        params["sort"] = sort
    if genre:
        genre_id = genre.strip()
        if not genre_id.isdigit():
            mapped = GENRES.get(genre_id.lower())
            if mapped is None:
                raise ApiError(
                    400,
                    f"Unknown genre '{genre}'. Use a TMDB genre id or one of: "
                    + ", ".join(sorted(GENRES.keys())),
                )
            genre_id = str(mapped)
        params["genre"] = genre_id
    if year_from is not None:
        params["year_from"] = year_from
    if year_to is not None:
        params["year_to"] = year_to
    if country:
        params["country"] = country.upper()
    if region:
        params["region"] = region.upper()
    if platform:
        params["platform"] = platform
    client = _get_client()
    return await _upstream_json(client, "/api/catalog/discover", params)


@app.get("/trending")
async def trending(
    window: str = Query("day", pattern="^(day|week)$"),
    page: int = Query(1, ge=1),
):
    client = _get_client()
    return await _upstream_json(
        client, "/api/catalog/trending", {"window": window, "page": page}
    )


@app.get("/home")
async def home():
    client = _get_client()
    return await _upstream_json(client, "/api/catalog/aoneroom-home")


@app.get("/hero")
async def hero(
    platform: Optional[str] = Query(None, min_length=1, max_length=40),
    type: Optional[str] = Query(None, pattern="^(movie|tv)$"),
    country: Optional[str] = Query(None, min_length=2, max_length=8),
):
    params: dict[str, Any] = {}
    if platform:
        params["platform"] = platform
    if type:
        params["type"] = type
    if country:
        params["country"] = country.upper()
    client = _get_client()
    return await _upstream_json(client, "/api/catalog/hero", params)


@app.get("/curated/{tab}")
async def curated(
    tab: str = Path(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$"),
):
    client = _get_client()
    return await _upstream_json(client, f"/api/catalog/curated/{tab}")


@app.get("/tabs")
async def tabs():
    client = _get_client()
    data = await _upstream_json(client, "/api/catalog/tabs")
    items = data.get("tabs") or []
    return {"ok": True, "totalTabs": len(items), "tabs": items}


@app.get("/explore/categories")
async def explore_categories():
    return {
        "ok": True,
        "categories": [
            {"slug": slug, "label": label}
            for slug, label in EXPLORE_CATEGORIES.items()
        ],
    }


@app.get("/explore/{category}")
async def explore(
    category: str = Path(..., min_length=1, max_length=40),
    page: int = Query(1, ge=1),
):
    slug = category.strip().lower()
    if slug not in EXPLORE_CATEGORIES:
        raise ApiError(
            400,
            f"Unknown explore category '{category}'. Use one of: "
            + ", ".join(EXPLORE_CATEGORIES.keys()),
            {"categories": list(EXPLORE_CATEGORIES.keys())},
        )
    client = _get_client()
    try:
        response = await client.get(
            f"{NETMIRROR_BASE}/explore/{slug}", params={"page": page}
        )
    except httpx.TimeoutException:
        raise ApiError(504, "Upstream request timed out")
    except httpx.RequestError as exc:
        raise ApiError(502, f"Network error: {str(exc)[:150]}")

    if response.status_code >= 400:
        raise ApiError(
            502, f"Upstream HTTP {response.status_code} while loading explore page"
        )

    items, total_pages, total_titles = _parse_explore_page(
        response.text, slug, page
    )
    return {
        "ok": True,
        "category": slug,
        "label": EXPLORE_CATEGORIES[slug],
        "page": page,
        "totalPages": total_pages,
        "totalTitles": total_titles,
        "count": len(items),
        "items": items,
    }


@app.get("/streamable")
async def streamable(
    items: str = Query(
        ...,
        min_length=3,
        description="Comma-separated type:tmdbId pairs, e.g. movie:597,tv:1396",
    ),
    limit: int = Query(40, ge=1, le=60),
):
    raw_items = [part.strip() for part in items.split(",") if part.strip()]
    if not raw_items:
        raise ApiError(400, "Provide at least one type:tmdbId pair")
    if len(raw_items) > limit:
        raise ApiError(
            400,
            f"Too many items ({len(raw_items)}). Max {limit} per request; split into batches",
        )

    parsed: list[tuple[str, int]] = []
    for entry in raw_items:
        parts = re.split(r"[:/-]", entry, maxsplit=1)
        if len(parts) != 2:
            raise ApiError(400, f"Invalid item '{entry}'. Use type:tmdbId")
        media_type, tmdb_raw = parts[0].strip().lower(), parts[1].strip()
        if media_type not in ("movie", "tv"):
            raise ApiError(400, f"Invalid type in '{entry}'. Use movie or tv")
        tmdb_id = _to_int(tmdb_raw)
        if not tmdb_id or tmdb_id <= 0:
            raise ApiError(400, f"Invalid tmdbId in '{entry}'")
        parsed.append((media_type, tmdb_id))

    client = _get_client()
    semaphore = asyncio.Semaphore(12)

    async def check(media_type: str, tmdb_id: int) -> dict[str, Any]:
        async with semaphore:
            try:
                data = await _upstream_json(
                    client, f"/api/catalog/title/{media_type}/{tmdb_id}"
                )
            except ApiError as exc:
                return {
                    "type": media_type,
                    "tmdbId": tmdb_id,
                    "streamable": None,
                    "error": exc.reason,
                }
        catalog = data.get("catalog") or {}
        return {
            "type": media_type,
            "tmdbId": tmdb_id,
            "title": data.get("title"),
            "streamable": bool(catalog.get("streamable")),
            "subjectId": catalog.get("subjectId"),
            "detailPath": catalog.get("detailPath"),
        }

    results = await asyncio.gather(
        *(check(media_type, tmdb_id) for media_type, tmdb_id in parsed)
    )
    streamable_count = sum(1 for item in results if item.get("streamable"))
    return {
        "ok": True,
        "requested": len(parsed),
        "streamableCount": streamable_count,
        "items": results,
    }


@app.get("/title/{media_type}/{tmdb_id}")
async def title(
    media_type: str = Path(..., pattern="^(movie|tv)$"),
    tmdb_id: int = Path(..., gt=0),
):
    client = _get_client()
    data = await _upstream_json(client, f"/api/catalog/title/{media_type}/{tmdb_id}")
    catalog = data.get("catalog")
    if isinstance(catalog, dict) and catalog.get("variants"):
        catalog = dict(catalog)
        catalog["variants"] = _normalize_variants(catalog)
        data = dict(data)
        data["catalog"] = catalog
    return data


@app.get("/season/{media_type}/{tmdb_id}/{season}")
async def season(
    media_type: str = Path(..., pattern="^(movie|tv)$"),
    tmdb_id: int = Path(..., gt=0),
    season: int = Path(..., ge=1),
):
    client = _get_client()
    return await _upstream_json(client, f"/api/catalog/season/{tmdb_id}/{season}")


@app.get("/stream")
async def stream(
    request: Request,
    tmdbId: Optional[int] = Query(None, gt=0),
    type: str = Query("movie", pattern="^(movie|tv)$"),
    subjectId: Optional[str] = Query(None, min_length=1),
    dp: Optional[str] = Query(None, description="detailPath from search/home/variants"),
    season: Optional[int] = Query(None, ge=1),
    episode: Optional[int] = Query(None, ge=1),
    lang: Optional[str] = Query(None, description="Preferred language, e.g. Hindi, English, Default"),
    language: Optional[str] = Query(None, description="Alias for lang"),
    quality: Optional[str] = Query(None, description="best/auto or 1080/720/480/360"),
    fresh: bool = Query(False, description="Bypass upstream cache and mint fresh stream URLs"),
):
    if tmdbId is None and subjectId is None:
        raise ApiError(400, "Provide tmdbId or subjectId")
    if tmdbId is not None and subjectId is not None:
        raise ApiError(400, "Provide either tmdbId or subjectId, not both")

    if type == "tv":
        selected_season = season or 1
        selected_episode = episode or 1
    else:
        if season is not None or episode is not None:
            raise ApiError(400, "Season and episode are only valid for TV")
        selected_season = None
        selected_episode = None

    client = _get_client()
    wanted_language = language or lang
    all_variants: list[dict[str, Any]] = []
    title_hint: Optional[str] = None
    chosen_variant: Optional[dict[str, Any]] = None

    if tmdbId is not None:
        variant_data = await _upstream_json(
            client, f"/api/variants-tmdb/{type}/{tmdbId}"
        )
        title_hint = variant_data.get("title")
        all_variants = _normalize_variants(variant_data)
        chosen_variant = _pick_variant(all_variants, wanted_language)

        if chosen_variant and chosen_variant.get("subjectId"):
            candidates = [chosen_variant]
        else:
            fallback = {
                "subjectId": variant_data.get("defaultSubjectId"),
                "detailPath": variant_data.get("defaultDetailPath") or "",
                "language": "Default",
            }
            candidates = [fallback] if fallback["subjectId"] else []

        if not wanted_language:
            for variant in all_variants:
                if variant is not chosen_variant and variant.get("subjectId"):
                    candidates.append(variant)
                if len(candidates) >= 4:
                    break

        if not candidates:
            raise ApiError(404, "No playable source found for this title")
    else:
        candidates = [
            {"subjectId": subjectId, "detailPath": dp or "", "language": "Default"}
        ]

    embed_data: Optional[dict[str, Any]] = None
    download_data: Optional[dict[str, Any]] = None
    streams: list[dict[str, Any]] = []
    last_reason = "No playable streams found for this title"
    last_status = 404

    for candidate in candidates:
        sid = candidate.get("subjectId")
        if not sid:
            continue
        params: dict[str, Any] = {"type": type}
        if type == "tv":
            params["se"] = selected_season
            params["ep"] = selected_episode
        candidate_dp = dp if (subjectId is not None and dp) else (
            candidate.get("detailPath") or candidate.get("dp") or None
        )
        if candidate_dp:
            params["dp"] = candidate_dp
        if fresh:
            params["fresh"] = "1"
        try:
            data = await _upstream_json(
                client, f"/api/embed-direct/{quote(str(sid), safe='')}", params
            )
        except ApiError as exc:
            last_reason = exc.reason
            last_status = exc.status_code
            if exc.status_code == 429 and not fresh:
                # retry once with fresh=true (CDN rate limit on server IPs)
                params["fresh"] = "1"
                continue
            continue

        if not data.get("ok"):
            last_reason = data.get("reason") or "Playback source unavailable"
            last_status = 502
            # try download-info for fresh URLs
            di_params: dict[str, Any] = {"subjectId": sid, "_": int(time.time())}
            if type == "tv":
                di_params["se"] = selected_season
                di_params["ep"] = selected_episode
            try:
                extra_info = await _upstream_json(client, "/api/download-info", di_params)
            except ApiError:
                extra_info = {}
            if extra_info.get("ok") and extra_info.get("qualities"):
                candidate_streams = _normalize_streams(
                    data, _base_url(request), extra_info.get("qualities")
                )
                if candidate_streams:
                    embed_data = data
                    download_data = extra_info if extra_info.get("ok") else None
                    streams = candidate_streams
                    chosen_variant = {
                        **candidate,
                        "subjectId": data.get("subjectId") or sid,
                        "detailPath": data.get("dp") or candidate_dp or "",
                        "language": candidate.get("language") or "Default",
                    }
                    break
            last_reason = "No playable streams found for this title"
            last_status = 404
            continue

        di_params: dict[str, Any] = {"subjectId": sid, "_": int(time.time())}
        if type == "tv":
            di_params["se"] = selected_season
            di_params["ep"] = selected_episode
        try:
            extra_info = await _upstream_json(client, "/api/download-info", di_params)
        except ApiError:
            extra_info = {}

        candidate_streams = _normalize_streams(
            data, _base_url(request), extra_info.get("qualities")
        )
        if candidate_streams:
            embed_data = data
            download_data = extra_info if extra_info.get("ok") else None
            streams = candidate_streams
            chosen_variant = {
                **candidate,
                "subjectId": data.get("subjectId") or sid,
                "detailPath": data.get("dp") or candidate_dp or "",
                "language": candidate.get("language") or "Default",
            }
            break
        last_reason = "No playable streams found for this title"
        last_status = 404

    if not embed_data or not streams:
        watch = _watch_url(
            request,
            tmdbId,
            subjectId,
            type,
            selected_season,
            episode,
            wanted_language or lang,
            quality,
        )
        raise ApiError(
            last_status,
            last_reason,
            {"watchUrl": watch, "hint": "Open /watch page in browser to play (required when CDN 429 blocks server IPs)."},
        )

    proxy_token = await _fetch_proxy_token(
        client,
        embed_data.get("subjectId") or chosen_variant.get("subjectId"),
        embed_data.get("dp") or chosen_variant.get("detailPath"),
    )
    for item in streams:
        upstream_proxy = _build_upstream_proxy(proxy_token, item["url"])
        item["upstreamProxyDirect"] = upstream_proxy
        if upstream_proxy:
            path = _proxy_path(upstream_proxy)
            item["upstreamProxyUrl"] = _base_url(request) + path
            item["upstreamProxyPath"] = path
        else:
            item["upstreamProxyUrl"] = None
            item["upstreamProxyPath"] = None

    selected_stream = _select_stream(streams, quality)
    captions = _normalize_captions(
        embed_data if embed_data.get("captions") else (download_data or {}),
        _base_url(request),
    )
    dubs = _normalize_dubs(embed_data)

    available_variants = []
    if all_variants:
        for variant in all_variants:
            available_variants.append(
                {
                    "subjectId": variant.get("subjectId"),
                    "language": variant.get("language"),
                    "detailPath": variant.get("detailPath") or "",
                    "original": bool(variant.get("isOriginal") or variant.get("original")),
                }
            )
    elif dubs:
        for dub in dubs:
            available_variants.append(
                {
                    "subjectId": dub.get("subjectId"),
                    "language": dub.get("language"),
                    "detailPath": dub.get("detailPath") or "",
                    "original": bool(dub.get("original")),
                }
            )

    return {
        "ok": True,
        "tmdbId": tmdbId,
        "subjectId": embed_data.get("subjectId") or chosen_variant.get("subjectId"),
        "type": type,
        "title": embed_data.get("title") or title_hint,
        "year": embed_data.get("year"),
        "poster": embed_data.get("poster"),
        "detailPath": embed_data.get("dp") or chosen_variant.get("detailPath") or "",
        "season": selected_season,
        "episode": selected_episode,
        "language": chosen_variant.get("language") if chosen_variant else None,
        "availableVariants": available_variants,
        "availableLanguages": [
            v.get("language") for v in available_variants if v.get("language")
        ],
        "mode": embed_data.get("mode"),
        "totalStreams": len(streams),
        "streams": streams,
        "selected": selected_stream,
        "mp4": selected_stream.get("url") if selected_stream else None,
        "proxyUrl": selected_stream.get("proxyUrl") if selected_stream else None,
        "upstreamProxyUrl": selected_stream.get("upstreamProxyUrl")
        if selected_stream
        else None,
        "fallbackChain": ["url", "proxyUrl", "upstreamProxyUrl"],
        "watchUrl": _watch_url(request, tmdbId, subjectId, type, selected_season, selected_episode, chosen_variant.get("language") if chosen_variant else None, quality),
        "captions": captions,
        "dubs": dubs,
    }


app.add_api_route("/play", stream, methods=["GET"])


WATCH_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>NetMirror Player</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin: 0; background: #0b0b0f; color: #e9e9ee; font: 14px/1.5 system-ui, sans-serif; }
  header { padding: 12px 16px; border-bottom: 1px solid #23232c; display: flex; gap: 12px; align-items: center; }
  header h1 { font-size: 15px; margin: 0; font-weight: 700; }
  header .title { color: #9a9aa8; font-size: 13px; }
  #wrap { max-width: 1100px; margin: 0 auto; padding: 16px; }
  video { width: 100%; background: #000; border-radius: 10px; }
  .row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 12px; }
  button, select { background: #1b1b24; color: #e9e9ee; border: 1px solid #2e2e3a; border-radius: 8px; padding: 7px 12px; font-size: 13px; cursor: pointer; }
  button.active { border-color: #ff6b00; color: #ff8a33; }
  .status { margin-top: 10px; font-size: 13px; }
  .status.err { color: #ff6b6b; }
  .status.ok { color: #59d17f; }
  #log { margin-top: 14px; background: #12121a; border: 1px solid #23232c; border-radius: 10px; padding: 12px; font: 12px/1.5 ui-monospace, Menlo, monospace; white-space: pre-wrap; color: #9a9aa8; max-height: 220px; overflow: auto; }
  .hint { color: #6f6f80; font-size: 12px; margin-top: 8px; }
</style>
</head>
<body>
<header>
  <h1>NetMirror Player</h1>
  <span class="title" id="heading"></span>
</header>
<div id="wrap">
  <video id="video" controls playsinline preload="metadata"></video>
  <div class="row">
    <label>Quality <select id="quality"></select></label>
    <span id="langs"></span>
    <button id="reload">Reload stream</button>
  </div>
  <div id="status" class="status"></div>
  <div class="hint">If this plays here but not in your app, your app/iframe is the problem. If it fails here too, the CDN is blocking your network.</div>
  <div id="log">Ready.</div>
</div>
<script>
(function () {
  const params = new URLSearchParams(location.search);
  const get = (k, d) => (params.get(k) !== null ? params.get(k) : (d !== undefined ? d : ""));
  const video = document.getElementById("video");
  const statusEl = document.getElementById("status");
  const logEl = document.getElementById("log");
  const qualityEl = document.getElementById("quality");
  const langsEl = document.getElementById("langs");
  const heading = document.getElementById("heading");

  let state = { streams: [], captions: [], selected: null, langs: [], meta: {} };

  function log(msg) {
    const t = new Date().toLocaleTimeString();
    logEl.textContent += "\\n[" + t + "] " + msg;
    logEl.scrollTop = logEl.scrollHeight;
  }
  function setStatus(msg, cls) {
    statusEl.textContent = msg || "";
    statusEl.className = "status" + (cls ? " " + cls : "");
  }

  function streamQuery(extra) {
    const q = new URLSearchParams();
    ["tmdbId", "subjectId", "type", "season", "episode", "lang", "quality", "dp"].forEach(k => {
      const v = get(k);
      if (v !== "") q.set(k, v);
    });
    q.set("fresh", "true");
    if (extra) for (const k in extra) q.set(k, extra[k]);
    return q.toString();
  }

  async function loadStream(extra) {
    setStatus("Resolving stream…");
    log("GET /stream?" + streamQuery(extra));
    let data;
    try {
      const res = await fetch("/stream?" + streamQuery(extra), { cache: "no-store" });
      data = await res.json();
      if (!res.ok || data.ok === false) throw new Error(data.reason || ("HTTP " + res.status));
    } catch (e) {
      log("resolve error: " + e.message);
      setStatus("Could not resolve a stream: " + e.message, "err");
      return;
    }
    state.streams = data.streams || [];
    state.captions = data.captions || [];
    state.selected = data.selected || state.streams[0] || null;
    state.langs = data.availableLanguages || [];
    state.meta = data;
    heading.textContent = (data.title || "") + (data.year ? " (" + data.year + ")" : "") +
      (data.season ? " · S" + data.season + "E" + data.episode : "");
    log("resolved: " + state.streams.length + " quality option(s), " +
        state.captions.length + " subtitle(s), language=" + (data.language || "?"));
    renderQualities();
    renderLangs();
    if (state.selected) playStream(state.selected);
    else setStatus("No playable streams returned.", "err");
  }

  function renderQualities() {
    qualityEl.innerHTML = "";
    state.streams.forEach((s, i) => {
      const opt = document.createElement("option");
      opt.value = String(i);
      opt.textContent = (s.resolution ? s.resolution + "p" : "auto") + (s.size ? " · " + fmtSize(s.size) : "");
      qualityEl.appendChild(opt);
    });
    const idx = state.streams.indexOf(state.selected);
    if (idx >= 0) qualityEl.value = String(idx);
  }
  function fmtSize(b) { const gb = b / 1e9; return gb >= 1 ? gb.toFixed(1) + " GB" : (b / 1e6).toFixed(0) + " MB"; }

  function renderLangs() {
    langsEl.innerHTML = "";
    state.langs.forEach(lang => {
      const b = document.createElement("button");
      b.textContent = lang;
      if ((state.meta.language || "").toLowerCase() === lang.toLowerCase()) b.className = "active";
      b.onclick = () => loadStream({ lang: lang });
      langsEl.appendChild(b);
    });
  }

  // Try direct CDN → this API proxy → upstream proxy. First that plays wins.
  function candidatesFor(s) {
    const list = [];
    if (s.url) list.push({ src: s.url, label: "direct CDN" });
    if (s.proxyUrl) list.push({ src: s.proxyUrl, label: "api proxy" });
    if (s.upstreamProxyUrl) list.push({ src: s.upstreamProxyUrl, label: "upstream proxy" });
    return list;
  }

  function playStream(s) {
    const cands = candidatesFor(s);
    let i = 0;
    const tryNext = () => {
      if (i >= cands.length) {
        setStatus("All sources failed. The CDN may be blocking this network or the URL expired. Try Reload.", "err");
        log("all sources failed for " + (s.resolution || "auto"));
        return;
      }
      const c = cands[i++];
      log("try " + c.label + ": " + c.src.slice(0, 90) + "…");
      setStatus("Trying " + c.label + "…");
      video.src = c.src;
      video.load();
      const onErr = () => { video.removeEventListener("error", onErr); log(c.label + " failed"); tryNext(); };
      video.addEventListener("error", onErr);
      video.play().then(() => {
        video.removeEventListener("error", onErr);
        setStatus("Playing via " + c.label + (s.resolution ? " (" + s.resolution + "p)" : ""), "ok");
        log("playing via " + c.label);
      }).catch(() => { /* autoplay may be blocked; error handler or controls handle it */ });
    };
    attachCaptions(s);
    tryNext();
  }

  function attachCaptions(s) {
    Array.from(video.querySelectorAll("track")).forEach(t => t.remove());
    state.captions.slice(0, 40).forEach((cap, idx) => {
      const track = document.createElement("track");
      track.kind = "subtitles";
      track.label = cap.name || cap.lang || ("Sub " + (idx + 1));
      track.srclang = cap.lang || "und";
      track.src = cap.proxyUrl || cap.url;
      if (idx === 0) track.default = true;
      video.appendChild(track);
    });
  }

  qualityEl.onchange = () => { const s = state.streams[Number(qualityEl.value)]; if (s) { state.selected = s; playStream(s); } };
  document.getElementById("reload").onclick = () => loadStream();

  video.addEventListener("error", () => {
    if (!video.currentSrc) return;
    log("video element error, code=" + (video.error && video.error.code));
  });

  loadStream();
})();
</script>
</body>
</html>
"""


@app.get("/watch", response_class=HTMLResponse)
async def watch():
    return HTMLResponse(WATCH_HTML)


app.add_api_route("/player", watch, methods=["GET"])


@app.api_route("/proxy", methods=["GET", "HEAD"])
async def proxy(
    request: Request,
    url: str = Query(..., min_length=1),
    referer: Optional[str] = Query(None, description="Optional Referer to send upstream"),
):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ApiError(400, "Invalid URL scheme")
    if parsed.port and parsed.port not in (80, 443):
        raise ApiError(400, "Only standard HTTP/HTTPS ports are allowed")
    if not _host_allowed(parsed.hostname):
        raise ApiError(403, "Host not in proxy allowlist")

    client = _get_client()
    fwd: dict[str, str] = {}
    if "range" in request.headers:
        fwd["Range"] = request.headers["range"]
    if "if-range" in request.headers:
        fwd["If-Range"] = request.headers["if-range"]
    ref = referer or NETMIRROR_BASE + "/"
    if ref.startswith("http://") or ref.startswith("https://"):
        fwd["Referer"] = ref

    method = "HEAD" if request.method == "HEAD" else "GET"
    upstream_request = client.build_request(method, url, headers=fwd)

    try:
        upstream_response = await client.send(upstream_request, stream=True)
    except httpx.TimeoutException:
        raise ApiError(504, "Upstream timed out")
    except httpx.RequestError as exc:
        raise ApiError(502, f"Network error: {str(exc)[:150]}")

    if upstream_response.status_code >= 400:
        code = upstream_response.status_code
        await upstream_response.aclose()
        if code == 429:
            raise ApiError(429, "Upstream CDN rate limited this request")
        raise ApiError(code if code in (400, 403, 404, 416) else 502, f"Upstream returned {code}")

    has_encoding = bool(upstream_response.headers.get("content-encoding"))
    out_headers: dict[str, str] = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Expose-Headers": (
            "Content-Length, Content-Range, Accept-Ranges, Content-Type"
        ),
        "Accept-Ranges": "bytes",
    }
    for header in (
        "content-length",
        "content-type",
        "content-range",
        "accept-ranges",
        "content-disposition",
        "cache-control",
        "etag",
        "last-modified",
    ):
        if header == "content-length" and has_encoding:
            continue
        value = upstream_response.headers.get(header)
        if value:
            out_headers[header] = value

    if request.method == "HEAD":
        await upstream_response.aclose()
        return Response(status_code=upstream_response.status_code, headers=out_headers)

    async def gen():
        try:
            async for chunk in upstream_response.aiter_bytes():
                yield chunk
        finally:
            await upstream_response.aclose()

    return StreamingResponse(
        gen(),
        status_code=upstream_response.status_code,
        headers=out_headers,
    )
