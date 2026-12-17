import json
import random
from datetime import date, timedelta
from pathlib import Path

from flask import current_app

from .db import get_db
from .domain import build_mission_payload, haversine_km, md5_hex, now_iso
from .security import hash_password

AGENTS = [
    ("admin", "admin123", "Rakoto Andrianina", "admin", "Centrale", "admin@ecotana.mg", "034 00 000 01"),
    ("responsable", "tanana2024", "Rasoa Raharisoa", "responsable", "Commune urbaine", "responsable@ecotana.mg", "034 00 000 02"),
    ("agent1", "123456", "Randria Rakoto", "agent", "Analakely", "randria@ecotana.mg", "034 00 000 03"),
    ("agent2", "azerty", "Rabe Andriamana", "agent", "Isotry", "rabe@ecotana.mg", "034 00 000 04"),
    ("agent3", "password", "Soa Rasoanaivo", "agent", "Mahamasina", "soa@ecotana.mg", "034 00 000 05"),
    ("agent4", "0000", "Hery Rakotondrabe", "agent", "Ankorondrano", "hery@ecotana.mg", "034 00 000 06"),
]

DEMO_PASSWORDS = {username: password for username, password, *_ in AGENTS}

QUARTIERS = [
    ("Analakely", -18.9036, 47.5254),
    ("Tsaralalàna", -18.9068, 47.5228),
    ("Behoririka", -18.8985, 47.5198),
    ("Andravoahangy", -18.8921, 47.5250),
    ("Isotry", -18.9008, 47.5163),
    ("67 Ha", -18.8947, 47.5098),
    ("Mahamasina", -18.9165, 47.5225),
    ("Ankorondrano", -18.8822, 47.5214),
    ("Ambohipo", -18.9078, 47.5036),
    ("Antanimena", -18.8988, 47.5305),
]

TOURNEES = [
    ("agent1", -2, "terminee", "CAM-01", "Analakely", 0),
    ("agent2", -1, "terminee", "CAM-02", "Isotry", 6),
    ("agent3", 0, "en_cours", "CAM-03", "Mahamasina", 12),
    ("agent4", 0, "planifiee", "CAM-04", "Ankorondrano", 18),
    ("agent1", 1, "planifiee", "CAM-01", "Behoririka", 24),
    ("agent2", 2, "planifiee", "CAM-02", "Tsaralalàna", 30),
]

SIGNALEMENTS = [
    ("agent1", "bac_deborde", "Bac débordant depuis deux jours, déchets sur la chaussée.", "Analakely", -18.9031, 47.5262, "nouveau"),
    ("agent2", "depot_sauvage", "Dépôt sauvage derrière le marché : sacs éventrés et odeur forte.", "Behoririka", -18.8981, 47.5204, "nouveau"),
    ("agent3", "canal_bouche", "Canal bouché par des sachets plastiques, risque d'inondation.", "Tsaralalàna", -18.9062, 47.5235, "en_cours"),
    ("agent4", "autre", "Bac endommagé, couvercle manquant et roues cassées.", "67 Ha", -18.8951, 47.5105, "nouveau"),
    ("agent1", "depot_sauvage", "Amas de déchets près de l'école primaire.", "Ambohipo", -18.9082, 47.5041, "traite"),
]


def seed_database(force=False):
    db = get_db()
    existing = db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]
    if existing and not force:
        return False
    if force:
        for table in (
            "tournee_bacs",
            "missions",
            "robot_telemetrie",
            "tournees",
            "signalements",
            "journal",
            "agents",
            "bacs",
            "meta",
        ):
            db.execute(f"DELETE FROM {table}")
        db.commit()

    rng = random.Random(2026)
    today = date.today()

    for username, password, nom, role, zone, email, telephone in AGENTS:
        db.execute(
            "INSERT INTO agents (username, password_plain, password_hash, nom, role, zone, email, telephone) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (username, password, md5_hex(password), nom, role, zone, email, telephone),
        )
    db.commit()

    for index in range(40):
        quartier, qlat, qlon = QUARTIERS[index // 4]
        numero = index % 4 + 1
        latitude = round(qlat + rng.uniform(-0.0065, 0.0065), 6)
        longitude = round(qlon + rng.uniform(-0.0075, 0.0075), 6)
        niveau = rng.randint(4, 100)
        prevu = max(0, min(100, niveau + rng.randint(-14, 24)))
        collecte = (today - timedelta(days=rng.randint(0, 9))).isoformat()
        capacite = rng.choice([120, 240, 360, 660])
        canal = 1 if rng.random() < 0.30 else 0
        ecole = 1 if rng.random() < 0.25 else 0
        statut = "maintenance" if index == 17 else "actif"
        db.execute(
            "INSERT INTO bacs (code, nom, quartier, latitude, longitude, capacite_l, niveau_pct, "
            "niveau_prevu_24h, derniere_collecte, canal_proche, ecole_proche, statut) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"BAC-{index + 1:03d}",
                f"Bac {quartier} {numero}",
                quartier,
                latitude,
                longitude,
                capacite,
                niveau,
                prevu,
                collecte,
                canal,
                ecole,
                statut,
            ),
        )
    db.commit()

    bacs = db.execute("SELECT * FROM bacs ORDER BY id").fetchall()
    agent_ids = {row["username"]: row["id"] for row in db.execute("SELECT id, username FROM agents").fetchall()}
    year = today.year
    tournee_ids = []

    for numero, (agent_username, offset, statut, camion, zone, start) in enumerate(TOURNEES, start=1):
        code = f"T-{year}-{numero:03d}"
        date_tournee = (today + timedelta(days=offset)).isoformat()
        points = [bacs[(start + step) % 40] for step in range(6)]
        distance = 0.0
        for first, second in zip(points, points[1:]):
            distance += haversine_km(first["latitude"], first["longitude"], second["latitude"], second["longitude"])
        distance = round(distance * 1.25, 1)
        cursor = db.execute(
            "INSERT INTO tournees (code, agent_id, date_tournee, heure_debut, zone, camion, statut, distance_km) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (code, agent_ids[agent_username], date_tournee, "06:30", zone, camion, statut, distance),
        )
        tournee_id = cursor.lastrowid
        tournee_ids.append(tournee_id)
        for ordre, bac in enumerate(points, start=1):
            collecte = 1 if statut == "terminee" else 0
            db.execute(
                "INSERT INTO tournee_bacs (tournee_id, bac_id, ordre, collecte) VALUES (?, ?, ?, ?)",
                (tournee_id, bac["id"], ordre, collecte),
            )
    db.commit()

    for agent_username, type_signalement, description, quartier, latitude, longitude, statut in SIGNALEMENTS:
        db.execute(
            "INSERT INTO signalements (agent_id, type, description, quartier, latitude, longitude, statut) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (agent_ids[agent_username], type_signalement, description, quartier, latitude, longitude, statut),
        )
    db.commit()

    for tournee_id, robot_id, statut in ((tournee_ids[0], "robot-01", "terminee"), (tournee_ids[3], "robot-01", "planifiee")):
        tournee = db.execute("SELECT * FROM tournees WHERE id = ?", (tournee_id,)).fetchone()
        points = db.execute(
            "SELECT b.*, tb.ordre, tb.collecte FROM tournee_bacs tb JOIN bacs b ON b.id = tb.bac_id "
            "WHERE tb.tournee_id = ? ORDER BY tb.ordre",
            (tournee_id,),
        ).fetchall()
        payload = build_mission_payload(tournee, points, robot_id=robot_id)
        db.execute(
            "INSERT INTO missions (mission_uid, tournee_id, robot_id, statut, payload, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (payload["mission_id"], tournee_id, robot_id, statut, json.dumps(payload, ensure_ascii=False, indent=2), now_iso()),
        )

    db.execute(
        "INSERT INTO robot_telemetrie (robot_id, latitude, longitude, batterie, statut) VALUES (?, ?, ?, ?, ?)",
        ("robot-01", -18.8992, 47.5231, 76, "en_mission"),
    )
    db.execute(
        "INSERT INTO meta (key, value) VALUES ('seed_version', '1') ON CONFLICT(key) DO UPDATE SET value = excluded.value"
    )
    db.commit()
    return True


def _sql_literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def write_backup():
    db = get_db()
    directory = Path(current_app.config["BACKUP_DIR"])
    directory.mkdir(parents=True, exist_ok=True)
    lines = [
        "-- EcoTanà - sauvegarde complète de la base (laboratoire)",
        f"-- Générée le {now_iso()}",
        f"-- SECRET_KEY: {current_app.config['SECRET_KEY']}",
        f"-- API_KEY: {current_app.config['API_KEY']}",
        "",
    ]
    for table in ("agents", "bacs", "tournees", "tournee_bacs", "signalements", "missions"):
        rows = db.execute(f"SELECT * FROM {table}").fetchall()
        if not rows:
            continue
        columns = list(rows[0].keys())
        lines.append(f"-- Table {table}")
        for row in rows:
            values = ", ".join(_sql_literal(row[column]) for column in columns)
            lines.append(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({values});")
        lines.append("")
    (directory / "ecotana_backup.sql").write_text("\n".join(lines), encoding="utf-8")


def remove_backup():
    directory = Path(current_app.config["BACKUP_DIR"])
    if directory.is_dir():
        for child in directory.iterdir():
            if child.is_file():
                child.unlink()


def sync_security_mode():
    db = get_db()
    agents = db.execute("SELECT id, username, password_plain, password_hash FROM agents").fetchall()
    if current_app.config["SECURE"]:
        for agent in agents:
            if agent["password_plain"]:
                hashed = hash_password(agent["password_plain"])
                db.execute(
                    "UPDATE agents SET password_hash = ?, password_plain = NULL WHERE id = ?",
                    (hashed, agent["id"]),
                )
            elif not (agent["password_hash"] or "").startswith("$2"):
                db.execute("UPDATE agents SET password_hash = NULL WHERE id = ?", (agent["id"],))
        db.commit()
        remove_backup()
    else:
        for agent in agents:
            plain = agent["password_plain"] or DEMO_PASSWORDS.get(agent["username"])
            if plain:
                db.execute(
                    "UPDATE agents SET password_plain = ?, password_hash = ? WHERE id = ?",
                    (plain, md5_hex(plain), agent["id"]),
                )
        db.commit()
        write_backup()
