
"""Executes the agent's tool calls against the real computer, browser and database.
Every function returns {'ok': True|False|None, 'message': ..., ...}; ok=None means 'awaiting confirmation'."""
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..models import AuditLog, CalendarEvent, Document, Memory, Note, Reminder, Task
from . import automation, browser, documents, skills, winctl

HINTS = {"notepad": ["notepad"], "calculator": ["calculator"], "paint": ["paint"], "task manager": ["task manager"],
         "chrome": ["chrome"], "edge": ["edge"], "firefox": ["firefox"], "vs code": ["visual studio code"],
         "word": ["word"], "excel": ["excel"], "powerpoint": ["powerpoint"], "spotify": ["spotify"], "settings": ["settings"]}


def _denied(ctx):
    ok, why = automation.check_permission(ctx.user, ctx.is_local)
    return None if ok else {"ok": False, "status": "denied", "message": why}


def _await(ctx, tool, args, summary):
    p = automation.create_pending(ctx.user.id, "tool", {"tool": tool, "args": args}, summary)
    ctx.pending_token, ctx.pending_label = p.token, summary
    return {"ok": None, "status": "awaiting_confirmation", "summary": summary,
            "message": "The user must confirm this first. Ask them briefly and wait."}


def _dt(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "")[:19])
    except ValueError:
        return None


def _audit(ctx, name, args, res):
    AuditLog.add(ctx.user.id, "tool:" + name, str(args)[:200], bool(res.get("ok")))
    return res


# ------------------------------------------------------------------ Windows
def open_application(ctx, a, confirmed):
    if (d := _denied(ctx)):
        return d
    name = str(a.get("name", "")).strip()
    key = automation.resolve_app(name)
    if key:
        if key in ("chrome", "edge", "firefox"):
            return _audit(ctx, "open_application", a, _launch_browser(key))
        argv = automation.APPS[key][1].get(automation.PLATFORM)
        if not argv:
            return {"ok": False, "message": f"{key} is not supported on this operating system."}
        if key == "file explorer":
            return _audit(ctx, "open_application", a, winctl.explorer_open(str(Path.home())))
        return _audit(ctx, "open_application", a, winctl.launch(argv, HINTS.get(key, [key]), key))
    lnk, near = winctl.find_start_menu_app(name)
    if lnk:
        return _audit(ctx, "open_application", a, winctl.launch_shortcut(lnk, lnk.stem))
    hint = f" Did you mean: {', '.join(near)}?" if near else ""
    return {"ok": False, "message": f"I could not find an installed app called '{name}' (checked the built-in list and the Start Menu).{hint}"}


def _launch_browser(key):
    exe, hint = winctl.BROWSERS[key]
    path = winctl._app_path(exe)
    if not path:
        return {"ok": False, "message": f"{hint} was not found on this computer."}
    return winctl.launch([path], [hint], hint)


def _allowed_path(path):
    if current_app.config.get("ALLOW_ALL_DRIVES", True):
        return True
    p = Path(path).resolve()
    return any(p == r or r in p.parents for r in automation.allowed_roots())


def open_location(ctx, a, confirmed):
    if (d := _denied(ctx)):
        return d
    extra = [str(r) for r in automation.allowed_roots()]
    r = winctl.resolve_location(a.get("drive"), a.get("path"), a.get("name"), a.get("kind") or "any",
                                allow_all=current_app.config.get("ALLOW_ALL_DRIVES", True), extra_roots=extra)
    if "error" in r:
        return _audit(ctx, "open_location", a, {"ok": False, "message": r["error"]})
    if not _allowed_path(r["path"]):
        return {"ok": False, "message": "That location is outside the folders Jarvis is allowed to open."}
    if r["type"] == "file":
        if Path(r["path"]).suffix.lower() not in winctl.SAFE_EXT:
            return {"ok": False, "message": "I only open documents, images, media and code files, never programs."}
        if not confirmed:
            return _await(ctx, "open_location", {**a, "path": r["path"]}, f"Open the file {r['path']}")
        res = winctl.explorer_open(r["path"]) if a.get("kind") == "reveal" else _open_file(r["path"])
    else:
        res = winctl.explorer_open(r["path"])
    if r["candidates"]:
        res["other_matches"] = r["candidates"]
        res["message"] += " Other matches: " + "; ".join(r["candidates"][:3])
    return _audit(ctx, "open_location", a, res)


def _open_file(path):
    import os
    try:
        if winctl.IS_WIN:
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        return {"ok": False, "message": f"Could not open the file: {exc}"}
    stem = Path(path).stem.lower()
    hwnd, state = winctl.wait_window(lambda t, c: stem in t.lower(), set(), timeout=8) if winctl.IS_WIN else (None, None)
    if hwnd:
        winctl.bring_to_front(hwnd)
        return {"ok": True, "verified": True, "message": f"Opened {path} (window confirmed)."}
    return {"ok": True, "verified": False, "message": f"Asked Windows to open {path}, but I could not confirm its window."}


def find_paths(ctx, a, confirmed):
    if (d := _denied(ctx)):
        return d
    roots = winctl.fixed_roots(a.get("drive")) or winctl.fixed_roots()
    hits = winctl.search(a.get("name", ""), roots, kind=a.get("kind") or "any")
    return {"ok": bool(hits), "matches": hits, "message": f"Found {len(hits)} match(es)." if hits else "Nothing matched."}


def list_drives(ctx, a, confirmed):
    drives = winctl.list_drives()
    return {"ok": True, "drives": drives, "message": "Drives: " + ", ".join(f"{d['letter']} ({d['type']})" for d in drives)}


def list_open_windows(ctx, a, confirmed):
    if (d := _denied(ctx)):
        return d
    titles = [t for _, t, c in winctl.list_windows() if t != "Program Manager"][:30]
    return {"ok": True, "windows": titles, "message": f"{len(titles)} windows open."}


def take_screenshot(ctx, a, confirmed):
    if (d := _denied(ctx)):
        return d
    return _audit(ctx, "take_screenshot", a, winctl.screenshot())


def open_website(ctx, a, confirmed):
    url = str(a.get("url", "")).strip()
    if "." in url and not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    if (d := _denied(ctx)):
        return d
    result = winctl.open_url(url, a.get("browser") or "default")
    if not result.get("verified"):
        result["ok"] = False
    return _audit(ctx, "open_website", a, result)


def play_youtube(ctx, a, confirmed):
    from urllib.parse import quote_plus
    q = str(a.get("query", "")).strip()
    results = "https://www.youtube.com/results?search_query=" + quote_plus(q)
    vid, title = None, None
    try:
        html = skills.http_get(results).text
        m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".{0,900}?"title":\{"runs":\[\{"text":"(.+?)"\}', html, re.S) or re.search(r'"videoId":"([\w-]{11})"', html)
        if m:
            vid, title = m.group(1), (m.group(2) if m.lastindex and m.lastindex > 1 else None)
    except skills.SkillError:
        pass
    url = f"https://www.youtube.com/watch?v={vid}" if vid else results
    res = open_website(ctx, {"url": url, "browser": "chrome"}, False)
    if res.get("ok"):
        res["message"] = (f"Opened the YouTube video '{title}'. " if vid and title else "Opened the top YouTube result. " if vid else "Could not pick a single video, opened the YouTube search results. ") + res.get("message", "")
        res["played"] = bool(vid)
    return res


def system_control(ctx, a, confirmed):
    if (d := _denied(ctx)):
        return d
    act = a.get("action")
    if act in ("lock", "shutdown", "restart") and not confirmed:
        return _await(ctx, "system_control", a, {"lock": "Lock the computer", "shutdown": "Shut down the computer in 30 seconds", "restart": "Restart the computer in 30 seconds"}[act])
    if act in ("volume_up", "volume_down", "mute"):
        ok, msg = automation.volume({"volume_up": "up", "volume_down": "down", "mute": "mute"}[act])
    elif act in ("lock", "shutdown", "restart"):
        ok, msg = automation.run_action(act, {})
    elif act == "cancel_shutdown":
        ok, msg = automation.run_action("cancel", {})
    else:
        return {"ok": False, "message": "Unknown action."}
    return _audit(ctx, "system_control", a, {"ok": ok, "verified": False, "message": msg})


def run_authorized_command(ctx, a, confirmed):
    if (d := _denied(ctx)):
        return d
    if not confirmed:
        return _await(ctx, "run_authorized_command", a, f"Run the authorized command '{a.get('name')}'")
    ok, out = automation.run_authorized(str(a.get("name", "")))
    return _audit(ctx, "run_authorized_command", a, {"ok": ok, "output": out, "message": out[:300]})


# ------------------------------------------------------------------ browser
def _browser_guard(ctx):
    if (d := _denied(ctx)):
        return d
    if not browser.available():
        return {"ok": False, "message": "Playwright is not installed. Run: pip install playwright   then: playwright install chromium"}
    return None


def _b(fn_name):
    def run(ctx, a, confirmed):
        if (g := _browser_guard(ctx)):
            return g
        fn = getattr(browser, fn_name)
        if fn_name == "open_url":
            res = fn(a.get("target", ""))
        elif fn_name == "click":
            res = fn(a.get("element_id"), confirmed)
            if res.get("needs_confirmation"):
                return _await(ctx, "browser_click", a, "Browser: " + res["describe"])
        elif fn_name == "press":
            res = fn(a.get("key", ""), confirmed)
            if res.get("needs_confirmation"):
                return _await(ctx, "browser_press", a, "Browser: " + res["describe"])
        elif fn_name == "fill":
            res = fn(a.get("element_id"), str(a.get("text", "")))
        elif fn_name == "select":
            res = fn(a.get("element_id"), str(a.get("value", "")))
        elif fn_name == "scroll":
            res = fn(a.get("direction", "down"))
        elif fn_name == "wait":
            res = fn(a.get("seconds", 1))
        else:
            res = fn()
        return _audit(ctx, "browser_" + fn_name, {k: v for k, v in a.items() if k != "text"}, res)
    return run


def browser_login(ctx, a, confirmed):
    if (g := _browser_guard(ctx)):
        return g
    site = str(a.get("site", ""))
    if not confirmed:
        cfg = browser.site_config(site)
        if not (cfg["url"] and cfg["user"] and cfg["password"]):
            return {"ok": False, "message": f"No login is configured for '{site}'. Add SITE_{site.upper()}_URL, SITE_{site.upper()}_USER and SITE_{site.upper()}_PASS to .env."}
        return _await(ctx, "browser_login", a, f"Log in to {site} ({cfg['url']}) with the saved credentials")
    return _audit(ctx, "browser_login", a, browser.login(site))


# ------------------------------------------------------------------ productivity and information
def add_task(ctx, a, confirmed):
    title = str(a.get("title", "")).strip()[:200]
    if not title:
        return {"ok": False, "message": "A task needs a title."}
    t = Task(user_id=ctx.user.id, title=title, priority=a.get("priority") if a.get("priority") in ("low", "medium", "high") else "medium", due_date=_dt(a.get("due")) if a.get("due") else None)
    db.session.add(t)
    db.session.commit()
    return {"ok": True, "task_id": t.id, "message": f"Task #{t.id} added: {t.title}."}


def list_tasks(ctx, a, confirmed):
    q = Task.query.filter_by(user_id=ctx.user.id)
    st = a.get("status") or "open"
    rows = (q if st == "all" else q.filter_by(status=st)).order_by(Task.id).limit(25).all()
    return {"ok": True, "tasks": [t.to_dict() for t in rows], "message": f"{len(rows)} {st} task(s)."}


def complete_task(ctx, a, confirmed):
    q = Task.query.filter_by(user_id=ctx.user.id, status="open")
    t = q.filter_by(id=a["task_id"]).first() if a.get("task_id") else None
    if not t and a.get("title"):
        t = next((x for x in q.all() if a["title"].lower() in x.title.lower()), None)
    if not t:
        return {"ok": False, "message": "I could not find that open task."}
    t.status, t.completed_at = "done", datetime.utcnow()
    db.session.commit()
    return {"ok": True, "message": f"Marked '{t.title}' as done."}


def add_note(ctx, a, confirmed):
    content = str(a.get("content", "")).strip()
    if not content:
        return {"ok": False, "message": "The note is empty."}
    n = Note(user_id=ctx.user.id, title=str(a.get("title") or content[:40])[:120], content=content)
    db.session.add(n)
    db.session.commit()
    return {"ok": True, "message": "Note saved."}


def set_reminder(ctx, a, confirmed):
    when = _dt(a.get("when"))
    if not when:
        return {"ok": False, "message": "I need the time as an ISO local datetime."}
    if when <= datetime.now():
        return {"ok": False, "message": "That time is already in the past."}
    r = Reminder(user_id=ctx.user.id, title=str(a.get("title", "Reminder"))[:200], remind_at=when, kind="alarm" if a.get("kind") == "alarm" else "reminder")
    db.session.add(r)
    db.session.commit()
    return {"ok": True, "message": f"{r.kind.capitalize()} '{r.title}' set for {when:%A %d %B %H:%M}."}


def add_calendar_event(ctx, a, confirmed):
    start = _dt(a.get("start"))
    if not start:
        return {"ok": False, "message": "I need the start time as an ISO local datetime."}
    ev = CalendarEvent(user_id=ctx.user.id, title=str(a.get("title", "Event"))[:200], start=start, end=start + timedelta(hours=1), location=str(a.get("location", ""))[:200])
    db.session.add(ev)
    db.session.commit()
    return {"ok": True, "message": f"Event '{ev.title}' added for {start:%A %d %B %H:%M}."}


def list_events(ctx, a, confirmed):
    now = datetime.now()
    rows = CalendarEvent.query.filter(CalendarEvent.user_id == ctx.user.id, CalendarEvent.start >= now.replace(hour=0, minute=0),
                                      CalendarEvent.start < now + timedelta(days=int(a.get("days") or 7))).order_by(CalendarEvent.start).limit(20).all()
    return {"ok": True, "events": [e.to_dict() for e in rows], "message": f"{len(rows)} event(s)."}


def remember_fact(ctx, a, confirmed):
    key, val = str(a.get("key", "")).strip().lower()[:60], str(a.get("value", "")).strip()[:300]
    if not key or not val:
        return {"ok": False, "message": "Need both a key and a value."}
    row = Memory.query.filter_by(user_id=ctx.user.id, key=key).first()
    if row:
        row.value = val
    else:
        db.session.add(Memory(user_id=ctx.user.id, key=key, value=val))
    db.session.commit()
    ctx.memory[key] = val
    return {"ok": True, "message": f"Remembered {key}: {val}."}


def _safe(fn):
    def run(ctx, a, confirmed):
        try:
            return fn(ctx, a)
        except skills.SkillError as e:
            return {"ok": False, "message": str(e)}
    return run


get_weather = _safe(lambda ctx, a: {"ok": True, "weather": (w := skills.weather(a.get("city") or ctx.city)), "message": f"{w['city']}: {w['temp']} C, {w['desc']}."})
get_news = _safe(lambda ctx, a: {"ok": True, "headlines": [i["title"] for i in skills.news(a.get("topic"), None, 5)], "message": "Headlines fetched."})
wikipedia_lookup = _safe(lambda ctx, a: ({"ok": True, **w, "message": "Found it."} if (w := skills.wiki(a.get("query", ""))) else {"ok": False, "message": "Nothing found on Wikipedia."}))


def ask_document(ctx, a, confirmed):
    q = Document.query.filter_by(user_id=ctx.user.id).order_by(Document.id.desc())
    doc = next((d for d in q if a.get("filename") and a["filename"].lower() in d.filename.lower()), None) or q.first()
    if not doc:
        return {"ok": False, "message": "No uploaded documents yet."}
    r = documents.answer(a.get("question", ""), doc.text)
    return {"ok": True, "document": doc.filename, "answer": r["answer"], "passages": r["passages"][:2], "message": "Answered from the document."}


EXEC = {"open_application": open_application, "open_location": open_location, "find_paths": find_paths, "list_drives": list_drives,
        "list_open_windows": list_open_windows, "take_screenshot": take_screenshot, "open_website": open_website, "play_youtube": play_youtube,
        "system_control": system_control, "run_authorized_command": run_authorized_command,
        "browser_open": _b("open_url"), "browser_snapshot": _b("snapshot"), "browser_click": _b("click"), "browser_fill": _b("fill"),
        "browser_select": _b("select"), "browser_press": _b("press"), "browser_scroll": _b("scroll"), "browser_read_page": _b("read_page"),
        "browser_wait": _b("wait"), "browser_login": browser_login, "browser_screenshot": _b("screenshot"), "browser_close": _b("close"),
        "add_task": add_task, "list_tasks": list_tasks, "complete_task": complete_task, "add_note": add_note, "set_reminder": set_reminder,
        "add_calendar_event": add_calendar_event, "list_events": list_events, "remember_fact": remember_fact,
        "get_weather": get_weather, "get_news": get_news, "wikipedia_lookup": wikipedia_lookup, "ask_document": ask_document}


def execute(name, args, ctx, confirmed=False):
    fn = EXEC.get(name)
    if not fn:
        return {"ok": False, "message": f"Unknown tool {name}."}
    try:
        return fn(ctx, args or {}, confirmed)
    except Exception as exc:  # noqa: BLE001 - report the real failure to the model and user
        db.session.rollback()
        return {"ok": False, "message": f"{name} failed: {exc.__class__.__name__}: {str(exc)[:200]}"}
