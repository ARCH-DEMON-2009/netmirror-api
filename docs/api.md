# NetMirror API — Complete Build Guide

A single-file FastAPI service that exposes a browsable movies / series / anime catalog and resolves **playable stream URLs** (multi-quality + subtitles + language dubs) for your app.

This document is written so another engineer or AI agent can build a complete streaming app from it end-to-end.

---

## 1. Base URL

**Live production (verified working):**

```
https://zxkai-tv.vercel.app
```

- Swagger UI: `https://zxkai-tv.vercel.app/docs`
- Health: `https://zxkai-tv.vercel.app/health` → `{"ok":true,"service":"netmirror-api","version":"6.0.0"}`

> ⚠️ The Render URL previously shared (`https://utttttttttttttttttttttttttttttttttk-api-1.onrender.com`) is **not this service** — it serves a different "Utkarsh API Server". Use the Vercel URL above, or redeploy this repository to Render with the `Procfile` included (see §10).

All examples below use `BASE=https://zxkai-tv.vercel.app`. Never hardcode a preview/localhost host into the app; store `BASE` in config.

---

## 2. Conventions

- **Every endpoint is `GET`** and returns JSON.
- **CORS:** every response includes `Access-Control-Allow-Origin: *`, so the API is callable directly from a browser, WebView, React Native, Flutter, etc.
- **Envelope:** most responses include `"ok": true|false`. Errors include `"ok": false` and a human-readable `"reason"`.
- **Media items** are identified by one of:
  - `tmdbId` (integer, TMDB id) — used with `/title`, `/season`, `/variants`, `/stream?tmdbId=`.
  - `subjectId` (string) — the provider's internal id, used with `/stream?subjectId=`.
  - `detailPath` (string slug) — optional, improves `/stream` reliability.
- **Pagination:** list endpoints accept `page` (1-based) and return `totalPages` (and sometimes `totalResults`). Loop `page` until `page > totalPages`.
- **Item portability:** an item returned by one endpoint may only carry *some* of these fields. See §4 for where `subjectId` / `streamable` are guaranteed.

### Error shape

```json
{ "ok": false, "reason": "Language 'Klingon' is not available for this title",
  "availableLanguages": ["Default", "Hindi"] }
```

| Status | Meaning |
|--------|---------|
| `400` | Bad/missing parameters (missing `q`, unknown genre, both `tmdbId` and `subjectId`, …) |
| `403` | `/proxy` tried a host outside its allowlist |
| `404` | Resource not found, language unavailable, or no playable source |
| `422` | FastAPI parameter validation (returns `errors: [{field, message}]`) |
| `429` | The media CDN / upstream is rate-limiting this IP (see §7.3) |
| `502` | Upstream returned an error / invalid JSON |
| `504` | Upstream timed out |

---

## 3. Endpoint index

| Endpoint | Purpose |
|----------|---------|
| `GET /health` | Liveness + version |
| `GET /` | Self-description / endpoint index (or legacy resolver — see §8) |
| `GET /tabs` | All home tabs/categories (20) with labels, colors, logos |
| `GET /home` | Netflix-style home rails (33 rails) |
| `GET /hero` | Hero banner items |
| `GET /trending?window=day\|week&page=` | Trending titles |
| `GET /curated/{tab}` | Curated rails for a tab id from `/tabs` |
| `GET /explore/categories` | List of valid explore category slugs |
| `GET /explore/{category}?page=` | Native catalog by language/type (full crawlable lists) |
| `GET /discover?type=&page=&sort=&genre=&year_from=&year_to=&country=&region=&platform=` | Full TMDB catalog with filters |
| `GET /search?q=&page=` | Search movies + series + anime |
| `GET /title/{media_type}/{tmdb_id}` | Full metadata + playability (`catalog`) + recommendations |
| `GET /season/{media_type}/{tmdb_id}/{season}` | Episode list for a season |
| `GET /variants?tmdbId=&type=` | Available languages/dubs (subject ids) |
| `GET /streamable?items=movie:597,tv:1396` | Batch-check playability (max 60) |
| `GET /stream` | **Resolve playable streams** (multi-quality, captions, dubs, proxy fallbacks) |
| `GET /play` | Alias of `/stream` |
| `GET /watch` | Built-in HTML player page (plays from the user's browser IP) |
| `GET /proxy?url=` | Range-enabled CORS proxy for media + subtitles |

---

## 4. Where do `subjectId`, `detailPath`, and `streamable` come from?

This matters for building a reliable UI. Different endpoints expose different fields:

| Source | `subjectId` | `detailPath` | `streamable` | Notes |
|--------|:-----------:|:------------:|:------------:|-------|
| `/search` items | ✅ | ✅ | ✅ | **Best source for direct playback.** |
| `/home` rails items | ✅ | ⚠️ may be null | ❌ | `tmdbId: 0`, `source: "aoneroom-direct"`; play with `subjectId`. |
| `/curated/{tab}` native items | ✅ | ✅ | ❌ | `source: "aoneroom-direct"`, often negative `tmdbId`. |
| `/curated/{tab}` TMDB items | ❌ | ❌ | ❌ | Positive `tmdbId`; hydrate via `/title`. |
| `/explore/{category}` items | ✅ | ✅ | ❌ | Native only; play with `subjectId`. |
| `/discover` items | ❌ | ❌ | ❌ | Positive `tmdbId`; hydrate via `/title` or `/streamable`. |
| `/title/{type}/{id}` → `catalog` | ✅ | ✅ | ✅ | Authoritative playability. |
| `/variants` | ✅ (per variant) | ✅ | ❌ | Best for language selection. |
| `/trending` items | ❌* | ❌* | ❌* | Augment like `/discover`. |

**Rule of thumb for the app:**
1. If an item already has `subjectId` → call `/stream?subjectId=...&type=...`.
2. If it only has `tmdbId` → call `/title/{type}/{tmdbId}` first; if `catalog.streamable` is `true`, play with `catalog.subjectId` (or just `/stream?tmdbId=...`).
3. To grey out unplayable cards, batch-check `/streamable`.

---

## 5. Browse & discover

### 5.1 `GET /tabs`

Returns the tabs to render in the app's navigation (20 items).

```bash
curl "$BASE/tabs"
```

```json
{ "ok": true, "totalTabs": 20, "tabs": [
  { "id": "trending", "label": "Trending", "kind": "trending", "color": "#ff6b00", "order": 0 },
  { "id": "Movies", "label": "Movies", "kind": "curated", "color": "#e50914", "icon": "🎬", "order": 10 },
  { "id": "Netflix", "label": "Netflix", "kind": "provider", "color": "#e50914",
    "logoPath": "/pbpMk2JmcoNnQwx5JGpXngfoWtp.jpg", "order": 20 },
  { "id": "Hindi", "label": "Hindi", "kind": "curated", "color": "#ff9933", "icon": "🇮🇳", "order": 30 }
] }
```

`kind` values: `trending`, `curated`, `provider`, `country` (e.g. `KDrama`). `logoPath` is a TMDB path → prefix `https://image.tmdb.org/t/p/w92` (or `/w185`).

Full id list: `trending, Movies, Series, Netflix, PrimeVideo, JioHotstar, AppleTV, SonyLIV, Zee5, MX, Crunchyroll, Hindi, Tamil, Telugu, Hollywood, Korean, AnimeAll, Universes, Awards, KDrama`.

### 5.2 `GET /home`

Netflix-style home rails. 33 rails of ready-to-render cards.

```bash
curl "$BASE/home"
```

```json
{ "rails": [
  { "title": "Popular Series", "items": [
    { "tmdbId": 0, "type": "tv", "title": "Frisco King",
      "subjectId": "838354851242329272", "detailPath": null, "source": "aoneroom-direct" }
  ]}
]}
```

### 5.3 `GET /hero`

```bash
curl "$BASE/hero"                       # all
curl "$BASE/hero?platform=Netflix&type=movie&country=IN"
```
Returns hero/billboard items (same card shape as above). Optional `platform`, `type` (`movie|tv`), `country` (2-letter ISO).

### 5.4 `GET /trending`

```bash
curl "$BASE/trending?window=week&page=1"
```
Returns `items` + `totalPages`. Items are TMDB-backed → hydrate with `/title` before playback.

### 5.5 `GET /curated/{tab}`

Returns `{ ok, tab, hero, rails:[{key,title,ranked,logo,auto,items}] }` for a `/tabs` id. Ids are **case-sensitive** (`Movies`, `Netflix`, `AnimeAll`). Some curated tabs are empty for certain ids — fall back to `/discover` or `/explore`.

Rails whose `auto` starts with `auto:` (e.g. `auto: tmdbTrendingPlayable:week`) are pre-filtered to playable titles.

### 5.6 `GET /explore/categories` and `GET /explore/{category}`

The **native catalog** (titles hosted directly, reliable `subjectId`). Great for language browsing and complete pagination.

```bash
curl "$BASE/explore/categories"
curl "$BASE/explore/hindi?page=1"
curl "$BASE/explore/korean?page=3"
```

```json
{ "ok": true, "category": "hindi", "label": "Hindi",
  "page": 1, "totalPages": 25, "totalTitles": 11764, "count": 60,
  "items": [
    { "subjectId": "1725055311972548808", "detailPath": "the-wonderfools-efSi79QLq32",
      "title": "The Wonderfools", "year": "2026", "type": "tv",
      "poster": "https://pbcdnw.aoneroom.com/image/2026/06/25/e2315aea8a05b5d31c64700078ebe4a8.jpg",
      "source": "native" }
  ] }
```

Valid categories: `all, movie, tv, english, hindi, hindi-dubbed, japanese, kannada, korean, malayalam, tamil, tamil-dubbed, telugu, telugu-dubbed`.

**Play these directly:** `GET /stream?subjectId={subjectId}&type={type}&dp={detailPath}` (add `season`/`episode` for TV).

### 5.7 `GET /discover`

The complete TMDB-backed catalog with filters (tens of thousands of titles).

```bash
curl "$BASE/discover?type=movie&sort=popularity&page=1"
curl "$BASE/discover?type=tv&genre=anime&page=1"
curl "$BASE/discover?type=movie&genre=28&year_from=2020&year_to=2026&country=IN"
curl "$BASE/discover?type=tv&region=KR&platform=Netflix&sort=rating"
```

```json
{ "ok": true, "page": 1, "totalPages": 1001, "totalResults": 20001,
  "type": "movie", "platform": null,
  "items": [
    { "tmdbId": 1003596, "type": "movie", "title": "Avengers: Doomsday", "year": "2026",
      "poster": "https://image.tmdb.org/t/p/w185/....jpg", "backdrop": "...",
      "rating": 6.682, "overview": "...", "popularity": 123.4 }
  ] }
```

Parameters:
- `type` — `movie` (default) or `tv`.
- `sort` — `popularity` (default), `release`, `rating`.
- `genre` — a name (`action, adventure, animation, anime, comedy, crime, documentary, drama, family, fantasy, history, horror, music, mystery, romance, science fiction, thriller, war, western`) **or** a TMDB genre id (`28, 16, …`). Anime = `animation`/`16`.
- `year_from`, `year_to` — integers.
- `country`, `region` — 2-letter ISO codes (uppercased automatically).
- `platform` — provider name (e.g. `Netflix`, `PrimeVideo`, `Crunchyroll`).

> `/discover` items are **not** playability-annotated. Use `/title` or `/streamable` (§6) before showing a "Play" button.

### 5.8 `GET /search`

Hybrid search across movies, series and anime. **Returns playability, `subjectId` and `detailPath` directly** — the most convenient browse→play path.

```bash
curl "$BASE/search?q=one%20piece&page=1"
```

```json
{ "ok": true, "query": "one piece", "page": 1, "totalPages": 1,
  "items": [
    { "tmdbId": 37854, "type": "tv", "title": "One Piece", "year": "1999",
      "poster": "https://image.tmdb.org/t/p/w185/....jpg", "rating": 8.7, "overview": "...",
      "streamable": true, "subjectId": "2867356962868579120",
      "detailPath": "one-piece-CTqWaizwOp3",
      "variants": [{ "subjectId": "2867356962868579120", "title": "One Piece",
                     "watchUrl": "https://h5.aoneroom.com/movie/one-piece-CTqWaizwOp3" }],
      "cta": "Watch Now" }
  ] }
```

`q` is required (alias `query`). `streamable:false` items have no `subjectId`.

---

## 6. Title details, seasons, languages, playability

### 6.1 `GET /title/{media_type}/{tmdb_id}`

`media_type` = `movie` | `tv`. Returns full metadata, cast, trailers, recommendations and a `catalog` block that tells you **how to play it**.

```bash
curl "$BASE/title/movie/27205"      # Inception
curl "$BASE/title/tv/1396"          # Breaking Bad
```

```json
{ "ok": true, "type": "movie", "title": "Inception", "year": "2010",
  "overview": "...", "poster": "...", "backdrop": "...", "runtime": 148,
  "genres": [{ "id": 28, "name": "Action" }],
  "cast": [{ "personId": 6193, "name": "Leonardo DiCaprio", "character": "Dom Cobb", "photo": "..." }],
  "trailerKey": "...",
  "catalog": {
    "streamable": true,
    "subjectId": "6391474290696802080",
    "detailPath": "inception-e1BOR6f19C7",
    "variants": [ ... ],
    "audioLangs": [],
    "nativeSeasons": null
  },
  "recommendations": [{ "tmdbId": 9620, "type": "movie", "title": "Paycheck", "year": "2003", "poster": "..." }]
}
```

**Build the detail screen from this.** If `catalog.streamable` is `false`, show a "Not available" state instead of a player.

> For a title's **language list**, prefer `/variants` over `catalog.variants` — `catalog.variants` is sometimes populated with junk values.

### 6.2 `GET /season/{media_type}/{tmdb_id}/{season}`

Episode list for a TV season.

```bash
curl "$BASE/season/tv/1396/1"
```

```json
{ "ok": true, "season": 1, "name": "Season 1", "episodes": [
  { "episode": 1, "name": "Pilot", "overview": "...",
    "still": "https://image.tmdb.org/t/p/w342/....jpg", "airDate": "2008-01-20" }
] }
```

### 6.3 `GET /variants`

Available languages/dubs and their `subjectId`s.

```bash
curl "$BASE/variants?tmdbId=1396&type=tv"
```

```json
{ "ok": true, "tmdbId": 1396, "type": "tv", "title": "Breaking Bad",
  "defaultSubjectId": "...", "defaultDetailPath": "...",
  "totalVariants": 3,
  "variants": [
    { "subjectId": "...", "dubSubjectId": "...", "language": "Default", "detailPath": "..." },
    { "subjectId": "...", "dubSubjectId": "...", "language": "Hindi",  "detailPath": "..." }
  ] }
```

Use `language` values as the `lang` param on `/stream`. `/resolve` is an alias.

### 6.4 `GET /streamable` (batch playability check)

Check up to **60** titles in one call (internal concurrency 12). Use it to grey-out cards.

```bash
curl "$BASE/streamable?items=movie:27205,tv:1396,movie:157336"
```

```json
{ "ok": true, "requested": 3, "streamableCount": 2, "items": [
  { "type": "movie", "tmdbId": 27205, "title": "Inception", "streamable": true,
    "subjectId": "6391474290696802080", "detailPath": "inception-e1BOR6f19C7" },
  { "type": "tv", "tmdbId": 1396, "title": "Breaking Bad", "streamable": true,
    "subjectId": "6207982430134357800", "detailPath": "breaking-bad-ej6Bp0MCAo7" },
  { "type": "movie", "tmdbId": 157336, "title": "Interstellar", "streamable": false,
    "subjectId": null, "detailPath": null }
] }
```

`items` format: `type:tmdbId[,type:tmdbId,...]` (also accepts `-` or `/` as separator). Max `limit=60`.

---

## 7. Playback

### 7.1 `GET /stream`

Resolves fresh, signed, playable media URLs plus subtitles and language options. Accepts **either** `tmdbId` **or** `subjectId`.

| Param | Required | Description |
|-------|:--------:|-------------|
| `tmdbId` | one of | TMDB id |
| `subjectId` | one of | Provider subject id (from search/home/curated/explore) |
| `type` | – | `movie` (default) or `tv` |
| `season`, `episode` | TV | 1-based; default `1` for TV |
| `lang` / `language` | – | Preferred language from `/variants`, e.g. `Hindi` |
| `quality` | – | `best`/`auto` (default) or `2160`/`1080`/`720`/`480`/`360` |
| `dp` | – | `detailPath` hint (recommended with `subjectId`) |
| `fresh` | – | Hint to bypass upstream caches |

```bash
# Movie by TMDB id
curl "$BASE/stream?tmdbId=27205&type=movie&quality=1080"

# TV episode, Hindi dub
curl "$BASE/stream?tmdbId=1396&type=tv&season=1&episode=1&lang=Hindi"

# Native title by subject id (from /explore, /home, /curated)
curl "$BASE/stream?subjectId=1725055311972548808&type=tv&dp=the-wonderfools-efSi79QLq32&season=1&episode=1"
```

Response (abridged):

```json
{ "ok": true, "tmdbId": 27205, "subjectId": "6391474290696802080",
  "type": "movie", "title": "Inception", "year": "2010", "language": "Default",
  "season": null, "episode": null,
  "availableLanguages": ["Default", "Hindi"],
  "totalStreams": 3,
  "mode": "proxy",
  "streams": [
    { "resolution": 1080, "size": 2414667149, "codec": "h264",
      "url": "https://bcdnxw.hakunaymatata.com/...mp4?sign=...&t=...",
      "proxyUrl": "https://zxkai-tv.vercel.app/proxy?url=...",
      "proxyPath": "/proxy?url=...",
      "upstreamProxyUrl": "https://zxkai-tv.vercel.app/proxy?url=https%3A%2F%2Fnet79.cc%2Fapi%2Fproxy%2Fvideo...",
      "upstreamProxyDirect": "https://net79.cc/api/proxy/video?url=...&exp=...&sig=..." },
    { "resolution": 480, ... }, { "resolution": 360, ... }
  ],
  "selected": { "resolution": 1080, "url": "...", "proxyUrl": "...", "upstreamProxyUrl": "..." },
  "mp4": "https://bcdnxw.hakunaymatata.com/...mp4?sign=...&t=...",
  "proxyUrl": "https://zxkai-tv.vercel.app/proxy?url=...",
  "upstreamProxyUrl": "https://zxkai-tv.vercel.app/proxy?url=https%3A%2F%2Fnet79.cc%2Fapi%2Fproxy%2Fvideo...",
  "fallbackChain": ["url", "proxyUrl", "upstreamProxyUrl"],
  "watchUrl": "https://zxkai-tv.vercel.app/watch?type=movie&tmdbId=27205&lang=Default",
  "captions": [
    { "lang": "en", "name": "English",
      "url": "https://cacdn.hakunaymatata.com/subtitle/....srt?Policy=...",
      "proxyUrl": "https://zxkai-tv.vercel.app/proxy?url=...", "proxyPath": "/proxy?url=..." }
  ],
  "dubs": [ { "subjectId": "...", "language": "Hindi", "detailPath": "...", "original": false } ]
}
```

Key fields:
- `streams[]` — all qualities, **highest resolution first**. Each has a direct `url` and two proxy URLs.
- `selected` — one stream chosen by `quality` (nearest ≤ requested, else nearest available).
- `mp4` / `proxyUrl` / `upstreamProxyUrl` — shortcuts for `selected`.
- `captions[]` — subtitles (`.srt`), already proxied for CORS.
- `availableLanguages` / `dubs[]` — languages you can pass back as `lang`.

### 7.2 Playback fallback chain (implement this in the player)

> **Critical:** the media hosts (`*.hakunaymatata.com`) **block datacenter/server IPs** — they return `429` to this API's server, to Vercel's serverless functions, and to the provider's own proxy. They serve bytes normally to **residential/mobile client IPs**. Therefore **the player must fetch the video from the end user's browser/device (directly), not through any server-side proxy.** The direct `stream.url` is CORS-enabled (`Access-Control-Allow-Origin: *`) for exactly this purpose.

Try, in order, for `selected`:

```
1. stream.url               → direct CDN, fetched by the user's browser (fastest; Range works)
2. stream.proxyUrl          → this API's /proxy (server-side; may 429 from datacenter IPs)
3. stream.upstreamProxyUrl  → this API's /proxy wrapping the provider proxy (same caveat)
```

Player logic:

```ts
async function play(title) {
  // Re-resolve right before playback so signed URLs are fresh.
  const s = await getJSON(`/stream?${toQuery(title)}`);
  const candidates = [
    s.selected.url,              // ← direct, from the user's browser: primary
    s.selected.proxyUrl,
    s.selected.upstreamProxyUrl,
  ].filter(Boolean);

  for (const src of candidates) {
    try { await attachAndPlay(src); return; }
    catch (e) { /* try next candidate */ }
  }
  showError("This title can't be played right now. Please retry.");
}
```

- **Always try `selected.url` first from the browser.** Reserved for cases where the client itself is blocked should you fall back to the proxies.
- Re-call `/stream` on each `play` click and after any failure, so signed URLs are fresh.
- For TV, re-resolve `/stream` per episode.
- If you want a zero-code sanity check, open `watchUrl` (`GET /watch?...`) in a **new browser tab** — it plays the same URLs from the browser and prints a per-source attempt log. If it plays there but not in your app, the problem is your app/iframe (e.g. CSP `media-src`, or embedding in a restricted preview iframe), not the API.

### 7.3 HTTP 429 handling (important)

The media CDN (`*.hakunaymatata.com`) rate-limits aggressively. A `429 Too Many Requests` almost always means the request came from a **blocked/datacenter IP** (a server or cloud function) rather than a user's device. From this API's server (and Vercel/Render function IPs) ALL media requests return `429`, including `GET /`. That is expected and is why playback must be browser-side.

**What this API does internally:**
- On every `/stream` request, if the first `/api/embed-direct` call returns `429`, the server retries once with `fresh=true`, minting new signed URLs that are valid for ~10 minutes.
- If `embed-direct` returns `ok: false`, the server falls back to `/api/download-info?subjectId=...&_={timestamp}`, which returns fresh CDN URLs with cache-busting timestamps.
- If **both** paths fail (server still gets 429 from the CDN), the API response includes a `watchUrl` field pointing to `GET /watch?...` — the built-in HTML player that plays from the user's browser, with automatic source fallback and a diagnostic log.

If a **client** still sees `429`:

1. Retry the same URL after 1–3 s (exponential backoff, 2–3 tries).
2. Switch to the next URL in the fallback chain.
3. Re-resolve `/stream?fresh=true` to mint new URLs (the API already does this internally).
4. As a last resort, direct the user to open `/watch?...` in a browser tab — it plays from their IP and logs each attempt.

The `/proxy` endpoint returns `429` (JSON `{ok:false,reason:"Upstream CDN rate limited this request"}`) whenever the CDN refuses the server-side fetch, so catch non-2xx responses and continue down the chain.

> Verified from the build sandbox and from the deployed Vercel function: both the direct CDN and the provider proxy return `429` for server-originated requests (IP-based), while catalog, metadata and **subtitles** work everywhere. Browser/client playback of `stream.url` is the supported path.

### 7.4 Subtitles

Each `captions[]` entry has `url` (signed `.srt`) and `proxyUrl` (CORS-safe). Fetch the subtitle text and feed it to your player:

```js
const srt = await fetch(caption.proxyUrl).then(r => r.text());
// convert SRT → cues, or pass to your player's addTextTrack()
```

Captions are served with `Range` support (`206 Partial Content`).

### 7.5 `GET /proxy?url=…`

Streaming, Range-enabled, CORS-enabled reverse proxy.

```bash
curl -r 0-1023 "$BASE/proxy?url=https%3A%2F%2Fcacdn.hakunaymatata.com%2Fsubtitle%2F....srt%3FPolicy%3D..." -o part.bin
```

- Only `http`/`https`, standard ports (`80`/`443`).
- Allowlisted hosts: `*.hakunaymatata.com`, `*.aoneroom.com`, `net79.cc`, `net78.cc`, `netmirror(s).vip` (extend with env `PROXY_ALLOWED_HOSTS`, comma-separated).
- Forwards `Range` / `If-Range`, returns `206` with `Accept-Ranges: bytes`. Supports `GET` and `HEAD`.
- Returns `403` for non-allowlisted hosts.

> If the upstream redirects to another host, the server follows it internally; the allowlist check applies to the initial `url`.

### 7.6 `GET /watch` — built-in player page

A ready-made HTML player that resolves `/stream` and plays **from the user's browser**, with automatic source fallback and a diagnostic log. Great for verifying playback without writing any client code.

```
GET /watch?tmdbId=27205&type=movie
GET /watch?tmdbId=1396&type=tv&season=1&episode=1&lang=Hindi
GET /watch?subjectId=1725055311972548808&type=tv&dp=the-wonderfools-efSi79QLq32&season=1&episode=1
```

Query params mirror `/stream` (`tmdbId`, `subjectId`, `type`, `season`, `episode`, `lang`, `quality`, `dp`). `/player` is an alias.

- Open it in a **new browser tab** (not inside a restricted preview iframe).
- It tries `url` → `proxyUrl` → `upstreamProxyUrl` per quality and logs each attempt.
- If it plays here but not in your app, the API is fine and the issue is your client (CORS/CSP/iframe).
- Every `/stream` response also contains a ready-to-use `watchUrl` field for the resolved title.

---

## 8. Legacy: `/` as a resolver

`GET /` with no params returns a JSON index of endpoints. If you pass `tmdbId` **or** `subjectId` it behaves like a metadata/link resolver (variants for `tmdbId`; quality links for `subjectId`). **New clients should use `/stream` and `/variants` instead.**

---

## 9. Recommended app flows

### Browse → Detail → Play (TMDB items)

```
/tabs ─┐
/home ─┼─▶ render cards
/curated/{tab} ─┘        │
                         ▼ (user taps a card)
   card has subjectId? ──yes──▶ /stream?subjectId=…&type=…
          │no (tmdbId only)
          ▼
   /title/{type}/{tmdbId}  ── catalog.streamable?
          │false → show "Unavailable"
          │true  → /stream?tmdbId={tmdbId}&type={type}[&season&episode&lang]
          ▼
   player: try url → proxyUrl → upstreamProxyUrl
```

### Native catalog → Play (language browsing)

```
/explore/{category}?page=1..totalPages  → items(subjectId, detailPath, type)
  → /stream?subjectId=…&type=…&dp=…[&season&episode]
```

### Search → Play

```
/search?q=… → items(streamable, subjectId, detailPath)
  streamable ? /stream?subjectId=…&type=… : "Unavailable"
```

### Language selection

```
/variants?tmdbId=&type= → variants[].language
  → /stream?tmdbId=&type=&lang={language}
```

---

## 10. Deployment

### Vercel (production)

- Entrypoint: root `main.py` exports `app` (FastAPI). `vercel.json`:
  ```json
  { "$schema": "https://openapi.vercel.sh/vercel.json",
    "functions": { "main.py": { "maxDuration": 60 } } }
  ```
- Environment: `NETMIRROR_BASE=https://net79.cc` (optional; this is the default).
  Optional: `PROXY_ALLOWED_HOSTS`, `SSL_CA_BUNDLE`, `HTTP(S)_PROXY`.
- Deploy: connect the repo, framework preset "Other", no build step. Redeploy after changing `main.py`.

### Render

The included `Procfile` runs:
```
web: uvicorn main:app --host 0.0.0.0 --port $PORT
```
Create a **Python** web service pointed at this repo, set the same env vars. Make sure the service is actually running **this** repo (verify `GET /health` returns `{"service":"netmirror-api"}`).

### Local

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

`requirements.txt`: `fastapi>=0.115.0`, `uvicorn[standard]>=0.30.0`, `httpx>=0.27.0`.

---

## 11. Build-the-app blueprint

A complete client needs these screens and behaviors.

### Screens

1. **Home** — top nav from `/tabs`; a hero from `/hero`; horizontal rails from `/home`. Each card: poster, title, year.
2. **Category / Explore** — for `kind:*` tabs call `/curated/{tab}`; for a language section call `/explore/{category}` with infinite scroll using `page`→`totalPages`.
3. **Browse / Discover** — `/discover` with filter chips (type, genre, year, country, platform) and infinite scroll.
4. **Search** — `/search?q=` with debounce; show a Play affordance only when `streamable`.
5. **Detail** — `/title/{type}/{tmdbId}`; hero backdrop, synopsis, cast, `recommendations`; for TV show seasons (`/season/{type}/{id}/{season}`) and episodes; playability from `catalog.streamable`.
6. **Player** — `/stream` resolution with the fallback chain (§7.2); quality menu from `streams[]`; subtitle menu from `captions[]`; language menu from `availableLanguages`/`dubs`.
7. **Continue watching / Favorites** — persist locally (localStorage / SQLite).

### TypeScript types (generate from responses)

```ts
type MediaType = "movie" | "tv";

interface Card {
  tmdbId: number;            // 0 or negative for some native items
  type: MediaType;
  title: string;
  year?: string | null;
  poster?: string | null;
  backdrop?: string | null;
  rating?: number | null;
  overview?: string | null;
  streamable?: boolean | null;
  subjectId?: string | null;
  detailPath?: string | null;
  source?: string | null;
}

interface Rail { key?: string; title: string; items: Card[]; auto?: string; ranked?: boolean }
interface ListResponse { ok: boolean; page: number; totalPages: number; totalResults?: number; items: Card[] }

interface Stream {
  resolution: number | null;
  size: number | null;
  codec?: string | null;
  url: string;
  proxyUrl: string;
  proxyPath: string;
  upstreamProxyUrl: string | null;
  upstreamProxyDirect: string | null;
}
interface Caption { lang?: string; name?: string; url: string; proxyUrl: string }
interface StreamResponse {
  ok: boolean; title?: string; year?: string; language?: string;
  season?: number | null; episode?: number | null;
  availableLanguages: string[];
  streams: Stream[]; selected: Stream | null;
  mp4: string | null; proxyUrl: string | null; upstreamProxyUrl: string | null;
  fallbackChain: string[];
  captions: Caption[]; dubs: { subjectId: string; language: string; detailPath: string }[];
}
```

### Fetch helper

```ts
const BASE = "https://zxkai-tv.vercel.app"; // put in config/env, never hardcode per-deploy hosts
async function api<T>(path: string, params: Record<string, unknown> = {}): Promise<T> {
  const q = new URLSearchParams(
    Object.entries(params)
      .filter(([, v]) => v !== undefined && v !== null && v !== "")
      .map(([k, v]) => [k, String(v)])
  ).toString();
  const res = await fetch(`${BASE}${path}${q ? "?" + q : ""}`);
  const data = await res.json();
  if (!res.ok || data.ok === false) throw new Error(data.reason || `HTTP ${res.status}`);
  return data as T;
}
```

### Player component (pseudocode React)

```tsx
function Player({ title }: { title: { tmdbId?: number; subjectId?: string; type: MediaType; season?: number; episode?: number } }) {
  const [state, setState] = useState<"loading"|"playing"|"error">("loading");
  const [stream, setStream] = useState<StreamResponse | null>(null);
  const [src, setSrc] = useState<string | null>(null);

  const resolve = useCallback(async () => {
    setState("loading");
    try {
      const s = await api<StreamResponse>("/stream", {
        tmdbId: title.tmdbId, subjectId: title.subjectId, type: title.type,
        season: title.season, episode: title.episode, quality: "best", fresh: true,
      });
      setStream(s);
      const chain = [s.selected?.url, s.selected?.proxyUrl, s.selected?.upstreamProxyUrl].filter(Boolean) as string[];
      await tryChain(chain);
    } catch { setState("error"); }
  }, [title]);

  async function tryChain(chain: string[]) {
    for (const candidate of chain) {
      try {
        setSrc(candidate);
        await waitForPlayable(candidate); // resolves on 'loadeddata', rejects on error/429/timeout
        setState("playing");
        return;
      } catch {}
    }
    setState("error");
  }

  useEffect(() => { resolve(); }, [resolve]);
  // render <video src={src} controls crossOrigin="anonymous" /> + subtitle tracks from stream.captions
}
```

### UX rules

- Show skeletons while loading; never render a raw error object.
- If `streamable === false`, replace the Play button with a clear "Not available to stream" label.
- Debounce search (~350 ms); cache lists per `(endpoint, page)`.
- Re-resolve `/stream` on each play and after `429`/expiry; keep the player resilient via the fallback chain.
- Persist favorites/continue-watching locally; store `subjectId`/`tmdbId`+`type` so playback works offline of search.

---

## 12. Known limitations

- Playability varies per title (~half of catalog). Always gate on `catalog.streamable` / search `streamable` / `/streamable`.
- Some `catalog.variants` values are noisy; use `/variants` for languages.
- `/discover` and `/trending` items lack `subjectId`/`streamable`; hydrate via `/title`.
- Native items (`/home`, `/curated`, `/explore`) use `subjectId` and often `tmdbId: 0` or negative — **do not** route them through `/title`.
- Media CDN can return `429` under rate limiting / IP restrictions; use the fallback chain and retries.
- Curated tab ids are case-sensitive; a few tabs can be empty.

---

## 13. Quick reference

```bash
BASE=https://zxkai-tv.vercel.app

curl "$BASE/health"
curl "$BASE/tabs"
curl "$BASE/home"
curl "$BASE/explore/hindi?page=1"
curl "$BASE/discover?type=tv&genre=anime&page=1"
curl "$BASE/search?q=inception"
curl "$BASE/title/movie/27205"
curl "$BASE/season/tv/1396/1"
curl "$BASE/variants?tmdbId=1396&type=tv"
curl "$BASE/streamable?items=movie:27205,tv:1396"
curl "$BASE/stream?tmdbId=27205&type=movie&quality=1080"
curl "$BASE/stream?tmdbId=1396&type=tv&season=1&episode=1&lang=Hindi"
curl "$BASE/stream?subjectId=1725055311972548808&type=tv&dp=the-wonderfools-efSi79QLq32&season=1&episode=1"
```
**Play in a new browser tab:** open `https://zxkai-tv.vercel.app/watch?tmdbId=27205&type=movie` (the built-in player fetches video from your own device, which is required — see §7.2/§7.3).
