
"""Integration tests: auth, permissions, API validation, chat flow, automation guard rails, admin."""
import io

from conftest import login
import pytest


def test_login_required(client):
    assert client.get("/").status_code == 302
    assert client.get("/api/tasks").status_code == 401


def test_bad_login_and_register_validation(client):
    r = client.post("/login", data={"username": "alice", "password": "wrong"})
    assert b"Invalid username or password" in r.data
    r = client.post("/register", data={"username": "x", "email": "bad", "password": "short", "confirm": "short"})
    assert r.status_code == 200 and b"Username must be" in r.data



def test_footer_branding(client):
    html = client.get("/login").data.decode()
    assert "Friday AI" in html
    assert "Your Personal AI Assistant" in html
    assert "Developed & Maintained by Friday AI" in html



def test_security_headers(client):
    r = client.get("/login")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"] and r.headers["X-Frame-Options"] == "DENY"


def test_tasks_crud_and_isolation(app, alice):
    t = alice.post("/api/tasks", json={"title": "Write tests", "priority": "high"}).get_json()
    assert alice.post("/api/tasks", json={"title": ""}).status_code == 400
    assert alice.patch(f"/api/tasks/{t['id']}", json={"status": "done"}).get_json()["status"] == "done"
    other = app.test_client()
    login(other, "bob")
    assert other.delete(f"/api/tasks/{t['id']}").status_code == 404
    assert alice.delete(f"/api/tasks/{t['id']}").status_code == 200


def test_chat_math_task_note_memory(alice):
    r = alice.post("/api/chat", json={"message": "what is 12 times 8"}).get_json()
    assert "96" in r["reply"]["content"] and r["reply"]["intent"] == "calculate"
    cid = r["conversation_id"]
    assert "Task added" in alice.post("/api/chat", json={"message": "add task buy milk high priority", "conversation_id": cid}).get_json()["reply"]["content"]
    assert alice.get("/api/tasks").get_json()["items"][0]["priority"] == "high"
    alice.post("/api/chat", json={"message": "take a note ideas for the weekend", "conversation_id": cid})
    assert alice.get("/api/notes").get_json()["items"]
    alice.post("/api/chat", json={"message": "my name is Sam", "conversation_id": cid})
    assert "Sam" in alice.post("/api/chat", json={"message": "what's my name", "conversation_id": cid}).get_json()["reply"]["content"]


def test_reminder_slot_filling(alice):
    r = alice.post("/api/chat", json={"message": "remind me to stretch"}).get_json()
    assert "When" in r["reply"]["content"]
    r2 = alice.post("/api/chat", json={"message": "in 20 minutes", "conversation_id": r["conversation_id"]}).get_json()
    assert r2["reply"]["intent"] == "reminder" and "stretch" in r2["reply"]["content"]
    assert alice.get("/api/reminders").get_json()["items"][0]["title"] == "stretch"


def test_automation_denied_without_permission(alice):
    r = alice.post("/api/chat", json={"message": "open notepad"}).get_json()
    assert "permission" in r["reply"]["content"].lower()


@pytest.mark.parametrize(("command", "expected_url"), [
    ("open Google", "https://www.google.com/"),
    ("open YouTube", "https://www.youtube.com/"),
    ("open Google Calendar", "https://calendar.google.com/calendar/u/0/r"),
    ("open ChatGPT", "https://chatgpt.com/"),
    ("open YouTube in Firefox", "https://www.youtube.com/"),
    ("open example.com", "https://example.com"),
    ("search Google for weather today", "https://www.google.com/search?q=weather+today"),
    ("play jazz on YouTube", "https://www.youtube.com/results?search_query=jazz"),
])
def test_website_commands_launch_directly_and_report_verified_success(app, client, monkeypatch, command, expected_url):
    from jarvis.services import winctl

    opened = []
    monkeypatch.setattr(winctl, "open_url", lambda url, browser="default": opened.append((url, browser)) or {
        "ok": True, "verified": True, "message": "Browser window confirmed."
    })
    login(client, "root")
    reply = client.post("/api/chat", json={"message": command}).get_json()["reply"]

    expected_browser = "firefox" if command.endswith("in Firefox") else "default"
    assert opened == [(expected_url, expected_browser)]
    assert "successfully" in reply["content"].lower()
    assert "open link" not in reply["content"].lower()
    assert not reply["actions"]


def test_website_command_does_not_report_success_when_launch_is_unverified(app, client, monkeypatch):
    from jarvis.services import winctl

    monkeypatch.setattr(winctl, "open_url", lambda *args: {
        "ok": False, "verified": False, "message": "The browser window could not be confirmed."
    })
    login(client, "root")
    reply = client.post("/api/chat", json={"message": "open YouTube"}).get_json()["reply"]

    assert "successfully" not in reply["content"].lower()
    assert "open link" not in reply["content"].lower()
    assert not reply["actions"]


def test_website_commands_stay_local_and_do_not_return_clickable_links(app, client, monkeypatch):
    from jarvis.services import winctl

    opened = []
    monkeypatch.setattr(winctl, "open_url", lambda *args: opened.append(args))
    login(client, "root")
    remote = {"environ_overrides": {"REMOTE_ADDR": "10.1.2.3"}}
    reply = client.post("/api/chat", json={"message": "open YouTube"}, **remote).get_json()["reply"]

    assert not opened
    assert "only works when Jarvis is opened on the computer" in reply["content"]
    assert not reply["actions"]


def test_automation_requires_local_and_confirmation(app, client):
    login(client, "root")
    remote = {"environ_overrides": {"REMOTE_ADDR": "10.1.2.3"}}
    r = client.post("/api/chat", json={"message": "lock my computer"}, **remote).get_json()
    assert "only works when Jarvis is opened on the computer" in r["reply"]["content"]
    r = client.post("/api/chat", json={"message": "lock my computer"}).get_json()
    assert r["reply"]["card"]["type"] == "confirm"  # sensitive action waits for confirmation
    r = client.post("/api/chat", json={"message": "no", "conversation_id": r["conversation_id"]}).get_json()
    assert "Cancelled" in r["reply"]["content"]


def test_unknown_app_is_not_executed(app, client):
    login(client, "root")
    r = client.post("/api/chat", json={"message": "open rm -rf /"}).get_json()
    assert "approved list" in r["reply"]["content"]


def test_document_upload_and_qa(alice):
    data = {"file": (io.BytesIO(b"The launch date is 12 March. The team has six engineers. Budget is approved."), "plan.txt")}
    d = alice.post("/api/documents", data=data, content_type="multipart/form-data").get_json()
    assert "12 March" in alice.post(f"/api/documents/{d['id']}/ask", json={"question": "When is the launch date?"}).get_json()["answer"]
    bad = alice.post("/api/documents", data={"file": (io.BytesIO(b"MZ"), "evil.exe")}, content_type="multipart/form-data")
    assert bad.status_code == 400


def test_settings_validation(alice):
    assert alice.put("/api/settings", json={"voice_rate": 9}).status_code == 400
    assert alice.put("/api/settings", json={"theme": "light", "voice_rate": 1.2}).get_json()["theme"] == "light"


def test_admin_access(app, client):
    login(client, "alice")
    assert client.get("/admin/").status_code == 403
    admin = app.test_client()
    login(admin, "root")
    for path in ("/admin/", "/admin/users", "/admin/settings", "/admin/analytics", "/admin/datasets", "/admin/commands", "/admin/audit"):
        assert admin.get(path).status_code == 200, path
    assert admin.post("/admin/commands", data={"name": "echo test", "argv": "echo hello"}).status_code == 302


# ---------------------------------------------------------------- real-time upgrade (OpenAI agent, confirmations, voice endpoints)
def _script_model(monkeypatch, script):
    from jarvis.services import llm
    it = iter(script)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "chat_tools", lambda m, s, t=None, max_tokens=900: next(it))


def _call(name, **args):
    import json
    return {"tool_calls": [{"id": name, "function": {"name": name, "arguments": json.dumps(args)}}]}


def test_hinglish_command_runs_real_tool_and_replies_in_hinglish(app, client, monkeypatch):
    from jarvis.services import winctl
    opened = []
    monkeypatch.setattr(winctl, "resolve_location", lambda *a, **k: {"path": "D:\\Python", "type": "folder", "candidates": []})
    monkeypatch.setattr(winctl, "explorer_open", lambda p: opened.append(p) or {"ok": True, "verified": True, "message": "Explorer opened (window confirmed)."})
    _script_model(monkeypatch, [_call("open_location", drive="D", name="Python", kind="folder"), {"content": "D drive ka Python folder khul gaya hai."}])
    login(client, "root")
    r = client.post("/api/chat", json={"message": "File Manager open karke D drive mein Python folder kholo"}).get_json()["reply"]
    assert opened == ["D:\\Python"] and r["intent"] == "open_location" and r["lang"] == "hinglish" and r["speech_lang"] == "en-IN"


def test_sensitive_tool_waits_for_confirmation_then_reports_result(app, client, monkeypatch):
    from jarvis.services import automation
    ran = []
    monkeypatch.setattr(automation, "run_action", lambda a, p: ran.append(a) or (True, "Locking your screen."))
    _script_model(monkeypatch, [_call("system_control", action="lock"), {"content": "Computer lock karun? Confirm kijiye."},
                                {"content": "Screen lock ho gayi hai."}])
    login(client, "root")
    r = client.post("/api/chat", json={"message": "computer lock kar do"}).get_json()
    assert r["reply"]["card"]["type"] == "confirm" and not ran                      # nothing happened yet
    done = client.post("/api/confirm", json={"token": r["reply"]["card"]["token"], "approve": True, "conversation_id": r["conversation_id"]}).get_json()
    assert ran == ["lock"] and done["reply"]["content"] == "Screen lock ho gayi hai."


def test_declining_a_confirmation_does_nothing(app, client, monkeypatch):
    from jarvis.services import automation
    ran = []
    monkeypatch.setattr(automation, "run_action", lambda a, p: ran.append(a) or (True, "x"))
    _script_model(monkeypatch, [_call("system_control", action="shutdown"), {"content": "Shutdown karun?"}, {"content": "Theek hai, kuch nahi kiya."}])
    login(client, "root")
    r = client.post("/api/chat", json={"message": "shutdown"}).get_json()
    out = client.post("/api/confirm", json={"token": r["reply"]["card"]["token"], "approve": False, "conversation_id": r["conversation_id"]}).get_json()
    assert not ran and "nahi" in out["reply"]["content"]


def test_duplicate_client_message_is_answered_once(alice):
    body = {"message": "what is 2 plus 2", "client_msg_id": "abc-123"}
    first = alice.post("/api/chat", json=body).get_json()
    second = alice.post("/api/chat", json={**body, "conversation_id": first["conversation_id"]}).get_json()
    assert second.get("duplicate") and second["reply"]["id"] == first["reply"]["id"]
    assert len(alice.get(f"/api/conversations/{first['conversation_id']}/messages").get_json()["items"]) == 2


def test_openai_voice_endpoints(alice, monkeypatch):
    from jarvis.services import llm
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "transcribe", lambda *a, **k: "नमस्ते जार्विस")
    monkeypatch.setattr(llm, "synthesize", lambda *a, **k: b"ID3fake")
    r = alice.post("/api/voice/transcribe", data={"audio": (io.BytesIO(b"RIFF" + b"0" * 70000), "s.wav")}, content_type="multipart/form-data").get_json()
    assert r["text"] == "नमस्ते जार्विस" and r["lang"] == "hi"
    tts = alice.post("/api/voice/tts", json={"text": "Hello"})
    assert tts.mimetype == "audio/mpeg" and tts.data == b"ID3fake"


def test_voice_endpoints_need_a_key(alice):
    assert alice.post("/api/voice/tts", json={"text": "hi"}).status_code == 501
