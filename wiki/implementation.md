# Implementation (Phase 1 POC)

Code is in `server/` (the server) and `app/` (the page). One Python file using only the standard library (`server.py`), one HTML page
(`app/index.html`), no build step. The same two files also run hosted on Heroku (see "Hosted mode" below and
`hosting.md`).

## Architecture

Two ways to run the same two files.

**Laptop (default, no env vars):**

```
Browser (laptop, or Pixel over USB via adb reverse)
  ├─ Translate, Classic Ask ──HTTP──> server.py ──> OpenAI: transcribe → chat (JSON schema) → speech
  └─ Realtime Ask ──WebRTC (audio + "oai-events" data channel)──> OpenAI Realtime
                    ^ session set up by server.py: client secret + SDP exchange (the key never leaves the server)
```

**Direct (`SHIRLEY_DIRECT=1`; always when `SHIRLEY_HOSTED=1`, i.e. Heroku):**

```
Phone (Chrome at the Heroku HTTPS URL; later a native app)
  ├─ POST /api/session?kind=translate|ask|sayit|buddy ──> server.py ──> OpenAI /realtime/client_secrets
  │      (device cookie, same Origin, Sec-Fetch-Site, JSON,            (the key stays on the server)
  │       daily + burst caps)          <── {value: "ek_…", expires_at, model, calls_url}
  └─ SDP offer ──POST calls_url, Bearer ek_…──> OpenAI /realtime/calls
     then WebRTC (audio + "oai-events") straight to OpenAI for Translate, Ask and Say it
Her audio, her text, Shirley's answers, recordings and the cost log never pass through the server.
```

## Server endpoints (`server.py`)

| Endpoint | In | Out | Notes |
| --- | --- | --- | --- |
| `GET /api/config` | | voices, models, `rt_models`, `rt_available`, `has_key`, `mock` | The page reads this at boot |
| `POST /api/turn?tip=&voice=&slow=&answer=` | audio (webm/mp4) or JSON `{text}` | card JSON + `audio_b64` + `reply_audio_b64` + timings | `answer=1` is Classic Ask; `answer=0` blanks `reply` |
| `POST /api/transcribe` | audio | `{text, ms}` | Say-it attempts; `language=en`, no target hint |
| `POST /api/tts?voice=&slow=` | JSON `{text}` | MP3 | Cached in `.tts_cache/` by model + voice + pace + text |
| `POST /api/realtime/connect?kind=&tip=&voice=&slow=&model=` | SDP offer | SDP answer | Mints a client secret with the session config, then POSTs the SDP to `/realtime/calls` with it. `kind` is `ask` (default) or `buddy`; prints one `session {"kind", "model", "relay": true, "ts"}` line |
| `POST /api/recording` | audio | `{name}` | Saves Realtime Ask audio as `recordings/*-ask.webm` |
| `POST /api/log` | turn JSON (incl. `usage`) | `{audio_cost_usd}` | Realtime turns are logged by the page |
| `POST /api/session?kind=&tip=&voice=&slow=&model=` | `{}` (JSON) | `{value, expires_at, model, calls_url}` | **Direct mode only** (404 otherwise). See below |

`GET /api/config` also returns `direct`, `rt_stt_model`, `rt_prices`, `buddy_model` and `buddy_voice` (the page computes the cost itself when
direct). **Hosted, the proxy endpoints `/api/turn`, `/api/transcribe`, `/api/tts`, `/api/recording`, `/api/log` and
`/api/realtime/connect` return 404.** With `SHIRLEY_DIRECT=1` on the laptop they stay, for Classic, `eval.py` and
USB testing.

`run_turn()` is the whole Classic pipeline and is shared with `eval.py`. The two speech clips are generated in
parallel.

**Device token.** When `SHIRLEY_DEVICE_TOKEN` is set, **every** request (the page, static files and `/api/*`) needs
the token, checked with `hmac.compare_digest` in `Handler._authorized()`. It's accepted from:

- the `shirley_token` cookie (how the phone's browser sends it), or
- the `X-Shirley-Token` header (tests, curl, a future native shell).

To set up a device, open `/?t=<token>` once. The server checks the token, sets the cookie (`HttpOnly`,
`SameSite=Lax` (Strict isn't sent when Chrome is opened from outside, e.g. a home-screen icon or an intent), `Secure` when hosted, valid for about 400 days), and redirects with 303 to the same URL
without `t`. `?t=` is only accepted on page URLs, never on `/api/`. Without a valid token:

- `/api/*` gets `401 {"error": "需要设备密钥 / This device isn't set up yet.", "code": "token"}`
- everything else gets a tiny bilingual 401 page

So a stranger with the URL sees neither the app nor the API. On the laptop the variable is unset and nothing
changes.

**The page side.** Every server call goes through one helper, `api(path, opts)` in `index.html`. The browser
sends the cookie by itself. A token in localStorage `shirley.token` is still sent as the header if present. After
a 401 the page shows only the calm setup message, and new taps show it again instead of recording.

## Direct mode: `POST /api/session`

The server builds the whole session config; the page picks only `kind`, `tip` (zh | en), `voice` (the list),
`slow` (0 | 1) and `model` (one of `SHIRLEY_RT_MODELS`; ignored for `sayit`; for `buddy` also `SHIRLEY_BUDDY_MODEL`).
Anything else is a 400. The secret
is minted with `expires_after: {anchor: "created_at", seconds: 60}`; that only limits *starting* a session (a
started session runs on, and one secret could start several sessions within the 60 s).

| `kind` | Session |
| --- | --- |
| `translate` | `type: realtime`, `TRANSLATE_RT_PROMPT`, tool `show_card` **without `reply` or `pronunciation`**, `tool_choice: "required"`, `output_modalities: ["text"]` |
| `ask` | `type: realtime`, `RT_PROMPT`, `SHOW_CARD_TOOL`, `tool_choice: "auto"`, audio out (as the laptop Realtime Ask) |
| `buddy` | `type: realtime`, `BUDDY_RT_PROMPT`, **no tools**, `output_modalities: ["audio"]`, `turn_detection: null`, near-field noise reduction, input `transcription: {model: SHIRLEY_BUDDY_STT_MODEL}` (no language forced: he may speak Chinese), voice from the page (default `SHIRLEY_BUDDY_VOICE`, `shimmer`), model `SHIRLEY_BUDDY_MODEL` (default the second `SHIRLEY_RT_MODELS` entry, the mini model). `tip` and `slow` are validated but unused |
| `sayit` | `type: transcription`, `SHIRLEY_RT_STT_MODEL` (default `gpt-transcribe`), `language: "en"` (`languages: ["en"]` for a `*live*` model), no prompt (no hint of the target), `turn_detection: null`, near-field noise reduction |

**Who may mint a secret.** All of these must pass, in this order:

1. The device token (cookie or `X-Shirley-Token`), as for every request: else **401**.
2. `Origin` equals the server's own origin (`X-Forwarded-Proto` + `Host`) **and** `Sec-Fetch-Site: same-origin`:
   else **403** `{"code": "origin"}`.
3. `POST` with `Content-Type: application/json` and a JSON object body: GET is **405**, other types **415**.
4. Options in the allowlists: else **400**.
5. `SHIRLEY_DAILY_SESSIONS` per UTC day (default 150) and 10 per rolling minute, counted in memory (reset on
   dyno restart): else **429** with a calm bilingual message (`code: "daily"` or `"burst"`).

Be honest about what this proves. Checks 2 and 3 stop other web sites (a browser can't fake `Origin` or
`Sec-Fetch-Site`) and casual scripts. A script that has the device token can set any header it likes, so **the
device token is the real gate**, and the caps limit the damage if it leaks. A web page can't prove
cryptographically that it is this app; Play Integrity in the Phase 2 native app is the upgrade for that.

If OpenAI refuses, the page gets a generic bilingual **502** with only `upstream_status`. OpenAI's error text isn't
passed on, because it can echo part of the key. stdout gets one line per secret: `session {"kind", "model", "ms",
"today", "ts"}`. The secret itself is never logged.

**CSP (direct mode, HTML only):** `default-src 'none'; script-src 'sha256-…'` (the inline script by hash),
`style-src 'unsafe-inline'`, `media-src 'self' blob: data:`, `connect-src 'self' https://api.openai.com` (from
`OPENAI_BASE_URL`), `frame-ancestors 'none'`. An injected script can't load code or send data anywhere else.

## Direct mode: the page

- `CFG.direct` from `/api/config`. Every Translate, Ask and Say it (spoken or typed) goes `api('/api/session')` →
  `fetch(calls_url, {Authorization: Bearer ek_…, Content-Type: application/sdp, body: offer.sdp})` → WebRTC.
  There's no Classic and no fallback to it; a failed connection shows a calm bilingual message.
- One connection per kind (`conns.translate`, `conns.ask`, `conns.sayit`), each reused for follow-ups and closed
  after 3 idle minutes or when the voice, tip language, speed or model changes. A tap interrupts whatever is
  talking.
- **Translate turn:** the same flow as Ask (below), but the card step is `response.create {tool_choice:
  "required", output_modalities: ["text"]}`, and the read-aloud is `response.create {tool_choice: "none",
  output_modalities: ["audio"], instructions: "Read aloud exactly: <speak>"}`.
- **Translate never answers, page side (`translateGuard()`):** only `heard`, `mode`, `english`, `tip`,
  `card_keep`, `card_front` are kept. `reply` and `pronunciation` are dropped. The read-aloud is `speak` only if
  it is one of the three allowed forms (`<english>`, `A more natural way to say that is: <english>`, `That sounds
  natural.`); otherwise it's the English. If the model talks without calling the tool, nothing is shown. The
  page guard is there because a client connection can change its own session (e.g. `session.update`), so the
  server config alone isn't a guarantee.
- **Say it:** the mic track is enabled while she speaks; then `input_audio_buffer.commit`; the score uses
  `conversation.item.input_audio_transcription.completed` (`transcript`). `…failed` or `error` shows a message.
- **Phone storage:** her recording (`<turn id>:me`) and Shirley's spoken answer, recorded from the WebRTC remote
  track between `output_audio_buffer.started` and `.stopped` (`<turn id>:shirley`), go into IndexedDB `shirley`
  / store `clips`. Above 60 MB the oldest clips are dropped. ▶ plays the stored clip (`playbackRate 0.85` when
  slow is on and the clip wasn't recorded slow); ▷ plays her clip; Review cards keep the turn id. There's no server
  TTS, so a turn without a clip (an interrupted answer, or clips dropped by the cap) says "这句没有录音 · No
  recording for this one."
- **Cost log:** `shirley.p.<profile>.costlog` in localStorage (last 300: `ts`, `kind`, `model`, `timings`, `usage`, `cost`).
  The cost is computed on the phone from `rt_prices`.

## Hosted mode (`SHIRLEY_HOSTED=1`)

All off by default; with no env vars the laptop POC behaves as before. Hosted implies direct (above).

- Listens on `0.0.0.0` (laptop: `127.0.0.1`); `PORT` from the environment.
- No `recordings/` and no `logs/` folders are created; `SHIRLEY_SAVE_AUDIO` is forced off; `/api/recording`
  returns `{name: ""}`.
- The proxy endpoints return 404 (see above); stdout gets one `session {...}` line per minted secret.
- (Laptop-Classic only, so no longer reached on Heroku:) `log_turn()` prints one line per turn to stdout instead of `turns.jsonl`: `turn {"engine", "model", "mode",
  "asked", "card_keep", "timings", "usage", "audio_cost_usd", "ts"}` (whichever exist). No `heard`, `english`,
  `reply`, `tip`, `raw_transcript` or `card_front`.
- The access log drops query strings, so the one-time `?t=` never reaches the app's own log lines.
- Plain `http://` (Heroku's `X-Forwarded-Proto: http`) is redirected to `https://` with 303 before anything else.
- Response headers: `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`.
- `.tts_cache/` on disk is kept (it only holds Shirley's English, and Heroku wipes it on each restart).
- Deploy: `server/deploy.sh` (see `server/DEPLOY.md`).

## Profiles and storage (Phase 2, 2026-11-29)

The page has two profiles, `coach` and `buddy`, and a picker (`showPicker()` / `enterProfile(p)`). `P` holds the
active one. Every read or write of a profile's data goes through `store` (the active profile) or `bstore` (always
Buddy, so a late transcript lands in Buddy's chat even after a switch); device-wide keys through `dev`.

**localStorage layout**

| Key | What |
| --- | --- |
| `shirley.profile` | The active profile (`coach` / `buddy`), removed while the picker shows |
| `shirley.lastProfile` | The last profile used (marked on the picker) |
| `shirley.names` | `{coach?, buddy?}` display names set in Settings; missing = the defaults "Coach · 练英语" and "Buddy" |
| `shirley.migrated` | `1` once the pre-profile data has been moved |
| `shirley.token` | Legacy device token (header), never backed up or restored over |
| `shirley.p.coach.settings` / `.history` / `.cards` / `.meta` / `.costlog` | Coach: the same values the page used to keep under `shirley.<k>` |
| `shirley.p.buddy.settings` | `{voice}` |
| `shirley.p.buddy.chats` | `[{id, started, updated, msgs: [{who: "me" \| "bot", text, ts}]}]`, last 200 chats, text only |
| `shirley.p.buddy.current` | The id of the open chat |
| `shirley.p.buddy.costlog` | Buddy's cost log (`kind: "buddy"`) |

**IndexedDB** `shirley` / store `clips` (unchanged schema, keyPath `id`): ids are `<profile>/<turn id>:me` and
`<profile>/<turn id>:shirley`, each record also has `profile`. History entries and Review cards keep the bare turn id
(`clip`); `clips.get/put/del` add the active profile. Buddy stores no clips. The 60 MB cap is across both profiles.

**Migration (once, `migrateLocal()` + `migrateClips()`):** on start, each old `shirley.{settings,history,cards,meta,
costlog}` is copied to `shirley.p.coach.<k>` (unless that already exists) and only then removed; `shirley.migrated`
is set when every key moved, so a failure (e.g. storage full) is retried next start and loses nothing. When the
IndexedDB opens, every clip id without a `/` is rewritten as `coach/<id>` in one transaction (put the new record, then
delete the old). Tested with seeded old data in `tests/e2e.py`.

**Backup file** (`makeBackup()`, version 1):

```
{app: "shirley", version: 1, created: <ISO>, profiles: ["coach", "buddy"],
 local: {<every shirley.* localStorage key except shirley.token>: <the raw stored string>},
 clips: [{id, profile, ts, size, slow?, kind?, type: <mime>, data: <base64>}]}
```

Restore (`restoreBackup()`) checks `app` and `version` (1..current), asks to confirm, then writes all clips in one
IndexedDB transaction (clear + put) **first**, and only then replaces the `shirley.*` localStorage keys (keeping
`shirley.token`), then runs the migration (an old backup could have un-prefixed keys). If the clip write fails,
nothing has changed. A future version bump must keep reading version 1.

**Bridge contract with the Android shell** (all optional; the page works without any of it, in Chrome and on the laptop):

| Call | Contract |
| --- | --- |
| `window.ShirleyShell.saveBackup(filename, text)` | Synchronous; saves `text` (the JSON) as `filename`; returns the saved path, or `""` on failure. The page toasts the path or "备份失败 · Backup failed." Without it the page triggers a normal download |
| `<input type=file accept=".json,application/json">` | Restore; the shell implements the WebView file chooser |
| `window.ShirleyShell.isKiosk()` | If true, the page adds class `kiosk` to `<html>` (a styling hook only; nothing depends on it) |
| `window.ShirleyShell.isShell()` | Not used yet |

## Buddy: one chat (Phase 3, 2026-11-29)

`conns.buddy` is a Realtime connection like the others (`rtConnect('buddy')`), with its own key
(`buddy|<voice>|<model>`). Direct: `POST /api/session?kind=buddy&tip=en&voice=<v>&slow=0&model=<buddy_model>`. Laptop
(not direct): the server relays the SDP (`/api/realtime/connect?kind=buddy…`); it needs `rt_available` (a key, not
mock mode). Events go to `buddyEvent()`.

1. Tap: `input_audio_buffer.clear`; the mic track is enabled; a local recorder runs for the level meter and pause
   detection only (its audio is discarded).
2. Tap again or pause: two bubbles appear (his, Buddy's, both "…"); after 250 ms the track is disabled,
   `input_audio_buffer.commit`, `response.create` (no options: the session's audio output, no tools).
3. `conversation.item.input_audio_transcription.completed` fills his bubble (matched by the committed `item_id`);
   `response.output_audio_transcript.delta`/`.done` fill Buddy's. `response.done` ends the turn (if no transcript
   came, the text in `response.output` is used), saves the chat and logs the cost on the phone.
4. A tap while Buddy is thinking or speaking sends `response.cancel` / `output_audio_buffer.clear`, then listens.
   An empty Buddy bubble is dropped.
5. The connection stays open for the whole chat. It's closed by **New chat**, deleting the open chat, a voice change,
   switching profile, 10 idle minutes, or an `error` mentioning "expired"; and renewed before 55 minutes (Realtime
   sessions end at 60, as of 2026-11). When a chat continues on a new connection, its last 12 lines are sent first as
   `conversation.item.create` messages (`input_text` for his, `output_text` for Buddy's), so Buddy keeps the context.
6. stdout (server): one metadata line per Buddy session, as for the other kinds. No transcript reaches the server.

## Register practice (laptop, 2026-12-04)

See `register/README.md`. Server side: `GET /register/` serves `register/app` (deployed as `register-app/`),
`GET /register/layout.json` the layout in use (`private/pos/layout.json` or `pos-private/layout.json`, else the
sample), `/api/config` adds `register_*`. `POST /api/session?kind=register&level=…` takes `{"scenario": {...}}`,
validated by `check_scenario` against the layout (400 `scenario` if anything is off), and mints a session with
`register_session` (server VAD, far-field noise reduction, transcription, random voice, `REGISTER_SPEED`, the
`order_done` tool with `tool_choice: none`). Same caps and checks as every kind; one metadata line per session.

## Prompts

- **`SYSTEM_PROMPT` + `CARD_SCHEMA`** (Translate and Classic Ask). Strict JSON schema: `mode` (translate | polish |
  natural), `heard`, `english`, `tip`, `speak`, `reply`, `card_keep`, `card_front`. The user message carries
  `tip_lang` and `answer_questions: yes|no`.
- **`RT_PROMPT` + `SHOW_CARD_TOOL`** (Realtime Ask). The same fields plus `pronunciation`. The model must call
  `show_card` before speaking.
- **`BUDDY_RT_PROMPT`** (Buddy, no tools). English only, even when he speaks Chinese; no translation, tips or
  corrections; 1–3 short sentences, simple words, often a question back; stories, riddles, jokes, 20 questions, "why"
  questions, simple science and maths; homework by hints, not answers; honest when unsure. Safety: age-appropriate
  only; no romance, sexual or violent role-play, gore or scary detail, drugs, weapons how-tos, self-harm; never
  promotes dangerous challenges or stunts, dieting, weight loss or extreme exercise, or comments negatively on bodies
  or looks (from OpenAI's usage policies for minors, 2026-11-29); never asks for or repeats personal details; anything
  worrying or serious feelings → talk to Mom or Dad or a trusted adult; no secrets from parents; says it's a
  computer helper if asked and doesn't present itself as a replacement for friends; no shopping, links or other apps.
  `eval.py` doesn't cover it: review real transcripts in Past chats (the Phase 3 gate).

## Realtime Ask: one turn

Session config (`realtime_session()`): `turn_detection: null` (tap-to-talk), near-field noise reduction, a voice,
speed 0.85 when slow, `tools: [show_card]`. The session is reused for follow-ups and closed after 3 idle minutes,
or when the Ask engine, voice, tip language or speed changes.

1. Tap: `input_audio_buffer.clear`; the cloned mic track is enabled; a local recorder runs for the level meter,
   pause detection and her own replay.
2. Tap again or pause: wait 250 ms (WebRTC flush), disable the track, `input_audio_buffer.commit`,
   `response.create {tool_choice: "required"}`.
3. `response.function_call_arguments.done` (or the function call in `response.done`): render the card, send
   `function_call_output`, then `response.create {tool_choice: "none", instructions: "Read aloud exactly: <speak>
   <reply>"}`.
4. `output_audio_buffer.started` records `voice_ms`. The second `response.done` finishes the turn: upload the
   recording, then `POST /api/log` with the summed `usage`. The cost appears under the card.
5. **Interrupting:** a new tap sends `response.cancel` / `output_audio_buffer.clear` if Shirley is talking.
6. **Fallbacks:** if the connection fails, that question goes through Classic with a message. If the model speaks
   without calling the tool, its transcript is shown as the answer.

Typed Ask in Realtime sends `conversation.item.create` with `input_text`, then step 3 onward.

## Data and logs

- **`logs/turns.jsonl`**: one line per turn. Classic: card + `raw_transcript` + timings. Realtime: `engine`,
  `model`, card, `usage`, `audio_cost_usd`.
- **`recordings/`**: every spoken turn (`SHIRLEY_SAVE_AUDIO=0` turns this off). This is the test set.
- **Browser localStorage (`shirley.*`)**: per profile under `shirley.p.<profile>.*` (see "Profiles and storage"):
  Coach's settings, last 50 turns, cards, review day counter and cost log; Buddy's settings, chat transcripts and
  cost log.
- **Browser IndexedDB `shirley` (direct mode)**: her recording and Shirley's answer per turn, capped at 60 MB.
  On the phone this is the only copy.
- **Approximate cost:** audio tokens × price. Per 1M audio tokens in / out: `gpt-realtime-2.1` $32 / $64,
  `gpt-realtime-2.1-mini` $10 / $20 (prices as of 2026-11; `RT_AUDIO_PRICES` in `server.py`). Text tokens aren't
  counted.

## Models (as of 2026-11-24)

| Use | Default | Override | Shutdown announced |
| --- | --- | --- | --- |
| Speech to text (laptop: Translate, Say it) | `gpt-4o-transcribe` | `SHIRLEY_STT_MODEL` | **2027-02-26** (newer: `gpt-transcribe`) |
| Coach (laptop: Translate, Classic Ask, `eval.py`) | `gpt-4.1-mini` | `SHIRLEY_CHAT_MODEL` | **2027-01-14** |
| Voice (laptop: Translate, Classic Ask, ▶ replays) | `gpt-4o-mini-tts` | `SHIRLEY_TTS_MODEL` | **2027-01-06** (named replacement: `gpt-realtime-2.1-mini`, which doesn't serve `/audio/speech`) |
| Realtime (laptop: Ask; direct/hosted: Translate and Ask) | `gpt-realtime-2.1`, `gpt-realtime-2.1-mini` | `SHIRLEY_RT_MODELS` | — |
| Buddy (Realtime) | the second `SHIRLEY_RT_MODELS` entry (`gpt-realtime-2.1-mini`) | `SHIRLEY_BUDDY_MODEL` | — |
| Buddy: his words (input transcription in the Buddy session) | `SHIRLEY_RT_STT_MODEL` (`gpt-transcribe`) | `SHIRLEY_BUDDY_STT_MODEL` | — |
| Say it, direct/hosted (Realtime transcription session) | `gpt-transcribe` | `SHIRLEY_RT_STT_MODEL` | — |

Hosted (direct), nothing uses the three models with shutdown dates. They remain for the laptop's Classic path
and `eval.py`.

**`gpt-transcribe` over WebRTC is an assumption** (2026-11-27). OpenAI's transcription guide says the
"transcribe a committed turn" workflow with `gpt-transcribe` "requires a WebSocket connection", and it points to
WebRTC for browser audio with `gpt-live-transcribe` (the recommended default, which takes `languages`, not
`language`). The client-secret reference lists both models for `type: "transcription"`. If the first live Say it
fails, set `SHIRLEY_RT_STT_MODEL=gpt-live-transcribe` (the server then sends `languages: ["en"]`). The page needs no
change.

Voices are the set both speech and Realtime offer: alloy, ash, ballad, coral (default), echo, sage, shimmer, verse.

## Testing

- **`tests/e2e.py`** (146 checks as of 2026-11-29): starts `tests/fake_openai.py` (fakes transcriptions, chat completions, speech,
  client_secrets and calls, and asserts on request shapes) and the POC, then drives Chrome via Playwright with a
  fake mic. `tests/rt_shim.js` replaces `RTCPeerConnection` and plays OpenAI's side of the Realtime events. It
  covers Translate, Classic Ask, Realtime Ask (spoken and typed), interrupting, session reuse, the engine switch,
  fallback, Say it, Review and logging, plus a `SHIRLEY_DIRECT=1` laptop run and hosted runs (`SHIRLEY_HOSTED=1` + a token). The hosted runs
  cover the token and cookie; `/api/session` refused without the cookie, from a foreign or missing `Origin`,
  without or with a cross-site `Sec-Fetch-Site`, with GET, non-JSON, an unknown kind or model, over the daily cap
  and over 10 a minute; the old endpoints return 404; Translate, Ask and Say it all go direct (the server sees only
  `/`, `/api/config` and `/api/session` with `{}`); the profile picker, the last profile reopening, Coach and
  Buddy data kept apart; the migration of seeded pre-profile localStorage and clips into Coach (history, settings,
  cards and a clip that still plays; runs once); Buddy on the laptop relay and direct (both bubbles, one session per
  chat, interrupting, New chat, Past chats with a transcript view and swipe-to-delete, transcript stored, no audio
  kept); the `buddy` kind refused without the cookie, from a foreign Origin, cross-site, with an unlisted model or
  voice, and minted with the Buddy config; Backup (download and the `ShirleyShell.saveBackup` path), clear, Restore
  with a bilingual confirm (Cancel changes nothing; every key and the clip come back; a wrong file is refused); **a Translate turn whose model sends a `reply` (and a `speak`
  with an answer in it) neither shows nor speaks it**; clips land in IndexedDB; the CSP is present and the page
  works under it; and stdout holds no learner text, token or `ek_`. `fake_openai.py` checks client-secret bodies
  per kind (the Translate tool has no `reply`, the transcription session has no prompt), mints `ek_<kind>_<n>`, and
  answers CORS on `/realtime/calls`. `rt_shim.js` plays each kind's events, including the transcription events.
- **`eval.py`**: replays `recordings/` or `tests.txt` through the Classic pipeline into a CSV. Realtime isn't
  covered.
- **Never verified against the live API from the build environment.** The first live run is the real test.
  (2026-11-27: the hosted `/api/session` minted real secrets for `translate` and `sayit`, so OpenAI accepts both
  session configs. The WebRTC part from the phone is still untested.)

- **`register/tests/e2e.py`** (2026-12-04): the register page, hosted with the generic sample layout at 1280×800: the
  token gate, the layout and config, scenario validation (unknown item or milk, no order, bad level, foreign Origin),
  the screen, the matcher rules (recipe standards, any order, wrong field, missing, extra, standard pumps, to go),
  ringing up in both tap orders with Copy / Void / Add Shot / Next Drink, Done freezing the register, a voice visit
  (customer first, hidden words, her transcript, a wrong milk and a missing item in the review with the phrase,
  中文, the better line and the transcript), the off-script path, goodbye and Done mid-sentence, history and
  Add to Review, and no order or conversation in stdout. See `register/README.md`.

## Known limitations

- On the laptop the phone needs the USB cable (`adb reverse`), because the mic requires `localhost` or HTTPS. The
  Heroku app (HTTPS) removes that; see `hosting.md`.
- Review scheduling is a simple multiplier, not FSRS.
- Say-it matching is word order only, with no pronunciation scoring (Realtime Ask's 发音 note is the closest).
- Laptop: ▶ replay on Realtime cards uses the speech endpoint, so the voice can differ slightly from the live
  answer. Direct: ▶ replays the recorded answer; on Ask that's the English and the answer together.
- The session caps are in memory, so a dyno restart resets them. That's fine on one Basic dyno.
- **Buddy is untested against the live API** (2026-11-29). Assumptions to check on the first real chat: OpenAI accepts
  `audio.input.transcription` with `gpt-transcribe` inside a `type: realtime` session over WebRTC (if not, set
  `SHIRLEY_BUDDY_STT_MODEL=gpt-live-transcribe` or `gpt-4o-transcribe`); the event names
  `response.output_audio_transcript.delta/.done` and `conversation.item.input_audio_transcription.completed`; and the
  60-minute session limit behind the 55-minute renewal.
- His transcript can arrive after Buddy's answer (it's a separate model); the bubble fills in when it does. A failed
  transcription shows "(couldn't catch the words)".
- Buddy's cost line counts audio tokens only, like the others, and isn't shown on his screen (it's in the cost log).
