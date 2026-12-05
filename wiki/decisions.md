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

## 2026-11-29

- **Proposed after a short pilot: two profiles in one web app; a café role-play for the adult; a "Why?" buddy
  for a 10-year-old; native app and kiosk mode shelved.** (Status: proposed, see `plan.md`.)
  - *Why:* her real problem at work is understanding customers (menu nicknames, accents), which needs the app to
    speak first as a customer. The child needs a safe voice companion instead of video apps. The phone may be
    returned, so nothing may depend on it.
  - *Kept:* the existing coach, as a side feature of her profile.
  - *Rejected:* two separate apps (two deploys and tokens for one family); kiosk mode via device owner (needs a
    native app and a factory reset on a phone that may go back; app pinning covers "no other apps"); putting the
    employer's name or menu terms in the repo (they stay in `private/packs/`).
- **Revised the same day: native app and kiosk mode are back in, as a thin Kotlin WebView shell.** Buddy speaks
  English only; she practises at home on this phone.
  - *Why:* kiosk mode is what keeps the child from drifting into other apps; app pinning is too easy to undo.
  - *Condition:* it must be fully reversible for a return: a PIN-protected exit and removal in the app, a test-only
    device owner removable over adb, and a factory reset with no Google account (so no FRP lock). Rehearsed in
    Phase 1 before relying on it.
  - *Rejected:* a full Jetpack Compose rewrite (two UIs to keep in sync); app pinning (a child can learn to unpin).
- **Kiosk shell details (built 2026-11-29):** setup goes to a separate `SetupActivity` guarded by the `DUMP`
  permission (only adb can change the URL or PIN); the token is sent through adb's stdin so it doesn't reach
  logcat; the PIN is a 4–12 digit salted PBKDF2 hash with a 60 s lockout after 5 tries; the HOME entry is enabled
  only while kiosk is on; `testOnly` so adb can always remove the owner; no AndroidX dependencies.
  *Rejected:* setup extras on `MainActivity` (any app could send them).
- **Profiles and Buddy details (built 2026-11-29):** Buddy uses the mini Realtime model and the `shimmer` voice
  (both `.env` overrides); one connection per chat, renewed after 10 idle minutes or at 55 minutes, replaying the
  last 12 lines as text; text only, no audio kept, last 200 chats. Existing data moves into Coach once. The backup
  file holds everything except the device token; after a Restore the profile picker shows.
- **2026-12-04 Register practice (laptop), built.** A separate page, `register/app/index.html`, served by the Heroku
  app at `/register/` so the token request stays same-origin; a new session kind `register` (`REGISTER_RT_PROMPT`,
  the `order_done` tool, hands-free server VAD). The page builds the order and sends it as data; the server checks
  every value against the register layout before it goes into the prompt, so no free text from the page reaches the
  model. The check runs in the page (deterministic), with recipe standards from the layout; the customer's
  `order_done` report wins over the plan when they differ. The real layout stays in `private/pos/layout.json`
  (copied at deploy); a generic sample is tracked for tests. Requirements Q1–Q8 took their defaults; a Text-only
  mode was added so the register and the check can be practised (and tested) without voice.
  *Rejected:* a local proxy for tokens (a second token path); folding the register into the phone's `index.html`;
  letting the model grade the order (not deterministic; the AI's own slips would count against her); tap-to-talk
  (her hands are on the register).
- **2026-12-05 Register: voice/speed choices and the real Drink Builder.** The page can fix the customer's voice
  (default random) and speed (0.8–1.2×, default by level); the server accepts only listed values. The Drink Builder
  follows photos of the real register: Syrup / Milk / Custom pages switched from the drink fields, the qualifier
  row (No / Sub / Pumps / Extra / Light) applied to the next key, dark keys for sub-pages. Syrups carry a qualifier
  (`q`: Light / Extra / No) in the scenario, the `order_done` report and the check. Layout format: `builder`,
  `submenus`, `food_mods` replace `milks` / `syrups` / `custom`. *Rejected:* per-syrup qualifier menus (not how the
  register works); guessing the Milk page from scratch (kept the earlier guess until there is a photo).

