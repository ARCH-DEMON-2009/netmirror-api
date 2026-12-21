# NetMirror API

FastAPI service for a movies & series app: catalog search, full discovery catalog, title metadata, seasons/episodes, language variants, and playable stream URLs (with subtitles and a Range-enabled fallback proxy).

Full integration guide: **[docs/api.md](docs/api.md)**

## Main endpoints

- `GET /health` — health check
- `GET /search?q=avatar&page=1` — search movies and series
- `GET /discover?type=movie&sort=popularity&page=1` — browse the full catalog (movies and TV)
- `GET /trending?window=week` — trending titles
- `GET /home` — home rails (includes native/direct titles)
- `GET /hero` — hero banner titles
- `GET /curated/{tab}` — curated lists
- `GET /title/{type}/{tmdbId}` — full metadata
- `GET /season/{type}/{tmdbId}/{season}` — season episodes
- `GET /variants?tmdbId=597&type=movie` — available languages / dubs
- `GET /stream?tmdbId=597&type=movie&quality=1080` — playable streams + captions
- `GET /proxy?url=...` — allowlisted media proxy with Range support

`/resolve` is an alias of `/variants`, and `/play` is an alias of `/stream`.
Swagger UI is available at `/docs`.

## Deploy on Vercel

This repo is preconfigured (`vercel.json`, `api/index.py`, `requirements.txt`).

1. Push the repo to GitHub/GitLab/Bitbucket.
2. Import it in Vercel and deploy with default settings.
3. Use `https://YOUR-PROJECT.vercel.app` as your app's base URL.

Optional env vars: `NETMIRROR_BASE` (default `https://net79.cc`), `PROXY_ALLOWED_HOSTS`, `HTTP_PROXY`, `HTTPS_PROXY`, `SSL_CA_BUNDLE`.

## Local development

```bash
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 4000
```

Or on Render: build `pip install -r requirements.txt`, start `uvicorn main:app --host 0.0.0.0 --port $PORT`.
