# Shirley · English Coach

A calm, single-purpose English coach for Mandarin speakers. Tap a button, speak Chinese, English or a mix, and
Shirley shows and says the natural English, with one tip when it helps.

- **翻译 Translate:** only the natural English. Questions are translated, never answered.
- **提问 Ask:** the natural English, then a short spoken answer.
- **Say it · 跟读:** repeat the sentence; matched words turn green.
- **Review:** useful sentences become spaced-review cards (up to 5 new a day). No streaks, no scores.
- Swipe a card left to delete it, along with its recordings.

It runs on OpenAI's Realtime API over WebRTC. The target device is an Android phone locked to this one app (kiosk
mode); today it's a web page in Chrome.

## Layout

| Path | What |
| --- | --- |
| `app/` | The web app: one `index.html`, no build step, no frameworks |
| `server/` | `server.py` (Python standard library only) serves `app/` and holds the OpenAI key. Also `eval.py` (prompt regression), `phone.sh` (USB phone testing) and the Heroku deploy files (`DEPLOY.md`) |
| `tests/` | Offline end-to-end tests: a fake OpenAI server, simulated WebRTC, Chrome via Playwright |
| `wiki/` | Plan, design, implementation, hosting, device setup, decision log (`wiki/INDEX.md` first) |
| `private/` | Git-ignored, not in the repo: your own deployment details and notes (`private/deploy.env` sets `HEROKU_APP` for `deploy.sh`) |

## Run it on a laptop

```
cd server
cp .env.example .env        # add OPENAI_API_KEY
python3 server.py           # http://localhost:8000
```

No key? `SHIRLEY_MOCK=1 python3 server.py` gives canned answers. More in `server/README.md`.

## Host it (phone over HTTPS)

On Heroku, the server only mints short-lived Realtime tokens. The phone talks to OpenAI directly, and no learner
audio or text passes through the server. Every request needs a device token, set once by a setup link. See
`server/DEPLOY.md` and `wiki/hosting.md`.

## Test

```
uv run --with playwright python tests/e2e.py   # no key, no network
```

## Privacy

The OpenAI key stays on the server. Recordings, cards and history stay on the device (the laptop's `recordings/`
and `logs/`, or the phone's browser storage). Never commit `.env`, `recordings/` or `logs/`.

## License

MIT
