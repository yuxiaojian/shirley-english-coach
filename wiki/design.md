# Design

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
swiping back closes it. Review cards made from that turn are kept.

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

Tip language · voice (shared by both buttons) · slow and clear · new cards per day · Ask engine (Realtime /
Realtime mini / Classic) · show timings and cost · clear conversation. On the device, Settings will sit behind a
parent PIN (Phase 4).

## Kids' flavor (Phase 5)

The same app and backend. A "Why?" persona that is Socratic, gives short answers and always ends with a question
back to the child. No review page; a parent transcript view behind the PIN. Not for preschoolers. Younger school-age
children use it with a parent nearby.
