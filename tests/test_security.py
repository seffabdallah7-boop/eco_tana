import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("ECOTANA_BCRYPT_ROUNDS", "4")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("ECOTANA_API_KEY", "test-api-key")

from ecotana import create_app

API_KEY = "test-api-key"


def make_app(tmp_path, mode):
    return create_app(
        mode=mode,
        db_path=str(tmp_path / f"ecotana-{mode}.db"),
        backup_dir=str(tmp_path / f"backup-{mode}"),
        testing=True,
        bcrypt_rounds=4,
    )


@pytest.fixture()
def vuln_app(tmp_path):
    return make_app(tmp_path, "vulnerable")


@pytest.fixture()
def secure_app(tmp_path):
    return make_app(tmp_path, "secure")


def csrf_from(client, path):
    response = client.get(path)
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True))
    return match.group(1) if match else ""


def login(client, username="admin", password="admin123", secure=False):
    data = {"username": username, "password": password}
    if secure:
        data["csrf_token"] = csrf_from(client, "/login")
    return client.post("/login", data=data, follow_redirects=False)


def logged_in(client, username="admin", password="admin123", secure=False):
    response = login(client, username, password, secure)
    assert response.status_code in (301, 302), response.get_data(as_text=True)
    return client


def tournee_count(client):
    response = client.get("/api/v1/tournees", headers={"X-API-Key": API_KEY})
    return response.get_json()["count"]


def test_sqli_login_vulnerable(vuln_app):
    client = vuln_app.test_client()
    response = login(client, "admin' -- ", "nimportequoi")
    assert response.status_code == 302
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "Tableau de bord" in dashboard.get_data(as_text=True)


def test_sqli_login_secure(secure_app):
    client = secure_app.test_client()
    response = login(client, "admin' -- ", "nimportequoi", secure=True)
    assert response.status_code == 401
    assert "Identifiants invalides" in response.get_data(as_text=True)
    assert client.get("/dashboard").status_code == 302


def test_xss_vulnerable(vuln_app):
    client = logged_in(vuln_app.test_client(), "agent1", "123456")
    payload = "<script>alert('xss')</script>"
    response = client.post(
        "/signalements",
        data={"type": "autre", "description": payload, "quartier": "Test"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert payload in client.get("/").get_data(as_text=True)


def test_xss_secure(secure_app):
    client = logged_in(secure_app.test_client(), "agent1", "123456", secure=True)
    token = csrf_from(client, "/signalements")
    payload = "<script>alert('xss')</script>"
    response = client.post(
        "/signalements",
        data={"csrf_token": token, "type": "autre", "description": payload, "quartier": "Test"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    home = client.get("/")
    body = home.get_data(as_text=True)
    assert "<script>alert('xss')</script>" not in body
    assert "alert" in body
    assert "script-src 'self'" in home.headers.get("Content-Security-Policy", "")


def test_csrf_vulnerable(vuln_app):
    client = logged_in(vuln_app.test_client())
    assert tournee_count(client) == 6
    response = client.post("/tournees/1/supprimer", data={}, follow_redirects=False)
    assert response.status_code == 302
    assert tournee_count(client) == 5


def test_csrf_secure(secure_app):
    client = logged_in(secure_app.test_client(), secure=True)
    token = csrf_from(client, "/tournees/1")
    assert client.post("/tournees/1/supprimer", data={}).status_code == 403
    response = client.post("/tournees/1/supprimer", data={"csrf_token": token})
    assert response.status_code == 302
    assert tournee_count(client) == 6
    response = client.post(
        "/tournees/1/supprimer",
        data={"csrf_token": token, "confirmation": "oui"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert tournee_count(client) == 5


def test_weak_auth_vulnerable(vuln_app):
    client = vuln_app.test_client()
    unknown = client.post("/login", data={"username": "fantome", "password": "x"})
    assert "Utilisateur inconnu" in unknown.get_data(as_text=True)
    wrong = client.post("/login", data={"username": "admin", "password": "faux"})
    assert "Mot de passe incorrect" in wrong.get_data(as_text=True)
    for _ in range(6):
        client.post("/login", data={"username": "admin", "password": "faux"})
    assert login(client, "admin", "admin123").status_code == 302


def test_weak_auth_secure(secure_app):
    client = secure_app.test_client()
    unknown = login(client, "fantome", "x", secure=True)
    wrong = login(client, "admin", "faux", secure=True)
    assert unknown.status_code == 401
    assert wrong.status_code == 401
    assert "Identifiants invalides" in unknown.get_data(as_text=True)
    assert "Identifiants invalides" in wrong.get_data(as_text=True)
    for _ in range(5):
        client.post(
            "/login",
            data={"username": "agent1", "password": "faux", "csrf_token": csrf_from(client, "/login")},
        )
    locked = client.post(
        "/login",
        data={"username": "agent1", "password": "123456", "csrf_token": csrf_from(client, "/login")},
    )
    assert locked.status_code == 429
    assert "verrouillé" in locked.get_data(as_text=True).lower()


def test_idor_vulnerable(vuln_app):
    client = logged_in(vuln_app.test_client(), "agent1", "123456")
    response = client.get("/agents/1")
    assert response.status_code == 200
    assert "admin@ecotana.mg" in response.get_data(as_text=True)


def test_idor_secure(secure_app):
    client = logged_in(secure_app.test_client(), "agent1", "123456", secure=True)
    assert client.get("/agents/1").status_code == 403
    assert client.get("/agents/3").status_code == 200


def test_misconfig_vulnerable(vuln_app):
    client = vuln_app.test_client()
    debug = client.get("/debug")
    assert debug.status_code == 200
    assert API_KEY in debug.get_data(as_text=True)
    backup = client.get("/backup/ecotana_backup.sql")
    assert backup.status_code == 200
    assert "INSERT INTO agents" in backup.get_data(as_text=True)
    assert "Content-Security-Policy" not in client.get("/login").headers
    login_response = login(client)
    cookies = " ".join(login_response.headers.getlist("Set-Cookie"))
    assert "HttpOnly" not in cookies


def test_misconfig_secure(secure_app):
    client = secure_app.test_client()
    assert client.get("/debug").status_code == 404
    assert client.get("/backup/ecotana_backup.sql").status_code == 404
    login_response = login(client, secure=True)
    home = client.get("/")
    assert "script-src 'self'" in home.headers.get("Content-Security-Policy", "")
    assert home.headers.get("X-Content-Type-Options") == "nosniff"
    assert home.headers.get("X-Frame-Options") == "DENY"
    cookies = " ".join(login_response.headers.getlist("Set-Cookie"))
    assert "HttpOnly" in cookies
    assert "SameSite=Lax" in cookies


def test_password_storage_vulnerable(vuln_app):
    import sqlite3

    connection = sqlite3.connect(vuln_app.config["DB_PATH"])
    row = connection.execute("SELECT password_plain, password_hash FROM agents WHERE username = 'admin'").fetchone()
    connection.close()
    assert row[0] == "admin123"
    assert len(row[1]) == 32


def test_password_storage_secure(secure_app):
    import sqlite3

    connection = sqlite3.connect(secure_app.config["DB_PATH"])
    rows = connection.execute("SELECT password_plain, password_hash FROM agents").fetchall()
    connection.close()
    assert all(row[0] is None for row in rows)
    assert all(str(row[1]).startswith("$2") for row in rows)


def test_api_flow_secure(secure_app):
    client = secure_app.test_client()
    headers = {"X-API-Key": API_KEY}
    assert client.get("/api/v1/bacs").status_code == 401
    bacs = client.get("/api/v1/bacs", headers=headers)
    assert bacs.status_code == 200
    assert bacs.get_json()["count"] == 40
    payload = {
        "robot_id": "robot-01",
        "points": [{"bac_id": 1, "code": "BAC-001", "latitude": -18.9, "longitude": 47.5}],
    }
    created = client.post("/api/v1/missions", json=payload, headers=headers)
    assert created.status_code == 201
    mission_uid = created.get_json()["mission_id"]
    assert client.get(f"/api/v1/missions/{mission_uid}", headers=headers).status_code == 200
    assert client.post(
        f"/api/v1/missions/{mission_uid}/statut", json={"statut": "en_cours"}, headers=headers
    ).status_code == 200
    telemetry = client.post(
        "/api/v1/telemetrie",
        json={"robot_id": "robot-01", "latitude": -18.899, "longitude": 47.523, "batterie": 80},
        headers=headers,
    )
    assert telemetry.status_code == 201
    assert client.get("/api/v1/telemetrie/robot-01", headers=headers).status_code == 200
    filtered = client.get("/api/v1/missions?statut=en_cours", headers=headers)
    assert filtered.get_json()["count"] == 1


def test_api_sqli_missions_vulnerable(vuln_app):
    client = vuln_app.test_client()
    headers = {"X-API-Key": API_KEY}
    total = client.get("/api/v1/missions", headers=headers).get_json()["count"]
    injected = client.get("/api/v1/missions?statut=' OR '1'='1", headers=headers)
    assert injected.status_code == 200
    assert injected.get_json()["count"] == total


def test_api_sqli_missions_secure(secure_app):
    client = secure_app.test_client()
    injected = client.get("/api/v1/missions?statut=' OR '1'='1", headers={"X-API-Key": API_KEY})
    assert injected.status_code == 200
    assert injected.get_json()["count"] == 0


def test_totp_login_secure(secure_app):
    import sqlite3

    import pyotp

    secret = pyotp.random_base32()
    connection = sqlite3.connect(secure_app.config["DB_PATH"])
    connection.execute("UPDATE agents SET totp_secret = ? WHERE username = 'agent1'", (secret,))
    connection.commit()
    connection.close()
    client = secure_app.test_client()
    token = csrf_from(client, "/login")
    response = client.post(
        "/login",
        data={"username": "agent1", "password": "123456", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "/login/2fa" in response.headers["Location"]
    token_2fa = csrf_from(client, "/login/2fa")
    verified = client.post(
        "/login/2fa",
        data={"csrf_token": token_2fa, "code": pyotp.TOTP(secret).now()},
        follow_redirects=False,
    )
    assert verified.status_code == 302
    assert client.get("/dashboard").status_code == 200


def test_generate_mission_secure(secure_app):
    client = logged_in(secure_app.test_client(), secure=True)
    before = tournee_count(client)
    token = csrf_from(client, "/tournees/4")
    response = client.post("/tournees/4/mission", data={"csrf_token": token}, follow_redirects=False)
    assert response.status_code == 302
    missions = client.get("/api/v1/missions", headers={"X-API-Key": API_KEY}).get_json()["count"]
    assert missions == 3
    assert before == 6


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_pages_load(tmp_path, mode):
    app = make_app(tmp_path, mode)
    client = app.test_client()
    logged_in(client, secure=(mode == "secure"))
    pages = [
        "/",
        "/dashboard",
        "/bacs",
        "/bacs/1",
        "/tournees",
        "/tournees/1",
        "/tournees/nouvelle",
        "/signalements",
        "/agents",
        "/agents/1",
        "/missions",
        "/journal",
        "/guide",
        "/profil",
        "/healthz",
    ]
    for page in pages:
        response = client.get(page)
        assert response.status_code == 200, (mode, page, response.status_code)
