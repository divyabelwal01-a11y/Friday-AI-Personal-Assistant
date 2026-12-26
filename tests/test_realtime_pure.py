
"""Tests for the real-time upgrade that need no Flask app: language detection, path search, agent loop, schemas, browser."""
import json
import os
import tempfile
import threading
import http.server
import socketserver
from pathlib import Path

import pytest

from jarvis.services import agent, browser, lang, tool_specs, winctl


@pytest.mark.parametrize("text,expected", [("File Manager open karke D drive mein Python folder kholo", "hinglish"),
                                           ("मुझे कल का मौसम बताओ", "hi"), ("what is the weather tomorrow", "en"),
                                           ("kya time hua hai", "hinglish"), ("open notepad", "en")])
def test_language_detection(text, expected):
    assert lang.detect(text) == expected


def test_speech_language_mapping():
    assert lang.speech_lang("hi") == "hi-IN" and lang.speech_lang("hinglish") == "en-IN" and lang.speech_lang("en", "en-GB") == "en-GB"


def test_drive_parsing():
    assert winctl.drive_root("d") == "D:\\" and winctl.drive_root("D drive") == "D:\\" and winctl.drive_root("hello") is None


def test_default_browser_launch_requires_a_confirmed_window(monkeypatch):
    monkeypatch.setattr(winctl, "IS_WIN", True)
    monkeypatch.setattr(winctl, "list_windows", lambda: [])
    monkeypatch.setattr(winctl.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(winctl, "wait_window", lambda *args, **kwargs: (None, None))

    result = winctl.open_url("https://www.youtube.com/", "default")

    assert not result["ok"] and not result["verified"]


def test_default_browser_launch_reports_success_after_window_confirmation(monkeypatch):
    monkeypatch.setattr(winctl, "IS_WIN", True)
    monkeypatch.setattr(winctl, "list_windows", lambda: [])
    monkeypatch.setattr(winctl.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(
        winctl, "wait_window",
        lambda match, before: (123, "new") if match("YouTube - Google Chrome", "Chrome_WidgetWin_1") else (None, None),
    )
    monkeypatch.setattr(winctl, "bring_to_front", lambda hwnd: None)

    result = winctl.open_url("https://www.youtube.com/", "default")

    assert result["ok"] and result["verified"]
    assert "window confirmed" in result["message"].lower()


def test_find_python_folder_prefers_exact_match():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "Projects" / "Python" / "src").mkdir(parents=True)
        (Path(d) / "Other" / "python_notes").mkdir(parents=True)
        hits = winctl.search("python", [d])
        assert hits[0]["exact"] and hits[0]["path"].endswith("Python")
        r = winctl.resolve_location(path=str(Path(d) / "Projects" / "Python"))
        assert r["type"] == "folder"


def test_unreachable_location_reports_error():
    assert "error" in winctl.resolve_location(drive="Q", name="Nothing")
    assert "error" in winctl.resolve_location(path="\\\\server\\share")


def test_every_tool_schema_is_well_formed():
    names = [t["function"]["name"] for t in tool_specs.TOOLS]
    assert len(names) == len(set(names)) >= 30
    for t in tool_specs.TOOLS:
        assert t["type"] == "function" and t["function"]["parameters"]["type"] == "object"


def test_agent_executes_hinglish_command_then_reports():
    script = iter([{"tool_calls": [{"id": "1", "function": {"name": "open_location", "arguments": json.dumps({"drive": "D", "name": "Python"})}}]},
                   {"content": "D drive ka Python folder khul gaya hai."}])
    seen = []
    out = agent.run_loop([{"role": "user", "content": "D drive mein Python folder kholo"}], "sys", tool_specs.TOOLS,
                         lambda n, a: seen.append((n, a)) or {"ok": True, "message": "opened"}, lambda m, s, t: next(script))
    assert seen == [("open_location", {"drive": "D", "name": "Python"})] and "khul gaya" in out["text"]


def test_agent_stops_tool_use_when_confirmation_is_pending():
    script = iter([{"tool_calls": [{"id": "1", "function": {"name": "system_control", "arguments": '{"action":"lock"}'}},
                                   {"id": "2", "function": {"name": "browser_press", "arguments": '{"key":"Enter"}'}}]},
                   {"content": "Kya main lock kar doon?"}])
    ran = []
    out = agent.run_loop([], "s", tool_specs.TOOLS, lambda n, a: ran.append(n) or {"ok": None, "status": "awaiting_confirmation"}, lambda m, s, t: next(script))
    assert ran == ["system_control"] and out["trace"][1]["result"]["status"] == "skipped"


def test_agent_reports_unknown_tool_and_api_failure():
    out = agent.run_loop([], "s", tool_specs.TOOLS, lambda n, a: {"ok": True}, lambda m, s, t: None)
    assert out["failed"] and out["text"] is None


def test_risky_browser_elements():
    assert browser.is_risky({"tag": "button", "text": "Mark attendance"}) and browser.is_risky({"type": "submit", "text": "Go"})
    assert not browser.is_risky({"tag": "a", "text": "Home"})


# ---- real Chromium (skipped where Playwright/Chromium is unavailable) ----
PAGE = (b"<html><title>HR</title><body><form method=post action=/d><input name=u placeholder=Username>"
        b"<input name=p type=password><button type=submit>Sign in</button></form></body></html>")
DASH = (b"<html><title>Dashboard</title><body><button onclick=\"document.getElementById('s').innerText='Attendance marked'\">"
        b"Mark attendance</button><p id=s>Not yet</p></body></html>")


class _H(http.server.BaseHTTPRequestHandler):
    def _send(self, body):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        self._send(PAGE)

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        self._send(DASH if "u=alex" in data and "p=s3cret" in data else PAGE)

    def log_message(self, *a):
        pass


def test_real_browser_login_and_attendance(monkeypatch, tmp_path):
    pytest.importorskip("playwright")
    monkeypatch.setenv("JARVIS_BROWSER_HEADLESS", "true")
    monkeypatch.setenv("BROWSER_CHANNEL", "")
    monkeypatch.setattr(browser, "PROFILE_DIR", tmp_path / "profile")
    srv = socketserver.TCPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("SITE_HR_URL", f"http://127.0.0.1:{srv.server_address[1]}/")
    monkeypatch.setenv("SITE_HR_USER", "alex")
    monkeypatch.setenv("SITE_HR_PASS", "s3cret")
    try:
        res = browser.login("hr")
        if not res["ok"] and "Executable" in res["message"]:
            pytest.skip("Chromium is not installed (run: playwright install chromium)")
        assert res["ok"], res
        btn = [e for e in browser.snapshot()["elements"] if "attendance" in e["text"].lower()][0]
        assert browser.click(btn["id"], False)["needs_confirmation"]          # gated until the user confirms
        assert browser.click(btn["id"], True)["ok"]
        assert "Attendance marked" in browser.read_page()["text"]            # outcome verified from the page itself
    finally:
        browser.close()
        srv.shutdown()
