# Design

Two profiles share the phone since 2026-11-29: **Coach** (this page's two buttons, for the adult learner) and
**Buddy** (an English voice chat for a 10-year-old). See "Profiles" and "Buddy" below.

Inspired by a concept demo ("Shirley / English Coach", a staged demo using OpenAI voices on a Unihertz keyboard
phone). We copied its feel (one calm screen, paper background, serif English) and changed one thing: two speak
buttons instead of one.

## Principles

- **Two buttons, no modes to remember.** Each tap says what she wants.
- **Say it, don't just read it.** Every card ends with "Say it · 跟读".
- **Her own sentences become the lesson.** Review cards come from real conversations, not a textbook.
- **One correction, at most one tip.** Never lecture.
- **Calm.** No streaks, scores or notifications.

## The two buttons

| | 翻译 Translate | 提问 Ask |
| --- | --- | --- |
| Use when | "How do I say this?" | "I want an answer too" |
| Gets | Natural English only. Questions are translated, not answered. | The same English, then Shirley answers in 1–3 short sentences of simple spoken English, on any topic |
| Shortcut (laptop) | Space | A |
| Engine (laptop) | Classic pipeline (transcribe → chat JSON → speech) | Realtime by default; Classic or Realtime mini in Settings |
| Engine (phone, hosted) | Realtime (or Realtime mini), card first, then Shirley reads the English | Realtime (or Realtime mini); no Classic |
| Extra | | Remembers the last few minutes for follow-ups; flags a clearly mispronounced word (发音); tap again to interrupt |

Both buttons work the same way: tap to start, tap again (or pause about 1.5 s) to finish. On the phone a tap also
interrupts Shirley on either button.

## What the coach does with each input

The coach decides the mode itself. Both buttons do this.

| She says | Card shows | Shirley says |
| --- | --- | --- |
| Chinese: 我想点一杯不加糖的咖啡。 | **In English:** I'd like a coffee with no sugar, please. | The English |
| Imperfect English: I very like this coffee. | **More natural:** I really like this coffee. + tip | "A more natural way to say that is: …" |
| Mixed: 我想 return 这个 jacket | One natural English sentence | The English |
| Already natural English | ✓ Sounds natural | "That sounds natural." |
| A question, on **Translate** | The question in natural English | The English, with no answer |
| A question, on **Ask** | The English + **Shirley 回答** (the answer) | The English, then the answer |

## The card (Coach page)

Top to bottom:

1. **What she said**, small and right-aligned, with ▷ to replay her own recording.
2. **In English / More natural**: the English in large serif type, with ▶. It plays automatically once. On the
   phone ▶ replays Shirley's recorded voice from that turn (on Ask: the English and the answer together); slow mode
   replays it at 0.85×. Recordings are kept on the phone only, oldest dropped first.
3. **Tip** (polish only), in Chinese or English (a setting). **发音** pronunciation note (Realtime Ask only).
4. **Say it · 跟读**: she repeats, the attempt is transcribed (English, with no hint of the target), and the words
   are compared in order. Matched words turn green; missed ones are underlined in red; "We heard: …" shows below.
5. **Shirley 回答** (Ask only): the answer, with ▶.
6. Timings and the approximate audio cost (a testing setting).

Older cards collapse to one line, so the newest turn always has the screen. Tap one to expand it.

**Deleting one:** swipe a card left to reveal a red **删除 Delete** button and tap it. The card, its history entry
and both recordings (hers and Shirley's) are removed from the phone, with a brief "已删除 · Deleted." There's no
undo and no confirmation dialog, because the swipe-then-tap is already two deliberate steps. Tapping elsewhere or
swiping back closes it. A swipe that starts on a card belongs to the card; only a swipe on the empty area
switches pages (or use the tabs at the top). Review cards made from that turn are kept.

**Layout on the phone:** the page fits the visible area (`100dvh`), so the button bar sits above Chrome's toolbar
without scrolling. Chrome's "Translate page?" offer is turned off (`notranslate`) so it never rewrites the Chinese.

## Review page

Swipe or tap the second line at the top.

- Cards come from turns the coach marks `card_keep`. Duplicates are skipped.
- **Front:** the Chinese meaning (translate) or her original sentence (polish). She says the English first, then
  taps 显示答案 to reveal and hear it.
- **Grades:** 再来 Again (10 min), 有点难 Hard (×1.2), 记得 Good (×2.5), 很简单 Easy (×4). Simple intervals in the POC;
  FSRS is planned for Phase 3.
- **Pacing:** at most 5 new cards a day (a setting). The empty state reads 慢慢积累，不必凑数。

## Settings

Name (the profile's display name) · tip language · voice (shared by both buttons) · slow and clear · new cards per
day · Ask engine (Realtime / Realtime mini / Classic) · show timings and cost · 备份 Back up · 恢复 Restore · clear
conversation. No PIN (decided 2026-11-29); only leaving kiosk mode is guarded, by the Android shell.

## Profiles (Phase 2, built 2026-11-29)

Two people share one phone. With no profile active the page shows a **start screen** with two big tiles:

| Tile (default name) | Who | Opens |
| --- | --- | --- |
| **Coach · 练英语** | The adult learner | Everything above, unchanged: Translate, Ask, Say it, Review, swipe-to-delete |
| **Buddy** | A 10-year-old | The Buddy screen (below) |

- The picker says 谁在用？ / Who's using Shirley? and marks the last-used tile (上次 · last used).
- The page reopens the active profile after a reload or restart. A small **⇄ 切换** (Coach) / **⇄ Switch** (Buddy)
  control at the top left returns to the picker. Switching stops whatever is recording or talking.
- No PIN on either profile, no time limits, no quiet hours.
- Each profile has its own history, cards, settings, cost log and recordings; nothing is shared or mixed.
- Names can be changed in Settings (Name). They're stored on the phone only.
- There's room for a third Coach mode (the café role-play, Phase 4) on the Coach screen; it doesn't need a new profile.

## Backup and Restore (both profiles at once)

In Settings on either profile.

- **备份 · Back up** writes one JSON file with everything on the phone: both profiles' data and all recordings. In
  the Android kiosk shell the shell saves the file and the page shows the saved path; in Chrome it's a normal download
  (`shirley-backup-YYYY-MM-DD-HHMM.json`).
- **恢复 · Restore** opens a file chooser. A file that isn't a Shirley backup is refused with a message. Otherwise a
  bilingual confirm says it **replaces everything on this phone (both profiles)** and can't be undone. Cancel changes
  nothing. After a restore the picker is shown.

## Buddy (Phase 3, built 2026-11-29)

A voice chat companion for a 10-year-old. **English only:** no translation, no Chinese, no tips or corrections. If
he speaks Chinese, Buddy answers in simple English.

- **One screen, big and calm.** The name at the top, the conversation as simple bubbles (his words on the right,
  Buddy's on the left in the serif type), and one large round green **Tap to talk** button.
- **Talking:** tap, speak, then tap again or pause for about 1.5 s. The button turns red while listening ("Listening…
  tap when done"), then "Thinking…". Tapping while Buddy speaks interrupts him and starts listening.
- **New chat** (bottom left) starts a fresh conversation; Buddy forgets the old one. Within a chat he remembers what
  was said.
- **Past chats** (top right): a list of earlier chats (date, number of messages, his first words). Tap one to read
  the whole transcript. Swipe a chat left to delete it. This is the parent view; there's no PIN.
- **Settings:** Name, Buddy's voice (default `shimmer`, a warm, playful voice), Back up, Restore.
- No Review page, no cards, no Say it, no tips, no timings, no streaks or scores.
- **What Buddy is like** (the prompt, `BUDDY_RT_PROMPT`): curious and kind; 1–3 short sentences in simple words; often
  ends with a question back or a fun follow-up. Does stories, riddles, jokes, "why" questions, 20 questions, simple
  science and maths. For homework he helps the child think (hints, smaller steps) rather than giving the answer.
  Honest when unsure. Age-appropriate only; never asks for or repeats personal details; steers away from unsafe
  topics and dangerous challenges; for anything worrying or about serious feelings, tells him to talk to Mom or Dad or
  a trusted adult; never asks him to keep secrets from his parents; says he's a computer helper if asked; no
  shopping, links or other apps.
- Only the **text** of his chats is kept, on the phone. No audio is recorded for Buddy.

## Register practice (laptop, built 2026-12-04)

A separate page for the laptop, not part of the phone app: `register/` (requirements, how it works, layout format).
The customer talks; she rings the order up on an on-screen copy of her work register (the layout is private) and
presses Done, or the customer says goodbye. The review shows "m/t 一致", each line side by side with ✓ or "check",
the customer's words with replay and slow replay, the meaning in English and 中文, the right button, one tip, and the
transcript. No scores or timers. Words are hidden during the visit unless she ticks "Show words"; a Text-only mode
shows the order in writing for practising the buttons alone.
