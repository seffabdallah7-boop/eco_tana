import hmac
import re
import secrets
from datetime import datetime, timezone
from functools import wraps
from html.parser import HTMLParser

import bcrypt
from flask import abort, current_app, g, redirect, request, session, url_for
from markupsafe import Markup, escape

from .db import execute, query
from .domain import now_iso


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def is_secure():
    return bool(current_app.config.get("SECURE"))


def hash_password(password):
    rounds = int(current_app.config.get("BCRYPT_ROUNDS", 12))
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=rounds)).decode("utf-8")


def verify_password(password, hashed):
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def password_policy_errors(password):
    errors = []
    if len(password) < 12:
        errors.append("au moins 12 caractères")
    if not re.search(r"[a-z]", password):
        errors.append("une minuscule")
    if not re.search(r"[A-Z]", password):
        errors.append("une majuscule")
    if not re.search(r"\d", password):
        errors.append("un chiffre")
    if not re.search(r"[^A-Za-z0-9]", password):
        errors.append("un caractère spécial")
    return errors


def strip_tags(value, max_length=1000):
    parser = _TextExtractor()
    try:
        parser.feed(value or "")
    except Exception:
        return (value or "")[:max_length]
    text = " ".join(" ".join(parser.parts).split())
    return text[:max_length]


def rich_text(value):
    if is_secure():
        return escape(value or "")
    return Markup(value or "")


def csrf_token():
    if not is_secure():
        return ""
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def verify_csrf():
    if not is_secure() or request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    if request.blueprint == "api":
        return None
    expected = session.get("_csrf", "")
    supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
    if not expected or not hmac.compare_digest(expected, supplied):
        abort(403, description="Jeton CSRF invalide ou absent.")
    return None


def load_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return None
    row = query("SELECT * FROM agents WHERE id = ?", (user_id,), one=True)
    if row is not None:
        g.user = dict(row)
    return None


def secure_headers(response):
    if not is_secure():
        response.headers["X-EcoTana-Mode"] = "vulnerable"
        return response
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: https://*.tile.openstreetmap.org https://tile.openstreetmap.org; style-src 'self'; "
        "script-src 'self'; object-src 'none'; base-uri 'self'; "
        "frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if current_app.config.get("HTTPS"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-EcoTana-Mode"] = "secure"
    return response


def log_action(action, cible="", details=""):
    try:
        user_id = g.user["id"] if g.get("user") else None
        execute(
            "INSERT INTO journal (ts, agent_id, action, cible, ip, details) VALUES (?, ?, ?, ?, ?, ?)",
            (now_iso(), user_id, action, cible, request.remote_addr or "", details),
        )
    except Exception:
        pass


def rate_limited(key, limit, window_seconds):
    store = current_app.extensions.setdefault("ecotana_rate", {})
    now = datetime.now(timezone.utc).timestamp()
    entries = [stamp for stamp in store.get(key, []) if now - stamp < window_seconds]
    blocked = len(entries) >= limit
    entries.append(now)
    store[key] = entries
    return blocked


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)

    return wrapped
