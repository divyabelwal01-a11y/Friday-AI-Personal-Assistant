
"""Pages: login, registration, logout and the main app shell."""
from urllib.parse import urlparse

from flask import Blueprint, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db
from ..models import User, UserSettings, get_setting, utcnow
from ..security import (EMAIL_RE, USERNAME_RE, clean_text, clear_failures, record_failure, throttled,
                        validate_password)

bp = Blueprint("auth", __name__)


def _safe_next(target):
    if target and target.startswith("/") and not target.startswith("//") and not urlparse(target).netloc:
        return target
    return url_for("auth.home")


@bp.route("/")
@login_required
def home():
    return render_template("app.html", theme=current_user.get_settings().theme)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("auth.home"))
    error = None
    if request.method == "POST":
        ident = clean_text(request.form.get("username"), 120)
        key = f"{request.remote_addr}:{ident.lower()}"
        if throttled(key):
            error = "Too many failed attempts. Try again in a few minutes."
        else:
            user = User.query.filter(db.func.lower(User.username) == ident.lower()).first() or \
                User.query.filter(db.func.lower(User.email) == ident.lower()).first()
            if user and user.is_active_user and user.check_password(request.form.get("password", "")):
                login_user(user, remember=bool(request.form.get("remember")))
                user.last_login = utcnow()
                db.session.commit()
                clear_failures(key)
                return redirect(_safe_next(request.args.get("next")))
            record_failure(key)
            error = "Invalid username or password."
    return render_template("auth.html", mode="login", error=error, theme="dark")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("auth.home"))
    if get_setting("registration_open", "true") != "true":
        return render_template("auth.html", mode="closed", error=None, theme="dark")
    error = None
    if request.method == "POST":
        username, email = clean_text(request.form.get("username"), 32), clean_text(request.form.get("email"), 120).lower()
        pw = request.form.get("password", "")
        if not USERNAME_RE.match(username):
            error = "Username must be 3-32 characters: letters, numbers, dot, dash or underscore."
        elif not EMAIL_RE.match(email):
            error = "Enter a valid email address."
        elif validate_password(pw):
            error = validate_password(pw)
        elif pw != request.form.get("confirm", ""):
            error = "Passwords do not match."
        elif User.query.filter(db.func.lower(User.username) == username.lower()).first() or User.query.filter_by(email=email).first():
            error = "That username or email is already registered."
        else:
            u = User(username=username, email=email, role="user", can_automate=False)
            u.set_password(pw)
            u.settings = UserSettings(city=get_setting("default_city", "Mumbai"))
            db.session.add(u)
            db.session.commit()
            login_user(u)
            return redirect(url_for("auth.home"))
    return render_template("auth.html", mode="register", error=error, theme="dark")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))
