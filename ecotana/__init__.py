import os
import secrets
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from . import api, auth, db, views
from .domain import niveau_classe
from .security import csrf_token, is_secure, load_user, rich_text, secure_headers, verify_csrf


def create_app(mode=None, db_path=None, backup_dir=None, testing=False, bcrypt_rounds=None):
    app = Flask(__name__)
    selected = (mode or os.environ.get("ECOTANA_MODE", "vulnerable")).strip().lower()
    if selected not in ("vulnerable", "secure"):
        selected = "vulnerable"
    root = Path(app.root_path).parent
    resolved_db = db_path or os.environ.get("ECOTANA_DB") or str(root / "instance" / "ecotana.db")
    https = os.environ.get("ECOTANA_HTTPS", "0").strip().lower() in ("1", "true", "yes", "on")
    secret = os.environ.get("SECRET_KEY")
    if not secret:
        secret = "ecotana-secret-faible" if selected == "vulnerable" else secrets.token_hex(32)
    app.config.update(
        MODE=selected,
        SECURE=selected == "secure",
        TESTING=testing,
        DB_PATH=resolved_db,
        BACKUP_DIR=backup_dir or os.path.join(os.path.dirname(os.path.abspath(resolved_db)), "backup"),
        SECRET_KEY=secret,
        API_KEY=os.environ.get("ECOTANA_API_KEY", "ecotana-robot-key-2026"),
        HTTPS=https,
        PORT=int(os.environ.get("PORT", "5000")),
        BCRYPT_ROUNDS=int(bcrypt_rounds or os.environ.get("ECOTANA_BCRYPT_ROUNDS", "12")),
        SESSION_COOKIE_HTTPONLY=selected == "secure",
        SESSION_COOKIE_SAMESITE="Lax" if selected == "secure" else None,
        SESSION_COOKIE_SECURE=bool(selected == "secure" and https),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    )
    app.extensions["ecotana_rate"] = {}
    db.init_app(app)
    app.register_blueprint(auth.bp)
    app.register_blueprint(views.bp)
    app.register_blueprint(api.bp)
    app.before_request(load_user)
    app.before_request(verify_csrf)
    app.after_request(secure_headers)
    app.jinja_env.globals.update(csrf_token=csrf_token, is_secure=is_secure)
    app.jinja_env.filters["rich"] = rich_text
    app.jinja_env.filters["niveau_classe"] = niveau_classe

    @app.context_processor
    def inject_mode():
        return {"secure": app.config["SECURE"], "mode": app.config["MODE"]}

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        if request.path.startswith("/api/"):
            return jsonify({"erreur": error.description, "code": error.code}), error.code
        messages = {
            400: "Requête invalide.",
            403: error.description or "Accès refusé.",
            404: "Page introuvable.",
            405: "Méthode non autorisée.",
        }
        message = messages.get(error.code, error.description)
        return render_template("erreur.html", code=error.code, message=message), error.code

    @app.errorhandler(Exception)
    def handle_unexpected(error):
        if app.config["TESTING"]:
            raise error
        app.logger.exception("Erreur inattendue")
        if request.path.startswith("/api/"):
            return jsonify({"erreur": "Erreur interne du serveur."}), 500
        return render_template("erreur.html", code=500, message="Erreur interne du serveur."), 500

    from .seed import seed_database, sync_security_mode

    with app.app_context():
        db.init_db()
        seed_database()
        sync_security_mode()

    if not testing:
        print(f"[EcoTanà] mode={app.config['MODE']} base={app.config['DB_PATH']} https={app.config['HTTPS']}")

    return app
