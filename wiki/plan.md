# Plan

**Goal:** a refurbished Pixel 8a that boots straight into one app, a daily English coach. It turns whatever the
learner says into natural English she can hear, repeat and review. The first learner is the author's family member. A kids'
explainer flavor comes after.

**Principle:** simple, and aimed at the exact pain point. One screen, two buttons, nothing else on the device.

## Phases

Each phase ends at a gate that must pass before the next starts.

| # | Phase | Scope | Gate | Status |
| --- | --- | --- | --- | --- |
| 1 | Laptop POC | Translate + Ask buttons, Say it, Review, Settings; Realtime for Ask; eval script | Right mode on 45 of 50 real utterances; voice starts under 3.5 s (Translate) | **Built 2026-11-24**; not yet run against the live OpenAI API |
| 1b | POC on the Pixel over USB | `phone.sh`, same POC in Chrome on the phone | The learner uses it daily for a week without help | Phone arrived 2026-11-27; checks passed (Verizon-locked, kept) |
| 2 | Android app | Native Kotlin + Jetpack Compose app, the same backend, phone works without the laptop | Daily use for a week; no regressions against the POC | Not started |
| 3 | Say it + Review (native) | Repeat-and-check on every card, FSRS review page, 5 new cards a day | The learner says the cards feel useful, not repetitive | Not started |
| 4 | Kiosk + pilot | Device owner, boot to app, PIN exit, nightly self-update, two-week pilot | No lockouts; spend stays under the daily cap | Not started |
| 5 | Kids' explainer | Same app and backend, "Why?" persona, parent transcript view, no review page | A parent reviews the first 20 transcripts | Not started |

## Next steps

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

## Open questions

- [ ] Tips in Chinese or English by default for her? (The POC defaults to Chinese; it's a setting.)
- [ ] Should Ask's answers sometimes be in Chinese when the topic is hard?
- [ ] Where should the backend run for Phase 2? Trying Heroku first (2026-11-27, see `hosting.md`); Cloud Run, Fly.io or a box at home remain the alternatives.
- [ ] Realtime or Realtime mini as the default Ask engine (decide after the comparison week).
