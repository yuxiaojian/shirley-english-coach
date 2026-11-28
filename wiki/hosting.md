# Hosting: the backend on Heroku

Started 2026-11-27. The goal is for the phone to reach Shirley over HTTPS from anywhere on Wi-Fi, without the USB
cable or the laptop. Heroku stands in for "the hosted backend" in the Phase 2 open question.

## App

| | |
| --- | --- |
| App | `<your-app>`, stack heroku-24 |
| URL | https://<your-app>.herokuapp.com/ |
| Git remote | https://git.heroku.com/<your-app>.git |
| Dyno | Basic (about $7/month, always on). Eco sleeps after 30 minutes idle and her first tap would wait ~10 s. |

## Config vars (`heroku config -a <your-app>`)

| Var | Value |
| --- | --- |
| `OPENAI_API_KEY` | **You set this:** `heroku config:set -a <your-app> OPENAI_API_KEY=sk-...` (a placeholder is set now) |
| `SHIRLEY_DEVICE_TOKEN` | Random secret, already set. Every `/api/` call must send it. Read it with `heroku config:get -a <your-app> SHIRLEY_DEVICE_TOKEN`. |
| `SHIRLEY_HOSTED` | `1`: listen on 0.0.0.0, require the token, direct mode (the server only mints Realtime secrets) |
| `SHIRLEY_SAVE_AUDIO` | `0`: no recordings on the server |
| `SHIRLEY_DAILY_SESSIONS` | Optional. Client secrets per UTC day (default 150); plus a fixed 10 per minute |
| `SHIRLEY_RT_STT_MODEL` | Optional. Say it model (default `gpt-transcribe`; fallback `gpt-live-transcribe`) |
| Model overrides | Optional, same `SHIRLEY_*` names as `server/.env.example` |

## Layout: one server, two ways to run it

`server/server.py` and `app/index.html` stay the only copy of the app. The Heroku files sit next to the server in
`server/`:

- `server/Procfile`, `server/.python-version`, `server/requirements.txt` (empty: stdlib only)
- `server/deploy.sh`: copies `server/server.py` and `app/` plus the files above into a temporary folder,
  commits it there, and pushes it to the Heroku remote. The project folder doesn't need to be a git repo.
- `server/DEPLOY.md`: how to deploy, set the key, connect the phone, read logs, and roll back

Copying at deploy time means the laptop POC and the hosted app can't drift apart.

## Server changes (in `server/server.py`, all off unless `SHIRLEY_HOSTED=1`)

1. **Bind** `0.0.0.0` when hosted; `127.0.0.1` stays the laptop default.
2. **Device token:** when `SHIRLEY_DEVICE_TOKEN` is set, every `/api/*` request needs the header
   `X-Shirley-Token`, checked with `hmac.compare_digest`. Otherwise it gets a 401. The page itself (`/`) stays
   public; it's harmless without the API.
3. **The page sends the token:** `index.html` reads `?t=<token>` once, stores it in localStorage, removes it from
   the address bar, and adds the header to every `fetch('/api/…')`. On a 401 it shows a calm bilingual message
   ("需要设备密钥 / This device isn't set up yet").
4. **Learner data:** when hosted, no `recordings/` and no `logs/turns.jsonl`. One metadata-only line per turn goes
   to stdout (mode, timings, cost, model), with **no transcript, English or reply text**. Heroku's filesystem is
   wiped at least daily anyway.
5. **Heroku specifics:** `PORT` comes from Heroku (already read). HTTPS is terminated by Heroku's router.

### As built (2026-11-27)

Implemented as planned, with these details:

- The 401 body is `{"error": "需要设备密钥 / This device isn't set up yet.", "code": "token"}`. After one 401 the
  page keeps showing that message (and new taps show it instead of recording), so it doesn't fall back to Classic
  and fail twice.
- The stdout line is `turn {...}` with `engine`, `model`, `mode`, `asked`, `card_keep`, `timings`, `usage`,
  `audio_cost_usd`, `ts`.
- Added: in hosted mode the access log drops query strings, so the one-time `?t=<token>` isn't written to the
  Heroku logs.
- `.tts_cache/` stays on disk when hosted (Shirley's English only; wiped on dyno restart).
- `server/.python-version` is `3.13` (built as 3.13.18 on heroku-24). First deploy: release v4; current v5.
- **Locked down (release v6, 2026-11-27):** the page and static files need the token too, not just `/api/`. The
  setup link sets an HttpOnly cookie, http redirects to https, and security headers are sent. Strangers with the
  URL get only a bilingual 401 page. Details in `implementation.md`.
- Deploying doesn't change the dyno: it runs one `web` dyno of type **Basic** (`heroku ps -a <your-app>`).

## Connecting the phone

Open `https://<your-app>.herokuapp.com/?t=<token>` once in Chrome, then use Add to home screen.
After that the plain URL works, and the mic works because it's HTTPS.

## Not in scope yet

- A daily spend cap. Watch the OpenAI usage page; set a monthly budget limit on the OpenAI project.
- ~~Moving the Translate models off the 2027-01-06 shutdown~~: done hosted in Plan v2 (Translate is on Realtime).
- A native app (Phase 2). It will reuse this backend and the same token header.

## Plan v2 (2026-11-27): Heroku only mints ephemeral tokens; the phone talks to OpenAI directly

Agreed: everything goes through Realtime. Heroku holds the key and mints short-lived client secrets.
The phone connects to OpenAI over WebRTC itself. **No learner audio or text passes through Heroku**, and
recordings live on the phone.

### Server (`server/server.py`; laptop behavior unchanged unless `SHIRLEY_DIRECT=1`; hosted implies direct)

- `POST /api/session?kind=translate|ask|sayit&tip=&voice=&slow=&model=` returns
  `{value: "ek_…", expires_at, model, calls_url}`. The server builds the whole session config; the client
  chooses only the options above, validated against allowlists. `expires_after.seconds = 60` (this only limits
  *starting* a session).
  - `translate`: `TRANSLATE_RT_PROMPT` (English only, never answer) plus a `show_card` tool **without `reply`**.
  - `ask`: today's `RT_PROMPT` plus `SHOW_CARD_TOOL`.
  - `sayit`: a `transcription` session (`SHIRLEY_RT_STT_MODEL`, default `gpt-transcribe`), English, no target
    hint.
- **Only the phone may mint a token.** All of these are required:
  1. The device cookie or token, as today.
  2. `Origin` equals the app's own origin and `Sec-Fetch-Site: same-origin`, so other sites and plain scripts
     are refused.
  3. Only `POST` with `Content-Type: application/json`.
  4. A per-day cap, `SHIRLEY_DAILY_SESSIONS` (default 150), plus a burst limit (10 per minute). Both are in
     memory; a 429 shows a calm bilingual message.

  A web page can't prove it is a specific app; Play Integrity in Phase 2 adds that.
- Hosted, the old proxy endpoints (`/api/turn`, `/api/transcribe`, `/api/tts`, `/api/recording`, `/api/log`,
  `/api/realtime/connect`) return 404. The laptop keeps them for Classic, `eval.py` and USB testing.
- A CSP header (`connect-src 'self' https://api.openai.com`) limits what an injected script could reach.

### Page (`index.html`)

- When `CFG.direct`, every Translate, Ask and Say-it goes through: `api('/api/session')` → WebRTC SDP to
  `calls_url` with `Bearer ek_…`. Classic remains only for the laptop.
- **Translate never answers, enforced in two layers.**
  - Server config: a prompt and a tool with no `reply`, and a forced tool call.
  - Page: only `english` and `tip` are used, and the read-aloud is exactly `speak`. Anything else is dropped.
- **Recordings on the phone:** her audio and Shirley's audio are recorded from the WebRTC remote track and kept in
  IndexedDB per turn, under a size cap with the oldest dropped. ▶ replays play the stored clip; slow mode is
  `playbackRate 0.85`. There's no server TTS when direct.
- The cost and timing log is kept in localStorage on the phone, with nothing posted to the server.

### Tests

`fake_openai.py` covers transcription-type client secrets and CORS on `/realtime/calls`. `rt_shim.js` plays the
Translate, Ask and Say-it events. Hosted tests check:

- `/api/session` is refused without the cookie, from a foreign `Origin`, without `Sec-Fetch-Site`, with GET, and
  over the cap
- the old endpoints return 404
- a Translate turn never shows or speaks a reply even if the fake model sends one

### As built v2 (2026-11-27, release v8)

Implemented as specified. Verified on Heroku with curl: the page without the cookie → 401; `/api/session` without
the cookie → 401; with the cookie from a foreign `Origin` → 403; without `Sec-Fetch-Site` → 403; GET → 405; with
the cookie, the right `Origin` and `Sec-Fetch-Site: same-origin` → 200 for `translate` and `sayit` (the real key was
already set in v7, so OpenAI accepted both session configs). The six old endpoints → 404. WebRTC from the phone is
not tested yet.

Details and deviations:

- **Refusal codes:** 401 (no device token), 403 `origin` (Origin or Sec-Fetch-Site wrong or missing), 405
  (GET), 415 (not JSON), 400 (option not in the allowlists), 429 `daily` / `burst`. The spec only said "refused".
- **What the checks prove:** other web sites can't get a secret (browsers set `Origin` and `Sec-Fetch-Site`
  themselves). A script with the device token can fake both headers, so the token is the real gate and the caps
  limit a leak. A web page can't prove it is the app; Play Integrity (Phase 2) adds that.
- **Upstream errors** give the page a generic bilingual 502 with only the status code, not OpenAI's message.
- **Translate** keeps output text-only for the card step (session `output_modalities: ["text"]`, and the card
  `response.create` says so too). The read-aloud overrides it with `["audio"]` for that one response. The page
  guard also drops a `speak` that isn't one of the three allowed forms (it reads the English instead), and it shows
  nothing if the model talks without calling the tool.
- **Say it** uses `gpt-transcribe` with `language: "en"`. OpenAI's guide says `gpt-transcribe` committed-turn
  transcription "requires a WebSocket connection" and points to `gpt-live-transcribe` for browser audio. Minting
  works; whether `gpt-transcribe` transcribes over WebRTC is unverified. The fallback is
  `heroku config:set -a <your-app> SHIRLEY_RT_STT_MODEL=gpt-live-transcribe` (the server then sends
  `languages: ["en"]`).
- **Phone storage:** both clips per turn go to IndexedDB (`shirley` / `clips`) with a **60 MB** cap, and the cost
  log to localStorage `shirley.costlog` (last 300). Shirley's clip is recorded from the remote track between
  `output_audio_buffer.started` and `.stopped`, so on Ask ▶ plays the English and the answer together.
- **Extra:** `SHIRLEY_DIRECT=1` also works on the laptop (no token, proxy endpoints kept) for testing direct mode
  with `adb reverse`. `/api/session` is 404 unless direct. The CSP hashes the inline script (no
  `'unsafe-inline'` for scripts) and is sent on HTML only, when direct. stdout gets `session {kind, model, ms,
  today, ts}`, never the secret.
- **Caps** are in memory per dyno and reset on restart (one Basic dyno; the daily restart resets the day count
  too). `SHIRLEY_DAILY_SESSIONS` is left at the default 150. Each Say it attempt reuses its session, so a secret is
  spent per connection, not per tap.
