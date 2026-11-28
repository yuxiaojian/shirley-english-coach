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

SESSION_KINDS = ("translate", "ask", "sayit")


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


def transcription_session() -> dict:
    """Say it in direct mode: English only, and no hint of the target sentence (no prompt)."""
    tr = {"model": RT_STT_MODEL}
    if "live" in RT_STT_MODEL:
        tr["languages"] = ["en"]  # gpt-live-transcribe takes `languages` and rejects both fields together
    else:
        tr["language"] = "en"
    return {"type": "transcription",
            "audio": {"input": {"noise_reduction": {"type": "near_field"}, "transcription": tr, "turn_detection": None}}}


def mint_session(kind: str, tip_lang: str, voice: str, slow: bool, model: str) -> dict:
    """Direct mode: mint a short-lived client secret for one session the page will start itself over WebRTC."""
    if kind == "sayit":
        session, model = transcription_session(), RT_STT_MODEL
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


def realtime_connect(offer_sdp: str, tip_lang: str, voice: str, slow: bool, model: str) -> str:
    """Mint a short-lived client secret for this session, then exchange the browser's SDP offer for an answer."""
    if model not in RT_MODELS:
        model = RT_MODELS[0]
    body = json.dumps({"session": realtime_session(tip_lang, voice, slow, model)}).encode()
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
            if not isinstance(json.loads(body or b"{}"), dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "Bad JSON.", "code": "bad"})
        q = {k: v[0] for k, v in parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "").items()}
        kind, tip, voice = q.get("kind", ""), q.get("tip", "zh"), q.get("voice", DEFAULT_VOICE)
        slow, model = q.get("slow", "0"), q.get("model", RT_MODELS[0])
        if (kind not in SESSION_KINDS or tip not in ("zh", "en") or voice not in VOICES or slow not in ("0", "1")
                or (kind != "sayit" and model not in RT_MODELS)):
            return self._json(400, {"error": "Unknown option.", "code": "bad"})
        limited = LIMITER.take()
        if limited:
            return self._json(429, {"error": LIMIT_MSGS[limited], "code": limited})
        t0 = time.perf_counter()
        try:
            out = mint_session(kind, tip, voice, slow == "1", model)
        except UpstreamError as e:  # OpenAI's error text can echo part of the key: log and return only the status
            print("session_error " + json.dumps({"kind": kind, "upstream_status": e.status}), flush=True)
            return self._json(502, {"error": "暂时连不上，请稍后再试。 · Couldn't reach Shirley's voice service. Try again soon.",
                                    "code": "upstream", "upstream_status": e.status})
        # Metadata only: never the secret, never anything the learner said.
        print("session " + json.dumps({"kind": kind, "model": out["model"], "ms": round((time.perf_counter() - t0) * 1000),
                                       "today": LIMITER.count, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}), flush=True)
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
                                    "direct": DIRECT, "rt_stt_model": RT_STT_MODEL, "rt_prices": RT_AUDIO_PRICES})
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
                model = q.get("model", RT_MODELS[0])
                answer_sdp = realtime_connect(body.decode(), tip_lang, voice, slow, model)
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
    if DIRECT:
        print(f"  DIRECT: the page talks to OpenAI itself; POST /api/session mints client secrets"
              f" (max {DAILY_SESSIONS}/day, {BURST_PER_MIN}/min)  say-it={RT_STT_MODEL}", flush=True)
    print("", flush=True)
    ThreadingHTTPServer((host, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
