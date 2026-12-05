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
    shutil.copytree(HERE.parent / "register" / "app", work / "register-app", dirs_exist_ok=True)  # the laptop register page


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

        print("Profile picker")
        check(await pg.is_visible("#picker") and not await pg.is_visible("#btn-translate"),
              "First start shows the profile picker, not a profile")
        check("Coach · 练英语" in await pg.inner_text("#pick-coach") and "Buddy" in await pg.inner_text("#pick-buddy"),
              "The picker has the two default names")
        await pg.click("#pick-coach"); await pg.wait_for_timeout(200)
        check(await pg.is_visible("#btn-translate") and await pg.is_visible("#btn-switch"), "Coach opens with a switch control")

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

        print("Buddy on the laptop (server relays the SDP)")
        await pg.reload(); await pg.wait_for_timeout(400)
        check(await pg.is_visible("#btn-translate"), "The last profile (Coach) opens again after a reload")
        coach_n = await turns()
        await pg.click("#btn-switch"); await pg.wait_for_timeout(200)
        check("last used" in await pg.inner_text("#pick-coach"), "The picker marks the last profile")
        await pg.click("#pick-buddy"); await pg.wait_for_timeout(300)
        check(await pg.is_visible("#b-talk") and not await pg.is_visible("#btn-translate") and await pg.locator(".bub").count() == 0,
              "Buddy shows its own screen, with none of Coach's turns")
        await pg.evaluate("window.__rtSent = []")
        relayed = []
        pg.on("request", lambda r: "/api/realtime/connect" in r.url and relayed.append(dict(
            kv.split("=", 1) for kv in r.url.split("?", 1)[1].split("&")).get("kind")))
        await pg.click("#b-talk"); await pg.wait_for_timeout(900); await pg.click("#b-talk")
        await pg.wait_for_selector(".bub.me:not(.wait)", timeout=8000)
        await pg.wait_for_function("document.querySelector('.bub.bot') && !document.querySelector('.bub.bot').classList.contains('wait')"
                                   " && document.querySelector('.bub.bot').textContent.includes('sunsets')", timeout=8000)
        check("sky blue" in await pg.inner_text(".bub.me"), "Laptop Buddy: his words are shown")
        await pg.wait_for_timeout(800)
        check((await pg.evaluate("window.__pcKinds"))[-1] == "buddy" and relayed == ["buddy"],
              "Laptop Buddy: a Buddy session, its SDP relayed by the server", (await pg.evaluate("window.__pcKinds"), relayed))
        ev = await pg.evaluate("window.__rtSent.map(e => e.type)")
        check(ev == ["input_audio_buffer.clear", "input_audio_buffer.commit", "response.create"], "Laptop Buddy event order", ev)
        await pg.click("#b-switch"); await pg.click("#pick-coach"); await pg.wait_for_timeout(300)
        check(await turns() == coach_n and await pg.locator(".bub:visible").count() == 0
              and "sky" not in await pg.inner_text("#coach-ui"), "Back in Coach: its turns, nothing of Buddy's",
              (await turns(), coach_n))

        check(not errs, "No page errors", errs)
        await b.close()

    print("Logs")
    lines = [json.loads(l) for l in (workdir / "logs" / "turns.jsonl").read_text().splitlines()]
    rt = [l for l in lines if l.get("engine") == "realtime"]
    check(any(l.get("audio_cost_usd", 0) > 0 for l in rt), "Realtime turns are logged with cost")
    check(any(f.name.endswith("-ask.webm") for f in (workdir / "recordings").iterdir()), "Realtime Ask recording saved")
    check(not any("sky" in json.dumps(l) for l in lines), "Laptop Buddy: nothing of the chat is logged on the server")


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
        await pg.click("#pick-coach"); await pg.wait_for_timeout(200)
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
        hist = await pg.evaluate("localStorage.getItem('shirley.p.coach.history')")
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
        check(ids and all(i.startswith("coach/") for i in ids), "Hosted: Coach's clips are keyed per profile", ids)
        await pg.click(".turn:last-child .eng .play"); await pg.wait_for_timeout(400)
        check(not any(path == "/api/tts" for _, path, _ in to_server), "Hosted: ▶ replays a stored clip (no server TTS)")
        check(len(await pg.evaluate("localStorage.getItem('shirley.p.coach.costlog')") or "") > 10, "Hosted: the cost log stays in localStorage")

        print("Swipe left to delete")
        n0 = await pg.evaluate("document.querySelectorAll('#stream .turn').length")
        h0 = await pg.evaluate("JSON.parse(localStorage.getItem('shirley.p.coach.history')).length")
        last = pg.locator("#stream .turn").last
        clip_id = await pg.evaluate("JSON.parse(localStorage.getItem('shirley.p.coach.history')).slice(-1)[0].clip")
        await last.scroll_into_view_if_needed()
        bb = await last.bounding_box()
        y = bb["y"] + 20
        await pg.mouse.move(bb["x"] + bb["width"] - 20, y); await pg.mouse.down()
        for i in range(1, 9):
            await pg.mouse.move(bb["x"] + bb["width"] - 20 - i * 20, y)
        await pg.mouse.up(); await pg.wait_for_timeout(300)
        check(await last.evaluate("el => el.classList.contains('swiped')"), "A left swipe reveals Delete")
        touch_swipe = """sel => { const el = document.querySelector(sel); const r = el.getBoundingClientRect();
            const t = (x) => new Touch({identifier: 1, target: el, clientX: x, clientY: r.top + 20});
            el.dispatchEvent(new TouchEvent('touchstart', {bubbles: true, touches: [t(r.right - 20)], changedTouches: [t(r.right - 20)]}));
            el.dispatchEvent(new TouchEvent('touchend', {bubbles: true, touches: [], changedTouches: [t(r.right - 180)]}));
            return document.getElementById('pages').classList.contains('review'); }"""
        check(not await pg.evaluate(touch_swipe, "#stream .turn:last-child"), "A left swipe on a card doesn't switch to Review")
        check(await pg.evaluate(touch_swipe, "#coach"), "A left swipe off the cards still switches to Review")
        await pg.evaluate("document.getElementById('tab-coach').click()")
        await last.locator(".del").click(); await pg.wait_for_timeout(300)
        check(await pg.evaluate("document.querySelectorAll('#stream .turn').length") == n0 - 1, "Delete removes the turn from the screen")
        check(await pg.evaluate("JSON.parse(localStorage.getItem('shirley.p.coach.history')).length") == h0 - 1, "Delete removes it from history")
        left = await pg.evaluate("""id => new Promise(res => { const r = indexedDB.open('shirley', 1); r.onsuccess = () => {
            const q = r.result.transaction('clips').objectStore('clips').getAllKeys(); q.onsuccess = () => res(q.result.filter(k => k.startsWith('coach/' + id + ':'))); }; })""", clip_id)
        check(clip_id and left == [], "Delete removes its recordings from the phone", (clip_id, left))

        allowed = {("GET", "/"), ("GET", "/api/config"), ("POST", "/api/session")}
        extra = [(m, pth) for m, pth, _ in to_server if (m, pth) not in allowed]
        bodies = {d for m, pth, d in to_server if pth == "/api/session"}
        check(not extra and bodies == {"{}"}, "Hosted: no learner audio or text goes to the server", (extra, bodies))
        check(await pg.evaluate("localStorage.getItem('shirley.token')") is None and "需要设备密钥" not in await pg.inner_text("#toast"),
              "Hosted: turns work on the cookie alone (no token in localStorage)")
        check(not errs, "Hosted: no page errors", errs)
        await b.close()


IDB_KEYS = """() => new Promise(res => { const r = indexedDB.open('shirley', 1); r.onsuccess = () => {
    const q = r.result.transaction('clips').objectStore('clips').getAllKeys(); q.onsuccess = () => res(q.result); }; })"""
SEED_OLD = """() => new Promise(res => {
    // Data as the phone had it before profiles: un-prefixed localStorage keys and clip ids without a profile.
    const turn = {heard: 'OLD-HEARD 我想喝咖啡', mode: 'translate', english: 'I would like a coffee.', tip: '', clip: '111',
                  asked: false, engine: 'realtime · translate', timings: {}, cost: 0.001};
    localStorage.setItem('shirley.history', JSON.stringify([turn]));
    localStorage.setItem('shirley.cards', JSON.stringify([{id: 1, front: '我想喝咖啡', back: 'I would like a coffee.', tip: '', clip: '111',
                         state: 'active', ivl: 0, due: 0, created: 1}]));
    localStorage.setItem('shirley.meta', JSON.stringify({day: '2026-11-01', added: 1, reviewed: 3}));
    localStorage.setItem('shirley.settings', JSON.stringify({tip: 'en', voice: 'sage', slow: true, limit: 7, timing: true, askEngine: 'rt-mini'}));
    localStorage.setItem('shirley.costlog', JSON.stringify([{ts: 'x', kind: 'translate', cost: 0.001}]));
    localStorage.removeItem('shirley.migrated');
    const r = indexedDB.open('shirley', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('clips', {keyPath: 'id'});
    r.onsuccess = () => { const tx = r.result.transaction('clips', 'readwrite'), os = tx.objectStore('clips');
      const blob = new Blob([new Uint8Array(3000).fill(7)], {type: 'audio/webm'});
      os.put({id: '111:me', blob, size: blob.size, ts: 1, kind: 'translate'});
      os.put({id: '111:shirley', blob, size: blob.size, ts: 2, kind: 'translate'});
      tx.oncomplete = () => res(true); };
  })"""


async def wait_until(pg, js, timeout=8000):
    """Poll a JS expression with evaluate (wait_for_function evaluates strings, which the hosted CSP forbids)."""
    end = time.time() + timeout / 1000
    while time.time() < end:
        if await pg.evaluate(js):
            return True
        await pg.wait_for_timeout(100)
    raise TimeoutError(js)


async def buddy_turn(pg, n):
    """Tap the talk button, speak, tap again; wait until Buddy's bubble has his answer (n bubbles from Buddy)."""
    await pg.click("#b-talk"); await pg.wait_for_timeout(900); await pg.click("#b-talk")
    await wait_until(pg, f"document.querySelectorAll('.bub.bot:not(.wait)').length >= {n}")
    await pg.wait_for_timeout(900)


async def profiles_ui(base):
    """Hosted (direct): migration of the old data into Coach, Buddy over WebRTC, isolation, Past chats, Backup/Restore."""
    async with async_playwright() as p:
        b = await launch(p)
        ctx = await b.new_context(accept_downloads=True)
        await ctx.add_init_script(SHIM)
        pg = await ctx.new_page()
        errs, to_server = [], []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and "favicon" not in m.text and errs.append(m.text))
        pg.on("request", lambda r: r.url.startswith(base) and to_server.append((r.method, r.url.split("?")[0][len(base):], r.post_data)))
        await pg.goto(base + "/?t=" + TOKEN); await pg.wait_for_timeout(400)

        print("Migration of pre-profile data into Coach")
        await pg.evaluate("localStorage.clear()")
        await pg.evaluate(SEED_OLD)
        await pg.reload(); await pg.wait_for_timeout(600)
        check(await pg.is_visible("#picker"), "After the update: the picker first")
        keys = await pg.evaluate("Object.keys(localStorage).sort()")
        check(not any(k in keys for k in ("shirley.history", "shirley.cards", "shirley.meta", "shirley.settings", "shirley.costlog"))
              and all(f"shirley.p.coach.{k}" in keys for k in ("history", "cards", "meta", "settings", "costlog")),
              "Old localStorage keys moved into Coach", keys)
        ids = sorted(await pg.evaluate(IDB_KEYS))
        check(ids == ["coach/111:me", "coach/111:shirley"], "Old clips renamed into Coach", ids)
        await pg.click("#pick-coach"); await pg.wait_for_timeout(300)
        check("OLD-HEARD" in await pg.inner_text("#stream"), "Coach shows the old history")
        await pg.click("#btn-settings")
        check(await pg.input_value("#s-tip") == "en" and await pg.input_value("#s-voice") == "sage"
              and await pg.input_value("#s-limit") == "7", "Coach keeps the old settings")
        await pg.click("#s-done")
        await pg.click("#tab-review"); await pg.wait_for_timeout(300)
        check("今日" in await pg.inner_text(".rv-head") and await pg.locator("#rv-show").count() == 1, "Coach keeps the old review cards")
        await pg.click("#tab-coach")
        await pg.click("#stream .turn .heard .play"); await pg.wait_for_timeout(300)
        check("没有录音" not in await pg.inner_text("#toast"), "An old clip still plays after the move")
        await pg.reload(); await pg.wait_for_timeout(500)
        check((await pg.evaluate("JSON.parse(localStorage.getItem('shirley.p.coach.history')).length")) == 1
              and sorted(await pg.evaluate(IDB_KEYS)) == ids, "The move runs once (a reload changes nothing)")

        print("Buddy (direct)")
        await pg.click("#btn-switch"); await pg.click("#pick-buddy"); await pg.wait_for_timeout(300)
        check(await pg.locator("#stream .turn:visible").count() == 0 and await pg.locator(".bub").count() == 0,
              "Buddy shows nothing of Coach's")
        check(not await pg.is_visible("#tab-review") and await pg.locator(".bbar .sayit-btn").count() == 0,
              "Buddy has no Review, cards or Say it")
        await pg.evaluate("window.__rtSentByKind.buddy = []")
        await buddy_turn(pg, 1)
        check(await pg.locator(".bub.me").count() == 1 and "sky blue" in await pg.inner_text(".bub.me"), "Buddy: his words in a bubble")
        check("sunsets" in await pg.inner_text(".bub.bot"), "Buddy: Buddy's words in a bubble")
        await pg.evaluate("window.__buddyHeard = 'Tell me a riddle'; window.__buddySays = 'What has keys but cannot open locks? A piano!'")
        await buddy_turn(pg, 2)
        check(await pg.evaluate("window.__pcKinds.filter(k => k === 'buddy').length") == 1, "Buddy: one session for the whole chat")
        sent = await pg.evaluate("window.__rtSentByKind.buddy.map(e => e.type)")
        check(sent == ["input_audio_buffer.clear", "input_audio_buffer.commit", "response.create"] * 2, "Buddy event order", sent)
        chats = await pg.evaluate("JSON.parse(localStorage.getItem('shirley.p.buddy.chats'))")
        check(len(chats) == 1 and [m["who"] for m in chats[0]["msgs"]] == ["me", "bot", "me", "bot"]
              and "piano" in chats[0]["msgs"][3]["text"], "Buddy: the transcript is stored on the phone", chats)
        check(all(k.startswith("coach/") for k in await pg.evaluate(IDB_KEYS)), "Buddy: no audio is kept")
        check((await pg.evaluate("JSON.parse(localStorage.getItem('shirley.p.coach.history')).length")) == 1
              and "sky" not in (await pg.evaluate("localStorage.getItem('shirley.p.coach.history')")),
              "Buddy's chat doesn't touch Coach's data")
        check(len(await pg.evaluate("localStorage.getItem('shirley.p.buddy.costlog')") or "") > 10, "Buddy has its own cost log")

        print("Buddy: interrupting, New chat, Past chats")
        await pg.evaluate("window.__buddyMs = 3000; window.__rtSentByKind.buddy = []")
        await pg.click("#b-talk"); await pg.wait_for_timeout(900); await pg.click("#b-talk")
        await pg.wait_for_selector("#b-talk.speaking", timeout=5000)
        await pg.click("#b-talk"); await pg.wait_for_timeout(300)
        types = await pg.evaluate("window.__rtSentByKind.buddy.map(e => e.type)")
        check("response.cancel" in types and "output_audio_buffer.clear" in types, "Buddy: a tap while he talks interrupts him", types)
        await pg.click("#b-talk"); await pg.wait_for_timeout(300)   # finish that recording
        await pg.evaluate("window.__buddyMs = 600"); await pg.wait_for_timeout(1500)
        await pg.click("#b-new"); await pg.wait_for_timeout(300)
        check(await pg.locator(".bub").count() == 0 and "Hi!" in await pg.inner_text("#bchat"), "New chat starts empty")
        await buddy_turn(pg, 1)
        check(await pg.evaluate("window.__pcKinds.filter(k => k === 'buddy').length") == 2, "New chat starts a new session")
        await pg.click("#b-past"); await pg.wait_for_timeout(200)
        check(await pg.locator(".pc-item").count() == 2, "Past chats lists both chats")
        await pg.locator(".pc-item").nth(1).locator(".turn-inner").click(); await pg.wait_for_timeout(200)
        view = await pg.inner_text("#b-panel-body")
        check("sky blue" in view and "piano" in view, "A past chat shows the whole transcript", view)
        await pg.click("#b-panel-back"); await pg.wait_for_timeout(200)
        row = pg.locator(".pc-item").nth(1)
        bb = await row.bounding_box(); y = bb["y"] + 20
        await pg.mouse.move(bb["x"] + bb["width"] - 20, y); await pg.mouse.down()
        for i in range(1, 9):
            await pg.mouse.move(bb["x"] + bb["width"] - 20 - i * 20, y)
        await pg.mouse.up(); await pg.wait_for_timeout(300)
        await row.locator(".del").click(); await pg.wait_for_timeout(200)
        check(await pg.locator(".pc-item").count() == 1 and len(await pg.evaluate("JSON.parse(localStorage.getItem('shirley.p.buddy.chats'))")) == 1,
              "Swipe-to-delete removes a past chat")
        await pg.click("#b-panel-back")
        await buddy_turn(pg, 2)   # a second turn in the current chat
        await pg.reload(); await pg.wait_for_timeout(500)
        check(await pg.is_visible("#b-talk") and await pg.locator(".bub").count() == 4, "Buddy reopens with the current chat")

        print("Settings: names stay on the phone")
        await pg.click("#b-settings"); await pg.fill("#s-name", "Space Pal"); await pg.click("#s-done")
        check(await pg.inner_text("#b-name") == "Space Pal", "Buddy can be renamed")
        await pg.click("#b-switch")
        check("Space Pal" in await pg.inner_text("#pick-buddy"), "The picker shows the new name")
        await pg.click("#pick-buddy")

        print("Backup and Restore")
        before = await pg.evaluate("JSON.stringify(Object.keys(localStorage).sort().map(k => [k, localStorage.getItem(k)]))")
        await pg.click("#b-settings")
        async with pg.expect_download() as dl:
            await pg.click("#s-backup")
        path = await (await dl.value).path()
        bk = json.loads(Path(path).read_text())
        check(bk["app"] == "shirley" and bk["version"] == 1 and "shirley.p.coach.history" in bk["local"]
              and "shirley.p.buddy.chats" in bk["local"] and any(c["id"] == "coach/111:me" and c["data"] for c in bk["clips"]),
              "Backup: one JSON file with both profiles and the clips", list(bk.get("local", {})))
        check("shirley.token" not in bk["local"], "Backup: no device token in the file")
        await pg.evaluate("window.ShirleyShell = {saveBackup: (n, t) => { window.__saved = [n, t.length]; return '/storage/Download/' + n; }}")
        await pg.click("#s-backup"); await pg.wait_for_timeout(500)
        saved = await pg.evaluate("window.__saved")
        check(saved and saved[0].startswith("shirley-backup-") and saved[1] > 1000 and "/storage/Download/" in await pg.inner_text("#toast"),
              "Backup: the kiosk shell's saveBackup gets the file, and the path is shown", saved)
        await pg.click("#s-done")
        # clear the phone
        await pg.evaluate("""() => new Promise(res => { localStorage.clear(); const r = indexedDB.open('shirley', 1);
            r.onsuccess = () => { const tx = r.result.transaction('clips', 'readwrite'); tx.objectStore('clips').clear(); tx.oncomplete = () => res(true); }; })""")
        await pg.reload(); await pg.wait_for_timeout(500)
        await pg.click("#pick-coach"); await pg.wait_for_timeout(200)
        check(await pg.locator("#stream .turn").count() == 0 and await pg.evaluate(IDB_KEYS) == [], "Cleared: nothing left")
        await pg.click("#btn-settings")
        await pg.set_input_files("#s-restore-file", path); await pg.wait_for_timeout(300)
        check(await pg.is_visible("#confirm") and "替换" in await pg.inner_text("#confirm") and "Replace" in await pg.inner_text("#confirm"),
              "Restore asks first, in Chinese and English")
        await pg.click("#confirm-no"); await pg.wait_for_timeout(200)
        check(await pg.evaluate(IDB_KEYS) == [], "Cancel changes nothing")
        await pg.set_input_files("#s-restore-file", path); await pg.wait_for_timeout(300)
        await pg.click("#confirm-yes"); await pg.wait_for_timeout(800)
        after = await pg.evaluate("JSON.stringify(Object.keys(localStorage).sort().map(k => [k, localStorage.getItem(k)]))")
        b_keys = {k for k, _ in json.loads(before)} - {"shirley.profile"}
        a = dict(json.loads(after))
        check(all(a.get(k) == v for k, v in json.loads(before) if k in b_keys), "Restore brings back every localStorage key",
              sorted(b_keys - set(a)))
        check(sorted(await pg.evaluate(IDB_KEYS)) == ["coach/111:me", "coach/111:shirley"], "Restore brings back the clips")
        check(await pg.is_visible("#picker"), "After Restore: the picker")
        await pg.click("#pick-coach"); await pg.wait_for_timeout(300)
        check("OLD-HEARD" in await pg.inner_text("#stream"), "Restored Coach history is shown")
        await pg.click("#stream .turn .heard .play"); await pg.wait_for_timeout(300)
        check("没有录音" not in await pg.inner_text("#toast"), "A restored clip plays")
        await pg.click("#btn-switch"); await pg.click("#pick-buddy"); await pg.wait_for_timeout(300)
        check(await pg.locator(".bub").count() == 4 and "Space Pal" == await pg.inner_text("#b-name"), "Restored Buddy chat and name")
        bad = Path(path).with_name("not-a-backup.json"); bad.write_text('{"hello": 1}')
        await pg.click("#b-settings"); await pg.set_input_files("#s-restore-file", str(bad)); await pg.wait_for_timeout(300)
        check(not await pg.is_visible("#confirm") and "isn’t a Shirley backup" in await pg.inner_text("#toast"), "A wrong file is refused")
        await pg.click("#s-done")

        allowed = {("GET", "/"), ("GET", "/api/config"), ("POST", "/api/session")}
        extra = [(m, pth) for m, pth, _ in to_server if (m, pth) not in allowed]
        check(not extra and {d for m, pth, d in to_server if pth == "/api/session"} == {"{}"},
              "Profiles: no learner audio or text goes to the server", extra)
        check(not errs, "Profiles: no page errors", errs)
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
        bq = "kind=buddy&tip=en&voice=shimmer&slow=0&model=gpt-realtime-2.1-mini"
        check(session_status(base, query=bq, cookie=False) == 401, "Buddy session: refused without the device cookie")
        check(session_status(base, query=bq, origin="https://evil.example") == 403, "Buddy session: refused from a foreign Origin")
        check(session_status(base, query=bq, site="cross-site") == 403, "Buddy session: refused cross-site")
        check(session_status(base, query="kind=buddy&tip=en&voice=shimmer&slow=0&model=gpt-5") == 400, "Buddy session: an unlisted model is refused")
        check(session_status(base, query="kind=buddy&tip=en&voice=nova&slow=0&model=gpt-realtime-2.1-mini") == 400, "Buddy session: an unlisted voice is refused")
        r = json.loads(_opener.open(urllib.request.Request(base + "/api/session?" + bq, data=b"{}", method="POST", headers={
            "Cookie": "shirley_token=" + TOKEN, "Origin": base, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}), timeout=10).read())
        check(r["value"].startswith("ek_buddy") and r["model"] == "gpt-realtime-2.1-mini", "Buddy session: minted with the Buddy config",
              {k: v for k, v in r.items() if k != "value"})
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
    check('"kind": "buddy"' in stdout, "Hosted: a metadata line for the Buddy session")
    check("SECRET" not in stdout and "咖啡" not in stdout and "coffee" not in stdout and "rain" not in stdout and LEAK not in stdout,
          "Hosted: stdout has no learner or coach text")
    check(TOKEN not in stdout and "ek_" not in stdout, "Hosted: neither the device token nor a client secret is printed")
    shutil.rmtree(work, ignore_errors=True)

    print("Hosted: profiles, Buddy, Backup")
    srv, base, work, out = start_server(fake_port)
    try:
        asyncio.run(profiles_ui(f"http://localhost:{base.rsplit(':', 1)[1]}"))
    finally:
        srv.terminate(); srv.wait(5)
    out.seek(0)
    stdout = out.read().decode()
    check(sum('"kind": "buddy"' in l for l in stdout.splitlines()) >= 2, "Buddy: one metadata line per session")
    check("sky" not in stdout and "piano" not in stdout and "riddle" not in stdout and "OLD-HEARD" not in stdout,
          "Buddy: stdout has none of the chat")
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
