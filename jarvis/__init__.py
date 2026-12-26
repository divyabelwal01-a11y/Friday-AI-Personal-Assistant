
"""Application factory for the Jarvis AI Personal Assistant."""
import secrets
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from flask_wtf.csrf import CSRFError

from config import Config

from .extensions import csrf, db, login_manager


def _ensure_secret(app):
    if app.config.get("SECRET_KEY"):
        return
    key_file = Path(app.config["INSTANCE_DIR"]) / "secret.key"
    if key_file.exists():
        app.config["SECRET_KEY"] = key_file.read_text().strip()
    else:
        key = secrets.token_hex(32)
        key_file.write_text(key)
        app.config["SECRET_KEY"] = key


def _wants_json():
    return request.path.startswith("/api/")


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    app.config.update(overrides or {})
    Path(app.config["INSTANCE_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    _ensure_secret(app)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth.login"

    from . import models
    from .routes.admin import bp as admin_bp
    from .routes.api import bp as api_bp
    from .routes.auth import bp as auth_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)

    @login_manager.unauthorized_handler
    def _unauth():
        if _wants_json():
            return jsonify(error="Authentication required."), 401
        from flask import redirect, url_for
        return redirect(url_for("auth.login", next=request.path))

    @app.context_processor
    def _brand():
        return {
            "brand_url": "",
            "bot_name": models.get_setting("bot_name", "Friday AI")
    }

    @app.after_request
    def _headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "microphone=(self), camera=()"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; img-src 'self' data: blob: https://upload.wikimedia.org https://*.wikipedia.org; "
            "connect-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        return resp

    def _err(code, msg):
        if _wants_json():
            return jsonify(error=msg), code
        return render_template("error.html", code=code, message=msg), code

    for code, msg in ((403, "You don't have permission to view this page."), (404, "That page doesn't exist."),
                      (413, "That file is too large."), (500, "Something went wrong on the server.")):
        app.register_error_handler(code, lambda e, c=code, m=msg: _err(c, m))
    app.register_error_handler(401, lambda e: _err(401, "Please sign in first."))
    app.register_error_handler(CSRFError, lambda e: _err(400, "Your session expired. Refresh the page and try again."))

    with app.app_context():
        db.create_all()
        models.ensure_default_settings()
    return app
