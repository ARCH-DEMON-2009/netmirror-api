# NetMirror API

FastAPI service powering a movies / series / anime streaming app: catalog browsing (home rails, tabs, language explore, discovery, search), title metadata and episodes, language variants, batch playability checks, and **playable stream resolution** with multi-quality URLs, subtitles and CORS-safe proxy fallbacks.

**Live base URL:** `https://zxkai-tv.vercel.app`
**Full integration guide for building the app:** **[docs/api.md](docs/api.md)**
**Swagger UI:** `https://zxkai-tv.vercel.app/docs`

## Endpoints

- `GET /health` — health check
- `GET /tabs` — navigation tabs/categories (20)
- `GET /home` — Netflix-style home rails (33)
- `GET /hero` — hero banner titles
- `GET /trending?window=week&page=1` — trending titles
- `GET /curated/{tab}` — curated rails for a `/tabs` id
- `GET /explore/categories` — valid explore slugs
- `GET /explore/{category}?page=1` — native catalog by language/type (fully paginated)
- `GET /discover?type=movie&sort=popularity&page=1` — full TMDB catalog with filters
- `GET /search?q=avatar&page=1` — search movies / series / anime (includes playability)
- `GET /title/{type}/{tmdbId}` — full metadata + playability (`catalog`)
- `GET /season/{type}/{tmdbId}/{season}` — season episodes
- `GET /variants?tmdbId=597&type=movie` — available languages / dubs
- `GET /streamable?items=movie:27205,tv:1396` — batch playability (max 60)
- `GET /stream?tmdbId=597&type=movie&quality=1080` — playable streams + captions + proxy fallbacks
- `GET /watch?tmdbId=597&type=movie` — built-in HTML player (plays from the user's browser; required because media hosts block server IPs)
- `GET /proxy?url=...` — allowlisted, Range-enabled media/subtitle proxy

`/resolve` aliases `/variants`; `/play` aliases `/stream`.

## Deploy on Vercel

This repo is preconfigured (`vercel.json`, root `main.py`, `requirements.txt`).

1. Push the repo to GitHub/GitLab/Bitbucket.
2. Import it in Vercel and deploy with the "Other" preset (no build step).
3. Use `https://YOUR-PROJECT.vercel.app` as your app's base URL.

Optional env vars: `NETMIRROR_BASE` (default `https://net79.cc`), `PROXY_ALLOWED_HOSTS`, `HTTP_PROXY`, `HTTPS_PROXY`, `SSL_CA_BUNDLE`.

## Deploy on Render

Start command (see `Procfile`): `uvicorn main:app --host 0.0.0.0 --port $PORT`. After deploying, verify `GET /health` returns `{"service":"netmirror-api"}` — if it returns something else, the service is running a different repo.

## Local development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 4000
```