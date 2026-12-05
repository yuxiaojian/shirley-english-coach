"""Minimal fake of the OpenAI endpoints the POC uses, to test it offline.

Realtime: /realtime/client_secrets mints ek_<kind>_<n> (kind = translate | ask | sayit | buddy, read from the session
config) and /realtime/calls answers with an SDP that names the kind, so tests/rt_shim.js knows which side to play.
/realtime/calls answers CORS (the page calls it directly in direct mode)."""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = []
SECRETS = {}  # ek_... -> kind
CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "Authorization, Content-Type"}


def session_kind(req):
    """Check a client_secrets body and say which session it is. Asserts mirror what OpenAI documents."""
    s = req["session"]
    if "expires_after" in req:  # direct mode: short secrets
        ea = req["expires_after"]
        assert ea["anchor"] == "created_at" and 10 <= ea["seconds"] <= 7200, ea
    if s["type"] == "transcription":
        tr = s["audio"]["input"]["transcription"]
        assert tr["model"] and not tr.get("prompt"), tr  # no hint of the target sentence
        assert ("language" in tr) != ("languages" in tr), "send language or languages, not both"
        assert tr.get("language", "en") == "en" and tr.get("languages", ["en"]) == ["en"]
        assert s["audio"]["input"]["turn_detection"] is None
        assert "model" not in s and "instructions" not in s and "tools" not in s
        return "sayit"
    assert s["type"] == "realtime" and s["model"] in ("gpt-realtime-2.1", "gpt-realtime-2.1-mini"), s["model"]
    if s["instructions"].startswith("You are playing ONE customer at the front counter"):  # the laptop register page
        assert [t["name"] for t in s["tools"]] == ["order_done"] and s["tool_choice"] == "none", s.get("tools")
        assert s["audio"]["input"]["turn_detection"]["type"] == "server_vad", s["audio"]["input"]
        assert s["audio"]["input"]["transcription"]["model"] and s["output_modalities"] == ["audio"]
        assert s["audio"]["output"]["speed"] in (0.8, 0.9, 1.0, 1.1, 1.15, 1.2), s["audio"]["output"]
        assert "{order}" not in s["instructions"] and "{steps}" not in s["instructions"] and "Your order." in s["instructions"]
        return "register"
    assert s["audio"]["input"]["turn_detection"] is None
    if s["instructions"].startswith("You are Buddy"):  # the child's English chat: no tools, his words transcribed
        assert "tools" not in s and "tool_choice" not in s, "Buddy has no card tool"
        assert s["output_modalities"] == ["audio"]
        assert s["audio"]["input"]["transcription"]["model"], s["audio"]["input"]
        assert s["audio"]["output"]["voice"] in ("shimmer", "sage", "coral", "verse"), s["audio"]["output"]
        assert "English only" in s["instructions"] and "Mom or Dad" in s["instructions"]
        assert "Chinese" in s["instructions"] and "{tip_lang}" not in s["instructions"]
        return "buddy"
    tool = s["tools"][0]
    assert tool["name"] == "show_card" and tool["type"] == "function"
    assert s["audio"]["output"]["voice"] in ("coral", "sage", "alloy")
    assert "{tip_lang}" not in s["instructions"]
    if "Translate button" in s["instructions"]:
        props = tool["parameters"]["properties"]
        assert "reply" not in props and "reply" not in tool["parameters"]["required"], "Translate tool must not have reply"
        assert s["tool_choice"] == "required" and s["output_modalities"] == ["text"], (s["tool_choice"], s["output_modalities"])
        return "translate"
    assert "reply" in tool["parameters"]["properties"]
    return "ask"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_OPTIONS(self):  # CORS preflight for the page's direct POST to /realtime/calls
        self.send_response(204 if self.path == "/v1/realtime/calls" else 404)
        for k, v in CORS.items():
            self.send_header(k, v)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        auth = self.headers.get("Authorization", "")
        ctype = self.headers.get("Content-Type", "")
        if self.path == "/v1/realtime/calls":
            kind = SECRETS.get(auth.removeprefix("Bearer "))
            assert kind, "unknown client secret: " + auth[:12]
            assert ctype == "application/sdp", ctype
            assert body.startswith(b"v=0"), body[:40]
            ans = f"v=0 fake-answer-sdp kind={kind}".encode()
            self.send_response(201)
            for k, v in CORS.items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/sdp")
            self.send_header("Content-Length", str(len(ans)))
            self.end_headers()
            self.wfile.write(ans)
            return
        assert auth == "Bearer test-key", auth
        if self.path == "/v1/realtime/client_secrets":
            req = json.loads(body)
            kind = session_kind(req)
            value = f"ek_{kind}_{len(SECRETS) + 1}"
            SECRETS[value] = kind
            return self._json({"value": value, "expires_at": 9999999999, "session": req["session"]})
        if self.path == "/v1/audio/transcriptions":
            assert ctype.startswith("multipart/form-data; boundary="), ctype
            assert b'name="model"' in body and b'gpt-4o-transcribe' in body
            assert b'filename="speech.webm"' in body, body[:300]
            lang = b'name="language"' in body
            text = "I realy like this coffee" if lang else "我想点一杯不加糖的咖啡。"
            return self._json({"text": text})
        if self.path == "/v1/chat/completions":
            req = json.loads(body)
            rf = req["response_format"]
            assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True
            schema = rf["json_schema"]["schema"]
            assert set(schema["required"]) == set(schema["properties"]), "strict needs all required"
            user = req["messages"][1]["content"]
            assert user.startswith("tip_lang: ")
            ask = "answer_questions: yes" in user
            assert "answer_questions: " in user
            card = {"mode": "translate", "heard": user.split("Input: ", 1)[1], "english": "I'd like a coffee with no sugar, please.",
                    "tip": "", "speak": "I'd like a coffee with no sugar, please.", "card_keep": True,
                    "card_front": "不加糖的咖啡",
                    "reply": "Sure! Most cafes have sugar-free options." if ask else "IGNORED-should-be-blanked"}
            return self._json({"choices": [{"message": {"content": json.dumps(card, ensure_ascii=False)}}],
                               "usage": {"prompt_tokens": 500, "completion_tokens": 60}})
        if self.path == "/v1/audio/speech":
            req = json.loads(body)
            assert req["model"] == "gpt-4o-mini-tts" and "instructions" in req and req["voice"]
            data = b"ID3fake-mp3" * 50
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.end_headers()

    def _json(self, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
