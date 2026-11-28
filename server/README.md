# Shirley · English Coach — server

Phase 1 of the plan: test Shirley's answers, voice and speed on a laptop before building the Android app.
One Python file (standard library only, nothing to install) and one web page.

## Run it (about 2 minutes)

1. Needs Python 3.9 or newer (`python3 --version`). macOS already has it.
2. In this folder, copy the example settings file and paste your OpenAI key into it:
   ```
   cp .env.example .env
   open -e .env          # paste the key after OPENAI_API_KEY=
   ```
3. Start the server:
   ```
   python3 server.py
   ```
4. Open **http://localhost:8000** in Chrome and allow the microphone.

Your key stays in `.env` on your laptop. The page talks only to this local server, and the server calls OpenAI.

## Using it

- Two speak buttons. Recording stops by itself after a short pause, or you can tap the button again.
  - **翻译 Translate** (Space key): talk in Chinese, English or both, and Shirley gives only the natural English. Questions are translated, not answered.
  - **提问 Ask** (A key): the same natural English, then Shirley answers you in simple spoken English (1 to 3 sentences). It works for any topic, not just English.
    It runs on OpenAI's **Realtime** API by default (see below): faster, it remembers the last few minutes for follow-up questions, and it can flag a clearly mispronounced word (发音).
    Tap again while Shirley is talking to interrupt her.
- Shirley shows the natural English, plays it, and adds one tip when it helps.
- **Say it · 跟读**: repeat the sentence. Green words matched; red underlined words were missed.
- **Type**: the same thing, typed. Enter translates; Ctrl/⌘ + Enter asks.
- **Review** (the second line at the top, or the → key): sentences worth keeping become cards, with up to 5 new cards a day.
- **Settings**: tip language (中文 / English), voice, slow mode, daily card limit, and timings.

## Realtime (Ask button)

- **How it works.** The page opens a WebRTC connection straight to OpenAI. `server.py` only sets up each session: it creates a short-lived client secret with the session settings (prompt, voice, the `show_card` tool), then exchanges the browser's connection offer. Your API key never reaches the browser.
- **Each turn:** tap, speak, tap again. The model must call `show_card` first, which fills the card on screen. Shirley then says the English and her answer aloud.
- **Settings → 提问引擎 Ask engine:** **Realtime** (`gpt-realtime-2.1`), **Realtime mini** (`gpt-realtime-2.1-mini`, about a third of the audio price), or **Classic** (the same pipeline as Translate). Use it to compare speed, answers and cost.
- **Under each Ask card (with timings on):** `card` = ms from the end of speech to the card, `voice` = ms until Shirley starts talking, and the approximate audio cost of that turn. It's computed from the token usage OpenAI reports, at $32 / $64 (2.1) or $10 / $20 (mini) per 1M audio tokens in / out. Check your bill for the real number.
- **Fallback:** if Realtime can't connect (wrong model name, no access), that question goes through Classic automatically and a message says why.
- **Logging:** Realtime turns are logged to `logs/turns.jsonl` with `"engine": "realtime"`, their token usage and cost, and the recording is saved as `recordings/*-ask.webm`.
- `eval.py` replays through the Classic pipeline only. Realtime is judged by using it.

## Model shutdowns to know about

OpenAI has announced shutdowns for the models the Translate pipeline uses:

- `gpt-4o-mini-tts` on Jan 6, 2027 (named replacement: `gpt-realtime-2.1-mini`)
- `gpt-4.1-mini` on Jan 14, 2027
- `gpt-4o-transcribe` on Feb 26, 2027

They all work today. Before January, Translate should also move to Realtime, or to the newer text and transcription models. Each one is a single line in `.env`.

## On the Pixel (USB)

The phone's browser only allows the microphone on `localhost` or HTTPS, so the phone connects to the laptop over the USB cable.

1. On the phone: finish setup (Wi-Fi is enough), then Settings > About phone > tap **Build number** 7 times, then Settings > System > Developer options > turn on **USB debugging**.
2. Plug it into the Mac and tap **Allow** on the "Allow USB debugging?" prompt.
3. Start the server (`python3 server.py`), then in another terminal run:
   ```
   ./phone.sh          # checks the phone, connects it, opens Shirley in Chrome on the phone
   ./phone.sh check    # arrival checks only: model, Android version, battery, accounts, OEM unlock
   ```
   The first run installs `adb` with Homebrew if it's missing. Tap **Allow** for the microphone the first time Chrome asks.

The server and your key stay on the laptop. The phone needs the cable for now; the real app (Phase 2) won't.

## Phase 1 test loop

Every spoken turn is saved to `recordings/`, and every result is logged to `logs/turns.jsonl`.

```
python3 eval.py --texts tests.txt --no-tts   # quick check against the starter sentences
python3 eval.py --texts tests.txt --no-tts --ask   # same, as the Ask button
python3 eval.py --no-tts                     # replay everything the learner has said so far
```

Each run writes `logs/eval-*.csv` (it opens in Excel or Numbers with the Chinese intact). Fill in `expected_mode`, then change
`SYSTEM_PROMPT` in `server.py`, re-run, and compare. The gate for moving to the Android app is the right mode on 45 of 50 real utterances, with the voice starting in under 3.5 s.

## Files

| File | What it is |
| --- | --- |
| `server.py` | Local server and the whole pipeline: transcribe → coach (JSON) → voice. **The prompt lives here.** |
| `../app/index.html` | The Coach and Review UI (served by `server.py`) |
| `eval.py` | Replays recordings or `tests.txt` and writes a CSV |
| `tests.txt` | Starter test sentences: translate, polish, mixed, natural, answer |
| `recordings/`, `logs/`, `.tts_cache/` | Created on first run. Delete any time. |

## Notes

- **Models** default to `gpt-4o-transcribe`, `gpt-4.1-mini` and `gpt-4o-mini-tts` with the `coral` voice. Change them in `.env` if your account has newer ones.
- **Try without a key:** `SHIRLEY_MOCK=1 python3 server.py` returns canned answers. The voice won't play in this mode.
- **Privacy:** audio is saved only in `./recordings` on this laptop (set `SHIRLEY_SAVE_AUDIO=0` to stop that). Review cards and history live in the browser's local storage.
- **To use it from her phone on the same Wi-Fi**, browsers require HTTPS for the microphone. That's Phase 2 (the real app). For now, use the laptop.
