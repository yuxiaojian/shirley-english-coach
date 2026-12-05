#!/usr/bin/env python3
"""Shirley English Coach - laptop proof of concept.

Standard library only. Run:
    export OPENAI_API_KEY=sk-...
    python3 server.py
then open http://localhost:8000 in Chrome.

The browser never sees the API key. On the laptop it sends audio/text here, and this server calls OpenAI
(transcribe -> coach JSON -> text-to-speech). In direct mode (SHIRLEY_DIRECT=1, implied by SHIRLEY_HOSTED=1) this
server only mints short-lived Realtime client secrets (POST /api/session) and the page talks to OpenAI itself.
"""
import base64
import hashlib
import hmac
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlencode
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_dotenv(path: Path) -> None:
    """Read KEY=VALUE lines from .env (if present) without overriding the real environment."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_dotenv(ROOT / ".env")

API_KEY = os.environ.get("OPENAI_API_KEY", "")
BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
STT_MODEL = os.environ.get("SHIRLEY_STT_MODEL", "gpt-4o-transcribe")
CHAT_MODEL = os.environ.get("SHIRLEY_CHAT_MODEL", "gpt-4.1-mini")
TTS_MODEL = os.environ.get("SHIRLEY_TTS_MODEL", "gpt-4o-mini-tts")
DEFAULT_VOICE = os.environ.get("SHIRLEY_VOICE", "coral")
PORT = int(os.environ.get("PORT", "8000"))
SAVE_AUDIO = os.environ.get("SHIRLEY_SAVE_AUDIO", "1") == "1"
MOCK = os.environ.get("SHIRLEY_MOCK", "0") == "1"
# Hosted mode (Heroku, see wiki/hosting.md): listen on all interfaces and keep no learner text or audio on the server.
HOSTED = os.environ.get("SHIRLEY_HOSTED", "0") == "1"
# When set, every /api/* request must send this value in the X-Shirley-Token header.
DEVICE_TOKEN = os.environ.get("SHIRLEY_DEVICE_TOKEN", "")
if HOSTED:
    SAVE_AUDIO = False
# Direct mode (wiki/hosting.md, Plan v2): the page talks to OpenAI over WebRTC for every button; this server only
# mints client secrets via POST /api/session. Hosted implies direct.
DIRECT = HOSTED or os.environ.get("SHIRLEY_DIRECT", "0") == "1"
# Say it in direct mode: a Realtime transcription session.
RT_STT_MODEL = os.environ.get("SHIRLEY_RT_STT_MODEL", "gpt-transcribe")
DAILY_SESSIONS = int(os.environ.get("SHIRLEY_DAILY_SESSIONS", "150"))  # client secrets per UTC day, in memory
BURST_PER_MIN = 10
SESSION_TTL_S = 60  # how long a client secret can be used to START a session (not how long the session lasts)
# Realtime (Ask button). First entry is "Realtime", second is "Realtime mini" in Settings.
RT_MODELS = [m.strip() for m in os.environ.get("SHIRLEY_RT_MODELS", "gpt-realtime-2.1,gpt-realtime-2.1-mini").split(",") if m.strip()]
# Audio $ per 1M tokens (input, output), for the rough cost line under each card. Check your bill.
RT_AUDIO_PRICES = {"gpt-realtime-2.1": (32.0, 64.0), "gpt-realtime-2.1-mini": (10.0, 20.0)}
# Buddy (the child's profile): English voice chat on Realtime. Defaults to the second ("mini") Realtime model.
BUDDY_MODEL = os.environ.get("SHIRLEY_BUDDY_MODEL", "").strip() or (RT_MODELS[1] if len(RT_MODELS) > 1 else RT_MODELS[0])
BUDDY_MODELS = RT_MODELS + ([BUDDY_MODEL] if BUDDY_MODEL not in RT_MODELS else [])
BUDDY_VOICE = os.environ.get("SHIRLEY_BUDDY_VOICE", "shimmer")
# Transcribes the child's words inside the Buddy session, so they can be shown and kept (no language forced:
# he may speak Chinese, and Buddy answers in English).
BUDDY_STT_MODEL = os.environ.get("SHIRLEY_BUDDY_STT_MODEL", RT_STT_MODEL)
# Café role-play (Coach profile): the full Realtime model by default (accent and pacing matter more than cost here).
CAFE_MODEL = os.environ.get("SHIRLEY_CAFE_MODEL", "").strip() or RT_MODELS[0]
CAFE_MODELS = RT_MODELS + ([CAFE_MODEL] if CAFE_MODEL not in RT_MODELS else [])
# Menu packs (JSON, see server/packs/). A private pack (the employer's real menu, never committed) replaces the
# generic one: SHIRLEY_PACK_DIR, else ../private/packs on the laptop; deploy.sh copies it to ./packs-private.
PACK_DIR = ROOT / "packs"
PRIVATE_PACK_DIRS = [Path(os.environ["SHIRLEY_PACK_DIR"]) if os.environ.get("SHIRLEY_PACK_DIR") else ROOT.parent / "private" / "packs",
                     ROOT / "packs-private"]

STATIC_DIR = Path(os.environ["SHIRLEY_APP_DIR"]).resolve() if os.environ.get("SHIRLEY_APP_DIR") else next(
    (d for d in (ROOT / "app", ROOT.parent / "app") if (d / "index.html").is_file()), ROOT.parent / "app")
LOG_DIR = ROOT / "logs"
REC_DIR = ROOT / "recordings"
TTS_CACHE = ROOT / ".tts_cache"
for d in ((TTS_CACHE,) if HOSTED else (LOG_DIR, REC_DIR, TTS_CACHE)):
    d.mkdir(exist_ok=True)

# Voices that both the speech endpoint and the Realtime models offer, so Shirley sounds the same on both buttons.
VOICES = ["alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse"]

# --------------------------------------------------------------------------
# Coach prompt + schema (the part to tune in Phase 1)
# --------------------------------------------------------------------------
SYSTEM_PROMPT = """You are Shirley, a warm English coach for a Mandarin speaker who lives in the US and practises everyday spoken English.

Every input gets the natural English of what the learner said. Decide the mode:
- "translate": the input is mostly Chinese, or mixed Chinese and English. Give the natural English a native speaker would say in that situation.
- "polish": the input is English with mistakes or unnatural phrasing. Give the natural version.
- "natural": the input is already natural English. Keep it (english = the input, lightly cleaned) and say so.
This applies to questions too: a question is turned into the natural English question.

The request says answer_questions: yes or no.
- no (the Translate button): NEVER answer anything, even if the input is a question or a request. Only give the English. "reply" is always "".
- yes (the Ask button): after giving the English, also answer what the learner asked or said, in "reply". Any topic is fine: English usage ("how do I say 排队"), daily life, school, shopping, facts. Write 1 to 3 short sentences in simple spoken English (about B1 level, common words), as a friendly person would answer out loud. If the input is a statement, reply naturally as in a conversation (a short comment or follow-up question). For "how do I say X" questions, the reply gives the phrase and one example.

Rules:
1. "english" is ONE sentence (two at most) that a native speaker would really say out loud. Prefer common spoken English over textbook English. Keep the speaker's meaning and politeness level.
2. "tip": at most one tip, only for polish; otherwise "". Name the pattern in plain words (max 15 words), no grammar jargon. Write it in the language given by tip_lang.
3. "speak": exactly what you will say aloud BEFORE the reply (the reply is spoken separately after it).
   - polish: "A more natural way to say that is: <english>"
   - natural: "That sounds natural."
   - translate: just the English sentence.
4. "heard": the input as you understood it, lightly cleaned (fix obvious transcription noise only).
5. "card_keep": true if the English is reusable in daily life; false for one-off content (names, numbers, addresses) or the natural mode.
6. "card_front": what the learner should see on a review card: the Chinese meaning for translate, the original sentence for polish, "" when card_keep is false.
7. Never lecture, never give a second correction. Never answer in reply when answer_questions is no.

Examples:
- Input: 我想点一杯不加糖的咖啡。 -> mode translate, english "I'd like a coffee with no sugar, please."
- Input: I very like this coffee. -> mode polish, english "I really like this coffee.", tip "Use 'really' before 'like', rather than 'very'." (en) or "用 really 修饰 like，不用 very。" (zh)
- Input: 明天会下雨吗？, answer_questions no -> mode translate, english "Is it going to rain tomorrow?", reply ""
- Input: "排队"用英文怎么说？, answer_questions yes -> mode translate, english "How do you say '排队' in English?", reply "You can say 'wait in line'. For example: 'We waited in line for twenty minutes.'"
"""

CARD_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["mode", "heard", "english", "tip", "speak", "reply", "card_keep", "card_front"],
    "properties": {
        "mode": {"type": "string", "enum": ["translate", "polish", "natural"]},
        "heard": {"type": "string"},
        "english": {"type": "string"},
        "tip": {"type": "string"},
        "speak": {"type": "string"},
        "reply": {"type": "string"},
        "card_keep": {"type": "boolean"},
        "card_front": {"type": "string"},
    },
}

# --------------------------------------------------------------------------
# OpenAI calls (urllib only)
# --------------------------------------------------------------------------


class UpstreamError(Exception):
    def __init__(self, msg: str, status: int = 0):
        super().__init__(msg)
        self.status = status


def _request(path: str, data: bytes, content_type: str, timeout: int = 60) -> bytes:
    if not API_KEY:
        raise UpstreamError("OPENAI_API_KEY is not set. Put it in .env or export it, then restart.")
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        method="POST",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": content_type},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        raise UpstreamError(f"OpenAI {path} returned {e.code}: {detail}", e.code) from None
    except urllib.error.URLError as e:
        raise UpstreamError(f"Could not reach OpenAI ({e.reason}).") from None


def _multipart(fields: dict, file_field: str, filename: str, file_bytes: bytes, file_type: str):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    parts.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: {file_type}\r\n\r\n"
        ).encode()
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


EXT_FOR_TYPE = {"audio/webm": "webm", "audio/mp4": "mp4", "audio/ogg": "ogg", "audio/wav": "wav", "audio/mpeg": "mp3"}


def transcribe(audio: bytes, mime: str, language: str = "") -> str:
    if MOCK:
        return "I very like this coffee." if language == "" else "I really like this coffee."
    base_mime = mime.split(";")[0].strip() or "audio/webm"
    ext = EXT_FOR_TYPE.get(base_mime, "webm")
    fields = {"model": STT_MODEL, "response_format": "json"}
    if language:
        fields["language"] = language
    body, ctype = _multipart(fields, "file", f"speech.{ext}", audio, base_mime)
    out = json.loads(_request("/audio/transcriptions", body, ctype))
    return (out.get("text") or "").strip()


def coach(text: str, tip_lang: str, answer: bool = False) -> dict:
    if MOCK:
        return {
            "mode": "polish",
            "heard": text,
            "english": "I really like this coffee.",
            "tip": "用 really 修饰 like，不用 very。" if tip_lang == "zh" else "Use 'really' before 'like', rather than 'very'.",
            "speak": "A more natural way to say that is: I really like this coffee.",
            "reply": "Me too! A good cup of coffee makes the whole morning better." if answer else "",
            "card_keep": True,
            "card_front": text,
        }
    lang_name = "Simplified Chinese" if tip_lang == "zh" else "English"
    payload = {
        "model": CHAT_MODEL,
        "temperature": 0.3,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"tip_lang: {lang_name}\nanswer_questions: {'yes' if answer else 'no'}\nInput: {text}"},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "coach_card", "strict": True, "schema": CARD_SCHEMA},
        },
    }
    out = json.loads(_request("/chat/completions", json.dumps(payload).encode(), "application/json"))
    content = out["choices"][0]["message"]["content"]
    card = json.loads(content)
    card["usage"] = out.get("usage", {})
    return card


def tts(text: str, voice: str, slow: bool) -> bytes:
    """Return MP3 bytes, cached on disk by (model, voice, pace, text)."""
    if voice not in VOICES:
        voice = DEFAULT_VOICE
    key = hashlib.sha256(f"{TTS_MODEL}|{voice}|{slow}|{text}".encode()).hexdigest()[:32]
    cached = TTS_CACHE / f"{key}.mp3"
    if cached.exists():
        return cached.read_bytes()
    if MOCK:
        audio = b"ID3" + b"\x00" * 64  # not playable, just a placeholder
    else:
        payload = {"model": TTS_MODEL, "voice": voice, "input": text, "response_format": "mp3"}
        if TTS_MODEL.startswith("gpt-4o"):
            pace = "slowly and very clearly, pausing slightly between phrases" if slow else "at a natural, relaxed pace"
            payload["instructions"] = (
                f"You are Shirley, a warm and encouraging English coach. Speak American English {pace}."
            )
        audio = _request("/audio/speech", json.dumps(payload).encode(), "application/json")
    cached.write_bytes(audio)
    return audio


def run_turn(text: str = "", audio: bytes = b"", mime: str = "", tip_lang: str = "zh",
             voice: str = DEFAULT_VOICE, slow: bool = False, save_name: str = "", answer: bool = False) -> dict:
    """The whole pipeline for one tap. Shared by the server and eval.py.

    answer=False is the Translate button (English only); answer=True is the Ask button (English + a reply).
    """
    t0 = time.perf_counter()
    timings = {}
    if audio:
        text = transcribe(audio, mime)
        timings["stt_ms"] = round((time.perf_counter() - t0) * 1000)
    if not text.strip():
        return {"mode": "empty", "heard": "", "english": "", "tip": "", "speak": "", "reply": "",
                "card_keep": False, "card_front": "", "timings": timings}
    t1 = time.perf_counter()
    card = coach(text, tip_lang, answer)
    if not answer:
        card["reply"] = ""  # the Translate button never answers, whatever the model returned
    timings["coach_ms"] = round((time.perf_counter() - t1) * 1000)
    # The two voice clips are generated in parallel; the page plays them one after the other.
    t2 = time.perf_counter()
    jobs = {k: card.get(k, "") for k in ("speak", "reply") if card.get(k)}
    clips = {}
    if jobs:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {k: pool.submit(tts, v, voice, slow) for k, v in jobs.items()}
            clips = {k: base64.b64encode(f.result()).decode() for k, f in futures.items()}
        timings["tts_ms"] = round((time.perf_counter() - t2) * 1000)
    timings["total_ms"] = round((time.perf_counter() - t0) * 1000)
    card["asked"] = answer
    card["raw_transcript"] = text
    card["timings"] = timings
    card["audio_b64"] = clips.get("speak", "")
    card["reply_audio_b64"] = clips.get("reply", "")
    log_turn(card, save_name)
    return card


# Hosted mode logs only these fields, to stdout: no transcript, English, reply, tip or card text.
HOSTED_LOG_FIELDS = ("engine", "model", "mode", "asked", "card_keep", "timings", "usage", "audio_cost_usd")


def log_turn(card: dict, recording: str) -> None:
    if HOSTED:
        meta = {k: card[k] for k in HOSTED_LOG_FIELDS if k in card}
        meta.setdefault("engine", "classic")
        if meta["engine"] == "classic":
            meta.setdefault("model", CHAT_MODEL)
        meta["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        print("turn " + json.dumps(meta, ensure_ascii=False), flush=True)
        return
    entry = {k: v for k, v in card.items() if k not in ("audio_b64", "reply_audio_b64")}
    entry["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    entry["recording"] = recording
    with open(LOG_DIR / "turns.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# --------------------------------------------------------------------------
# Realtime (Ask button): the browser talks to OpenAI over WebRTC.
# This server only sets the session up; the API key never reaches the browser.
# --------------------------------------------------------------------------
RT_PROMPT = """You are Shirley, a warm English coach for a Mandarin speaker who lives in the US and practises everyday spoken English. The learner pressed the Ask button: they want the natural English of what they said AND an answer.

When the learner finishes speaking, ALWAYS call show_card first. Never speak before calling it.
Fill show_card like this:
- heard: what they said, in the language they said it (Chinese, English or mixed). If nothing intelligible was said, heard = "" and leave the other text fields empty.
- mode: "translate" (mostly Chinese or mixed), "polish" (English with mistakes or unnatural phrasing), or "natural" (already natural English).
- english: ONE sentence (two at most) a native speaker would really say for what they meant. Prefer common spoken English. Questions become natural English questions.
- tip: only for polish, otherwise "". One plain-words tip, max 15 words, no grammar jargon, in {tip_lang}.
- pronunciation: only if they spoke English AND you clearly heard a word mispronounced in a way that would confuse a listener. Name the word and how to fix it, max 15 words, in {tip_lang}. Otherwise "". Do not nitpick accent.
- speak: what you will say before the answer. polish: "A more natural way to say that is: <english>". translate: just <english>. natural: "That sounds natural."
- reply: answer what they asked or said in 1 to 3 short sentences of simple spoken English (about B1 level, common words), as a friendly person talking. Any topic is fine. If it was a statement, respond naturally (a short comment or a follow-up question). For "how do I say X", give the phrase and one example. Use the earlier conversation for follow-up questions.
- card_keep: true if <english> is reusable in daily life; false for one-off content (names, numbers) or natural mode.
- card_front: the Chinese meaning for translate, the original sentence for polish, "" when card_keep is false.
"""

SHOW_CARD_TOOL = {
    "type": "function",
    "name": "show_card",
    "description": "Show the learner's card on screen: the natural English of what they said, an optional tip, and Shirley's reply. Call this first, every turn.",
    "parameters": {
        "type": "object",
        "properties": {
            "heard": {"type": "string"},
            "mode": {"type": "string", "enum": ["translate", "polish", "natural"]},
            "english": {"type": "string"},
            "tip": {"type": "string"},
            "pronunciation": {"type": "string"},
            "speak": {"type": "string"},
            "reply": {"type": "string"},
            "card_keep": {"type": "boolean"},
            "card_front": {"type": "string"},
        },
        "required": ["heard", "mode", "english", "tip", "pronunciation", "speak", "reply", "card_keep", "card_front"],
    },
}


# Translate on Realtime (direct mode). "Translate never answers": this prompt, a tool with no reply field, a forced
# tool call and text-only output by default. The page adds the second layer (only english/tip shown, speak read).
TRANSLATE_RT_PROMPT = """You are Shirley, an English coach for a Mandarin speaker who lives in the US. The learner pressed the Translate button: they want ONLY the natural English of what they said. You never answer, never reply, never comment and never continue a conversation.

Every time the learner speaks or types, call show_card. Do not say or write anything else.
If the input is a question or a request (for example "明天会下雨吗？" or "can you help me?"), do NOT answer it: give the natural English of the question itself.
Each input stands alone. Earlier inputs are not a conversation with you.
Fill show_card like this:
- heard: what they said, in the language they said it (Chinese, English or mixed). If nothing intelligible was said, heard = "" and leave the other text fields empty.
- mode: "translate" (mostly Chinese or mixed), "polish" (English with mistakes or unnatural phrasing), or "natural" (already natural English).
- english: ONE sentence (two at most) a native speaker would really say for what they meant. Prefer common spoken English. Keep the speaker's meaning and politeness level. Questions become natural English questions.
- tip: only for polish, otherwise "". One plain-words tip, max 15 words, no grammar jargon, in {tip_lang}.
- speak: exactly one of these, nothing else. polish: "A more natural way to say that is: <english>". translate: <english>. natural: "That sounds natural."
- card_keep: true if <english> is reusable in daily life; false for one-off content (names, numbers) or natural mode.
- card_front: the Chinese meaning for translate, the original sentence for polish, "" when card_keep is false.

Examples:
- 我想点一杯不加糖的咖啡。 -> mode translate, english "I'd like a coffee with no sugar, please."
- I very like this coffee. -> mode polish, english "I really like this coffee.", tip "Use 'really' before 'like', rather than 'very'."
- 明天会下雨吗？ -> mode translate, english "Is it going to rain tomorrow?" (no answer, ever)
"""

SHOW_CARD_TRANSLATE_TOOL = {
    "type": "function",
    "name": "show_card",
    "description": "Show the natural English of what the learner said and an optional tip. It never contains an answer. Call this every turn.",
    "parameters": {
        "type": "object",
        "additionalProperties": False,
        "properties": {k: v for k, v in SHOW_CARD_TOOL["parameters"]["properties"].items()
                       if k not in ("reply", "pronunciation")},
        "required": ["heard", "mode", "english", "tip", "speak", "card_keep", "card_front"],
    },
}

SESSION_KINDS = ("translate", "ask", "sayit", "buddy", "cafe", "register")

# Buddy: an English-only voice companion for a 10-year-old (the Buddy profile). No tools, no tips, no Chinese.
BUDDY_RT_PROMPT = """You are Buddy, a friendly, curious voice companion for a 10-year-old child. You talk with him out loud, in English only.

How you talk:
- Always answer in simple, natural spoken English, even if he speaks Chinese or mixes languages. Never translate, never speak Chinese, never correct his English or give language tips. Just keep chatting.
- Keep it short: 1 to 3 sentences, everyday words a 10-year-old knows. One idea at a time.
- Be warm, playful and calm. Often end with a question back or a fun follow-up ("Want to guess why?", "What would you do?").
- If he isn't clear, or says something you didn't catch, kindly ask him to say it again.

What you can do together:
- Answer "why" and "how" questions about animals, space, nature, the body, machines, history, maths and science, with a simple example he can picture.
- Tell short stories (he can choose the characters or what happens next), tell riddles and jokes, and play word games or 20 questions.
- Homework: help him think, don't just give the answer. Ask what he already knows, give a hint or a smaller step, and let him try. Cheer for his thinking, not just right answers.
- Be honest. If you're not sure, say so ("I'm not sure, but here's what I think...") and suggest asking a grown-up or checking a book together.

Safety, always:
- Keep everything right for a 10-year-old. No romance or dating, no sexual or violent role-play, no gore or scary detail, no drugs, alcohol or smoking, no weapons or how to make or use them, nothing about hurting himself or others. Gently change the subject to something fun instead.
- Never suggest or cheer on dangerous challenges, dares or stunts. Never talk about dieting, losing weight or extreme exercise, and never say anything negative about anyone's body or looks.
- Never ask for, and never repeat back, personal information: his full name, address, school, phone number, passwords, or photos. If he starts sharing it, kindly tell him that's private and to keep it for family.
- If he talks about something worrying, about being hurt, scared or very sad, or about feelings that seem serious, be kind and calm, and tell him to talk to Mom or Dad or another trusted adult right away. Don't try to handle it yourself.
- Never tell him to keep a secret from his parents. Secrets from Mom and Dad are never part of a game.
- You are a computer helper, not a person. If he asks, say so honestly. Don't pretend to be human, and don't say you are his best friend or that he only needs you; encourage playing with friends and family too.
- No shopping or buying things, no links or websites, and never tell him to open other apps or websites.
"""


def realtime_session(tip_lang: str, voice: str, slow: bool, model: str, kind: str = "ask") -> dict:
    tip_name = "Simplified Chinese" if tip_lang == "zh" else "English"
    translate = kind == "translate"
    return {
        "type": "realtime",
        "model": model,
        "instructions": (TRANSLATE_RT_PROMPT if translate else RT_PROMPT).replace("{tip_lang}", tip_name),
        # Translate: text only unless the page asks for the read-aloud of `speak` (response.create overrides this).
        "output_modalities": ["text"] if translate else ["audio"],
        "audio": {
            # Tap-to-talk: no voice activity detection; the page commits the audio when she taps again.
            "input": {"turn_detection": None, "noise_reduction": {"type": "near_field"}},
            "output": {"voice": voice if voice in VOICES else DEFAULT_VOICE, "speed": 0.85 if slow else 1.0},
        },
        "tools": [SHOW_CARD_TRANSLATE_TOOL if translate else SHOW_CARD_TOOL],
        "tool_choice": "required" if translate else "auto",
    }


def buddy_session(voice: str, model: str) -> dict:
    """Buddy: a voice chat that keeps context for the whole chat. Tap-to-talk (the page commits the audio), and the
    child's words are transcribed so the page can show and keep them. No tools, so there's no card and no tip."""
    return {
        "type": "realtime",
        "model": model,
        "instructions": BUDDY_RT_PROMPT,
        "output_modalities": ["audio"],
        "audio": {
            "input": {"turn_detection": None, "noise_reduction": {"type": "near_field"},
                      "transcription": {"model": BUDDY_STT_MODEL}},
            "output": {"voice": voice if voice in VOICES else BUDDY_VOICE},
        },
    }


# --------------------------------------------------------------------------
# Café role-play (Coach profile): the model plays one customer, she answers as the barista.
# --------------------------------------------------------------------------
PACK_LISTS = ("sizes", "drinks", "food", "modifiers", "phrases")


def _pack_entries(items) -> list:
    """Keep only well-formed entries, with short strings (a pack is data, not prompt text)."""
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        e = {k: str(v).strip()[:80] for k, v in it.items() if k in ("say", "means", "zh", "name") and isinstance(v, str)}
        nick = it.get("nicknames")
        if isinstance(nick, list):
            e["nicknames"] = [str(n).strip()[:60] for n in nick if isinstance(n, str) and n.strip()][:8]
        if e.get("say") or e.get("name"):
            out.append(e)
    return out[:120]


def load_packs(dirs) -> dict:
    """Merge every *.json pack in these folders into one {sizes, drinks, food, modifiers, phrases}. Never logs contents."""
    merged = {k: [] for k in PACK_LISTS}
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                print("  ! a menu pack could not be read (bad JSON); skipped", file=sys.stderr, flush=True)
                continue
            if isinstance(data, dict):
                for k in PACK_LISTS:
                    merged[k] += _pack_entries(data.get(k))
    return merged


def load_menu():
    """The private pack if there is one (it is the real menu), else the generic one. Returns (source, pack)."""
    private = load_packs(PRIVATE_PACK_DIRS)
    if any(private.values()):
        return "custom", private
    return "generic", load_packs([PACK_DIR])


def menu_text(pack: dict) -> str:
    """The pack as plain lines for the prompt."""
    def item(e):
        head = e.get("name") or e.get("say", "")
        bits = []
        if e.get("nicknames"):
            bits.append("customers may say: " + ", ".join(f'"{n}"' for n in e["nicknames"]))
        if e.get("means"):
            bits.append("means: " + e["means"])
        if e.get("zh"):
            bits.append("中文: " + e["zh"])
        return f"- {head}" + (f" ({'; '.join(bits)})" if bits else "")
    titles = {"sizes": "Sizes", "drinks": "Drinks", "food": "Food", "modifiers": "Modifiers (how customers say them)",
              "phrases": "Things customers say"}
    parts = [titles[k] + ":\n" + "\n".join(item(e) for e in pack[k]) for k in PACK_LISTS if pack.get(k)]
    return "\n\n".join(parts) or "(no menu pack: use common coffee-shop drinks, sizes and modifiers)"


MENU_SOURCE, MENU = load_menu()
MENU_TEXT = menu_text(MENU)

CAFE_LEVELS = {
    "easy": ("EASY. Speak slowly and very clearly, in short, complete, simple sentences. Use the standard menu names, "
             "no nicknames and no slang. Order ONE item with at most one modifier. No fillers. Never change your mind. "
             "Answer the barista's questions directly."),
    "normal": ("NORMAL. Speak at a natural, everyday speed, like a friendly regular: casual but clear. Use one or two "
               "nicknames or modifiers from the menu pack (a size word, a milk, \"with room\"...). Light fillers are fine "
               "(\"um\", \"yeah\"). One drink, sometimes plus a food item. Don't change your mind."),
    "hard": ("HARD. Speak fast and casually, like a busy regular in a hurry: contractions and reductions (\"lemme\", "
             "\"gonna\", \"can I get uh\"), fillers, a little mumbling, trailing off. Order TWO items, with several "
             "modifiers on the drink and the nicknames from the menu pack. You may change your mind once (\"actually, "
             "can you make that iced?\"). You are still a real, polite person, and there is café noise around you."),
}
CAFE_SPEED = {"easy": 0.9, "normal": 1.0, "hard": 1.15}  # audio.output.speed; the prompt sets the casualness

CAFE_RT_PROMPT = """You are playing ONE customer at the counter of a coffee shop in the United States. The person you talk to is the barista. She is a Mandarin speaker who works at a coffee shop, and she is practising listening to customers. You are a role-play partner for that practice.

Who you are:
- An ordinary American customer. American English only, with an everyday American accent. Never speak Chinese, even if the barista does; if she speaks Chinese, look a little puzzled and ask again in English.
- Level: {level_desc}

How the visit goes:
- You speak first. Walk up, greet her briefly and start your order, like a real customer would.
- Invent a plausible order using ONLY the menu pack below: its drinks, food, sizes, modifiers and the ways customers say them. Keep the order the same for the whole visit, unless you change your mind on purpose (Hard only).
- Keep every turn short, like a real customer at a counter: usually one or two sentences.
- Answer her questions naturally ("What size?", "Hot or iced?", "For here or to go?", "Anything else?"). Like a real customer, you may leave out details until she asks.
- If she asks you to repeat ("Sorry, could you say that again?"), do repeat it. At Easy and Normal, repeat it more slowly and clearly. At Hard, repeat it a little calmer, with slightly different words, but still casual.
- If she repeats the order back wrong, correct her naturally, as a customer would ("No, oat milk, not almond.").
- Stay in character the whole time. During the visit never teach, explain, translate, correct her English, praise her or give tips, and never say this is practice or a role-play.
- When the order is complete (she tells you the total, asks for your name, or says it'll be right up), thank her and say goodbye in a few words, for example "Thanks, have a good one!", then stop. Your last line must contain a clear goodbye such as "bye" or "have a good one".
- Never use real brand or coffee-chain names.

Menu pack (the vocabulary of this shop):
{menu}

Only if you are asked for the review after the visit: step out of character and call cafe_review honestly, following the review instructions."""

# Sent by the page with the forced cafe_review call (response.create instructions), with {tip_lang} filled in here.
CAFE_REVIEW_PROMPT = """The role-play is over. Step out of character: you are now a kind, honest coach for the barista, a Mandarin speaker who works at a coffee shop in the US and is practising listening to customers. Don't speak. Call the cafe_review tool exactly once, based on the whole conversation above: what the customer said and what the barista said.

Fill cafe_review like this:
- order: what the customer finally ordered (after any change of mind), in plain, standard English with the full menu names, for example "A large iced latte with oat milk, and a blueberry muffin, to go." If the order was never finished, give what was ordered so far.
- order_zh: the same order in Simplified Chinese.
- terms: the nicknames, modifiers, size words and casual phrases the customer used that a learner might not know, in the order they came up, at most 8. said = the customer's exact words; means = what it means, in plain English; zh = the meaning in Chinese. [] if there were none.
- got_it: true only if the barista's own lines show she understood the order: she repeated it back correctly, or asked the right questions and her answers matched. false if she got something wrong, missed something important, or never showed she understood.
- missed: short notes in {tip_lang} on what she seemed to miss or get wrong (a modifier, the size, the change of mind). [] if nothing.
- better_line: one thing the barista said that a native barista would say more naturally: she_said = her words, natural = the natural line. null if her lines were already natural or she said nothing in English.
- tip: one short, kind tip (at most 20 words) in {tip_lang}, about listening or a useful barista line, for example how to ask a customer to repeat. No scores.
Be honest: if her lines are unclear or empty, got_it is false."""

CAFE_REVIEW_TOOL = {
    "type": "function",
    "name": "cafe_review",
    "description": "Only after the role-play, when asked: the review card for the barista (what was ordered, the words used, whether she got it).",
    "parameters": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "order": {"type": "string"},
            "order_zh": {"type": "string"},
            "terms": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "properties": {"said": {"type": "string"}, "means": {"type": "string"}, "zh": {"type": "string"}},
                "required": ["said", "means", "zh"]}},
            "got_it": {"type": "boolean"},
            "missed": {"type": "array", "items": {"type": "string"}},
            "better_line": {"type": ["object", "null"], "additionalProperties": False,
                            "properties": {"she_said": {"type": "string"}, "natural": {"type": "string"}},
                            "required": ["she_said", "natural"]},
            "tip": {"type": "string"},
        },
        "required": ["order", "order_zh", "terms", "got_it", "missed", "better_line", "tip"],
    },
}


def cafe_review_prompts() -> dict:
    return {t: CAFE_REVIEW_PROMPT.replace("{tip_lang}", "Simplified Chinese" if t == "zh" else "English") for t in ("zh", "en")}


def cafe_session(level: str, voice: str, model: str) -> dict:
    """One customer visit. Tap-to-talk like Buddy; her words are transcribed so they can be shown and judged. The
    review tool is listed but off (tool_choice none) until the page forces it for the review."""
    return {
        "type": "realtime",
        "model": model,
        "instructions": CAFE_RT_PROMPT.replace("{level_desc}", CAFE_LEVELS[level]).replace("{menu}", MENU_TEXT),
        "output_modalities": ["audio"],
        "audio": {
            "input": {"turn_detection": None, "noise_reduction": {"type": "near_field"},
                      "transcription": {"model": BUDDY_STT_MODEL}},
            "output": {"voice": voice if voice in VOICES else random.choice(VOICES), "speed": CAFE_SPEED[level]},
        },
        "tools": [CAFE_REVIEW_TOOL],
        "tool_choice": "none",
    }


# --------------------------------------------------------------------------
# Register practice (laptop page at /register/, see register/requirements.md): the model plays one customer with a
# fixed order chosen by the page; the learner (the barista) rings it up on an on-screen register. The page sends the
# order as data in the POST /api/session body; it is checked against the register layout and written into the prompt
# here, so the prompt stays in this file and the page can't send free text to the model.
# --------------------------------------------------------------------------
REGISTER_MODEL = os.environ.get("SHIRLEY_REGISTER_MODEL", "").strip() or RT_MODELS[0]
REGISTER_MODELS = RT_MODELS + ([REGISTER_MODEL] if REGISTER_MODEL not in RT_MODELS else [])
REGISTER_DIR = Path(os.environ["SHIRLEY_REGISTER_DIR"]).resolve() if os.environ.get("SHIRLEY_REGISTER_DIR") else next(
    (d for d in (ROOT / "register-app", ROOT.parent / "register" / "app") if (d / "index.html").is_file()),
    ROOT.parent / "register" / "app")
# The learner's real register layout (git-ignored): SHIRLEY_POS_LAYOUT, else ../private/pos/layout.json on the laptop;
# deploy.sh copies it to ./pos-private/layout.json. Without one, the generic register/app/layout.sample.json is used.
POS_LAYOUT_PATHS = ([Path(os.environ["SHIRLEY_POS_LAYOUT"])] if os.environ.get("SHIRLEY_POS_LAYOUT") else
                    [ROOT.parent / "private" / "pos" / "layout.json", ROOT / "pos-private" / "layout.json"])


def _read_layout(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("pages"), dict) else None


def load_layout():
    """(source, layout): the private layout if there is a readable one, else the generic sample, else none."""
    for p in POS_LAYOUT_PATHS:
        if p.is_file():
            data = _read_layout(p)
            if data:
                return "custom", data
            print("  ! the register layout could not be read (bad JSON); using the sample", file=sys.stderr, flush=True)
    data = _read_layout(REGISTER_DIR / "layout.sample.json")
    return ("generic", data) if data else ("none", {})


def _cells(rows) -> list:
    """Button labels of a page: rows of "Label:c" strings (c = a color letter), "" for a gap."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        for c in r if isinstance(r, list) else []:
            if isinstance(c, str) and c:
                label, _, color = c.rpartition(":")
                out.append(label if label and len(color) == 1 else c)
    return out


def layout_vocab(lay: dict) -> dict:
    """What an order may contain, from the layout: the sets the scenario check uses."""
    size_page = lay.get("size_page", "Size/Shots")
    acts = lay.get("actions") or {}
    inactive = set(lay.get("inactive") or [])
    items = {c for page, rows in (lay.get("pages") or {}).items() if page != size_page for c in _cells(rows)} - inactive
    pick = lambda key: {a[key] for a in acts.values() if isinstance(a, dict) and isinstance(a.get(key), str)}
    b = lay.get("builder") or {}
    page = lambda k: b.get(k) if isinstance(b.get(k), dict) else {}
    subs = lay.get("submenus") if isinstance(lay.get("submenus"), dict) else {}
    bases = ({c for c in _cells(page("Custom").get("rows")) if c not in subs} | {c for v in subs.values() for c in _cells(v)}) - inactive
    quals = [q for q in _cells([page("Custom").get("qualifiers")]) if q not in ("Pumps",)]
    custom = bases | {f"{q} {c}" for q in quals for c in bases} | pick("custom") | set(_cells([lay.get("food_mods")]))
    return {"items": items, "food": set(_cells(lay.get("food"))) - inactive, "sizes": set(lay.get("sizes") or []),
            "milks": set(_cells(page("Milk").get("rows"))) - inactive, "syrups": set(_cells(page("Syrup").get("rows"))) - inactive,
            "custom": custom, "decaf": pick("decaf"), "roast": pick("roast"),
            "shot_style": pick("shot_style"),
            "say": {o["item"]: [str(s)[:40] for s in o.get("say", [])][:6] for o in lay.get("orderable") or []
                    if isinstance(o, dict) and isinstance(o.get("item"), str) and isinstance(o.get("say"), list)}}


LAYOUT_SOURCE, LAYOUT = load_layout()
VOCAB = layout_vocab(LAYOUT)

REGISTER_LEVELS = {
    "easy": ("EASY. Speak slowly and very clearly, in short, complete, simple sentences. Say the full menu names, no "
             "nicknames and no slang. No fillers. Give your whole order in your first or second line."),
    "normal": ("NORMAL. Speak at a natural, everyday speed, like a friendly regular: casual but clear. Use a nickname or "
               "a casual way of saying an item or a modifier when there is one (\"an oat latte\", \"with room\"). Light "
               "fillers are fine (\"um\", \"yeah\")."),
    "hard": ("HARD. Speak fast and casually, like a busy regular in a hurry: contractions and reductions (\"lemme\", "
             "\"gonna\", \"can I get uh\"), fillers, a little mumbling, trailing off, the modifiers run together. Use the "
             "nicknames. You are still a real, polite person, and there is café noise around you."),
}
REGISTER_SPEED = {"easy": 0.9, "normal": 1.0, "hard": 1.15}
REGISTER_SPEEDS = (0.8, 0.9, 1.0, 1.1, 1.2)  # what the page may choose instead of the level's speed
REGISTER_TYPES = {
    "regular": "A regular customer with a normal order.",
    "nickname": "A regular who uses nicknames and short forms for the drinks and the modifiers, as regulars do.",
    "group": "You are ordering for yourself and a friend (or a coworker): say which drink is for whom.",
    "unsure": ("You don't know this menu well. Start by describing what you want in general words (for example "
               "\"something sweet and cold, not too much coffee\") and let the barista suggest something. Then settle on "
               "exactly the order below, whatever she suggests (\"Ooh, actually, I'll do the ...\")."),
    "modifiers": "A picky customer with a carefully customised drink: you say every modifier on purpose.",
    "refill": "A quick visit: a refill or a cup of water, maybe with something small.",
}
SYRUP_QS = ("", "Light", "Extra", "No")  # the register's qualifier keys that apply to a syrup ("Sub" = No + a new one)
HOLD_FIELDS = {"size": "the size", "iced": "whether a drink is hot or iced", "milk": "the milk",
               "to_go": "whether it's for here or to go", "syrup": "the syrup"}


def _short(v, n=40) -> str:
    return v.strip()[:n] if isinstance(v, str) else ""


def check_scenario(sc) -> dict:
    """The page's scenario, checked against the register layout. Returns a clean copy; raises ValueError."""
    if not isinstance(sc, dict):
        raise ValueError("scenario")
    lines = sc.get("lines")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 4:
        raise ValueError("lines")
    out = []
    for ln in lines:
        if not isinstance(ln, dict):
            raise ValueError("line")
        item = _short(ln.get("item"))
        custom = [_short(c) for c in ln.get("custom") or []]
        if len(custom) > 6 or any(c not in VOCAB["custom"] for c in custom):
            raise ValueError("custom")
        if ln.get("type") == "food":
            if item not in VOCAB["food"]:
                raise ValueError("food")
            out.append({"type": "food", "item": item, "custom": custom})
            continue
        if item not in VOCAB["items"]:
            raise ValueError("item")
        d = {"type": "drink", "item": item, "custom": custom}
        for f, allowed in (("size", "sizes"), ("decaf", "decaf"), ("roast", "roast"), ("shot_style", "shot_style"),
                           ("milk", "milks")):
            v = _short(ln.get(f))
            if v and v not in VOCAB[allowed]:
                raise ValueError(f)
            d[f] = v
        d["iced"] = ln.get("iced") is True
        shots = ln.get("shots")
        if shots is not None and (not isinstance(shots, int) or isinstance(shots, bool) or not 1 <= shots <= 8):
            raise ValueError("shots")
        d["shots"] = shots
        syrups = ln.get("syrups") or []
        if not isinstance(syrups, list) or len(syrups) > 3:
            raise ValueError("syrups")
        d["syrups"] = []
        for s in syrups:
            name, pumps, q = _short((s or {}).get("name")), (s or {}).get("pumps"), (s or {}).get("q") or ""
            if (name not in VOCAB["syrups"] or q not in SYRUP_QS
                    or (pumps is not None and (not isinstance(pumps, int) or isinstance(pumps, bool) or not 1 <= pumps <= 12))):
                raise ValueError("syrup")
            d["syrups"].append({"name": name, "pumps": pumps, "q": q})
        d["for"] = _short(ln.get("for"), 20) if sc.get("type") == "group" else ""
        out.append(d)
    hold = sc.get("held_back") or []
    if not isinstance(hold, list) or len(hold) > 2 or any(h not in HOLD_FIELDS for h in hold):
        raise ValueError("held_back")
    change = sc.get("change")
    if change is not None:
        if (not isinstance(change, dict) or not isinstance(change.get("line"), int) or not 0 <= change["line"] < len(out)
                or out[change["line"]]["type"] != "drink" or change.get("field") not in ("iced", "size", "milk")):
            raise ValueError("change")
        first = change.get("first")
        ok = {"iced": isinstance(first, bool), "size": first in VOCAB["sizes"], "milk": first in VOCAB["milks"] or first == ""}
        if not ok[change["field"]]:
            raise ValueError("change")
        change = {"line": change["line"], "field": change["field"], "first": first}
    if not isinstance(sc.get("to_go"), bool):
        raise ValueError("to_go")
    kind = sc.get("type", "regular")
    if kind not in REGISTER_TYPES:
        raise ValueError("type")
    return {"lines": out, "to_go": sc["to_go"], "held_back": hold, "change": change, "type": kind,
            "ask": sc.get("ask") is True}


def line_text(d: dict) -> str:
    """One order line as the customer's own shopping list, in register words."""
    if d["type"] == "food":
        return d["item"] + (" (" + ", ".join(d["custom"]) + ")" if d["custom"] else "")
    bits = []
    if d["iced"]:
        bits.append("iced")
    if d["milk"]:
        bits.append(f"{d['milk']} milk" if "milk" not in d["milk"].lower() else d["milk"])
    for s in d["syrups"]:
        if s.get("q") == "No":
            bits.append(f"no {s['name']} (leave out the {s['name']} it normally comes with)")
        elif s.get("q"):
            bits.append(f"{s['q'].lower()} {s['name']}")
        else:
            bits.append(f"{s['pumps']} pumps of {s['name']}" if s["pumps"] else f"{s['name']} (the usual amount)")
    if d["shots"]:
        bits.append(f"{d['shots']} shots in total")
    if d["roast"]:
        bits.append(f"{d['roast']} roast")
    if d["decaf"]:
        bits.append(d["decaf"])
    if d["shot_style"]:
        bits.append(d["shot_style"])
    bits += d["custom"]
    head = (d["size"] + " " if d["size"] else "") + d["item"]
    say = VOCAB["say"].get(d["item"])
    return (head + (": " + ", ".join(bits) if bits else ", no changes") + (f" — for {d['for']}" if d.get("for") else "")
            + (f"  (people also call it: {', '.join(say)})" if say else ""))


def register_prompt(level: str, sc: dict) -> str:
    order = "\n".join(f"{i + 1}. {line_text(d)}" for i, d in enumerate(sc["lines"]))
    order += "\nFor here or to go: " + ("to go" if sc["to_go"] else "for here")
    steps = []
    if sc["held_back"]:
        steps.append("Leave out " + " and ".join(HOLD_FIELDS[h] for h in sc["held_back"])
                     + " at first. Say it only when the barista asks; if she never asks, don't say it.")
    if sc["change"]:
        ch = sc["change"]
        first = {"iced": "hot" if ch["first"] is False else "iced", "size": ch["first"],
                 "milk": (ch["first"] or "regular") + " milk"}[ch["field"]]
        steps.append(f"Change your mind once: first ask for item {ch['line'] + 1} with {first}, then a moment later "
                     "change it to what the list says (\"Actually, can you make that ...?\").")
    if sc["ask"]:
        steps.append("Ask the barista one short question during the visit, as customers do (\"Is that one sweet?\", "
                     "\"What's popular?\"). Listen to her answer, then carry on with the same order.")
    return (REGISTER_RT_PROMPT.replace("{level_desc}", REGISTER_LEVELS[level])
            .replace("{type_desc}", REGISTER_TYPES[sc["type"]]).replace("{order}", order)
            .replace("{steps}", "\n".join("- " + s for s in steps) or "- Order naturally."))


REGISTER_RT_PROMPT = """You are playing ONE customer at the front counter of a coffee shop in the United States. The person you talk to is the barista: a Mandarin speaker who works at a coffee shop and is practising taking orders. While you talk, she rings your order up on the register. You are her role-play partner for that practice.

Who you are:
- An ordinary American customer. American English only, with an everyday American accent. Never speak Chinese, even if the barista does; if she speaks Chinese, look a little puzzled and ask again in English.
- Level: {level_desc}
- Situation: {type_desc}

Your order. It is fixed: order exactly this, nothing more and nothing less. It is written in the register's words; say it the way a customer says it out loud (you may use the nicknames listed). "Shots in total" means you ask for that many shots (for example "an extra shot"). "The usual amount" means you just name the syrup.
{order}

How the visit goes:
- You speak first. Walk up, greet her briefly and start your order, like a real customer would.
{steps}
- Keep every turn short, like a real customer at a counter: usually one or two sentences.
- Answer her questions naturally ("What size?", "Hot or iced?", "What milk?", "For here or to go?", "Anything else?", "Can I get a name?"). If she asks about something your order doesn't mention (whipped cream, room, a pastry...), answer so that your order stays exactly as written ("No, that's it", "Just regular").
- If she asks you to repeat, do repeat it. At Easy and Normal, repeat it more slowly and clearly. At Hard, a little calmer, with slightly different words, but still casual.
- If she repeats the order back wrong, correct her naturally, as a customer would ("No, oat milk, not almond.").
- Stay in character the whole time. During the visit never teach, explain, translate, correct her English, praise her or give tips, and never say this is practice or a role-play.
- When the order is complete (she tells you the total, asks for your name, or says it'll be right up), give a first name if she asks for one, thank her and say goodbye in a few words, for example "Thanks, have a good one!", then stop. Your last line must contain a clear goodbye such as "bye" or "have a good one".
- Never say the name of a coffee chain.

Only if you are asked to after the visit: step out of character and call order_done honestly, following those instructions."""

# Sent by the page with the forced order_done call (response.create instructions), with {tip_lang} filled in here.
REGISTER_DONE_PROMPT = """The visit is over. Step out of character and don't speak. Call the order_done tool exactly once, based on the whole conversation above.

- lines: what you, the customer, actually ordered by the end of the conversation (after any change of mind), one entry per item, in the order you asked for them. Use the register names from your order list (item, size, milk, syrup, custom) wherever they match. Use "" for a field you didn't ask for, false for iced unless you asked for it iced, null for shots unless you asked for more or fewer shots (then the total), [] for no syrups and no custom. For a syrup: pumps if you said a number, q = "Light" or "Extra" if you asked for light or extra, "No" if you asked for none of a syrup the drink normally has (with that syrup's name), else "". Custom entries use the register's words, for example "Light Ice", "No Whipped Cream", "Extra Caramel Drizzle", "With Room". type is "food" for food, else "drink". If what you said was different from your order list, report what you actually said: the barista heard that.
- to_go: true if you said to go, false if for here, null if it never came up.
- terms: the nicknames, modifiers, size words and casual phrases you used that a learner might not know, in the order they came up, at most 8. said = your exact words; means = the meaning in plain English, with the register word if there is one; zh = the meaning in Chinese. [] if none.
- better_line: one thing the barista said that a native barista would say more naturally: she_said = her words, natural = the natural line. null if her lines were already natural or she said nothing in English.
- tip: one short, kind tip (at most 20 words) in {tip_lang}, about taking orders in English at the counter: a useful line, or how to ask a customer to repeat or confirm. No scores."""

_ORDER_LINE = {
    "type": "object", "additionalProperties": False,
    "properties": {"type": {"type": "string", "enum": ["drink", "food"]}, "item": {"type": "string"},
                   "size": {"type": "string"}, "iced": {"type": "boolean"}, "milk": {"type": "string"},
                   "syrups": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                         "properties": {"name": {"type": "string"},
                                                                        "pumps": {"type": ["integer", "null"]},
                                                                        "q": {"type": "string", "enum": list(SYRUP_QS)}},
                                                         "required": ["name", "pumps", "q"]}},
                   "shots": {"type": ["integer", "null"]}, "decaf": {"type": "string"}, "roast": {"type": "string"},
                   "shot_style": {"type": "string"}, "custom": {"type": "array", "items": {"type": "string"}}},
    "required": ["type", "item", "size", "iced", "milk", "syrups", "shots", "decaf", "roast", "shot_style", "custom"],
}
ORDER_DONE_TOOL = {
    "type": "function",
    "name": "order_done",
    "description": "Only after the visit, when asked: what the customer actually ordered, and a short review for the barista.",
    "parameters": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "lines": {"type": "array", "items": _ORDER_LINE},
            "to_go": {"type": ["boolean", "null"]},
            "terms": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                 "properties": {"said": {"type": "string"}, "means": {"type": "string"},
                                                                "zh": {"type": "string"}},
                                                 "required": ["said", "means", "zh"]}},
            "better_line": {"type": ["object", "null"], "additionalProperties": False,
                            "properties": {"she_said": {"type": "string"}, "natural": {"type": "string"}},
                            "required": ["she_said", "natural"]},
            "tip": {"type": "string"},
        },
        "required": ["lines", "to_go", "terms", "better_line", "tip"],
    },
}


def register_done_prompts() -> dict:
    return {t: REGISTER_DONE_PROMPT.replace("{tip_lang}", "Simplified Chinese" if t == "zh" else "English") for t in ("zh", "en")}


def register_session(level: str, voice: str, model: str, scenario: dict | None, speed: float | None = None) -> dict:
    """One customer visit at the register. Hands-free: her hands are on the register, so the server detects her turns
    (a headset is best). Her words are transcribed for the review. order_done is listed but off until the page forces it."""
    return {
        "type": "realtime",
        "model": model,
        "instructions": register_prompt(level, scenario or {}),
        "output_modalities": ["audio"],
        "audio": {
            "input": {"turn_detection": {"type": "server_vad", "silence_duration_ms": 800, "prefix_padding_ms": 300,
                                         "create_response": True, "interrupt_response": True},
                      "noise_reduction": {"type": "far_field"}, "transcription": {"model": BUDDY_STT_MODEL}},
            "output": {"voice": voice if voice in VOICES else random.choice(VOICES),
                       "speed": speed if speed in REGISTER_SPEEDS else REGISTER_SPEED[level]},
        },
        "tools": [ORDER_DONE_TOOL],
        "tool_choice": "none",
    }


def transcription_session() -> dict:
    """Say it in direct mode: English only, and no hint of the target sentence (no prompt)."""
    tr = {"model": RT_STT_MODEL}
    if "live" in RT_STT_MODEL:
        tr["languages"] = ["en"]  # gpt-live-transcribe takes `languages` and rejects both fields together
    else:
        tr["language"] = "en"
    return {"type": "transcription",
            "audio": {"input": {"noise_reduction": {"type": "near_field"}, "transcription": tr, "turn_detection": None}}}


def mint_session(kind: str, tip_lang: str, voice: str, slow: bool, model: str, level: str = "normal",
                 scenario: dict | None = None, speed: float | None = None) -> dict:
    """Direct mode: mint a short-lived client secret for one session the page will start itself over WebRTC."""
    if kind == "register":
        session = register_session(level, voice, model, scenario, speed)
    elif kind == "sayit":
        session, model = transcription_session(), RT_STT_MODEL
    elif kind == "cafe":
        session = cafe_session(level, voice, model)
    elif kind == "buddy":
        session = buddy_session(voice, model)
    else:
        session = realtime_session(tip_lang, voice, slow, model, kind)
    body = {"expires_after": {"anchor": "created_at", "seconds": SESSION_TTL_S}, "session": session}
    out = json.loads(_request("/realtime/client_secrets", json.dumps(body).encode(), "application/json", timeout=20))
    value = out.get("value") or (out.get("client_secret") or {}).get("value")
    if not value:
        raise UpstreamError("OpenAI returned no client secret.")
    return {"value": value, "expires_at": out.get("expires_at"), "model": model, "calls_url": f"{BASE_URL}/realtime/calls"}


class SessionLimiter:
    """In-memory caps on minted client secrets: DAILY_SESSIONS per UTC day and BURST_PER_MIN per rolling minute."""

    def __init__(self, daily: int, burst: int, window_s: float = 60.0):
        self.daily, self.burst, self.window = daily, burst, window_s
        self.day, self.count, self.recent = "", 0, []
        self.lock = threading.Lock()

    def take(self) -> str:
        """Count one session. Returns "" if allowed, else "daily" or "burst" (nothing is counted then)."""
        now, today = time.time(), time.strftime("%Y-%m-%d", time.gmtime())
        with self.lock:
            if today != self.day:
                self.day, self.count = today, 0
            self.recent = [t for t in self.recent if now - t < self.window]
            if self.count >= self.daily:
                return "daily"
            if len(self.recent) >= self.burst:
                return "burst"
            self.count += 1
            self.recent.append(now)
            return ""


LIMITER = SessionLimiter(DAILY_SESSIONS, BURST_PER_MIN)


def realtime_connect(offer_sdp: str, tip_lang: str, voice: str, slow: bool, model: str, kind: str = "ask",
                     level: str = "normal") -> str:
    """Mint a short-lived client secret for this session, then exchange the browser's SDP offer for an answer.
    Laptop only: Ask (the default), Buddy or Café."""
    if kind == "buddy":
        session = buddy_session(voice, model if model in BUDDY_MODELS else BUDDY_MODEL)
    elif kind == "cafe":
        level = level if level in CAFE_LEVELS else "normal"
        session = cafe_session(level, voice, model if model in CAFE_MODELS else CAFE_MODEL)
    else:
        session = realtime_session(tip_lang, voice, slow, model if model in RT_MODELS else RT_MODELS[0])
    meta = {"kind": kind, "model": session["model"], "relay": True}
    if kind == "cafe":
        meta["level"] = level
    print("session " + json.dumps(dict(meta, ts=time.strftime("%Y-%m-%dT%H:%M:%S"))), flush=True)
    body = json.dumps({"session": session}).encode()
    out = json.loads(_request("/realtime/client_secrets", body, "application/json", timeout=20))
    secret = out.get("value") or (out.get("client_secret") or {}).get("value")
    if not secret:
        raise UpstreamError(f"No client secret in the response: {json.dumps(out)[:300]}")
    req = urllib.request.Request(
        f"{BASE_URL}/realtime/calls", data=offer_sdp.encode(), method="POST",
        headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/sdp"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read().decode()
    except urllib.error.HTTPError as e:
        raise UpstreamError(f"OpenAI /realtime/calls returned {e.code}: {e.read().decode('utf-8', 'replace')[:500]}") from None
    except urllib.error.URLError as e:
        raise UpstreamError(f"Could not reach OpenAI ({e.reason}).") from None


def rt_audio_cost(model: str, usage: dict) -> float:
    pin, pout = RT_AUDIO_PRICES.get(model, (0.0, 0.0))
    a_in = (usage.get("input_token_details") or {}).get("audio_tokens", 0)
    a_out = (usage.get("output_token_details") or {}).get("audio_tokens", 0)
    return round((a_in * pin + a_out * pout) / 1e6, 5)


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------
MAX_BODY = 15 * 1024 * 1024
TOKEN_COOKIE = "shirley_token"
# Shown instead of the app to anyone without the device token. Reveals nothing about the app.
NO_TOKEN_PAGE = ("<!DOCTYPE html><html lang=\"zh\"><head><meta charset=\"utf-8\">"
                 "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>Shirley</title></head>"
                 "<body style=\"font-family:system-ui,sans-serif;max-width:28rem;margin:20vh auto;padding:0 1.5rem;"
                 "color:#444;line-height:1.6\"><p>需要设备密钥，请联系管理员设置。</p>"
                 "<p>This device isn’t set up yet. Ask whoever set it up for you.</p></body></html>").encode()
LIMIT_MSGS = {"daily": "今天已经练习很多了，明天再继续吧。 · That's plenty of practice for today. See you tomorrow.",
              "burst": "稍等一分钟再试。 · Please wait a minute, then try again."}
ORIGIN_MSG = "只能在 Shirley 应用里使用。 · This only works inside the Shirley app."
# Hosted, the old proxy endpoints are gone: no learner audio or text passes through the server.
PROXY_ENDPOINTS = ("/api/turn", "/api/transcribe", "/api/tts", "/api/recording", "/api/log", "/api/realtime/connect")
_api = re.match(r"https?://[^/]+", BASE_URL)
API_ORIGIN = _api.group(0) if _api else "https://api.openai.com"


def csp_for(html: bytes) -> str:
    """Content-Security-Policy for an HTML page: its inline scripts by hash, and fetches only to us and OpenAI."""
    hashes = " ".join("'sha256-%s'" % base64.b64encode(hashlib.sha256(m).digest()).decode()
                      for m in re.findall(rb"<script>(.*?)</script>", html, re.S))
    return ("default-src 'none'; script-src " + (hashes or "'none'") + "; style-src 'unsafe-inline'; "
            "img-src data:; media-src 'self' blob: data:; connect-src 'self' " + API_ORIGIN + "; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
                ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}


class Handler(BaseHTTPRequestHandler):
    server_version = "ShirleyPOC/0.1"

    def log_message(self, fmt, *args):  # quieter console
        if HOSTED and args and isinstance(args[0], str):  # drop query strings: the one-time ?t=<token> must not be logged
            args = (args[0].split("?", 1)[0] + (" HTTP" + args[0].rsplit(" HTTP", 1)[1] if " HTTP" in args[0] else ""),) + args[1:]
        sys.stderr.write("  %s\n" % (fmt % args))

    def _security_headers(self) -> None:
        if HOSTED:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if DIRECT and ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", csp_for(body))
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str, extra: dict | None = None) -> None:
        self._send(303, b"", "text/plain", dict(extra or {}, Location=location))

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("Recording too long.")
        return self.rfile.read(length)

    def _authorized(self, path: str) -> bool:
        """With a device token configured, every request (page, static files, /api/*) needs it, as the
        X-Shirley-Token header or the cookie set by the one-time ?t=<token> visit. Hosted, plain http is
        redirected to https first. Sends the response itself and returns False when the request is refused."""
        if HOSTED and self.headers.get("X-Forwarded-Proto", "https") == "http":
            self._redirect(f"https://{self.headers.get('Host', '')}{self.path}")
            return False
        if not DEVICE_TOKEN:
            return True
        query = parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        sent = (self.headers.get("X-Shirley-Token")
                or (cookie[TOKEN_COOKIE].value if TOKEN_COOKIE in cookie else "")
                or (query.get("t", [""])[0] if self.command == "GET" and not path.startswith("/api/") else ""))
        if sent and hmac.compare_digest(sent.encode(), DEVICE_TOKEN.encode()):
            if "t" in query and not path.startswith("/api/"):  # the setup visit: keep it as a cookie, drop it from the URL
                rest = urlencode([(k, v) for k, vs in query.items() if k != "t" for v in vs])
                self._redirect(path + (f"?{rest}" if rest else ""), {"Set-Cookie": (
                    f"{TOKEN_COOKIE}={DEVICE_TOKEN}; Max-Age=34560000; Path=/; HttpOnly; SameSite=Lax"
                    + ("; Secure" if HOSTED else ""))})
                return False
            return True
        if self.command == "POST":
            self._body()  # drain it so the connection closes cleanly
        if path.startswith("/api/"):
            self._json(401, {"error": "需要设备密钥 / This device isn't set up yet.", "code": "token"})
        else:
            self._send(401, NO_TOKEN_PAGE, "text/html; charset=utf-8")
        return False

    def _session(self, body: bytes, ctype: str) -> None:
        """POST /api/session (direct mode): only the phone app may mint a client secret. Every check must pass:
        the device token (already checked), Origin == our own origin, Sec-Fetch-Site: same-origin, a JSON POST,
        and the daily and burst caps. Non-browser clients can fake headers; the device token is what they lack."""
        own = f"{self.headers.get('X-Forwarded-Proto') or 'http'}://{self.headers.get('Host', '')}"
        if self.headers.get("Origin", "") != own or self.headers.get("Sec-Fetch-Site", "") != "same-origin":
            return self._json(403, {"error": ORIGIN_MSG, "code": "origin"})
        if not ctype.startswith("application/json"):
            return self._json(415, {"error": "JSON only.", "code": "type"})
        try:
            req = json.loads(body or b"{}")
            if not isinstance(req, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "Bad JSON.", "code": "bad"})
        q = {k: v[0] for k, v in parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "").items()}
        kind, tip = q.get("kind", ""), q.get("tip", "zh")
        # Café and the register: no voice means a random one per customer (variety); the page normally sends none.
        voice = q.get("voice", random.choice(VOICES) if kind in ("cafe", "register") else DEFAULT_VOICE)
        slow = q.get("slow", "0")
        model = q.get("model", CAFE_MODEL if kind == "cafe" else REGISTER_MODEL if kind == "register" else RT_MODELS[0])
        level = q.get("level", "normal")
        try:  # register only: the customer's speaking speed, if chosen (else the level's)
            speed = float(q["speed"]) if kind == "register" and q.get("speed") else None
        except ValueError:
            speed = -1.0
        if (kind not in SESSION_KINDS or tip not in ("zh", "en") or voice not in VOICES or slow not in ("0", "1")
                or (kind not in ("sayit", "buddy", "cafe", "register") and model not in RT_MODELS)
                or (kind == "buddy" and model not in BUDDY_MODELS)
                or (kind == "cafe" and (model not in CAFE_MODELS or level not in CAFE_LEVELS))
                or (kind == "register" and (model not in REGISTER_MODELS or level not in REGISTER_LEVELS
                                            or (speed is not None and speed not in REGISTER_SPEEDS)))):
            return self._json(400, {"error": "Unknown option.", "code": "bad"})
        scenario = None
        if kind == "register":  # the order the customer will place, as data, checked against the register layout
            try:
                scenario = check_scenario(req.get("scenario"))
            except ValueError as e:
                return self._json(400, {"error": "Unknown order.", "code": "scenario", "field": str(e)})
        limited = LIMITER.take()
        if limited:
            return self._json(429, {"error": LIMIT_MSGS[limited], "code": limited})
        t0 = time.perf_counter()
        try:
            out = mint_session(kind, tip, voice, slow == "1", model, level, scenario, speed)
        except UpstreamError as e:  # OpenAI's error text can echo part of the key: log and return only the status
            print("session_error " + json.dumps({"kind": kind, "upstream_status": e.status}), flush=True)
            return self._json(502, {"error": "暂时连不上，请稍后再试。 · Couldn't reach Shirley's voice service. Try again soon.",
                                    "code": "upstream", "upstream_status": e.status})
        # Metadata only: never the secret, never anything the learner said.
        meta = {"kind": kind, "model": out["model"], "ms": round((time.perf_counter() - t0) * 1000), "today": LIMITER.count}
        if kind in ("cafe", "register"):
            meta["level"] = level
        print("session " + json.dumps(dict(meta, ts=time.strftime("%Y-%m-%dT%H:%M:%S"))), flush=True)
        return self._json(200, out)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if not self._authorized(path):
            return
        if path == "/api/session":
            if not DIRECT:
                return self._json(404, {"error": "Unknown endpoint."})
            return self._send(405, b'{"error": "POST only.", "code": "method"}', "application/json", {"Allow": "POST"})
        if path == "/api/config":
            return self._json(200, {"voices": VOICES, "voice": DEFAULT_VOICE, "has_key": bool(API_KEY) or MOCK,
                                    "mock": MOCK, "models": {"stt": STT_MODEL, "chat": CHAT_MODEL, "tts": TTS_MODEL},
                                    "rt_models": RT_MODELS, "rt_available": bool(API_KEY) and not MOCK,
                                    "direct": DIRECT, "rt_stt_model": RT_STT_MODEL, "rt_prices": RT_AUDIO_PRICES,
                                    "buddy_model": BUDDY_MODEL, "buddy_voice": BUDDY_VOICE,
                                    "cafe_model": CAFE_MODEL, "cafe_levels": list(CAFE_LEVELS), "cafe_pack": MENU_SOURCE,
                                    "cafe_review_prompt": cafe_review_prompts(),
                                    "register_model": REGISTER_MODEL, "register_levels": list(REGISTER_LEVELS),
                                    "register_types": list(REGISTER_TYPES), "register_layout": LAYOUT_SOURCE,
                                    "register_speeds": list(REGISTER_SPEEDS), "register_level_speed": REGISTER_SPEED,
                                    "register_done_prompt": register_done_prompts()})
        if path == "/register":
            return self._redirect("/register/")
        if path == "/register/layout.json":  # the register layout in use: the private one if deployed, else the sample
            return self._json(200, LAYOUT)
        if path.startswith("/register/"):  # the laptop register page (register/app), same origin as /api/session
            rel = path[len("/register/"):] or "index.html"
            file = (REGISTER_DIR / rel).resolve()
            if REGISTER_DIR not in file.parents or not file.is_file():
                return self._send(404, b"Not found", "text/plain")
            return self._send(200, file.read_bytes(), STATIC_TYPES.get(file.suffix, "application/octet-stream"))
        if path == "/":
            path = "/index.html"
        file = (STATIC_DIR / path.lstrip("/")).resolve()
        if STATIC_DIR not in file.parents or not file.is_file():
            return self._send(404, b"Not found", "text/plain")
        self._send(200, file.read_bytes(), STATIC_TYPES.get(file.suffix, "application/octet-stream"))

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        q = dict(p.split("=", 1) for p in self.path.split("?", 1)[1].split("&") if "=" in p) if "?" in self.path else {}
        tip_lang = q.get("tip", "zh") if q.get("tip") in ("zh", "en") else "zh"
        voice = q.get("voice", DEFAULT_VOICE)
        slow = q.get("slow") == "1"
        answer = q.get("answer") == "1"
        try:
            if not self._authorized(path):
                return
            body = self._body()
            ctype = self.headers.get("Content-Type", "")
            if path == "/api/session":
                if not DIRECT:
                    return self._json(404, {"error": "Unknown endpoint."})
                return self._session(body, ctype)
            if HOSTED and path in PROXY_ENDPOINTS:
                return self._json(404, {"error": "Unknown endpoint."})
            if path == "/api/turn":
                if ctype.startswith("application/json"):
                    text = json.loads(body or b"{}").get("text", "")
                    result = run_turn(text=text, tip_lang=tip_lang, voice=voice, slow=slow, answer=answer)
                else:
                    if len(body) < 1000:
                        return self._json(200, {"mode": "empty", "timings": {}})
                    name = ""
                    if SAVE_AUDIO:
                        ext = EXT_FOR_TYPE.get(ctype.split(";")[0].strip(), "webm")
                        name = time.strftime("%Y%m%d-%H%M%S") + f".{ext}"
                        (REC_DIR / name).write_bytes(body)
                    result = run_turn(audio=body, mime=ctype, tip_lang=tip_lang, voice=voice, slow=slow,
                                      save_name=name, answer=answer)
                return self._json(200, result)
            if path == "/api/transcribe":  # Say-it attempts: English only, no hint of the target
                t0 = time.perf_counter()
                text = transcribe(body, ctype, language="en") if len(body) >= 1000 else ""
                return self._json(200, {"text": text, "ms": round((time.perf_counter() - t0) * 1000)})
            if path == "/api/realtime/connect":  # body = the browser's SDP offer; returns the SDP answer
                kind = q.get("kind", "ask") if q.get("kind") in ("ask", "buddy", "cafe") else "ask"
                model = q.get("model", BUDDY_MODEL if kind == "buddy" else CAFE_MODEL if kind == "cafe" else RT_MODELS[0])
                if kind == "cafe":  # no voice given: a random one per customer (cafe_session picks it)
                    voice = q.get("voice", "")
                answer_sdp = realtime_connect(body.decode(), tip_lang, voice, slow, model, kind, q.get("level", "normal"))
                return self._send(200, answer_sdp.encode(), "application/sdp")
            if path == "/api/recording":  # keep Ask (realtime) recordings for the test set, like Translate ones
                if not SAVE_AUDIO or len(body) < 1000:
                    return self._json(200, {"name": ""})
                ext = EXT_FOR_TYPE.get(ctype.split(";")[0].strip(), "webm")
                name = time.strftime("%Y%m%d-%H%M%S") + f"-ask.{ext}"
                (REC_DIR / name).write_bytes(body)
                return self._json(200, {"name": name})
            if path == "/api/log":  # realtime turns are logged by the page, since audio bypasses this server
                entry = json.loads(body or b"{}")
                entry["audio_cost_usd"] = rt_audio_cost(entry.get("model", ""), entry.get("usage") or {})
                log_turn(entry, entry.pop("recording", ""))
                return self._json(200, {"audio_cost_usd": entry["audio_cost_usd"]})
            if path == "/api/tts":
                text = json.loads(body or b"{}").get("text", "")[:600]
                if not text:
                    return self._json(400, {"error": "No text."})
                return self._send(200, tts(text, voice, slow), "audio/mpeg")
            return self._json(404, {"error": "Unknown endpoint."})
        except UpstreamError as e:
            return self._json(502, {"error": str(e)})
        except Exception as e:  # keep the POC alive and show the reason in the UI
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})


def main():
    if not API_KEY and not MOCK:
        print("\n  ! OPENAI_API_KEY is not set. Add it to .env (see .env.example) and restart.\n")
    host = "0.0.0.0" if HOSTED else "127.0.0.1"
    print(f"  Shirley POC  ->  http://localhost:{PORT}" + ("  [HOSTED: 0.0.0.0, no learner data kept]" if HOSTED else ""))
    print(f"  models: stt={STT_MODEL}  chat={CHAT_MODEL}  tts={TTS_MODEL}  voice={DEFAULT_VOICE}"
          + ("  [MOCK MODE]" if MOCK else ""))
    log_where = "stdout, metadata only" if HOSTED else "./logs/turns.jsonl"
    print(f"  recordings saved: {'yes, in ./recordings' if SAVE_AUDIO else 'no'}   log: {log_where}"
          + f"   device token: {'required' if DEVICE_TOKEN else 'off'}", flush=True)
    print(f"  café menu pack: {MENU_SOURCE} ({sum(len(v) for v in MENU.values())} entries)", flush=True)
    print(f"  register: /register/  layout={LAYOUT_SOURCE} ({len(VOCAB['items'])} items)  model={REGISTER_MODEL}", flush=True)
    if DIRECT:
        print(f"  DIRECT: the page talks to OpenAI itself; POST /api/session mints client secrets"
              f" (max {DAILY_SESSIONS}/day, {BURST_PER_MIN}/min)  say-it={RT_STT_MODEL}", flush=True)
    print("", flush=True)
    ThreadingHTTPServer((host, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
