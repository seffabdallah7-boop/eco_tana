import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import pyotp
from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for

from .db import execute, query
from .domain import md5_hex, now_iso
from .security import (
    hash_password,
    is_secure,
    log_action,
    login_required,
    password_policy_errors,
    rate_limited,
    verify_password,
)

bp = Blueprint("auth", __name__)

_DUMMY_HASH = bcrypt.hashpw(b"ecotana-dummy-password", bcrypt.gensalt(rounds=12)).decode("utf-8")


def _safe_next(target):
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("views.dashboard")


def _finish_login(agent):
    session.clear()
    session["user_id"] = agent["id"]
    if is_secure():
        session["_csrf"] = secrets.token_urlsafe(32)
    execute(
        "UPDATE agents SET derniere_connexion = ?, failed_attempts = 0, locked_until = NULL WHERE id = ?",
        (now_iso(), agent["id"]),
    )
    log_action("auth.login", f"agent:{agent['id']}", f"connexion réussie ({agent['username']})")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(url_for("views.dashboard"))
    error = None
    username = ""
    next_url = request.args.get("next", "")
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_url = request.form.get("next", "")
        if is_secure():
            client_ip = request.remote_addr or "inconnu"
            if rate_limited(f"login:{client_ip}", 10, 60):
                log_action("auth.rate_limit", "", f"trop de tentatives depuis {client_ip}")
                return (
                    render_template(
                        "login.html",
                        error="Trop de tentatives. Réessayez dans une minute.",
                        username=username,
                        next_url=next_url,
                    ),
                    429,
                )
            agent = query("SELECT * FROM agents WHERE username = ?", (username,), one=True)
            if agent is not None and agent["locked_until"]:
                try:
                    locked_until = datetime.strptime(agent["locked_until"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                except ValueError:
                    locked_until = None
                if locked_until and locked_until > datetime.now(timezone.utc):
                    log_action("auth.locked", f"agent:{agent['id']}", "connexion refusée, compte verrouillé")
                    return (
                        render_template(
                            "login.html",
                            error="Compte temporairement verrouillé. Réessayez dans quelques minutes.",
                            username=username,
                            next_url=next_url,
                        ),
                        429,
                    )
            valid = verify_password(password, agent["password_hash"]) if agent is not None else verify_password(password, _DUMMY_HASH)
            if not valid:
                if agent is not None:
                    attempts = (agent["failed_attempts"] or 0) + 1
                    locked = None
                    if attempts >= 5:
                        locked = (datetime.now(timezone.utc) + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
                        attempts = 0
                    execute(
                        "UPDATE agents SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                        (attempts, locked, agent["id"]),
                    )
                    log_action("auth.failure", f"agent:{agent['id']}", "mot de passe invalide")
                else:
                    log_action("auth.failure", "", f"utilisateur inconnu: {username[:50]}")
                return (
                    render_template(
                        "login.html",
                        error="Identifiants invalides.",
                        username=username,
                        next_url=next_url,
                    ),
                    401,
                )
            if agent["totp_secret"]:
                session.clear()
                session["pending_2fa"] = agent["id"]
                session["pending_next"] = next_url
                return redirect(url_for("auth.login_2fa"))
            _finish_login(agent)
            return redirect(_safe_next(next_url))
        first = query(f"SELECT * FROM agents WHERE username = '{username}'", one=True)
        if first is None:
            error = "Utilisateur inconnu."
            log_action("auth.failure", "", f"utilisateur inconnu: {username[:50]}")
        else:
            agent = query(
                f"SELECT * FROM agents WHERE username = '{username}' AND password_plain = '{password}'",
                one=True,
            )
            if agent is None:
                error = "Mot de passe incorrect."
                log_action("auth.failure", f"agent:{first['id']}", "mot de passe invalide")
            else:
                _finish_login(agent)
                return redirect(_safe_next(next_url))
    return render_template("login.html", error=error, username=username, next_url=next_url)


@bp.route("/login/2fa", methods=["GET", "POST"])
def login_2fa():
    pending = session.get("pending_2fa")
    if not pending:
        return redirect(url_for("auth.login"))
    agent = query("SELECT * FROM agents WHERE id = ?", (pending,), one=True)
    if agent is None:
        session.clear()
        return redirect(url_for("auth.login"))
    error = None
    if request.method == "POST":
        code = request.form.get("code", "").strip()
        if pyotp.TOTP(agent["totp_secret"]).verify(code, valid_window=1):
            next_url = session.get("pending_next", "")
            _finish_login(agent)
            return redirect(_safe_next(next_url))
        error = "Code de vérification invalide."
        log_action("auth.2fa_failure", f"agent:{agent['id']}", "code TOTP invalide")
    return render_template("login_2fa.html", error=error)


@bp.route("/logout", methods=["POST"])
def logout():
    if g.get("user"):
        log_action("auth.logout", f"agent:{g.user['id']}", "déconnexion")
    session.clear()
    flash("Vous êtes déconnecté.", "info")
    return redirect(url_for("views.index"))


@bp.route("/profil")
@login_required
def profil():
    return render_template("profil.html")


@bp.route("/profil/mot-de-passe", methods=["POST"])
@login_required
def changer_mot_de_passe():
    current = request.form.get("current", "")
    new_password = request.form.get("nouveau", "")
    confirmation = request.form.get("confirmation", "")
    if new_password != confirmation:
        flash("Les deux mots de passe ne correspondent pas.", "error")
        return redirect(url_for("auth.profil"))
    if is_secure():
        if not verify_password(current, g.user["password_hash"]):
            flash("Mot de passe actuel incorrect.", "error")
            return redirect(url_for("auth.profil"))
        errors = password_policy_errors(new_password)
        if errors:
            flash("Mot de passe trop faible : " + ", ".join(errors) + ".", "error")
            return redirect(url_for("auth.profil"))
        execute(
            "UPDATE agents SET password_hash = ?, password_plain = NULL WHERE id = ?",
            (hash_password(new_password), g.user["id"]),
        )
        log_action("auth.password_change", f"agent:{g.user['id']}", "mot de passe mis à jour")
    else:
        if g.user["password_plain"] and current != g.user["password_plain"]:
            flash("Mot de passe actuel incorrect.", "error")
            return redirect(url_for("auth.profil"))
        execute(
            "UPDATE agents SET password_plain = ?, password_hash = ? WHERE id = ?",
            (new_password, md5_hex(new_password), g.user["id"]),
        )
        log_action("auth.password_change", f"agent:{g.user['id']}", "mot de passe mis à jour")
    flash("Mot de passe mis à jour.", "success")
    return redirect(url_for("auth.profil"))


@bp.route("/profil/2fa/activer", methods=["POST"])
@login_required
def activer_2fa():
    if not is_secure():
        abort(404)
    session["pending_totp_secret"] = pyotp.random_base32()
    return redirect(url_for("auth.profil"))


@bp.route("/profil/2fa/confirmer", methods=["POST"])
@login_required
def confirmer_2fa():
    if not is_secure():
        abort(404)
    secret = session.get("pending_totp_secret")
    code = request.form.get("code", "").strip()
    if not secret or not pyotp.TOTP(secret).verify(code, valid_window=1):
        flash("Code invalide. Vérifiez la configuration de votre application d'authentification.", "error")
        return redirect(url_for("auth.profil"))
    execute("UPDATE agents SET totp_secret = ? WHERE id = ?", (secret, g.user["id"]))
    session.pop("pending_totp_secret", None)
    log_action("auth.2fa_enabled", f"agent:{g.user['id']}", "double authentification activée")
    flash("Double authentification activée.", "success")
    return redirect(url_for("auth.profil"))


@bp.route("/profil/2fa/desactiver", methods=["POST"])
@login_required
def desactiver_2fa():
    if not is_secure():
        abort(404)
    password = request.form.get("password", "")
    if not verify_password(password, g.user["password_hash"]):
        flash("Mot de passe incorrect.", "error")
        return redirect(url_for("auth.profil"))
    execute("UPDATE agents SET totp_secret = NULL WHERE id = ?", (g.user["id"],))
    log_action("auth.2fa_disabled", f"agent:{g.user['id']}", "double authentification désactivée")
    flash("Double authentification désactivée.", "success")
    return redirect(url_for("auth.profil"))
