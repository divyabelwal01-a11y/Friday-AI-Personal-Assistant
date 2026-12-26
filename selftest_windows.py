
"""Real-world self-test. Run this on YOUR Windows PC (it opens and closes real windows):

    python selftest_windows.py                 # everything
    python selftest_windows.py --headless      # run the browser checks without a visible window
    python selftest_windows.py --skip-openai   # skip checks that call the OpenAI API (costs a few cents)

Each check prints PASS / FAIL / SKIP with the actual evidence, and the exit code is non-zero on any FAIL.
"""
import argparse
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ap = argparse.ArgumentParser()
ap.add_argument("--headless", action="store_true")
ap.add_argument("--skip-openai", action="store_true")
args = ap.parse_args()
if args.headless:
    os.environ["Jarvis_BROWSER_HEADLESS"] = "true"
os.environ["Jarvis_BROWSER_PROFILE"] = tempfile.mkdtemp(prefix="jarvis_selftest_profile_")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent / ".env")
from Jarvis.services import agent, browser, lang, llm, tool_specs, winctl  # noqa: E402

RESULTS = []


class Skip(Exception):
    pass


def check(name, fn):
    try:
        out = fn()
        ok, detail = (out if isinstance(out, tuple) else (bool(out), ""))
        status = "PASS" if ok else "FAIL"
    except Skip as s:
        status, detail = "SKIP", str(s)
    except Exception as exc:  # noqa: BLE001
        status, detail = "FAIL", f"{exc.__class__.__name__}: {exc}"
    RESULTS.append(status)
    print(f"[{status}] {name}" + (f"  -> {detail}" if detail else ""), flush=True)


def need_windows():
    if not winctl.IS_WIN:
        raise Skip("Windows only")


def close_new(before):
    for h, _, _ in winctl.list_windows():
        if h not in before:
            winctl.close_window(h)


def t_drives():
    need_windows()
    d = winctl.list_drives()
    return any(x["letter"] == "C" for x in d), ", ".join(f"{x['letter']}:{x['type']}" for x in d)


def t_notepad():
    need_windows()
    before = {h for h, _, _ in winctl.list_windows()}
    r = winctl.launch(["notepad.exe"], ["notepad"], "Notepad")
    time.sleep(0.5)
    close_new(before)
    return r.get("ok") and r.get("verified"), r["message"]


def t_explorer_drive():
    need_windows()
    before = {h for h, _, _ in winctl.list_windows()}
    root = os.environ.get("SystemDrive", "C:") + "\\"
    r = winctl.explorer_open(root)
    time.sleep(0.5)
    close_new(before)
    return r.get("verified"), r["message"]


def t_python_folder_scenario():
    """The 'D drive -> Python folder' request, on a temporary folder so it works on any PC."""
    need_windows()
    base = Path(tempfile.mkdtemp(prefix="jarvis_selftest_"))
    target = base / "Projects" / "Python"
    target.mkdir(parents=True)
    hits = winctl.search("python", [str(base)])
    if not hits or not hits[0]["path"].endswith("Python"):
        return False, f"search failed: {hits}"
    before = {h for h, _, _ in winctl.list_windows()}
    r = winctl.explorer_open(hits[0]["path"])
    time.sleep(0.5)
    close_new(before)
    return r.get("verified"), r["message"]


def t_real_drive_search():
    need_windows()
    drives = {d["letter"]: d for d in winctl.list_drives() if d["type"] == "fixed"}
    letter = "D" if "D" in drives else None
    if not letter:
        raise Skip("no fixed D: drive on this PC")
    hits = winctl.search("python", ["D:\\"], max_depth=3)
    if not hits:
        raise Skip("no folder named Python within 3 levels of D:\\")
    return True, hits[0]["path"]


def t_screenshot():
    need_windows()
    r = winctl.screenshot()
    return r.get("ok"), r["message"]


def t_chrome():
    need_windows()
    before = {h for h, _, _ in winctl.list_windows()}
    r = winctl.open_url("https://example.com", "chrome")
    time.sleep(1)
    if r.get("verified"):
        close_new(before)
    return r.get("ok") and r.get("verified"), r["message"]


def t_start_menu():
    need_windows()
    lnk, near = winctl.find_start_menu_app("notepad")
    return lnk is not None, str(lnk or near)


PAGE = (b"<html><title>HR login</title><body><form method=post action=/d><input name=u placeholder=Username>"
        b"<input name=p type=password><button type=submit>Sign in</button></form></body></html>")
DASH = (b"<html><title>HR dashboard</title><body><button onclick=\"document.getElementById('s').innerText='Attendance marked'\">"
        b"Mark attendance</button><p id=s>Not yet</p><input placeholder='Task title'></body></html>")


class _H(http.server.BaseHTTPRequestHandler):
    def _send(self, b):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        self._send(PAGE)

    def do_POST(self):
        d = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        self._send(DASH if "u=alex" in d and "p=s3cret" in d else PAGE)

    def log_message(self, *a):
        pass


def t_browser():
    if not browser.available():
        raise Skip("pip install playwright  (and: playwright install chromium)")
    srv = socketserver.TCPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ.update(SITE_SELFTEST_URL=f"http://127.0.0.1:{srv.server_address[1]}/", SITE_SELFTEST_USER="alex", SITE_SELFTEST_PASS="s3cret")
    try:
        r = browser.login("selftest")
        if not r["ok"]:
            return False, r["message"]
        els = browser.snapshot()["elements"]
        btn = next(e for e in els if "attendance" in e["text"].lower())
        gated = browser.click(btn["id"], False).get("needs_confirmation")
        clicked = browser.click(btn["id"], True)
        field = next(e for e in browser.snapshot()["elements"] if e["label"] == "Task title")
        filled = browser.fill(field["id"], "Buy milk")
        text = browser.read_page()["text"]
        ok = bool(gated and clicked["ok"] and filled["verified"] and "Attendance marked" in text)
        return ok, f"login ok, click gated={gated}, page now says '{'Attendance marked' if 'Attendance marked' in text else text[:40]}'"
    finally:
        browser.close()
        srv.shutdown()


def t_openai_agent_hinglish():
    if args.skip_openai or not llm.openai_available():
        raise Skip("no OPENAI_API_KEY (or --skip-openai)")

    class C:  # minimal stand-in for the request context
        bot, name, memory = "Jarvis", "Tester", {}

    msg = llm.chat_tools([{"role": "user", "content": "File Manager open karke D drive mein Python folder kholo"}],
                         agent.build_system(C), tool_specs.TOOLS)
    if not msg or not msg.get("tool_calls"):
        return False, f"no tool call returned ({llm.last_error or msg})"
    call = msg["tool_calls"][0]["function"]
    a = json.loads(call["arguments"])
    return call["name"] == "open_location" and str(a.get("drive", "")).upper().startswith("D"), f"{call['name']}({a})"


def t_openai_reply_language():
    if args.skip_openai or not llm.openai_available():
        raise Skip("no OPENAI_API_KEY (or --skip-openai)")

    class C:
        bot, name, memory = "Jarvis", "Tester", {}

    outs = {}
    for text, want in (("mujhe kal ka plan batao, kya karna hai?", "hinglish"), ("मुझे एक छोटा सा मज़ाक सुनाओ", "hi"), ("tell me a short joke", "en")):
        m = llm.chat_tools([{"role": "user", "content": text}], agent.build_system(C), None)
        outs[want] = lang.detect((m or {}).get("content") or "")
    return all(k == v for k, v in outs.items()), str(outs)


def t_openai_voice_roundtrip():
    if args.skip_openai or not llm.openai_available():
        raise Skip("no OPENAI_API_KEY (or --skip-openai)")
    audio = llm.synthesize("नमस्ते, आप कैसे हैं? Python folder kholo.", "alloy", lang.tts_instructions("hinglish"))
    if not audio:
        return False, llm.last_error
    text = llm.transcribe(audio, "a.mp3", "audio/mpeg")
    return bool(text), f"spoke and re-heard: {text!r}"


for name, fn in [("Drives are listed", t_drives), ("Notepad opens and its window is confirmed", t_notepad),
                 ("File Explorer opens a drive root (window confirmed)", t_explorer_drive),
                 ("Find a 'Python' folder and open it in Explorer", t_python_folder_scenario),
                 ("Search a real D: drive for a Python folder", t_real_drive_search), ("Screenshot saved to Pictures\\Jarvis", t_screenshot),
                 ("Chrome opens a URL (window confirmed)", t_chrome), ("Start Menu app lookup", t_start_menu),
                 ("Playwright: login, gated click, fill, verify page", t_browser),
                 ("OpenAI picks open_location for the Hinglish D-drive command", t_openai_agent_hinglish),
                 ("OpenAI replies in the user's language (Hinglish/Hindi/English)", t_openai_reply_language),
                 ("OpenAI voice round trip (Hindi/Hinglish TTS then STT)", t_openai_voice_roundtrip)]:
    check(name, fn)

print(f"\n{RESULTS.count('PASS')} passed, {RESULTS.count('FAIL')} failed, {RESULTS.count('SKIP')} skipped")
sys.exit(1 if "FAIL" in RESULTS else 0)
