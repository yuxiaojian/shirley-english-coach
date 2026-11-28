#!/usr/bin/env python3
"""End-to-end test of the POC with no API key and no network.

Starts tests/fake_openai.py and a copy of server/server.py + app/ pointed at it, then drives Chrome (Playwright) with a fake
microphone. tests/rt_shim.js stands in for RTCPeerConnection and plays OpenAI's side of the Realtime events.

    pip install playwright && playwright install chromium     # once
    python3 tests/e2e.py                                      # CHROME_PATH=/path/to/chrome to use a specific browser
"""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent / "server"
APP = HERE.parent / "app"
SHIM = (HERE / "rt_shim.js").read_text()


def copy_poc(work):
    """server/ and app/ side by side in a temp folder, without any learner data or secrets."""
    skip = shutil.ignore_patterns(".env", "logs", "recordings", ".tts_cache", "__pycache__")
    shutil.copytree(SERVER, work, dirs_exist_ok=True, ignore=skip)
    shutil.copytree(APP, work / "app", dirs_exist_ok=True)
FAILS = []


def check(cond, label, detail=""):
    print(("  PASS " if cond else "  FAIL ") + label + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        FAILS.append(label)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_http(url, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except urllib.error.HTTPError:  # any HTTP answer (e.g. 401 when hosted) means it's up
            return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError(f"{url} did not come up")


def post_json(url, obj, headers=None):
    req = urllib.request.Request(url, data=json.dumps(obj).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def status(url, data=None, headers=None):
    """HTTP status code of a GET (or a POST when data is given), without raising on 4xx or following redirects."""
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET", headers=headers or {})
    try:
        return _opener.open(req, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


async def launch(p):
    args = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            "--autoplay-policy=no-user-gesture-required"]
    if os.environ.get("CHROME_PATH"):
        return await p.chromium.launch(executable_path=os.environ["CHROME_PATH"], args=args)
    try:
        return await p.chromium.launch(args=args)
    except Exception:
        return await p.chromium.launch(channel="chrome", args=args)


async def ui(base, workdir):
    async with async_playwright() as p:
        b = await launch(p)
        ctx = await b.new_context(viewport={"width": 900, "height": 950})
        await ctx.add_init_script(SHIM)
        pg = await ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and "favicon" not in m.text and errs.append(m.text))
        await pg.goto(base)
        await pg.wait_for_timeout(500)
        turns = lambda: pg.locator(".turn").count()

        print("Translate")
        await pg.click("#btn-translate"); await pg.wait_for_timeout(800)
        check(await pg.is_disabled("#btn-ask"), "Ask is disabled while Translate records")
        await pg.click("#btn-translate")
        await pg.wait_for_function("document.querySelectorAll('.turn').length>=1", timeout=8000)
        check(await pg.locator(".turn:last-child .reply").count() == 0, "Translate shows no answer")
        await pg.click("#btn-type"); await pg.fill("#typein", "我想点一杯不加糖的咖啡。"); await pg.press("#typein", "Enter")
        await pg.wait_for_function("document.querySelectorAll('.turn').length>=2", timeout=8000)
        check(await turns() == 2, "Typed Translate adds a turn")

        print("Say it")
        sb = pg.locator(".turn:last-child .sayit-btn")
        await sb.click(); await pg.wait_for_timeout(900); await sb.click()
        await pg.wait_for_selector('.turn:last-child .sayit-note:has-text("We heard")', timeout=8000)
        check(await pg.locator(".turn:last-child .w-ok").count() > 0, "Say it marks matched words")

        print("Realtime Ask")
        await pg.evaluate("window.__rtSent = []")
        await pg.click("#btn-ask"); await pg.wait_for_timeout(900); await pg.click("#btn-ask")
        await pg.wait_for_function("document.querySelectorAll('.turn').length>=3", timeout=8000)
        check(await pg.locator(".turn:last-child .reply").count() == 1, "Realtime Ask shows the answer")
        await pg.wait_for_timeout(2200)
        timing = await pg.inner_text(".turn:last-child .timing")
        check("realtime" in timing and "voice" in timing and "$" in timing, "Timing line shows engine, voice ms and cost", timing)
        seq = await pg.evaluate("window.__rtSent.map(e => e.type + (e.response ? ':' + e.response.tool_choice : ''))")
        check(seq == ["input_audio_buffer.clear", "input_audio_buffer.commit", "response.create:required",
                      "conversation.item.create", "response.create:none"], "Realtime event order", seq)

        print("Typed Ask + interrupting")
        await pg.evaluate("window.__rtSent = []")
        await pg.fill("#typein", "明天会下雨吗？"); await pg.keyboard.press("Control+Enter")
        await pg.wait_for_function("document.querySelectorAll('.turn').length>=4", timeout=8000)
        await pg.wait_for_timeout(200)
        check(await pg.locator(".turn:last-child .tip").count() >= 1, "Pronunciation note shown")
        await pg.click("#btn-ask"); await pg.wait_for_timeout(500)
        types = await pg.evaluate("window.__rtSent.map(e => e.type)")
        check("response.cancel" in types and "output_audio_buffer.clear" in types, "A new tap interrupts Shirley", types)
        await pg.click("#btn-ask")
        await pg.wait_for_function("document.querySelectorAll('.turn').length>=5", timeout=8000)
        check(await pg.evaluate("window.__pcCount") == 1, "The Realtime session is reused")

        print("Classic Ask")
        await pg.click("#btn-settings"); await pg.select_option("#s-engine", "classic"); await pg.click("#s-done")
        await pg.evaluate("window.__rtSent = []")
        await pg.click("#btn-ask"); await pg.wait_for_timeout(900); await pg.click("#btn-ask")
        await pg.wait_for_function("document.querySelectorAll('.turn').length>=6", timeout=8000)
        check(await pg.locator(".turn:last-child .reply").count() == 1, "Classic Ask shows the answer")
        check(await pg.evaluate("window.__rtSent.length") == 0, "Classic Ask sends no Realtime events")

        print("Review")
        await pg.click("#tab-review"); await pg.wait_for_timeout(400)
        await pg.click("#rv-show"); await pg.wait_for_timeout(200)
        await pg.click("[data-g=good]"); await pg.wait_for_timeout(200)
        check("今日已复习 1" in await pg.inner_text(".rv-head"), "Grading a card counts a review")

        print("Fallback")
        pg2 = await ctx.new_page()
        await pg2.route("**/api/realtime/connect**", lambda r: r.fulfill(
            status=502, content_type="application/json", body=json.dumps({"error": "OpenAI /realtime/calls returned 403"})))
        await pg2.goto(base); await pg2.wait_for_timeout(400)
        await pg2.click("#btn-settings"); await pg2.select_option("#s-engine", "rt"); await pg2.click("#s-done")
        await pg2.click("#btn-ask"); await pg2.wait_for_timeout(700)
        check("Classic" in await pg2.inner_text("#toast"), "Realtime failure falls back to Classic")
        await pg2.click("#btn-ask"); await pg2.wait_for_timeout(2500)

        check(not errs, "No page errors", errs)
        await b.close()

    print("Logs")
    lines = [json.loads(l) for l in (workdir / "logs" / "turns.jsonl").read_text().splitlines()]
    rt = [l for l in lines if l.get("engine") == "realtime"]
    check(any(l.get("audio_cost_usd", 0) > 0 for l in rt), "Realtime turns are logged with cost")
    check(any(f.name.endswith("-ask.webm") for f in (workdir / "recordings").iterdir()), "Realtime Ask recording saved")


TOKEN = "test-device-token"
LEAK = "LEAKED-ANSWER"


def start_server(fake_port, **extra):
    """A hosted copy of the POC (SHIRLEY_HOSTED=1 + a device token) in its own folder. Returns (proc, base, work, out)."""
    work = Path(tempfile.mkdtemp(prefix="shirley-hosted-"))
    copy_poc(work)
    port = free_port()
    env = dict(os.environ, OPENAI_API_KEY="test-key", OPENAI_BASE_URL=f"http://127.0.0.1:{fake_port}/v1", PORT=str(port),
               SHIRLEY_HOSTED="1", SHIRLEY_DEVICE_TOKEN=TOKEN, SHIRLEY_SAVE_AUDIO="1", SHIRLEY_MOCK="0", **extra)
    out = tempfile.TemporaryFile()
    srv = subprocess.Popen([sys.executable, "server.py"], cwd=work, env=env, stdout=out, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    wait_http(base + "/")
    return srv, base, work, out


def session_status(base, kind="translate", origin=None, site="same-origin", method="POST", ctype="application/json",
                   cookie=True, query=None):
    """Status of /api/session as the phone would call it, with one thing changed at a time."""
    headers = {}
    if cookie:
        headers["Cookie"] = "shirley_token=" + TOKEN
    headers["Origin"] = base if origin is None else origin
    if not origin and origin is not None:
        del headers["Origin"]
    if site:
        headers["Sec-Fetch-Site"] = site
    if ctype:
        headers["Content-Type"] = ctype
    q = query or f"kind={kind}&tip=zh&voice=coral&slow=0&model=gpt-realtime-2.1"
    return status(f"{base}/api/session?{q}", b"{}" if method == "POST" else None, headers)


async def hosted_ui(base):
    """Without the token the app isn't served at all; the setup link sets a cookie. Then every button goes to
    OpenAI directly: the server only sees GET /, GET /api/config and POST /api/session with an empty JSON body."""
    async with async_playwright() as p:
        b = await launch(p)
        ctx = await b.new_context()
        await ctx.add_init_script(SHIM)
        pg = await ctx.new_page()
        errs, to_server = [], []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and "favicon" not in m.text and errs.append(m.text))
        pg.on("request", lambda r: r.url.startswith(base) and to_server.append((r.method, r.url.split("?")[0][len(base):], r.post_data)))
        r = await pg.goto(base + "/")
        check(r.status == 401 and "需要设备密钥" in await pg.inner_text("body") and not await pg.query_selector("#btn-type"),
              "No token: the app isn't served, only the bilingual setup message")
        await pg.goto(base + "/?t=" + TOKEN); await pg.wait_for_timeout(500)
        check("t=" not in pg.url, "The token is removed from the address bar", pg.url)
        cookies = {c["name"]: c for c in await ctx.cookies()}
        c = cookies.get("shirley_token", {})
        check(c.get("value") == TOKEN and c.get("httpOnly") and c.get("sameSite") == "Lax",
              "The setup link sets an HttpOnly, SameSite=Lax cookie", c)
        check(await pg.evaluate("document.cookie.includes('shirley_token')") is False, "Page scripts can't read the token")
        errs.clear()  # the 401 of the no-token visit above is expected
        r = await pg.goto(base + "/"); await pg.wait_for_timeout(500)
        csp = (await r.all_headers()).get("content-security-policy", "")
        check("connect-src 'self' http://127.0.0.1:" in csp and "unsafe-inline" not in csp.split("script-src", 1)[1].split(";")[0],
              "Hosted: CSP limits fetches to the server and OpenAI, scripts by hash", csp)

        print("Hosted: Translate on Realtime")
        await pg.evaluate("window.__rtSent = []")
        await pg.click("#btn-translate"); await pg.wait_for_timeout(900); await pg.click("#btn-translate")
        await pg.locator(".turn").nth(0).wait_for(timeout=8000)
        await pg.wait_for_timeout(2000)
        check(await pg.locator(".turn:last-child .reply").count() == 0, "Hosted: Translate shows no answer")
        seq = await pg.evaluate("window.__rtSentByKind.translate.map(e => e.type + (e.response ? ':' + e.response.tool_choice + ':' + (e.response.output_modalities||[]).join() : ''))")
        check(seq == ["input_audio_buffer.clear", "input_audio_buffer.commit", "response.create:required:text",
                      "conversation.item.create", "response.create:none:audio"], "Hosted: Translate event order (text card, then audio)", seq)
        timing = await pg.inner_text(".turn:last-child .timing")
        check("translate" in timing and "$" in timing, "Hosted: Translate cost is computed on the phone", timing)

        print("Hosted: Translate never answers (page guard)")
        await pg.evaluate("""window.__translateArgs = {heard: '明天会下雨吗？', mode: 'translate', english: 'Is it going to rain tomorrow?',
          tip: '', speak: 'Is it going to rain tomorrow? %s: it will be sunny.', reply: '%s It will be sunny!',
          pronunciation: '%s', card_keep: true, card_front: '明天会下雨吗？'}; window.__rtSentByKind.translate = []""" % (LEAK, LEAK, LEAK))
        await pg.click("#btn-type"); await pg.fill("#typein", "明天会下雨吗？"); await pg.press("#typein", "Enter")
        await pg.locator(".turn").nth(1).wait_for(timeout=8000)
        await pg.wait_for_timeout(300)
        said = await pg.evaluate("window.__rtSentByKind.translate.filter(e => e.type === 'response.create' && e.response.tool_choice === 'none').map(e => e.response.instructions)")
        check(LEAK not in await pg.inner_text("#stream") and await pg.locator(".turn:last-child .reply").count() == 0,
              "Hosted: a reply from the model in a Translate turn is not shown")
        check(len(said) == 1 and LEAK not in said[0] and said[0].rstrip().endswith("\n\nIs it going to rain tomorrow?"),
              "Hosted: a Translate read-aloud is exactly the English, never the reply", said)
        hist = await pg.evaluate("localStorage.getItem('shirley.history')")
        check(LEAK not in hist, "Hosted: the reply isn't kept in history either")
        await pg.evaluate("window.__translateArgs = null")
        await pg.wait_for_timeout(1800)

        print("Hosted: Ask and Say it")
        await pg.click("#btn-ask"); await pg.wait_for_timeout(900); await pg.click("#btn-ask")
        await pg.locator(".turn").nth(2).wait_for(timeout=8000)
        check(await pg.locator(".turn:last-child .reply").count() == 1, "Hosted: Ask shows the answer")
        await pg.wait_for_timeout(2000)
        sb = pg.locator(".turn:last-child .sayit-btn")
        await sb.click(); await pg.wait_for_timeout(900); await sb.click()
        await pg.wait_for_selector('.turn:last-child .sayit-note:has-text("We heard")', timeout=8000)
        check("I realy like this coffee" in await pg.inner_text(".turn:last-child .sayit-note"),
              "Hosted: Say it uses a Realtime transcription session")
        kinds = await pg.evaluate("window.__pcKinds")
        check(sorted(set(kinds)) == ["ask", "sayit", "translate"], "Hosted: one WebRTC session per kind", kinds)
        sayit = await pg.evaluate("window.__rtSentByKind.sayit.map(e => e.type)")
        check(sayit == ["input_audio_buffer.clear", "input_audio_buffer.commit"], "Hosted: Say it sends only clear + commit", sayit)

        print("Hosted: recordings on the phone")
        await pg.wait_for_timeout(500)
        ids = await pg.evaluate("""new Promise(res => { const r = indexedDB.open('shirley', 1); r.onsuccess = () => {
            const q = r.result.transaction('clips').objectStore('clips').getAllKeys(); q.onsuccess = () => res(q.result); }; })""")
        check(any(i.endswith(":me") for i in ids) and any(i.endswith(":shirley") for i in ids),
              "Hosted: her audio and Shirley's are kept in IndexedDB", ids)
        await pg.click(".turn:last-child .eng .play"); await pg.wait_for_timeout(400)
        check(not any(path == "/api/tts" for _, path, _ in to_server), "Hosted: ▶ replays a stored clip (no server TTS)")
        check(len(await pg.evaluate("localStorage.getItem('shirley.costlog')") or "") > 10, "Hosted: the cost log stays in localStorage")

        print("Swipe left to delete")
        n0 = await pg.evaluate("document.querySelectorAll('#stream .turn').length")
        h0 = await pg.evaluate("JSON.parse(localStorage.getItem('shirley.history')).length")
        last = pg.locator("#stream .turn").last
        clip_id = await pg.evaluate("JSON.parse(localStorage.getItem('shirley.history')).slice(-1)[0].clip")
        await last.scroll_into_view_if_needed()
        bb = await last.bounding_box()
        y = bb["y"] + 20
        await pg.mouse.move(bb["x"] + bb["width"] - 20, y); await pg.mouse.down()
        for i in range(1, 9):
            await pg.mouse.move(bb["x"] + bb["width"] - 20 - i * 20, y)
        await pg.mouse.up(); await pg.wait_for_timeout(300)
        check(await last.evaluate("el => el.classList.contains('swiped')"), "A left swipe reveals Delete")
        await last.locator(".del").click(); await pg.wait_for_timeout(300)
        check(await pg.evaluate("document.querySelectorAll('#stream .turn').length") == n0 - 1, "Delete removes the turn from the screen")
        check(await pg.evaluate("JSON.parse(localStorage.getItem('shirley.history')).length") == h0 - 1, "Delete removes it from history")
        left = await pg.evaluate("""id => new Promise(res => { const r = indexedDB.open('shirley', 1); r.onsuccess = () => {
            const q = r.result.transaction('clips').objectStore('clips').getAllKeys(); q.onsuccess = () => res(q.result.filter(k => k.startsWith(id + ':'))); }; })""", clip_id)
        check(clip_id and left == [], "Delete removes its recordings from the phone", (clip_id, left))

        allowed = {("GET", "/"), ("GET", "/api/config"), ("POST", "/api/session")}
        extra = [(m, pth) for m, pth, _ in to_server if (m, pth) not in allowed]
        bodies = {d for m, pth, d in to_server if pth == "/api/session"}
        check(not extra and bodies == {"{}"}, "Hosted: no learner audio or text goes to the server", (extra, bodies))
        check(await pg.evaluate("localStorage.getItem('shirley.token')") is None and "需要设备密钥" not in await pg.inner_text("#toast"),
              "Hosted: turns work on the cookie alone (no token in localStorage)")
        check(not errs, "Hosted: no page errors", errs)
        await b.close()


def hosted(fake_port):
    """SHIRLEY_HOSTED=1 (direct): only /api/session, only from the app, nothing about the learner kept or logged."""
    print("Hosted mode")
    srv, base, work, out = start_server(fake_port)
    try:
        ok = {"X-Shirley-Token": TOKEN}
        check(status(base + "/") == 401, "Hosted: the page itself is refused without the token")
        check(status(base + "/index.html") == 401, "Hosted: static files are refused without the token")
        check(status(base + "/?t=wrong") == 401, "Hosted: a wrong setup link is refused")
        check(status(base + "/", headers=ok) == 200, "Hosted: the page is served with the token")
        check(status(base + "/api/config", headers={"Cookie": "shirley_token=" + TOKEN}) == 200,
              "Hosted: the token cookie opens /api")
        check(status(base + "/api/config?t=" + TOKEN) == 401, "Hosted: ?t= alone doesn't open /api")
        check(status(base + "/", headers={"X-Forwarded-Proto": "http", "Host": "x.test", **ok}) == 303,
              "Hosted: plain http is redirected to https")
        check(status(base + "/api/config", headers={"X-Shirley-Token": "wrong"}) == 401, "Hosted: a wrong token is 401")
        cfg = json.loads(_opener.open(urllib.request.Request(base + "/api/config", headers=ok), timeout=10).read())
        check(cfg.get("direct") is True and cfg.get("rt_stt_model") == "gpt-transcribe", "Hosted: config says direct", cfg)

        print("Hosted: who may mint a session")
        check(session_status(base, cookie=False) == 401, "Session: refused without the device cookie")
        check(session_status(base, origin="https://evil.example") == 403, "Session: refused from a foreign Origin")
        check(session_status(base, origin="") == 403, "Session: refused without an Origin")
        check(session_status(base, site=None) == 403, "Session: refused without Sec-Fetch-Site")
        check(session_status(base, site="cross-site") == 403, "Session: refused with Sec-Fetch-Site: cross-site")
        check(session_status(base, method="GET") == 405, "Session: GET is refused")
        check(session_status(base, ctype="text/plain") == 415, "Session: non-JSON is refused")
        check(session_status(base, query="kind=chat&tip=zh&voice=coral&slow=0") == 400, "Session: an unknown kind is refused")
        check(session_status(base, query="kind=ask&tip=zh&voice=coral&slow=0&model=gpt-5") == 400, "Session: an unlisted model is refused")
        h = {"Cookie": "shirley_token=" + TOKEN, "Origin": base, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
        r = json.loads(_opener.open(urllib.request.Request(base + "/api/session?kind=sayit&tip=zh&voice=coral&slow=0",
                                                           data=b"{}", method="POST", headers=h), timeout=10).read())
        check(r["value"].startswith("ek_sayit") and r["calls_url"].endswith("/v1/realtime/calls") and r["model"] == "gpt-transcribe",
              "Session: the app gets {value, expires_at, model, calls_url}", {k: v for k, v in r.items() if k != "value"})
        for path in ("/api/turn", "/api/transcribe", "/api/tts", "/api/recording", "/api/log", "/api/realtime/connect"):
            check(status(base + path, b'{"text":"SECRET-LEARNER-TEXT"}', {"Content-Type": "application/json", **ok}) == 404,
                  f"Hosted: {path} is gone (404)")
        asyncio.run(hosted_ui(f"http://localhost:{base.rsplit(':', 1)[1]}"))
    finally:
        srv.terminate(); srv.wait(5)
    out.seek(0)
    stdout = out.read().decode()
    check(not (work / "logs").exists() and not (work / "recordings").exists(), "Hosted: no logs/ or recordings/ folder")
    check(sum(l.startswith("session ") for l in stdout.splitlines()) >= 4, "Hosted: one metadata line per session")
    check("SECRET" not in stdout and "咖啡" not in stdout and "coffee" not in stdout and "rain" not in stdout and LEAK not in stdout,
          "Hosted: stdout has no learner or coach text")
    check(TOKEN not in stdout and "ek_" not in stdout, "Hosted: neither the device token nor a client secret is printed")
    shutil.rmtree(work, ignore_errors=True)

    print("Hosted: limits")
    srv, base, work, out = start_server(fake_port, SHIRLEY_DAILY_SESSIONS="3")
    try:
        codes = [session_status(base) for _ in range(4)]
        check(codes == [200, 200, 200, 429], "Session: the daily cap gives 429", codes)
        h = {"Cookie": "shirley_token=" + TOKEN, "Origin": base, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
        try:
            _opener.open(urllib.request.Request(base + "/api/session?kind=ask", data=b"{}", method="POST", headers=h), timeout=10)
            msg = ""
        except urllib.error.HTTPError as e:
            msg = json.loads(e.read()).get("error", "")
        check("明天" in msg and "tomorrow" in msg, "Session: the cap message is calm and bilingual", msg)
    finally:
        srv.terminate(); srv.wait(5)
        shutil.rmtree(work, ignore_errors=True)
    srv, base, work, out = start_server(fake_port)
    try:
        codes = [session_status(base) for _ in range(11)]
        check(codes == [200] * 10 + [429], "Session: more than 10 a minute gives 429", codes)
    finally:
        srv.terminate(); srv.wait(5)
        shutil.rmtree(work, ignore_errors=True)


def direct_laptop(fake_port):
    """SHIRLEY_DIRECT=1 on the laptop: no device token, the proxy endpoints stay, /api/session works."""
    work = Path(tempfile.mkdtemp(prefix="shirley-direct-"))
    copy_poc(work)
    port = free_port()
    env = dict(os.environ, OPENAI_API_KEY="test-key", OPENAI_BASE_URL=f"http://127.0.0.1:{fake_port}/v1", PORT=str(port),
               SHIRLEY_DIRECT="1", SHIRLEY_MOCK="0", SHIRLEY_HOSTED="0", SHIRLEY_DEVICE_TOKEN="")
    srv = subprocess.Popen([sys.executable, "server.py"], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        base = f"http://127.0.0.1:{port}"
        wait_http(base + "/api/config")
        print("Direct on the laptop")
        check(session_status(base, cookie=False) == 200, "Direct laptop: /api/session works without a token")
        check(session_status(base, cookie=False, origin="http://evil.example") == 403, "Direct laptop: still same-origin only")
        check(post_json(base + "/api/turn?answer=0", {"text": "明天会下雨吗？"})["reply"] == "", "Direct laptop: /api/turn still works")
    finally:
        srv.terminate(); srv.wait(5)
        shutil.rmtree(work, ignore_errors=True)


def main():
    work = Path(tempfile.mkdtemp(prefix="shirley-e2e-"))
    copy_poc(work)
    fake_port, port = free_port(), free_port()
    env = dict(os.environ, OPENAI_API_KEY="test-key", OPENAI_BASE_URL=f"http://127.0.0.1:{fake_port}/v1", PORT=str(port),
               SHIRLEY_SAVE_AUDIO="1", SHIRLEY_MOCK="0")
    fake = subprocess.Popen([sys.executable, str(HERE / "fake_openai.py"), str(fake_port)], stderr=subprocess.PIPE)
    srv = subprocess.Popen([sys.executable, "server.py"], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        wait_http(f"http://127.0.0.1:{port}/api/config")
        base = f"http://localhost:{port}"
        print("Server API")
        r = post_json(f"{base}/api/turn?answer=0", {"text": "明天会下雨吗？"})
        check(r["reply"] == "" and r["english"], "Translate blanks any answer the model returns")
        r = post_json(f"{base}/api/turn?answer=1", {"text": "明天会下雨吗？"})
        check(r["reply"] != "" and r["reply_audio_b64"], "Classic Ask returns an answer and its audio")
        check(status(f"{base}/api/session?kind=ask", b"{}", {"Content-Type": "application/json", "Origin": base,
                                                          "Sec-Fetch-Site": "same-origin"}) == 404,
              "Laptop: /api/session is off unless direct")
        asyncio.run(ui(base, work))
        direct_laptop(fake_port)
        hosted(fake_port)
    finally:
        srv.terminate(); fake.terminate()
        fake_err = fake.stderr.read().decode() if fake.stderr else ""
        if "AssertionError" in fake_err:
            check(False, "Request shapes accepted by the fake OpenAI server", fake_err[-500:])
        shutil.rmtree(work, ignore_errors=True)
    print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED: ' + '; '.join(FAILS)}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
