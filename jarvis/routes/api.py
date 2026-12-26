
"""JSON API used by the single-page UI. Every endpoint requires a signed-in user and validates input."""
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, request
from flask_login import current_user
from werkzeug.utils import secure_filename

from ..extensions import db
from ..models import (CalendarEvent, Conversation, Document, Memory, Message, Note, Reminder, Task, UserSettings,
                      get_setting, iso)
from ..security import api_login_required, clean_text, is_local_request, rate_limit, validate_password
from ..services import assistant, automation, browser, documents, lang, llm, skills, voice

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.before_request
@api_login_required
def _guard():
    return None


def bad(msg, code=400):
    return jsonify(error=msg), code


def parse_dt(value, required=True):
    if not value:
        if required:
            raise ValueError("A date and time is required.")
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "")[:19])
    except ValueError as exc:
        raise ValueError("Invalid date/time format.") from exc


def own(model, ident):
    row = db.session.get(model, ident)
    if not row or row.user_id != current_user.id:
        return None
    return row


# ---------------------------------------------------------------- bootstrap / dashboard
@bp.get("/bootstrap")
def bootstrap():
    allowed, why = automation.check_permission(current_user, is_local_request())
    return jsonify(user={"username": current_user.username, "role": current_user.role},
                   settings=current_user.get_settings().to_dict(),
                   bot_name=get_setting("bot_name", "Friday"), ai_provider=llm.provider(),
                   voice={"python_tts": voice.tts_available(), "python_stt": voice.stt_available(), "local": is_local_request(),
                          "openai": llm.openai_available()},
                   agent=llm.openai_available() and get_setting("ai_enabled", "true") == "true",
                   playwright=browser.available(), windows=sys.platform.startswith("win"), sites=browser.configured_sites(),
                   automation={"allowed": allowed, "reason": why})


@bp.get("/dashboard")
def dashboard():
    uid, now = current_user.id, datetime.now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    mem = Memory.query.filter_by(user_id=uid, key="name").first()
    return jsonify(
        name=mem.value if mem else current_user.username,
        counts=dict(open_tasks=Task.query.filter_by(user_id=uid, status="open").count(),
                    notes=Note.query.filter_by(user_id=uid).count(),
                    events_today=CalendarEvent.query.filter(CalendarEvent.user_id == uid, CalendarEvent.start >= day, CalendarEvent.start < day + timedelta(days=1)).count(),
                    reminders=Reminder.query.filter_by(user_id=uid, status="pending").count(),
                    conversations=Conversation.query.filter_by(user_id=uid).count(),
                    documents=Document.query.filter_by(user_id=uid).count()),
        tasks=[t.to_dict() for t in Task.query.filter_by(user_id=uid, status="open").order_by(Task.due_date.is_(None), Task.due_date).limit(5)],
        events=[e.to_dict() for e in CalendarEvent.query.filter(CalendarEvent.user_id == uid, CalendarEvent.start >= now).order_by(CalendarEvent.start).limit(5)],
        reminders=[r.to_dict() for r in Reminder.query.filter_by(user_id=uid, status="pending").order_by(Reminder.remind_at).limit(5)],
        city=current_user.get_settings().city)


@bp.get("/weather")
def weather():
    city = clean_text(request.args.get("city"), 80) or current_user.get_settings().city
    try:
        return jsonify(skills.weather(city))
    except skills.SkillError as e:
        return bad(str(e), 502)


@bp.get("/news")
def news():
    topic = clean_text(request.args.get("topic"), 80) or None
    try:
        return jsonify(items=skills.news(topic, get_setting("news_feed")))
    except skills.SkillError as e:
        return bad(str(e), 502)


# ---------------------------------------------------------------- chat
_chat_locks, _chat_seen, _guard_lock = {}, {}, threading.Lock()


def _user_lock(uid):
    with _guard_lock:
        return _chat_locks.setdefault(uid, threading.Lock())


@bp.post("/chat")
@rate_limit(60, 60)
def chat():
    data = request.get_json(silent=True) or {}
    text = clean_text(data.get("message"), 2000)
    if not text:
        return bad("Message is empty.")
    cid = data.get("conversation_id")
    cid = int(cid) if isinstance(cid, (int, str)) and str(cid).isdigit() else None
    mid = clean_text(data.get("client_msg_id"), 64)
    uid = current_user.id
    with _user_lock(uid):  # one message at a time per user; a repeated client_msg_id returns the first answer
        now = time.time()
        for k in [k for k, (t, _) in _chat_seen.items() if now - t > 180]:
            _chat_seen.pop(k, None)
        if mid and (uid, mid) in _chat_seen:
            return jsonify({**_chat_seen[(uid, mid)][1], "duplicate": True})
        out = assistant.process(current_user, cid, text, is_local_request())
        if mid:
            _chat_seen[(uid, mid)] = (now, out)
        return jsonify(out)


@bp.post("/confirm")
def confirm():
    data = request.get_json(silent=True) or {}
    cid = data.get("conversation_id")
    with _user_lock(current_user.id):
        out = assistant.confirm(current_user, int(cid) if str(cid).isdigit() else None, data.get("token", ""),
                                bool(data.get("approve")), is_local_request())
    return jsonify(out) if out else bad("That confirmation expired. Please ask again.", 410)


@bp.get("/conversations")
def conversations():
    rows = Conversation.query.filter_by(user_id=current_user.id).order_by(Conversation.updated_at.desc()).limit(200).all()
    return jsonify(items=[c.to_dict() for c in rows])


@bp.get("/conversations/<int:cid>/messages")
def conv_messages(cid):
    c = own(Conversation, cid)
    return jsonify(items=[m.to_dict() for m in c.messages]) if c else bad("Not found.", 404)


@bp.delete("/conversations/<int:cid>")
def conv_delete(cid):
    c = own(Conversation, cid)
    if not c:
        return bad("Not found.", 404)
    db.session.delete(c)
    db.session.commit()
    return jsonify(ok=True)


@bp.delete("/conversations")
def conv_clear():
    for c in Conversation.query.filter_by(user_id=current_user.id).all():
        db.session.delete(c)
    db.session.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- tasks
def _task_fields(t, d, creating=False):
    if creating or "title" in d:
        title = clean_text(d.get("title"), 200)
        if not title:
            raise ValueError("Title is required.")
        t.title = title
    if "description" in d:
        t.description = clean_text(d.get("description"), 2000)
    if "priority" in d:
        if d["priority"] not in ("low", "medium", "high"):
            raise ValueError("Invalid priority.")
        t.priority = d["priority"]
    if "due_date" in d:
        t.due_date = parse_dt(d["due_date"], required=False)
    if "status" in d:
        if d["status"] not in ("open", "done"):
            raise ValueError("Invalid status.")
        t.status = d["status"]
        t.completed_at = datetime.utcnow() if d["status"] == "done" else None


@bp.route("/tasks", methods=["GET", "POST"])
def tasks():
    if request.method == "POST":
        t = Task(user_id=current_user.id)
        try:
            _task_fields(t, request.get_json(silent=True) or {}, True)
        except ValueError as e:
            return bad(str(e))
        db.session.add(t)
        db.session.commit()
        return jsonify(t.to_dict()), 201
    q = Task.query.filter_by(user_id=current_user.id)
    st = request.args.get("status")
    if st in ("open", "done"):
        q = q.filter_by(status=st)
    return jsonify(items=[t.to_dict() for t in q.order_by(Task.status.desc(), Task.due_date.is_(None), Task.due_date, Task.id.desc())])


@bp.route("/tasks/<int:tid>", methods=["PATCH", "DELETE"])
def task_item(tid):
    t = own(Task, tid)
    if not t:
        return bad("Not found.", 404)
    if request.method == "DELETE":
        db.session.delete(t)
    else:
        try:
            _task_fields(t, request.get_json(silent=True) or {})
        except ValueError as e:
            return bad(str(e))
    db.session.commit()
    return jsonify(t.to_dict() if request.method == "PATCH" else {"ok": True})


# ---------------------------------------------------------------- notes
@bp.route("/notes", methods=["GET", "POST"])
def notes():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        content = clean_text(d.get("content"), 10000)
        if not content:
            return bad("Note content is required.")
        n = Note(user_id=current_user.id, title=clean_text(d.get("title"), 120), content=content, pinned=bool(d.get("pinned")))
        db.session.add(n)
        db.session.commit()
        return jsonify(n.to_dict()), 201
    rows = Note.query.filter_by(user_id=current_user.id).order_by(Note.pinned.desc(), Note.updated_at.desc()).all()
    return jsonify(items=[n.to_dict() for n in rows])


@bp.route("/notes/<int:nid>", methods=["PATCH", "DELETE"])
def note_item(nid):
    n = own(Note, nid)
    if not n:
        return bad("Not found.", 404)
    if request.method == "DELETE":
        db.session.delete(n)
        db.session.commit()
        return jsonify(ok=True)
    d = request.get_json(silent=True) or {}
    if "content" in d:
        c = clean_text(d["content"], 10000)
        if not c:
            return bad("Note content is required.")
        n.content = c
    if "title" in d:
        n.title = clean_text(d["title"], 120)
    if "pinned" in d:
        n.pinned = bool(d["pinned"])
    db.session.commit()
    return jsonify(n.to_dict())


# ---------------------------------------------------------------- calendar events
@bp.route("/events", methods=["GET", "POST"])
def events():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        title = clean_text(d.get("title"), 200)
        if not title:
            return bad("Title is required.")
        try:
            start, end = parse_dt(d.get("start")), parse_dt(d.get("end"), required=False)
        except ValueError as e:
            return bad(str(e))
        if end and end < start:
            return bad("End must be after start.")
        ev = CalendarEvent(user_id=current_user.id, title=title, description=clean_text(d.get("description"), 1000),
                           location=clean_text(d.get("location"), 200), start=start, end=end or start + timedelta(hours=1))
        db.session.add(ev)
        db.session.commit()
        return jsonify(ev.to_dict()), 201
    q = CalendarEvent.query.filter_by(user_id=current_user.id)
    try:
        if request.args.get("start"):
            q = q.filter(CalendarEvent.start >= parse_dt(request.args["start"]))
        if request.args.get("end"):
            q = q.filter(CalendarEvent.start < parse_dt(request.args["end"]))
    except ValueError as e:
        return bad(str(e))
    return jsonify(items=[e.to_dict() for e in q.order_by(CalendarEvent.start)])


@bp.delete("/events/<int:eid>")
def event_delete(eid):
    e = own(CalendarEvent, eid)
    if not e:
        return bad("Not found.", 404)
    db.session.delete(e)
    db.session.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- reminders & alarms
@bp.route("/reminders", methods=["GET", "POST"])
def reminders():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        title = clean_text(d.get("title"), 200) or "Reminder"
        kind = d.get("kind", "reminder")
        if kind not in ("reminder", "alarm"):
            return bad("Invalid kind.")
        try:
            when = parse_dt(d.get("remind_at"))
        except ValueError as e:
            return bad(str(e))
        r = Reminder(user_id=current_user.id, title=title, remind_at=when, kind=kind)
        db.session.add(r)
        db.session.commit()
        return jsonify(r.to_dict()), 201
    rows = Reminder.query.filter_by(user_id=current_user.id).order_by(Reminder.remind_at.desc()).limit(100).all()
    return jsonify(items=[r.to_dict() for r in rows])


@bp.get("/reminders/due")
def reminders_due():
    rows = Reminder.query.filter(Reminder.user_id == current_user.id, Reminder.status == "pending", Reminder.remind_at <= datetime.now()).all()
    out = [r.to_dict() for r in rows]
    for r in rows:
        r.status = "fired"
    db.session.commit()
    return jsonify(items=out)


@bp.post("/reminders/<int:rid>/snooze")
def reminder_snooze(rid):
    r = own(Reminder, rid)
    if not r:
        return bad("Not found.", 404)
    minutes = min(max(int((request.get_json(silent=True) or {}).get("minutes", 5)), 1), 120)
    r.remind_at, r.status = datetime.now() + timedelta(minutes=minutes), "pending"
    db.session.commit()
    return jsonify(r.to_dict())


@bp.delete("/reminders/<int:rid>")
def reminder_delete(rid):
    r = own(Reminder, rid)
    if not r:
        return bad("Not found.", 404)
    db.session.delete(r)
    db.session.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- settings / memory / account
@bp.route("/settings", methods=["GET", "PUT"])
def settings():
    s = current_user.get_settings()
    if request.method == "GET":
        return jsonify(s.to_dict())
    d = request.get_json(silent=True) or {}
    try:
        if "theme" in d:
            assert d["theme"] in ("dark", "light"); s.theme = d["theme"]
        if "voice_engine" in d:
            assert d["voice_engine"] in ("openai", "browser", "python"); s.voice_engine = d["voice_engine"]
        if "voice_name" in d:
            s.voice_name = clean_text(d["voice_name"], 200)
        for k, lo, hi in (("voice_rate", 0.5, 2.0), ("voice_pitch", 0.0, 2.0), ("voice_volume", 0.0, 1.0)):
            if k in d:
                v = float(d[k]); assert lo <= v <= hi; setattr(s, k, v)
        if "language" in d:
            assert re.fullmatch(r"[a-z]{2}-[A-Z]{2}", d["language"]); s.language = d["language"]
        if "city" in d:
            s.city = clean_text(d["city"], 80)
        for k in ("auto_speak", "continuous"):
            if k in d:
                setattr(s, k, bool(d[k]))
        if "wake_word" in d:
            w = clean_text(d["wake_word"], 20).lower()
            assert w == "" or re.fullmatch(r"[a-z0-9 \u0900-\u097F]{2,20}", w); s.wake_word = w
    except (AssertionError, ValueError, TypeError):
        db.session.rollback()
        return bad("One of the settings has an invalid value.")
    db.session.commit()
    return jsonify(s.to_dict())


@bp.get("/memory")
def memory_list():
    return jsonify(items=[m.to_dict() for m in Memory.query.filter_by(user_id=current_user.id).order_by(Memory.key)])


@bp.delete("/memory/<int:mid>")
def memory_delete(mid):
    m = own(Memory, mid)
    if not m:
        return bad("Not found.", 404)
    db.session.delete(m)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/account/password")
def change_password():
    d = request.get_json(silent=True) or {}
    if not current_user.check_password(d.get("current", "")):
        return bad("Current password is incorrect.")
    err = validate_password(d.get("new", ""))
    if err:
        return bad(err)
    current_user.set_password(d["new"])
    db.session.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- documents & vision
@bp.route("/documents", methods=["GET", "POST"])
@rate_limit(30, 60)
def docs():
    if request.method == "GET":
        rows = Document.query.filter_by(user_id=current_user.id).order_by(Document.id.desc()).all()
        return jsonify(items=[d.to_dict() for d in rows])
    f = request.files.get("file")
    if not f or not f.filename:
        return bad("Choose a file to upload.")
    name = secure_filename(f.filename) or "document"
    ext = Path(name).suffix.lower()
    if ext not in documents.DOC_EXT:
        return bad("Unsupported file type. Allowed: " + ", ".join(sorted(documents.DOC_EXT)))
    stored = uuid.uuid4().hex + ext
    path = Path(current_app.config["UPLOAD_FOLDER"]) / stored
    f.save(path)
    try:
        text = documents.extract_text(path, ext)
    except Exception as exc:
        path.unlink(missing_ok=True)
        return bad(str(exc) if isinstance(exc, ValueError) else "I couldn't read that file.")
    d = Document(user_id=current_user.id, filename=name[:200], stored_name=stored, text=text, char_count=len(text))
    db.session.add(d)
    db.session.commit()
    return jsonify(d.to_dict()), 201


@bp.delete("/documents/<int:did>")
def doc_delete(did):
    d = own(Document, did)
    if not d:
        return bad("Not found.", 404)
    (Path(current_app.config["UPLOAD_FOLDER"]) / d.stored_name).unlink(missing_ok=True)
    db.session.delete(d)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/documents/<int:did>/summarize")
@rate_limit(20, 60)
def doc_summarize(did):
    d = own(Document, did)
    return jsonify(documents.summarize(d.text)) if d else bad("Not found.", 404)


@bp.post("/documents/<int:did>/ask")
@rate_limit(30, 60)
def doc_ask(did):
    d = own(Document, did)
    q = clean_text((request.get_json(silent=True) or {}).get("question"), 500)
    if not d:
        return bad("Not found.", 404)
    if not q:
        return bad("Ask a question first.")
    return jsonify(documents.answer(q, d.text))


@bp.post("/vision/analyze")
@rate_limit(10, 60)
def vision():
    f = request.files.get("image")
    if not f or not f.filename:
        return bad("Choose an image.")
    ext = Path(f.filename).suffix.lower()
    if ext not in documents.IMG_EXT:
        return bad("Supported images: png, jpg, jpeg, gif, webp.")
    data = f.read(8 * 1024 * 1024 + 1)
    if len(data) > 8 * 1024 * 1024:
        return bad("Image is larger than 8 MB.")
    try:
        return jsonify(documents.analyze_image(data, documents.IMG_EXT[ext], clean_text(request.form.get("question"), 400)))
    except Exception:
        return bad("That file isn't a valid image.")


# ---------------------------------------------------------------- server-side voice (local machine only)
def _local_only():
    return None if is_local_request() else bad("Server-side voice only works on the machine running Jarvis.", 403)


@bp.get("/voice/voices")
def voice_voices():
    if _local_only():
        return _local_only()
    if not voice.tts_available():
        return bad("pyttsx3 is not installed.", 501)
    try:
        return jsonify(items=voice.list_voices())
    except Exception:
        return bad("No text-to-speech engine is available.", 501)


@bp.post("/voice/speak")
@rate_limit(40, 60)
def voice_speak():
    if _local_only():
        return _local_only()
    if not voice.tts_available():
        return bad("pyttsx3 is not installed.", 501)
    s = current_user.get_settings()
    text = clean_text((request.get_json(silent=True) or {}).get("text"), 1500)
    voice.speak(text, s.voice_rate, s.voice_volume, s.voice_name or None)
    return jsonify(ok=True)


@bp.post("/voice/listen")
@rate_limit(20, 60)
def voice_listen():
    if _local_only():
        return _local_only()
    text, err = voice.listen(current_user.get_settings().language)
    return jsonify(text=text) if text else bad(err or "Nothing recognised.", 422)


# ---------------------------------------------------------------- OpenAI speech (works from any browser)
_HALLUCINATIONS = re.compile(r"^(thank you\.?|thanks for watching\.?|you\.?|bye\.?|\.+|ok\.?)$", re.I)


@bp.post("/voice/transcribe")
@rate_limit(90, 60)
def voice_transcribe():
    if not llm.openai_available():
        return bad("OPENAI_API_KEY is not set, so OpenAI speech recognition is unavailable.", 501)
    f = request.files.get("audio")
    data = f.read(12 * 1024 * 1024 + 1) if f else b""
    if not data or len(data) > 12 * 1024 * 1024:
        return bad("Send an audio recording under 12 MB.")
    text = llm.transcribe(data, f.filename or "speech.wav", f.mimetype or "audio/wav")
    if text is None:
        return bad("Speech recognition failed: " + (llm.last_error or "unknown error"), 502)
    if _HALLUCINATIONS.match(text.strip()) and len(data) < 60000:  # silence/noise artefacts
        text = ""
    return jsonify(text=text, lang=lang.detect(text) if text else None)


@bp.post("/voice/tts")
@rate_limit(60, 60)
def voice_tts():
    if not llm.openai_available():
        return bad("OPENAI_API_KEY is not set, so OpenAI voices are unavailable.", 501)
    d = request.get_json(silent=True) or {}
    text = clean_text(d.get("text"), 3000)
    if not text:
        return bad("Nothing to speak.")
    voice_name = d.get("voice") if d.get("voice") in ("alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer") else "alloy"
    audio = llm.synthesize(text, voice_name, lang.tts_instructions(lang.detect(text)))
    if not audio:
        return bad("Speech synthesis failed: " + (llm.last_error or "unknown error"), 502)
    return Response(audio, mimetype="audio/mpeg", headers={"Cache-Control": "no-store"})
