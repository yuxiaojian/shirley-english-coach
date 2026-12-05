# Register practice (laptop)

A laptop page where an AI customer orders out loud at a coffee-shop counter and the learner, as the barista, rings the
order up on an on-screen register. When the visit ends, the page checks what was rung up against what the customer
ordered. Requirements: [requirements.md](requirements.md) (draft 2026-12-04).

## Where things are

| Path | What |
| --- | --- |
| `app/index.html` | The page: register, visit, check, review, history. One file, no build step. |
| `app/layout.sample.json` | A generic register layout (tracked), used when there is no private one. |
| `../private/pos/layout.json` | **Git-ignored.** The learner's real register layout, transcribed from the printout in `../private/pos/`. Same format. |
| `tests/e2e.py` | Offline end-to-end test (fake OpenAI, simulated WebRTC, Chrome at 1280×800). |
| `../server/server.py` | Serves the page at `/register/` and mints the `register` session (prompt, tool, order check). |

## Run and test

```
cd server && SHIRLEY_DIRECT=1 python3 server.py          # http://localhost:8000/register/ (voice needs a key and direct mode)
SHIRLEY_MOCK=1 python3 server.py                          # no key: Text-only mode still works (ring up a written order)
uv run --with playwright python register/tests/e2e.py    # from the repo root; also run tests/e2e.py after server changes
```

Hosted: open `https://<app>/register/?t=<device token>` once on the laptop; the cookie keeps it set up.
`deploy.sh` copies the page into `register-app/` and, if present, the private layout into `pos-private/`.

## How it works

- **The scenario.** Before a visit the page builds the target order from the layout's `orderable` recipes, the level
  and the customer type: lines (drink fields or food), for here / to go, details held back until asked, one change of
  mind at Hard, maybe one question for the barista. It is sent as data in the `POST /api/session?kind=register` body.
- **The server** checks every value against the layout (`check_scenario`: item, size, milk, syrup, custom, decaf,
  roast and shot style must be real buttons; counts in range) and writes the order into `REGISTER_RT_PROMPT`. The page
  never sends prompt text. The session is hands-free (server VAD), audio out, the barista's words transcribed, and
  the `order_done` tool listed but off.
- **Voice and speed.** "声音 · Voice" picks one of the shared voices (default Random: a new one each visit) and
  "语速 · Speed" one of 0.8–1.2× (default By level: Easy 0.9, Normal 1.0, Hard 1.15). Both are remembered and
  sent as `voice=` / `speed=`; the server accepts only listed values. The level still sets how casually the customer talks.
- **The visit.** The customer speaks first. The mic is muted while the customer talks unless "Headset" is ticked.
  Words are hidden unless "Show words" is ticked (remembered). Each customer line's audio is recorded for replay.
  A goodbye from the customer, or **Done**, ends it; Done mid-sentence cancels the customer's response first.
- **The report.** The page sends `REGISTER_DONE_PROMPT` and forces `order_done` (text only). The customer reports what
  it actually ordered; if that differs from the plan, the report wins and the review notes "the customer changed this".
  Report values are mapped back to register buttons; anything unknown is dropped.
- **The check** (in the page, deterministic): every one-to-one pairing of ordered and rung-up lines is tried and the
  best kept, so order doesn't matter. Per line it compares item, size, iced, milk, syrups with pumps, shots, decaf,
  roast, shot style and custom, using the recipe's standard (milk, shots, pumps by size) for anything not said.
  Missing and extra lines count. For here / To go counts when it came up.
- **The review**: "m of t details matched · m/t 一致", each line side by side with ✓ or "check", the customer's line
  with replay and slow replay, the meaning of the phrase (EN + 中文), the right button, the transcript, one tip and a
  better line, and "Add to Review" (saved to this page's own phrase list).
- **Data**: localStorage only (`register.history`, last 100 visits; `register.phrases`; settings). Audio is kept for
  the current visit only. The server logs one metadata line per session (kind, model, level, time).

## Drink Builder (from photos of the real register, 2026-12-05)

The Syrup, Milk and Custom fields on the right switch the Drink Builder page, as on the register. Syrup and Custom
have the qualifier row: on Syrup, **No / Sub / Pumps / Extra / Light** apply to the next syrup tapped (Pumps then a
syrup opens the number pad; Sub takes out the drink's own syrup and adds the new one); on Custom, **No / Extra /
Light** make "No Ice", "Light Water", "Extra Caramel Drizzle"… A plain tap toggles a topping; dark keys open a
sub-page (Cold Foams, More Custom Directions) or are inactive. The Milk page and the sub-pages are still guesses.
Food has Warmed / Not Warmed under the items. The check treats "No <recipe syrup>" as removing it and "Light / Extra"
as its own amount.

## Layout format

`pages` holds rows of `"Label:c"` cells (c = color: b blue, p purple, c cream, y yellow, o orange, m mint, l lime,
s slate, w white; `""` is a gap). `actions` says what the Size/Shots buttons do. `builder` holds the Drink Builder pages (`Syrup`, `Milk`, `Custom`,
each with `qualifiers` and `rows`), `submenus` the sub-pages opened from dark keys, `food` the Food tab and `food_mods`
its Warmed keys. `orderable` lists the items customers order, with their recipe standards
(`milk`, `shots`/`iced_shots` and `pumps`/`iced_pumps` by size, built-in `syrups`), the modifiers that make sense
(`mods`, `custom_ok`), how customers say them (`say`) and the lowest level (`level` 1–3). `inactive` buttons and
`inactive_tabs` show "not in practice mode".
