# Shirley · English Coach

A single-purpose English-practice device for a Mandarin speaker (the first learner is the author's family member). She taps a
button, speaks Chinese, English or a mix, and Shirley shows and says the natural English, with one tip when it
helps. A second button also answers her question. Useful sentences become spaced-review cards. The target
hardware is a refurbished Pixel 8a locked to this one app (kiosk mode). A kids' "Why?" explainer is planned as a
second flavor of the same app.

**Start every session by reading `wiki/INDEX.md`.** It lists the wiki pages and what each covers.

## Where things are

| Path | What |
| --- | --- |
| `wiki/` | Plan, design, implementation notes, device setup, decision log. `INDEX.md` is the entry point. |
| `app/` | The web app the learner uses: one page, `index.html` (no build step) |
| `server/` | `server.py` (stdlib Python): serves `app/`, runs on the laptop or on Heroku. Also `eval.py`, `phone.sh` (USB phone testing), and the Heroku files (`Procfile`, `.python-version`, `requirements.txt`, `deploy.sh`, `DEPLOY.md`) |
| `private/` | **Git-ignored.** The real names, the Heroku app/URL/team and the phone's purchase details (`notes.md`), plus `deploy.env` for `deploy.sh`. Read it for local context; never copy its contents into tracked files. |
| `tests/` | Offline test kit: fake OpenAI server, simulated WebRTC, end-to-end browser test |

## Run

```
cd server
cp .env.example .env        # put OPENAI_API_KEY in it; never commit .env
python3 server.py           # http://localhost:8000 (serves ../app)
./phone.sh                  # optional: run it on the Pixel over USB
python3 eval.py --texts tests.txt --no-tts   # prompt regression run -> logs/eval-*.csv
```

## Test (no API key, no network)

```
uv run --with playwright python tests/e2e.py   # fake OpenAI + the POC (laptop, direct, hosted), drives Chrome
```

It needs Playwright for Python and Chrome or Chromium. Run it after any change to `server.py` or `index.html`.
`SHIRLEY_MOCK=1 python3 server.py` gives canned answers for UI work without a key (Realtime is off in mock mode).

## Rules

- **Standard library only** in `server/server.py`: nothing to install on the laptop. One HTML file, no build step,
  no frameworks.
- **The OpenAI key stays on the server.** The browser and phone never see it. On the laptop, Realtime Ask uses a
  client secret minted by the server, which also relays the SDP. In direct mode (`SHIRLEY_DIRECT=1`, always when
  `SHIRLEY_HOSTED=1`) the server mints a short-lived secret for every button (`POST /api/session`, phone-only checks
  in `wiki/implementation.md`) and the page sends its SDP to OpenAI itself; no learner audio or text reaches the server.
- **Translate never answers.** The Translate button returns only the English. Laptop Classic: the prompt rule
  plus the server blanking `reply`. Direct: the server's session config (`TRANSLATE_RT_PROMPT`, a `show_card` tool
  with no `reply`, a forced tool call, text-only card step) plus the page guard (`translateGuard()`: only
  `english`/`tip` shown, the read-aloud is exactly `speak`, any reply dropped). Keep both layers in each mode.
- **Prompts live in `server.py`** (`SYSTEM_PROMPT` for Translate/Classic, `RT_PROMPT` + the `show_card` tool for
  Realtime Ask, `TRANSLATE_RT_PROMPT` + `SHOW_CARD_TRANSLATE_TOOL` for Translate on Realtime). `eval.py` covers
  only `SYSTEM_PROMPT`. After changing one, run `eval.py` and compare the CSV with the previous run.
- **The learner's data stays local.** Laptop: recordings in `server/recordings/`, logs in `server/logs/`. Phone (direct):
  recordings in the browser's IndexedDB, the cost log in localStorage; nothing on Heroku. Cards, history and settings
  are in localStorage in both. Never commit those folders.
- **UI copy is bilingual** (Chinese first for the learner, English second) and calm: no streaks or scores.
- **Model names change.** Check the deprecation dates in `wiki/implementation.md` before adding a model, and keep
  model names in `.env` overrides, not hard-coded elsewhere.

## Keeping the wiki current

- **Behavior or architecture changed:** update `wiki/design.md` or `wiki/implementation.md` in the same change.
- **A decision made:** add a dated line to `wiki/decisions.md` (what, why, what was rejected).
- **Phase status or next steps changed:** update `wiki/plan.md`.
- **A new page:** add it to `wiki/INDEX.md` with a one-line description.
