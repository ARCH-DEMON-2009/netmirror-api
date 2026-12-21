# NetMirror API Guide

Base URL (after deploying to Vercel):

```
https://YOUR-PROJECT.vercel.app
```

All endpoints are `GET`, return JSON, and allow cross-origin requests (`Access-Control-Allow-Origin: *`), so you can call them directly from a web app, mobile web view, React Native, or any HTTP client.

- Interactive Swagger UI: `https://YOUR-PROJECT.vercel.app/docs`
- Health check: `GET /health`

---

## What this API gives your app

1. **Search** any movie or series (`/search`)
2. **Browse the full catalog** of movies and TV series with filters and pagination (`/discover`)
3. **Trending, home rails, hero banners and curated lists** (`/trending`, `/home`, `/hero`, `/curated/{tab}`)
4. **Full title metadata** including cast, genres, seasons, recommendations (`/title/{type}/{tmdbId}`, `/season/{type}/{tmdbId}/{season}`)
5. **Available languages / dubs** for a title (`/variants`)
6. **Playable stream URLs** at every quality plus subtitles (`/stream`)
7. **Range-enabled media proxy** as a fallback if a client cannot load a direct CDN URL (`/proxy`)

---

## Quick start (movies and series app)

### 1. Search

```bash
curl "https://YOUR-PROJECT.vercel.app/search?q=avatar"
```

```js
const res = await fetch(`${BASE_URL}/search?q=${encodeURIComponent(query)}&page=1`);
const data = await res.json();
// data.items = [{ tmdbId, type, title, year, poster, rating, overview, subjectId, detailPath, variants }]
```

### 2. Browse everything

```bash
# Movies, page 1
curl "https://YOUR-PROJECT.vercel.app/discover?type=movie&sort=popularity&page=1"

# TV series, page 1
curl "https://YOUR-PROJECT.vercel.app/discover?type=tv&sort=popularity&page=1"
```

The response contains `page`, `totalPages`, `totalResults`, and `items`. Loop `page` from `1` to `totalPages` to walk the entire available catalog (tens of thousands of titles).

### 3. Get title details and episodes

```bash
curl "https://YOUR-PROJECT.vercel.app/title/movie/597"
curl "https://YOUR-PROJECT.vercel.app/title/tv/1396"
curl "https://YOUR-PROJECT.vercel.app/season/tv/1396/1"
```

### 4. Get playable streams

```bash
# Movie
curl "https://YOUR-PROJECT.vercel.app/stream?tmdbId=597&type=movie&quality=1080"

# TV episode
curl "https://YOUR-PROJECT.vercel.app/stream?tmdbId=1396&type=tv&season=1&episode=1&quality=720"

# Choose a language (Hindi dub, etc.)
curl "https://YOUR-PROJECT.vercel.app/stream?tmdbId=1396&type=tv&season=1&episode=1&lang=Hindi"

# Direct subjectId from /home, /search, /variants or /title
curl "https://YOUR-PROJECT.vercel.app/stream?subjectId=838354851242329272&type=tv&season=1&episode=1"
```

The response has sorted `streams` (highest resolution first), a `selected` stream based on your `quality` parameter, and `captions` with subtitle URLs.

### 5. Play it

```js
const streamRes = await fetch(
  `${BASE_URL}/stream?tmdbId=1396&type=tv&season=1&episode=1&quality=720`
);
const data = await streamRes.json();

if (!data.ok) throw new Error(data.reason);

const video = document.querySelector("video");
video.src = data.selected.url;          // direct CDN URL, works in browsers (CORS enabled)
video.play();

// Optional subtitles (WebVTT/SRT track)
data.captions.forEach((c) => {
  const track = document.createElement("track");
  track.kind = "subtitles";
  track.label = c.name;
  track.srclang = c.lang;
  track.src = c.proxyUrl;               // proxied so browsers can fetch it cross-origin
  video.appendChild(track);
});
```

**Important:** stream URLs are signed and expire after a short period. Call `/stream` again before starting playback and when resuming old content instead of storing URLs forever.

If a direct CDN URL fails to load on a particular device/network, retry with `selected.proxyUrl` (or any `streams[i].proxyUrl`). The proxy forwards `Range` requests and returns proper `206 Partial Content`, so seeking works.

---

## Endpoint reference

### `GET /health`

Returns `{ "ok": true, "service": "netmirror-api", "version": "6.0.0" }`.

### `GET /`

With no parameters, returns API info and an endpoint map.
With `tmdbId` or `subjectId`, behaves as a legacy resolver (language variants for `tmdbId`, qualities for `subjectId`). New apps should use `/stream`.

### `GET /search`

Search movies and series.

| Param | Type | Required | Description |
|---|---|---|---|
| `q` | string | yes | Search text (e.g. `avatar`, `breaking bad`). `query` is accepted as an alias. |
| `page` | int | no | Page number, default `1` |

Response fields: `ok`, `query`, `page`, `totalPages`, `items[]`.

Each item contains `tmdbId`, `type` (`movie`/`tv`), `title`, `year`, `poster`, `rating`, `overview`, `popularity`, `votes`, `streamable`, `subjectId`, `detailPath`, and `variants[]` (language-specific subject IDs).

### `GET /discover`

Browse the full available catalog with filters.

| Param | Type | Description |
|---|---|---|
| `type` | `movie` \| `tv` | Media type. Default `movie`. |
| `page` | int | Page number, default `1` |
| `sort` | `popularity` \| `release` \| `rating` | Sort order |
| `genre` | string/int | Genre name (`Action`, `Comedy`, `Drama`, `Sci-Fi`, `Anime`, ...) or TMDB genre id (`28`, `35`, ...) |
| `year_from` | int | Minimum release year |
| `year_to` | int | Maximum release year |
| `country` | string | 2-letter country code, e.g. `KR` for Korean series |
| `region` | string | 2-letter region code, e.g. `IN`, `US` |
| `platform` | string | `Netflix`, `PrimeVideo`, `Crunchyroll`, etc. |

Examples:

```bash
# Action movies sorted by popularity
/discover?type=movie&genre=Action&sort=popularity&page=1

# New releases in 2025-2026
/discover?type=movie&sort=release&year_from=2025&year_to=2026&page=1

# Korean drama series
/discover?type=tv&country=KR&sort=popularity&page=1

# Netflix movies
/discover?type=movie&platform=Netflix&region=IN&page=1

# Anime series
/discover?type=tv&genre=Animation&sort=popularity&page=1
```

Response: `ok`, `page`, `totalPages`, `totalResults`, `platform`, `type`, `items[]`.

### `GET /trending`

| Param | Type | Description |
|---|---|---|
| `window` | `day` \| `week` | Trending window, default `day` |
| `page` | int | Page number, default `1` |

Response: `ok`, `window`, `page`, `totalPages`, `items[]`.

### `GET /home`

Returns server-curated home rails, including native/direct titles that are not in TMDB (`tmdbId: 0`, use their `subjectId` with `/stream`).

Response: `{ rails: [{ title, items: [...] }] }`.

Each item has `tmdbId`, `type`, `title`, `year`, `poster`, `backdrop`, `rating`, and usually `subjectId` and `detailPath`.

### `GET /hero`

Hero banner titles.

| Param | Type | Description |
|---|---|---|
| `platform` | string | Optional, e.g. `Netflix` |
| `type` | `movie` \| `tv` | Optional filter |
| `country` | string | Optional 2-letter code, e.g. `KR` |

Response: `ok`, `platform`, `items[]` with `tmdbId`, `type`, `title`, `year`, `backdrop`, `overview`, `rating`.

### `GET /curated/{tab}`

Curated lists and rails. Example tabs: `trending`, `netflix`, `prime`, `anime`, `kdrama`, `new-releases`. Tab names are passed through to the upstream catalog and are case-sensitive where applicable.

Response includes `hero[]` and `rails[]`.

### `GET /variants` (alias: `/resolve`)

All language/dub variants for a title.

| Param | Type | Required | Description |
|---|---|---|---|
| `tmdbId` | int | yes | TMDB id |
| `type` | `movie` \| `tv` | no | Default `movie` |

Response:

```json
{
  "ok": true,
  "tmdbId": 597,
  "type": "movie",
  "title": "Titanic",
  "defaultSubjectId": "5390197429792821032",
  "defaultDetailPath": "titanic-m7a9yt0abq6",
  "totalVariants": 12,
  "variants": [
    {
      "subjectId": "5390197429792821032",
      "dubSubjectId": "5390197429792821032",
      "language": "Default",
      "isOriginal": false,
      "detailPath": "titanic-m7a9yt0abq6"
    },
    {
      "subjectId": "5089465579589829680",
      "language": "Hindi dub",
      "detailPath": "titanic-Wv5kKBZNX36"
    }
  ]
}
```

### `GET /title/{type}/{tmdbId}`

Full metadata for a movie or series: overview, poster, backdrop, year, rating, runtime, genres, cast, trailer key, seasons, recommendations, and a `catalog` block with `streamable`, `subjectId`, `detailPath`, `variants[]`, and `audioLangs[]`.

```bash
/title/movie/597
/title/tv/1396
```

### `GET /season/{type}/{tmdbId}/{season}`

Episode list and season metadata for a series.

```bash
/season/tv/1396/1
```

Response: `ok`, `season`, `name`, `overview`, `episodes[]` where each episode has `episode`, `name`, `overview`, `airDate`, `runtime`, `still`, `rating`.

> If the upstream has no episode metadata for a season, you can still call `/stream` with the season and episode numbers and it will resolve playable streams.

### `GET /stream` (alias: `/play`)

Resolves playable streams. Provide **either** `tmdbId` **or** `subjectId`.

| Param | Type | Required | Description |
|---|---|---|---|
| `tmdbId` | int | option A | TMDB id of the title |
| `type` | `movie` \| `tv` | no | Default `movie` |
| `subjectId` | string | option B | Direct upstream subject id (from `/home`, `/search`, `/variants`, `/title`) |
| `dp` | string | no | `detailPath` (optional, passed to upstream; safe to include) |
| `season` | int | TV only | Season number, default `1` for TV |
| `episode` | int | TV only | Episode number, default `1` for TV |
| `lang` / `language` | string | no | Preferred language, e.g. `Hindi`, `English`, `Default`, `Tamil`, `Spanish`. Partial match works (`Hindi` matches `Hindi dub`). Defaults to the title's default/original variant. |
| `quality` | string | no | `best`/`auto` or a resolution: `1080`, `720`, `480`, `360` |
| `fresh` | bool | no | `true` asks upstream to bypass cache and mint new signatures |

Response:

```json
{
  "ok": true,
  "tmdbId": 1396,
  "subjectId": "6207982430134357800",
  "type": "tv",
  "title": "Breaking Bad S1-S5",
  "year": "2008",
  "poster": "https://...",
  "detailPath": "breaking-bad-ej6Bp0MCAo7",
  "season": 1,
  "episode": 1,
  "language": "Default",
  "availableVariants": [
    { "subjectId": "6207982430134357800", "language": "Default", "detailPath": "...", "original": false },
    { "subjectId": "1382465867459478920", "language": "Hindi dub", "detailPath": "...", "original": false }
  ],
  "availableLanguages": ["Default", "Arabic sub", "French dub", "Hindi dub"],
  "mode": "proxy",
  "totalStreams": 4,
  "streams": [
    {
      "resolution": 1080,
      "size": 1439519712,
      "codec": null,
      "id": "1410070013112977200",
      "url": "https://bcdn...hakunaymatata.com/...mp4?sign=...&t=...",
      "proxyUrl": "https://YOUR-PROJECT.vercel.app/proxy?url=https%3A%2F%2F...",
      "proxyPath": "/proxy?url=https%3A%2F%2F..."
    }
  ],
  "selected": {
    "resolution": 720,
    "url": "https://...",
    "proxyUrl": "https://.../proxy?url=..."
  },
  "mp4": "https://...",
  "captions": [
    {
      "lang": "en",
      "name": "English",
      "url": "https://cacdn...hakunaymatata.com/...srt?...",
      "proxyUrl": "https://YOUR-PROJECT.vercel.app/proxy?url=https%3A%2F%2F...",
      "proxyPath": "/proxy?url=https%3A%2F%2F..."
    }
  ],
  "dubs": [
    { "subjectId": "...", "language": "Original Audio", "detailPath": "...", "original": true }
  ]
}
```

Field guide:

- `streams` — all available qualities, highest first.
- `selected` — the stream matching `quality` (or the highest one if `quality` is omitted / `best`).
- `url` — direct CDN MP4 URL. The CDN sends `Access-Control-Allow-Origin: *`, so browsers can play it directly. Use this first.
- `proxyUrl` — absolute URL through this API's `/proxy`. Use as a fallback if the direct URL fails (network restriction, CORS issue, etc.). It supports HTTP Range so seeking works.
- `captions` — subtitles with direct `url` and CORS-friendly `proxyUrl`.
- `availableVariants` / `availableLanguages` — pass any language to `lang` to switch audio/dub.
- `dubs` — dub list reported by upstream for the resolved title.

Error responses are JSON: `{ "ok": false, "reason": "..." }` with an appropriate HTTP status (`400`, `404`, `429`, `502`, `504`). When a requested `lang` is unavailable, the response includes `availableLanguages`.

### `GET /proxy`

Streams upstream media or subtitles through the API.

| Param | Type | Required | Description |
|---|---|---|---|
| `url` | string | yes | Full upstream URL to fetch. Only allowlisted hosts are accepted (`*.hakunaymatata.com`, `*.aoneroom.com`, NetMirror mirror domains, plus `PROXY_ALLOWED_HOSTS`). |

Headers forwarded: `Range`, `If-Range`. Response preserves `Content-Length`, `Content-Type`, `Content-Range`, `Accept-Ranges`, and adds CORS headers. Supports `HEAD`.

> Prefer direct `url` from `/stream` for video playback. Use `/proxy` only as a fallback, because streaming video through a serverless function consumes bandwidth and function time.

---

## App integration blueprint

### Home screen

1. Call `/home` for rails, `/hero` for the hero banner, and `/trending?window=week` for trending.
2. Render posters directly from the `poster` URLs (TMDB / CDN images work in `<img>` tags without a proxy).
3. For an item:
   - If it has a `tmdbId > 0`, open details with `/title/{type}/{tmdbId}`.
   - If it has `subjectId` (including `tmdbId: 0` native items), go straight to `/stream?subjectId=...&type=...`.

### Search screen

- Debounce input, call `/search?q=...&page=1`.
- Render `items`; selecting an item opens details using `tmdbId` + `type`.

### Browse / category screen

- Call `/discover` with `type`, filters, and `page`.
- Use `totalPages` for infinite scroll or pagination. This covers all available movies and series in the catalog.

### Details screen

- Movie: `/title/movie/{tmdbId}` → show metadata, then Play → `/stream?tmdbId={tmdbId}&type=movie&quality=best`.
- Series: `/title/tv/{tmdbId}` → show seasons; on season select call `/season/tv/{tmdbId}/{season}`; on episode select call `/stream?tmdbId={tmdbId}&type=tv&season={s}&episode={e}&quality=best`.
- Language picker: use `catalog.variants` / `/variants` languages, then pass `lang=<language>` to `/stream`.

### Player checklist ("make sure it plays properly")

1. Always fetch a fresh `/stream` response right before playback; signed URLs expire.
2. Use `data.selected.url` first.
3. Listen for the video `error` event; if it fails, retry with `data.selected.proxyUrl`.
4. If the proxy still fails, retry once with `/stream?...&fresh=true` to get new signatures, and optionally try the next quality down.
5. For TV, use `/season/.../{season}` to populate the episode list and include `season` + `episode` in `/stream`.
6. Add captions via `<track src={caption.proxyUrl}>`; direct caption URLs may be blocked by cross-origin rules.
7. Check `data.ok` before using the response and surface `data.reason` on failure.

### Minimal player helper

```js
const BASE = "https://YOUR-PROJECT.vercel.app";

export async function playTitle(videoEl, params) {
  const qs = new URLSearchParams(params);
  const res = await fetch(`${BASE}/stream?${qs}`);
  const data = await res.json();
  if (!data.ok) throw new Error(data.reason);

  const sources = [data.selected?.url, data.selected?.proxyUrl].filter(Boolean);
  let index = 0;

  const tryNext = () => {
    if (index >= sources.length) return;
    videoEl.src = sources[index++];
    videoEl.play().catch(() => {});
  };

  videoEl.onerror = tryNext;
  tryNext();

  return data;
}
```

---

## Deployment on Vercel

This repository is already configured for Vercel:

- `api/index.py` — FastAPI app (self-contained serverless entrypoint)
- `main.py` — re-exports `app` so `uvicorn main:app` still works locally
- `vercel.json` — routes every path to the Python function and sets `maxDuration` to 60s
- `requirements.txt` — Python dependencies

Steps:

1. Push this repository to GitHub/GitLab/Bitbucket.
2. In Vercel, **Add New → Project** and import the repository.
3. Keep the default settings (Framework Preset: Other / no build command needed). Vercel detects `api/index.py` and installs `requirements.txt`.
4. Deploy. Your base URL is `https://<project-name>.vercel.app`.
5. Verify:
   - `https://<project-name>.vercel.app/health` → `{"ok":true,...}`
   - `https://<project-name>.vercel.app/search?q=avatar` → results
   - `https://<project-name>.vercel.app/stream?tmdbId=597&type=movie` → streams

Optional environment variables (Vercel → Project → Settings → Environment Variables):

| Variable | Default | Purpose |
|---|---|---|
| `NETMIRROR_BASE` | `https://net79.cc` | Upstream API base. Change if the upstream domain rotates. |
| `PROXY_ALLOWED_HOSTS` | built-in allowlist | Comma-separated extra hostnames allowed through `/proxy` (subdomains included). |
| `HTTP_PROXY` / `HTTPS_PROXY` | unset | Optional outbound proxy for upstream requests. |
| `SSL_CA_BUNDLE` | unset | Optional custom CA bundle path. |

Local development:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 4000
```

---

## Notes and limits

- **Expiring URLs:** CDN stream URLs carry `sign` and `t` query parameters. Refetch `/stream` for every new playback session.
- **Upstream availability:** Catalog and streams come from the upstream service. If upstream rotates its domain, set `NETMIRROR_BASE` in Vercel and redeploy.
- **Rate limits:** If upstream/CDN returns `429`, wait briefly and retry (or use another quality/direct URL). Responses use `{ "ok": false, "reason": "..." }` with status `429`.
- **Vercel function duration:** `vercel.json` sets `maxDuration: 60`. Long video streaming through `/proxy` is limited by that duration, which is why direct CDN URLs are recommended for playback.
- **No API key required.**
