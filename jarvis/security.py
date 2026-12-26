
"""Validation helpers, role checks, rate limiting and login throttling."""
import functools
import re
import time
from collections import defaultdict, deque

from flask import abort, jsonify, request
from flask_login import current_user

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value, max_len=2000):
    """Strip control characters and trim; always returns a string."""
    if value is None:
        return ""
    return _CTRL.sub("", str(value)).strip()[:max_len]


def validate_password(pw):
    if len(pw or "") < 8:
        return "Password must be at least 8 characters."
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        return "Password must contain letters and numbers."
    return None


def is_local_request():
    """True only for direct loopback connections (proxy headers are never trusted)."""
    if request.headers.get("X-Forwarded-For") or request.headers.get("Forwarded"):
        return False
    return request.remote_addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def admin_required(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        if not current_user.is_authenticated:
            abort(401)
        if not current_user.is_admin:
            abort(403)
        return fn(*a, **kw)
    return wrapper


def api_login_required(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        if not current_user.is_authenticated:
            return jsonify(error="Authentication required."), 401
        return fn(*a, **kw)
    return wrapper


_hits = defaultdict(deque)


def rate_limit(max_calls, per_seconds):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            key = (fn.__name__, current_user.get_id() or request.remote_addr)
            now = time.time()
            q = _hits[key]
            while q and now - q[0] > per_seconds:
                q.popleft()
            if len(q) >= max_calls:
                return jsonify(error="Too many requests. Please slow down."), 429
            q.append(now)
            return fn(*a, **kw)
        return wrapper
    return deco


_fails = defaultdict(deque)


def throttled(key, limit=5, window=300):
    q, now = _fails[key], time.time()
    while q and now - q[0] > window:
        q.popleft()
    return len(q) >= limit


def record_failure(key):
    _fails[key].append(time.time())


def clear_failures(key):
    _fails.pop(key, None)
