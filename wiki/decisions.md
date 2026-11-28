# Decision log

Newest first. Each entry: the decision, why, and what was rejected.

## 2026-11-24

- **Ask runs on the OpenAI Realtime API (WebRTC); Translate stays on the Classic pipeline for now.** Realtime is
  faster, keeps context for follow-ups, can be interrupted, and hears her actual pronunciation. Translate wants
  one predictable sentence that `eval.py` can replay, and Realtime models tend to chat. *Rejected:*
  `gpt-realtime-translate` (no function calling or structured output, can't polish English or give tips,
  Mandarin support not stated). *Revisit before 2027-01-06*, when the Classic models start shutting down.
- **Realtime cards come from a required `show_card` tool call, followed by a second response that reads the
  card aloud.** This gives a structured card from a voice model, and the spoken words match the card exactly.
  *Rejected:* parsing the spoken transcript (fragile).
- **The server relays session setup (client secret + SDP); the browser never gets a key.** The same pattern will
  work from the phone in Phase 2.
- **Two buttons (Translate / Ask) instead of one auto-mode button or a mode toggle.** Each tap says what she
  wants, with no hidden state. It matches the original two-button idea. *Rejected:* a toggle (one more thing
  to remember), and the demo's single button (it couldn't tell "translate this question" from "answer it").
- **Translate never answers, enforced twice:** a prompt rule, plus the server blanking `reply`.
- **Phase 1 is a laptop POC:** a stdlib Python server plus one HTML page. There's nothing to install, and it tests
  prompts, voice and latency before any Android work.
- **The phone connects over USB (`adb reverse`) for testing**, because the mic requires `localhost` or HTTPS.
  *Rejected for now:* a LAN HTTPS self-signed cert (certificate warnings), and public tunnels (they would expose a
  key-backed server).
- **Device: refurbished Pixel 8a from Amazon Renewed** (see `device.md`). No root; kiosk mode via device owner.
- **Kids' explainer is a second flavor of the same app**, not a separate project.

## 2026-11-27

- **Keep the Pixel 8a even though it's carrier-locked (Verizon; OEM unlocking greyed out).** Nothing in the plan
  needs bootloader access: kiosk mode uses device owner, and apps install over ADB. Otherwise the unit is
  excellent: stock software, no previous account, battery at full rated capacity. The 90-day refund window (until
  about 2027-02-25) stays open in case something else turns up. *Rejected:* swapping it now (it could come back as
  a worse unit, just to get a feature the project doesn't use). *Given up:* custom OSes like GrapheneOS, and some
  resale value.
- **Host the backend on Heroku (your own app) as the first try.** The author already had the CLI
  and a team account. It gives HTTPS, so the mic works without USB, and it reuses `server/server.py` unchanged apart from
  a hosted mode. The token header protects the key-backed API. When hosted, no learner text or audio is kept on
  the server. *Rejected for now:* Cloud Run and Fly.io (new accounts and setup for no gain at this size), and a
  box at home (it needs an always-on machine plus Tailscale on the phone). *Also rejected:* a separate backend
  codebase, because the deploy script copies `server/` and `app/` so the two can't drift.
- **The whole hosted app is behind the device token, not just `/api/`, and it's carried in an HttpOnly cookie.**
  Only the owner's device should be able to use it. The cookie is set by the one-time `?t=` link. *Rejected:*
  Heroku-level IP allowlisting (home and mobile IPs change; Private Spaces cost far more), HTTP basic auth (a
  browser prompt she would see), and keeping the token in localStorage (any injected script could read it).
- **Heroku only mints ephemeral Realtime tokens; the phone talks to OpenAI directly, and Translate moves onto
  Realtime.**
  - *Why:* no learner audio or text passes through Heroku, and recordings live on the phone. It also solves the
    2027-01-06 Translate model shutdowns.
  - *Cost:* "Translate never answers" is now enforced by the session config (a prompt and a tool with no `reply`)
    plus a page-side guard, instead of the server blanking `reply`. The session config is visible to the token
    holder.
  - *The token request is limited to the phone app:* it needs the device cookie, a same-origin request
    (`Origin` / `Sec-Fetch-Site`), POST JSON, and a daily cap plus a burst limit. A web page can't prove which app
    it is; Play Integrity is the Phase 2 upgrade.
  - *Rejected:* keeping Translate on the server (the middle option), because audio would pass through Heroku and
    the newer server models would still need migrating.

## 2026-11-28

- **Published as a public repo; code split into `app/` (the page) and `server/` (server + Heroku files).** The
  personal details, the purchase and serial details, and the real Heroku app name and URL were replaced with
  placeholders (`<your-app>`). `deploy.sh` now needs `HEROKU_APP`. *Rejected:* keeping a separate `backend/`
  folder, because the Heroku files only make sense next to `server.py`.
