# Shirley backend on Heroku

The hosted copy of `server/server.py` + `app/`, on your Heroku app (`HEROKU_APP`) (stack heroku-24):
https://<your-app>.herokuapp.com/. Background and config vars: `wiki/hosting.md`.

**What runs here (Plan v2, release v8 on):** the server only mints short-lived OpenAI Realtime client secrets
(`POST /api/session`). The phone connects to OpenAI over WebRTC itself for Translate, Ask and Say it. No learner
audio or text passes through Heroku, and her recordings stay on the phone (IndexedDB). The old proxy endpoints
(`/api/turn`, `/api/transcribe`, `/api/tts`, `/api/recording`, `/api/log`, `/api/realtime/connect`) return 404 here.
Details: `wiki/implementation.md` ("Direct mode").

The Heroku files (`Procfile`, `.python-version`, an empty `requirements.txt`, `deploy.sh`) sit next to
`server.py`. `deploy.sh` bundles `server.py` with `app/`, so the laptop and the hosted app run the same code.

## Deploy

```
HEROKU_APP=<your-app> ./server/deploy.sh
```

Or put `HEROKU_APP=<your-app>` in `private/deploy.env` (git-ignored) and run `./server/deploy.sh`.

It copies `server/server.py`, `app/` and the files here into a temporary folder, commits it there and
force-pushes to `https://git.heroku.com/<your-app>.git` (`main`). `.env`, `recordings/`, `logs/` and
`.tts_cache/` are never copied. Run `uv run --with playwright python tests/e2e.py` first (it must say ALL PASSED).

## Set the OpenAI key

```
heroku config:set -a <your-app> OPENAI_API_KEY=sk-...
```

Setting a config var restarts the dyno. Model overrides use the same `SHIRLEY_*` names as `server/.env.example`.
Hosted, the ones that matter are `SHIRLEY_RT_MODELS` (Translate and Ask) and `SHIRLEY_RT_STT_MODEL` (Say it,
default `gpt-transcribe`; if Say it fails live, try `gpt-live-transcribe`).

## Who can get a session

`POST /api/session` hands out a secret only if **all** of these hold: the device cookie (or `X-Shirley-Token`),
`Origin` equal to the app's own URL, `Sec-Fetch-Site: same-origin`, a JSON POST, known options, and the caps:
`SHIRLEY_DAILY_SESSIONS` per UTC day (default 150) and 10 per minute, in memory. Otherwise 401 / 403 / 405 / 415 /
400 / 429. Each secret is valid for 60 s to *start* a session.

To be clear about the limits: browsers can't fake `Origin` or `Sec-Fetch-Site`, so other web sites are locked out,
but a script that has the device token can send any headers. **The device token is the real gate**; the caps limit
the cost if it leaks (then rotate it, below). A web page can't prove it is the app; Play Integrity in the Phase 2
native app adds that.

Quick check (prints status codes only, never the token or the secret):

```
U=https://<your-app>.herokuapp.com; T="$(heroku config:get -a <your-app> SHIRLEY_DEVICE_TOKEN)"
curl -s -o /dev/null -w "%{http_code}\n" -X POST -b "shirley_token=$T" -H "Origin: $U" -H "Sec-Fetch-Site: same-origin" \
  -H "Content-Type: application/json" -d '{}' "$U/api/session?kind=translate&tip=zh&voice=coral&slow=0&model=gpt-realtime-2.1"
unset T
```

200 means OpenAI accepted the key and the session config; 502 means OpenAI refused (the log line shows the status).

## Connect the phone

1. Get the device token: `heroku config:get -a <your-app> SHIRLEY_DEVICE_TOKEN`
2. On the phone, open `https://<your-app>.herokuapp.com/?t=<token>` once in Chrome. The server
   stores the token in a secure cookie and redirects to the plain URL.
3. Chrome menu → Add to home screen. From then on the plain URL works.

Without the token **nothing** is served: the page, static files and `/api/` all return 401, and visitors see only
"需要设备密钥 / This device isn't set up yet". Plain `http://` is redirected to `https://`.
To change the token: `heroku config:set -a <your-app> SHIRLEY_DEVICE_TOKEN=$(openssl rand -hex 24)`, then repeat
step 2 on each device. This also locks out every existing cookie.

## Logs

```
heroku logs --tail -a <your-app>
```

Each minted secret prints one `session {"kind", "model", "ms", "today", "ts"}` line; a refusal by OpenAI prints
`session_error {"kind", "upstream_status"}`. The secret is never logged, and the server never sees her audio or
text, so there is nothing else to log. The cost and timing log is on the phone (localStorage `shirley.costlog`).

## Roll back

```
heroku releases -a <your-app>
heroku releases:rollback -a <your-app>          # to the previous release
heroku releases:rollback v12 -a <your-app>      # or to a specific one
```

## Dyno

`heroku ps -a <your-app>` shows the dyno type. Changing it (`heroku ps:type`) changes the bill.
