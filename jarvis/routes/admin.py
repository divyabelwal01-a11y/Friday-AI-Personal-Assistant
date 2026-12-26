
"""Custom admin dashboard: users, chatbot settings, analytics, datasets, authorized commands, audit log."""
import json
import re
import shlex
from collections import Counter
from datetime import datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..models import (AppSetting, AuditLog, AuthorizedCommand, Conversation, Document, Message, Reminder, Task, User,
                      UserSettings, get_setting, set_setting)
from ..nlp.engine import METRICS_FILE, get_classifier, load_intents, save_intents
from ..security import EMAIL_RE, USERNAME_RE, admin_required, clean_text, validate_password
from ..services import assistant, llm

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
@admin_required
def _guard():
    return None


def back(endpoint):
    return redirect(url_for(endpoint))


@bp.route("/")
def overview():
    stats = dict(users=User.query.count(), conversations=Conversation.query.count(), messages=Message.query.count(),
                 tasks=Task.query.count(), reminders=Reminder.query.filter_by(status="pending").count(),
                 documents=Document.query.count())
    recent = Message.query.filter_by(role="user").order_by(Message.id.desc()).limit(8).all()
    return render_template("admin/overview.html", stats=stats, recent=recent, provider=llm.provider(), page="overview")


# ---------------------------------------------------------------- users
@bp.route("/users")
def users():
    return render_template("admin/users.html", users=User.query.order_by(User.id).all(), page="users")


@bp.post("/users/create")
def user_create():
    username, email, pw = clean_text(request.form.get("username"), 32), clean_text(request.form.get("email"), 120).lower(), request.form.get("password", "")
    role = "admin" if request.form.get("role") == "admin" else "user"
    err = (None if USERNAME_RE.match(username) else "Invalid username.") or (None if EMAIL_RE.match(email) else "Invalid email.") or validate_password(pw)
    if not err and (User.query.filter(db.func.lower(User.username) == username.lower()).first() or User.query.filter_by(email=email).first()):
        err = "Username or email already exists."
    if err:
        flash(err, "error")
    else:
        u = User(username=username, email=email, role=role, can_automate=bool(request.form.get("can_automate")))
        u.set_password(pw)
        u.settings = UserSettings(city=get_setting("default_city", "Mumbai"))
        db.session.add(u)
        db.session.commit()
        AuditLog.add(current_user.id, "admin_user_create", username)
        flash(f"User {username} created.", "ok")
    return back("admin.users")


@bp.post("/users/<int:uid>/update")
def user_update(uid):
    u = db.session.get(User, uid)
    if not u:
        flash("User not found.", "error")
        return back("admin.users")
    role = "admin" if request.form.get("role") == "admin" else "user"
    active = bool(request.form.get("active"))
    if u.id == current_user.id and (role != "admin" or not active):
        flash("You can't demote or deactivate your own account.", "error")
        return back("admin.users")
    u.role, u.is_active_user, u.can_automate = role, active, bool(request.form.get("can_automate")) or role == "admin"
    pw = request.form.get("password", "")
    if pw:
        err = validate_password(pw)
        if err:
            flash(err, "error")
            return back("admin.users")
        u.set_password(pw)
    db.session.commit()
    AuditLog.add(current_user.id, "admin_user_update", u.username)
    flash(f"Saved {u.username}.", "ok")
    return back("admin.users")


@bp.post("/users/<int:uid>/delete")
def user_delete(uid):
    u = db.session.get(User, uid)
    if not u or u.id == current_user.id:
        flash("You can't delete your own account.", "error")
        return back("admin.users")
    for model in (Message, Conversation, Task, Reminder, Document):
        model.query.filter_by(user_id=u.id).delete()
    from ..models import CalendarEvent, Memory, Note, PendingAction
    for model in (CalendarEvent, Memory, Note, PendingAction):
        model.query.filter_by(user_id=u.id).delete()
    db.session.delete(u)
    db.session.commit()
    AuditLog.add(current_user.id, "admin_user_delete", u.username)
    flash("User deleted.", "ok")
    return back("admin.users")


# ---------------------------------------------------------------- chatbot / system settings
@bp.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        f = request.form
        try:
            thr = float(f.get("confidence_threshold", "0.35"))
            turns = int(f.get("context_turns", "6"))
            assert 0.05 <= thr <= 0.95 and 1 <= turns <= 20
            feed = clean_text(f.get("news_feed"), 300)
            assert re.match(r"^https?://", feed)
        except (ValueError, AssertionError):
            flash("Check the values: threshold 0.05-0.95, context turns 1-20, news feed must be an http(s) URL.", "error")
            return back("admin.settings")
        set_setting("bot_name", clean_text(f.get("bot_name"), 30) or "Friday")
        set_setting("greeting", clean_text(f.get("greeting"), 200))
        set_setting("confidence_threshold", thr)
        set_setting("context_turns", turns)
        set_setting("news_feed", feed)
        set_setting("default_city", clean_text(f.get("default_city"), 60))
        for k in ("ai_enabled", "registration_open", "automation_enabled"):
            set_setting(k, "true" if f.get(k) else "false")
        db.session.commit()
        AuditLog.add(current_user.id, "admin_settings", "updated")
        flash("Settings saved.", "ok")
        return back("admin.settings")
    cfg = {k: get_setting(k) for k in ("bot_name", "greeting", "confidence_threshold", "context_turns", "news_feed", "default_city", "ai_enabled", "registration_open", "automation_enabled")}
    return render_template("admin/settings.html", cfg=cfg, provider=llm.provider(), llm_error=llm.last_error, page="settings")


# ---------------------------------------------------------------- analytics
@bp.route("/analytics")
def analytics():
    bots = Message.query.filter_by(role="assistant")
    total = bots.count()
    intents = Counter(i for (i,) in db.session.query(Message.intent).filter_by(role="assistant").all() if i)
    sources = Counter(s for (s,) in db.session.query(Message.source).filter_by(role="assistant").all() if s)
    avg = db.session.query(db.func.avg(Message.confidence)).filter(Message.role == "assistant", Message.source == "ml").scalar() or 0
    fallback_n = intents.get("fallback", 0)
    days = []
    for i in range(13, -1, -1):
        d0 = (datetime.utcnow() - timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0)
        days.append((d0.strftime("%d %b"), Message.query.filter(Message.role == "user", Message.created_at >= d0, Message.created_at < d0 + timedelta(days=1)).count()))
    unknown = []
    for m in Message.query.filter_by(role="assistant", intent="fallback").order_by(Message.id.desc()).limit(15):
        q = Message.query.filter(Message.conversation_id == m.conversation_id, Message.id < m.id, Message.role == "user").order_by(Message.id.desc()).first()
        if q:
            unknown.append((q.content, m.confidence))
    top = intents.most_common(10)
    return render_template("admin/analytics.html", total=total, top=top, top_max=max([c for _, c in top] or [1]), sources=sources.most_common(),
                           avg=round(avg * 100, 1), fallback_rate=round(100 * fallback_n / total, 1) if total else 0,
                           days=days, day_max=max([c for _, c in days] or [1]) or 1, unknown=unknown, page="analytics")


# ---------------------------------------------------------------- datasets
@bp.route("/datasets")
def datasets():
    metrics = json.loads(METRICS_FILE.read_text()) if METRICS_FILE.exists() else None
    return render_template("admin/datasets.html", intents=load_intents(), metrics=metrics, core=set(assistant.HANDLERS), page="datasets",
                           test=request.args.get("q"), preds=session_preds(request.args.get("q")))


def session_preds(q):
    return get_classifier().predict(clean_text(q, 300), 5) if q else None


@bp.post("/datasets/save")
def dataset_save():
    tag = clean_text(request.form.get("tag"), 30).lower()
    patterns = [clean_text(p, 200) for p in request.form.get("patterns", "").splitlines() if p.strip()]
    responses = [clean_text(p, 500) for p in request.form.get("responses", "").splitlines() if p.strip()]
    if not re.fullmatch(r"[a-z][a-z_]{1,29}", tag) or len(patterns) < 3:
        flash("Tag must be lowercase letters/underscores and at least 3 example patterns are required.", "error")
        return back("admin.datasets")
    intents = load_intents()
    found = next((i for i in intents if i["tag"] == tag), None)
    if found:
        found["patterns"], found["responses"] = patterns, responses if not found.get("dynamic") or responses else []
    else:
        if not responses:
            flash("A new custom intent needs at least one response.", "error")
            return back("admin.datasets")
        intents.append({"tag": tag, "patterns": patterns, "responses": responses, "dynamic": False})
    save_intents(intents)
    AuditLog.add(current_user.id, "dataset_save", tag)
    flash(f"Intent '{tag}' saved. Retrain the model to apply it.", "ok")
    return back("admin.datasets")


@bp.post("/datasets/<tag>/delete")
def dataset_delete(tag):
    if tag in assistant.HANDLERS:
        flash("Built-in intents can't be deleted because Jarvis has code attached to them.", "error")
        return back("admin.datasets")
    save_intents([i for i in load_intents() if i["tag"] != tag])
    AuditLog.add(current_user.id, "dataset_delete", tag)
    flash("Intent deleted. Retrain the model to apply it.", "ok")
    return back("admin.datasets")


@bp.post("/datasets/retrain")
def dataset_retrain():
    try:
        m = get_classifier().retrain()
    except ValueError as e:
        flash(str(e), "error")
        return back("admin.datasets")
    AuditLog.add(current_user.id, "model_retrain", json.dumps(m))
    flash(f"Model retrained on {m['examples']} examples across {m['intents']} intents.", "ok")
    return back("admin.datasets")


# ---------------------------------------------------------------- authorized commands
@bp.route("/commands", methods=["GET", "POST"])
def commands():
    if request.method == "POST":
        name, desc = clean_text(request.form.get("name"), 60), clean_text(request.form.get("description"), 200)
        try:
            argv = shlex.split(request.form.get("argv", ""))
            assert name and 1 <= len(argv) <= 12 and all(len(a) < 300 for a in argv)
        except (ValueError, AssertionError):
            flash("Give a name and a command line of 1-12 arguments.", "error")
            return back("admin.commands")
        if AuthorizedCommand.query.filter(db.func.lower(AuthorizedCommand.name) == name.lower()).first():
            flash("A command with that name exists.", "error")
            return back("admin.commands")
        db.session.add(AuthorizedCommand(name=name, description=desc, argv=json.dumps(argv)))
        db.session.commit()
        AuditLog.add(current_user.id, "command_add", name)
        flash("Command authorized.", "ok")
        return back("admin.commands")
    return render_template("admin/commands.html", cmds=AuthorizedCommand.query.order_by(AuthorizedCommand.name).all(), page="commands")


@bp.post("/commands/<int:cid>/<op>")
def command_op(cid, op):
    c = db.session.get(AuthorizedCommand, cid)
    if c and op == "toggle":
        c.enabled = not c.enabled
    elif c and op == "delete":
        db.session.delete(c)
    db.session.commit()
    return back("admin.commands")


@bp.route("/audit")
def audit():
    return render_template("admin/audit.html", logs=AuditLog.query.order_by(AuditLog.id.desc()).limit(200).all(), page="audit")
