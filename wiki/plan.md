# Plan

**Goal (revised 2026-11-29, after a short pilot):** one web app with **two profiles** on one phone, each for a
different person and purpose:

| Profile | Who | Purpose |
| --- | --- | --- |
| **Coach** | The adult learner (a Mandarin speaker who works as a barista at a coffee chain) | **Main:** practise the café counter: understand customers' menu nicknames and different accents, and answer them. **Side:** the existing Translate / Ask / Say it / Review coach, unchanged. |
| **Buddy** | A 10-year-old | Someone to talk with by voice: curious questions, stories, riddles. No video, no browsing, no other apps. Time-limited, with a parent view. |

**Principle:** still simple and aimed at the exact pain point. Each profile gets one calm screen. Real names,
the employer and its menu terms live in `private/`, never in tracked files.

## Requirements, evaluated (2026-11-29)

1. **Café practice: nicknames and accents.** Her problem is *listening*, not translating. The coach today waits
   for her to speak; here the app has to speak *first*, as a customer, and she answers as the barista.
   - **Vocabulary** (menu nicknames, sizes, modifiers like "with room", "extra hot", "upside down") is a fixed,
     learnable list: a good fit for the existing Review cards.
   - **Accents** are the hard part. Realtime voices are a fixed set; accent and speed are steered only through
     the instructions ("a customer with a strong Southern accent, speaking fast"). It works partly and is
     **unverified**: test it in week 1. What we *can* control well: speech speed, café background noise mixed in
     on the phone, mumbled or half-said orders, and replay slowed down.
   - **Clarifying is a skill too:** she should learn the barista lines for "Sorry, could you say that again?"
     The role-play rewards asking rather than guessing.
2. **A chat companion for a 10-year-old, without other apps.** (Decided 2026-11-29: native app + kiosk mode.)
   - The "Why?" persona (old Phase 5) moves up. **English only**: no translating, no Chinese, no tips or
     corrections; he just chats. Voice first, short answers, ends with a question back, redirects unsafe topics
     to "ask Mom or Dad", never asks for personal details.
   - **"No other apps": kiosk mode.** The app is the device owner and runs in lock task mode: it is the home
     screen, the status bar and notifications are hidden, Home and Recents do nothing, nothing else can open.
     App pinning was rejected: a child can learn the unpin gesture, and the PIN screen invites guessing.
   - **Guardrails:** no time limits and no PIN on the profiles (decided 2026-11-29); only leaving kiosk mode needs the
     parent PIN; his transcripts are kept on the phone for a parent view.
   - **To check before building:** OpenAI's usage policies for products used by children under 13 (the parent is
     the account holder and supervises; confirm what is required).
3. **The phone may be returned, so kiosk mode must be fully reversible.**
   - **Built-in exit:** parent PIN → "Leave kiosk mode" (stops lock task) and "Remove kiosk completely" (the app
     calls `clearDeviceOwnerApp()`, then it can be uninstalled like any app).
   - **Backstop over USB:** the app is installed as a test-only device owner, so
     `adb shell dpm remove-active-admin <package>/.AdminReceiver` removes it even if the app breaks.
   - **Last resort, always available:** a factory reset from recovery mode (power + volume down). No Google
     account is ever added, so there's no Factory Reset Protection lock afterwards.
   - **Return checklist** in `device.md`: back up → remove kiosk → uninstall → factory reset → check the setup
     screen appears with no account lock. Rehearse it once in Phase 1 before relying on it.
   - Backup / Restore (one file: history, cards, recordings per profile) still matters, so moving to another
     phone loses nothing.
   - She practises at home on this phone, so one phone and one device token are enough for now.

## Approach for the native app

A **thin Kotlin shell around a WebView**, not a rewrite in Jetpack Compose.

- The WebView loads the hosted page, so `app/index.html` stays the only UI and every feature is built once.
  Web changes ship with `deploy.sh` and need no APK update; the shell changes rarely and is installed over USB.
  That replaces the old "nightly self-update" work.
- The shell does what a web page can't: device owner and lock task, the kiosk exit and removal, microphone
  permission for the WebView (WebRTC works in Android WebView), keep the screen on, and holding the device token.
- The WebView only navigates to the app's own origin; any other link is blocked. No address bar, no browser.
- Rejected: a full Compose rewrite (two UIs to keep in sync, weeks of work, no gain for the learners).
- **Toolchain (installed 2026-11-29):** JDK 21 (Homebrew `openjdk@21`), the Android command-line tools with
  platform 37 and build-tools 37.0.0, Gradle 9.9.3. Build with `android/kiosk.sh build`; see `android.md`.

## Phases (revised 2026-11-29)

| # | Phase | Scope | Gate | Status |
| --- | --- | --- | --- | --- |
| 1 | Kiosk shell | Install the toolchain; Kotlin WebView shell; device owner + lock task; mic in WebView; parent-PIN exit and removal; return checklist | **Rehearsal:** set up kiosk, use it, then fully remove it and factory reset back to a clean setup screen. Then set up again. | **Built 2026-11-29** (`android/`); verified as a normal app on the phone. Device owner, kiosk and the rehearsal not done yet. |
| 2 | Profiles | Profile picker (Coach / Buddy); per-profile storage; today's data moves into Coach; no PIN; Backup / Restore | Both profiles on one phone, no data mixing; a backup restores after a reset | **Built 2026-11-29**; offline tests pass. Not yet tried on the phone or the live API. || **Built 2026-11-29**; offline tests pass. Not yet tried on the phone or the live API. |
| 3 | Buddy | "Why?" persona in English on Realtime mini, its own voice; push to talk; parent transcript view | A parent reviews the first 20 conversations; no unsafe answers; he uses it without help | **Built 2026-11-29**; offline tests pass. Not yet tried on the phone or the live API. || **Built 2026-11-29**; offline tests pass. Not yet tried on the phone or the live API. |
| 4 | Café role-play (Coach) | "顾客 Customer" mode: Shirley plays a customer with an order from a menu pack, at a chosen difficulty (speed, mumbling, noise, nicknames; American accents only). She answers as the barista. Afterwards a card: what the customer meant, a more natural barista line, the words she missed, ▶ slow replay. Menu words go to Review. | She handles 8 of 10 practice orders at "normal" difficulty, and says it matches real customers | Not started |
| R | Register practice (laptop) | `register/`: the AI customer orders, she rings it up on an on-screen copy of her work register, the page checks it and reviews the differences (`register/requirements.md`) | About 10 visits in one sitting; Easy near-perfect; each mistake shown clearly | **Built 2026-12-04**, deployed 2026-12-05 (Heroku v18: page, `register` kind, private layout; a live session minted). Voice and speed choices added 2026-12-05; Drink Builder rebuilt from photos of the real register 2026-12-05 (not yet deployed). Offline tests pass. Live visits with her not done yet. |
| 5 | Two-week pilot | Both profiles in daily use; cost per profile; accent results | Spend within the caps; both still want to use it | Not started |
| 6 | Keep or return | Decide; if returning, run the return checklist | Decided a week before the window closes | Not started |

Buddy comes before the café mode because it depends on kiosk mode, and the café mode first needs the accent
spike. The existing coach keeps working throughout.

## Next steps

- [x] Android toolchain approved (2026-11-29).
- [ ] Check the phone has no accounts (device owner requires none), then start Phase 1.
- [x] OpenAI usage policies checked (2026-11-29): no under-13 rules for API apps; under-18 rules ban exposing minors
      to graphic self-harm, sexual or violent content, dangerous challenges, unhealthy dieting, body shaming, and
      sexual or violent role-play. The Buddy prompt covers each; the parent, as account holder, supervises.
- [ ] Spike, before Phase 4: can a Realtime voice hold a fast, casual American delivery when told to? Have her rate a few.
- [ ] Write the menu pack: a generic café pack in the repo; the chain's real nicknames in `private/packs/`
      (copied in at deploy time, not committed).

- [x] Register practice deployed (2026-12-05, v18).
- [ ] Register practice: deploy the Drink Builder rebuild; photos of the Milk page, the Food tab and the Cold Foams / More Custom Directions sub-pages; open `/register/?t=…` on the laptop, run ~10 live visits; then tune the levels, the recipe standards in `private/pos/layout.json`, and ask her for the real Food / Milk / Syrup / Custom buttons (requirements Q1).

## Open questions

- [x] Buddy's language: English only, no translation (2026-11-29).
- [x] Where she practises: at home, on this phone (2026-11-29).
- [x] Buddy: no daily limit and no quiet hours (2026-11-29).
- [x] Buddy: no moderation check; the persona prompt plus transcripts on the phone (2026-11-29).
- [x] Café accents: American only (2026-11-29). Variety comes from speed, mumbling, noise and nicknames.
- [x] No PIN on either profile (2026-11-29). Only *leaving kiosk mode* is guarded (a hidden gesture plus a parent PIN), otherwise the child could exit it.
- [ ] Carried over: tips in Chinese or English by default; Realtime or Realtime mini for Ask.

## Earlier plan (2026-11-24, superseded 2026-11-29)

Goal then: a phone that boots straight into one app, a daily English coach.

### Phases

Each phase ends at a gate that must pass before the next starts.

| # | Phase | Scope | Gate | Status |
| --- | --- | --- | --- | --- |
| 1 | Laptop POC | Translate + Ask buttons, Say it, Review, Settings; Realtime for Ask; eval script | Right mode on 45 of 50 real utterances; voice starts under 3.5 s (Translate) | **Built 2026-11-24**; not yet run against the live OpenAI API |
| 1b | POC on the Pixel over USB | `phone.sh`, same POC in Chrome on the phone | The learner uses it daily for a week without help | Phone arrived 2026-11-27; checks passed (Verizon-locked, kept) |
| 2 | Android app | Native Kotlin + Jetpack Compose app, the same backend, phone works without the laptop | Daily use for a week; no regressions against the POC | Not started |
| 3 | Say it + Review (native) | Repeat-and-check on every card, FSRS review page, 5 new cards a day | The learner says the cards feel useful, not repetitive | Not started |
| 4 | Kiosk + pilot | Device owner, boot to app, PIN exit, nightly self-update, two-week pilot | No lockouts; spend stays under the daily cap | Not started |
| 5 | Kids' explainer | Same app and backend, "Why?" persona, parent transcript view, no review page | A parent reviews the first 20 transcripts | Not started |

### Next steps

- [ ] First live run: put the key in `server/.env`, try Translate, Ask (Realtime) and Ask (Classic). Fix whatever the
      live API rejects.
- [ ] Collect real utterances from the learner (recordings are saved automatically). Run `eval.py`, fill in
      `expected_mode`, and tune `SYSTEM_PROMPT`.
- [ ] Compare Ask engines for a week (Realtime vs Realtime mini vs Classic): speed, answer quality, cost per turn
      (shown under each card and logged).
- [x] Pixel arrived 2026-11-27: `./phone.sh check` passed. It's Verizon-locked and kept; the refund window runs to
      about 2027-02-25 (see `device.md`).
- [ ] Pixel: update Android, confirm battery health % and a clean test recording, then `./phone.sh`.
- [ ] **Before 2027-01-06:** move Translate off the models being shut down (in progress 2026-11-27: Translate on Realtime via ephemeral tokens, see `hosting.md` Plan v2) (see `implementation.md` → Models).
      The likely path is running Translate on Realtime too.

### Open questions

- [ ] Tips in Chinese or English by default for her? (The POC defaults to Chinese; it's a setting.)
- [ ] Should Ask's answers sometimes be in Chinese when the topic is hard?
- [ ] Where should the backend run for Phase 2? Trying Heroku first (2026-11-27, see `hosting.md`); Cloud Run, Fly.io or a box at home remain the alternatives.
- [ ] Realtime or Realtime mini as the default Ask engine (decide after the comparison week).
