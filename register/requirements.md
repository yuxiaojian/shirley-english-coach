# Register practice: requirements (draft 2026-12-04)

A laptop web app that simulates the front counter of a coffee shop. Shirley plays the customer and speaks
an order. The learner plays the barista: she listens, asks questions, and rings the order up on an on-screen
register (POS). When the visit ends, the app checks what she rang up against what the customer ordered and shows
the differences.

This is a separate practice tool from the phone coach and the Café role-play page (`wiki/design.md`). It reuses the same
Heroku backend for OpenAI ephemeral tokens.

**Privacy.** The real chain's button layout, item names and menu are in `private/` (`private/pos/` and
`private/packs/`). Tracked files stay generic ("the register", "the menu pack"). They hold no chain name, no
trademarked item names, and nothing about who works where. This follows the rule for `server/packs/cafe-generic.json`.

## 1. Goal and success

- **Goal:** the learner gets faster and more accurate at hearing real American orders (nicknames, modifiers, fast
  casual speech, changes of mind) *and* at turning them into the right register buttons, as she does at work.
- **Success for the POC:** about 10 practice visits in one sitting on the laptop. The Easy level is near-perfect,
  and the review shows each mistake clearly: what was said, what she rang up, and what the right button was.
- Calm, no scores, no streaks (this is the project rule). The result is shown as "matched / to check", not as a grade.

## 2. Users and setting

| Who | Where | How |
| --- | --- | --- |
| The learner (barista) | At home, on the laptop (Chrome, large screen, mouse or touchscreen) | Talks to the customer through the laptop mic, or a headset (better: it stops the customer hearing herself) |
| The parent (setup) | Same laptop | Opens the Heroku URL once with the device token. Nothing else to configure. |

## 3. Scope

### In (v1)

1. **Customer voice (R1).** An AI customer with an American accent who speaks first and orders by voice.
2. **Register (R2).** An on-screen register that copies the button layout of the work register.
3. **Ring-up (R3).** Building the order on the register while the conversation goes on.
4. **Check (R4).** Comparing the order with the customer's real order after the visit, and the review screen.
5. **Levels (R5).** Easy, Normal and Hard levels, plus scenario variety.
6. **Token (R6).** Ephemeral tokens from the existing Heroku app.
7. **History (R7).** Local history of visits.

### Out (v1)

- Payment / Tender flow, cash and change, discounts and coupons, loyalty and rewards apps.
- Real prices and tax. The total stays $0.00 unless the parent fills in prices (open question Q4).
- The Beans, Bottled, Misc and Functions tabs, and SKU Entry, Item Availability and Ask Me. They are shown but inactive ("not in practice mode").
- The phone. This is laptop-only for now. A phone layout is not required.
- Drive-thru (a headset-only, no-face scenario), which could be a later level.
- Several customers in a queue.

## 4. Functional requirements

### R1 — The customer (Shirley)

- **R1.1** Pressing **Start a visit / 开始** opens a Realtime voice session, and the customer speaks first: a greeting and the start of the order.
- **R1.2** American English only, with an everyday accent. A different voice is picked at random each visit for variety. If the learner speaks Chinese, the customer stays in character and asks again in English.
- **R1.3** The customer orders only items and modifiers that **exist on the register** (the layout) and in the menu pack, so every order can be rung up.
- **R1.4** Real counter behavior:
  - The customer answers the barista's questions (size? hot or iced? milk? for here or to go? anything else? name?).
  - Details may be left out until asked.
  - Asked to repeat, the customer repeats, more slowly at Easy and Normal.
  - If the barista reads the order back wrong, the customer corrects it.
- **R1.5** The customer never teaches, translates, praises or gives hints during the visit, and never says it's practice.
- **R1.6** The visit ends when the barista closes it (she says the total, asks for a name, or presses **Done / 完成**). The customer says goodbye, the session closes, and the check runs.
- **R1.7** The audio of the customer's lines is kept for the visit, so the review can replay each line, plus a slower replay.
- **R1.8** During the visit the customer's words are **hidden** by default, because this is listening practice. A "Show words / 显示文字" toggle shows them live. It is off by default and the choice is remembered.

### R2 — The register (on screen)

The layout follows the learner's 7-page register printout in `private/pos/`, transcribed into
`private/pos/layout.json`.

- **R2.1 Frame**
  - Top tabs: Order, Tender, Functions, Misc, Beans, Bottled, Food, Drink Builder.
  - Left: the **ORDER** panel, with Subtotal / Discounts / Tax / TOTAL DUE and **For Here / To Go**.
  - Centre: the button grid.
  - Right: the **drink fields** column (Iced, Decaf, Shots, Size, Syrup, Milk, Custom), showing the current drink's values.
  - Bottom row 1: the categories (Brewed, Espresso, Blended, Tea, Refreshers, Other).
  - Bottom row 2: the functions (Item Availability, SKU Entry, Copy Drink, Add Shot, Ask Me, Next Drink).
- **R2.2 Pages:** Size/Shots (page 1), Brewed, Espresso, Blended, Tea, Refreshers and Other (pages 2–7). The button labels, grouping and colors follow the PDF, so muscle memory carries over to work.
- **R2.3 Size/Shots page:**
  - Iced and roast.
  - Decaf and partial decaf (1/2, 2/3, 1/3).
  - Shot count (single to quad, more).
  - Shot styles (long shot, ristretto...).
  - Kids.
  - The five cup sizes.
- **R2.4 Pages missing from the PDF:** the **Food** tab and the **Syrup / Milk / Custom** buttons (pumps, milk types, foam, drizzle, whip, ice, temperature, room) are not in the PDF. They are built from the private menu pack until the learner provides the real layout (Q1). They open from the drink fields column, or from a "Drink Builder" page.
- **R2.5 Order panel**
  - Each drink is one line, with its modifiers indented under it, as on the real register: "Medium Iced Oat Latte / + 2 Vanilla / + Blonde roast".
  - Tapping a line selects it, so modifiers apply to the selected drink.
  - There is a **Void / 删除** for a line or a modifier.
  - **Next Drink** starts a new line.
  - **Copy Drink** duplicates the selected line.
  - **Add Shot** adds one shot to the selected drink.
- **R2.6 Order of taps:** both orders must work, size/modifier first then drink, or drink first then size. The real register allows both, so the check compares the result, not the order of taps.
- **R2.7 Input:** mouse, touchscreen and keyboard focus all work. Buttons are big enough to hit fast, and there is no hover-only behavior.
- **R2.8 Distractions:** none. No timer is shown by default; an optional timer is an open question (Q5).

### R3 — Ringing up during the visit

- **R3.1** The register is live while the customer talks. The learner can ring up, ask a question, then fix things.
- **R3.2** If the customer changes their mind (Hard level), the learner fixes the line: void it and re-ring, or change a field.
- **R3.3** For Here / To Go is part of the order and is checked.
- **R3.4** **Done / 完成** freezes the register and runs the check, even if the customer is mid-sentence.

### R4 — The check and the review

- **R4.1 The true order.**
  - The app makes the scenario before the visit: the target order, as structured data built from the layout, plus the twists for the level (a detail held back, a change of mind). The customer is told to order exactly that.
  - At the end, the customer also reports, through a tool call, what it actually ordered.
  - If the two differ (the AI went off script), the review uses what the customer **actually said**, and notes "the customer changed this". The learner is never marked wrong for the AI's mistake.
- **R4.2 Matching.** The check runs in the page, so it is deterministic.
  - Drinks are matched one to one, in any order.
  - For each drink it compares the item, size, iced/hot, decaf, shots, roast (blonde), syrup with pumps, milk, and custom modifiers, plus For Here / To Go.
  - An extra drink or a missing drink is shown as such.
- **R4.3 Defaults.**
  - A modifier equal to the drink's standard recipe counts as a match. Examples: "2% milk" on a latte, the standard pump count for the size, and "hot" when nothing was said.
  - Each item's defaults come from the menu pack.
- **R4.4 Review screen**
  - **Side by side:** the customer's order and what was rung up, line by line. Every field shows ✓ or "check", with the right button name.
  - **For each difference:** the customer line where it was said (text, plus a replay and a slow replay), the phrase or nickname that mattered, what it means, and 中文. Example: "'with room' = leave space for milk / 留空间加奶".
  - **The full transcript,** shown now: the customer's lines and the learner's lines.
  - **One coaching tip** from the AI on the learner's spoken English at the counter (a better line to say). This is optional and short.
  - **Add to Review / 加入复习:** this sends a phrase to the Coach's spaced-review cards, if the register is in the same app. This is open question Q3.
- **R4.5** All copy is bilingual (Chinese first) and calm. The summary says "4 of 5 details matched · 4/5 一致", not a score or a grade.

### R5 — Levels and scenarios

| Level | Customer | Order |
| --- | --- | --- |
| Easy / 简单 | Slow, clear, standard names, no fillers | 1 drink, at most 1 modifier |
| Normal / 普通 | Natural speed, a nickname or two ("an oat latte"), light fillers | 1 drink plus maybe a food item, 2–3 modifiers |
| Hard / 困难 | Fast and casual, with reductions ("lemme get uh"), café noise, mumbling | 2–3 items, several modifiers, one change of mind |

- **R5.1** Scenario types, picked at random or chosen:
  - a regular order
  - a "secret menu" or nickname order
  - an order for a group or friend
  - a customer who doesn't know the menu ("something sweet, not coffee")
  - a modifier-heavy order
  - a refill or water
- **R5.2** The customer's accent stays American (the user's decision of 2026-11-29). Accent variety within the US (Southern, New York...) is open question Q6.

### R6 — Token and backend (the existing Heroku app)

- **R6.1** The laptop page gets its OpenAI ephemeral secret from the **existing Heroku app** (`POST /api/session`). The OpenAI key never reaches the laptop.
- **R6.2** Because `/api/session` accepts only same-origin requests with the device token (`wiki/implementation.md`), the register page is **served by the Heroku app itself** (for example `https://<app>/register/`). The laptop opens it once with `?t=<device token>`, which sets the cookie. The alternative was a local server forwarding to Heroku; it is rejected because it would need a second token path.
- **R6.3** A new session kind, `register`. It has its own prompt (`REGISTER_RT_PROMPT`) and an `order_done` tool for the customer's final order (R4.1). The scenario is sent by the page at the start of the session. The prompt and tool live in `server.py`, as the project rules require.
- **R6.4** The real layout and menu are deployed from `private/`, as the café pack is (copied in by `deploy.sh`). The tracked repo has a generic sample layout so the tests and the public code work without it.
- **R6.5** The existing daily and burst caps apply. One visit = one session. The default model is the full Realtime model (for the accent and speed quality), set by an `.env` override. Cost is about the same as the Café page per minute.

### R7 — Data

- **R7.1** Nothing about a visit is stored on Heroku. Only metadata is logged: kind, level and time, as today.
- **R7.2** The laptop's localStorage keeps the last 100 visits, with the scenario, what was rung up, the diff and the transcript. Audio is kept for the current visit only, unless Q7 says otherwise.
- **R7.3** A simple history list shows the date, the level and "matched / to check", and opens the old review.

## 5. Non-functional

- **N1** Stdlib-only `server.py`, and pages with no build step and no frameworks (project rules). The project lives in its own folder, `register/`: the page (`register/app/index.html`), its tests and its docs. The Heroku server serves it at `/register/`, and the only shared change is the new session kind in `server/server.py`. It is not part of the phone's `app/index.html`.
- **N2** Latency: the first customer line within about 2 s of Start; a button press shows in the order panel within 100 ms.
- **N3** Tested offline with the existing kit: the fake OpenAI, the WebRTC shim, and a Playwright e2e for the register.
  - The e2e covers ringing up correct and wrong orders, the matching rules (any order, defaults, extra or missing lines), voids and copies, the "customer went off script" path, and the review screen.
- **N4** Laptop screen: 1280×800 and larger, Chrome. The layout scales to the window, as in the PDF's proportions.
- **N5** Wiki: `design.md` and `implementation.md` updated, a decision log entry, and the plan phase status.

## 6. Open questions (for the parent / learner)

| # | Question | Default if no answer |
| --- | --- | --- |
| Q1 | Food tab and Syrup/Milk/Custom buttons aren't in the PDF. Can the learner photo or list them? | Built from the private menu pack, as a plain grid |
| Q2 | Should the customer ever ask the barista something (price, "what's popular?", "is it sweet?")? | Yes at Normal and Hard, short answers expected; not checked |
| Q3 | Same app as the Coach (shared review cards), or fully separate? | Separate page on the same Heroku app; "Add to Review" saves to its own list |
| Q4 | Prices and total due: practise saying the total? | Off (all $0.00) |
| Q5 | Show a timer, like a real rush? | Off; optional per visit |
| Q6 | Regional American accents (Southern, New York, etc.) at Hard? | No; one standard American accent with random voices |
| Q7 | Keep customer audio in history for re-listening later? | Current visit only |
| Q8 | Hidden-words default during the visit | Hidden; toggle remembered |

## 7. Phases (proposal)

1. **Register UI only.** The layout from the private file, the order panel, the drink fields, and a hand-entered target order checked by the matcher. No AI. Tests pass.
2. **Customer voice.** The `register` session kind on Heroku, the scenario injection, levels, and the `order_done` tool.
3. **Review.** The side-by-side diff, replays, the phrase explanations, the transcript, and the tip. Then history.
4. **Deploy and pilot** (with the user's approval for the deploy). The learner runs about 10 visits; then tune the levels and the defaults.
