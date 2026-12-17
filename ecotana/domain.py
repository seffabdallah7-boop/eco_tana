import hashlib
import math
import uuid
from datetime import date, datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def md5_hex(value):
    return hashlib.md5((value or "").encode("utf-8")).hexdigest()


def haversine_km(lat1, lon1, lat2, lon2):
    radius = 6371.0
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    delta_phi = math.radians(float(lat2) - float(lat1))
    delta_lambda = math.radians(float(lon2) - float(lon1))
    a = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def jours_depuis(iso_date):
    if not iso_date:
        return 30
    try:
        collected = datetime.strptime(str(iso_date)[:10], "%Y-%m-%d").date()
    except ValueError:
        return 30
    return max(0, (date.today() - collected).days)


def priorite_bac(bac):
    niveau = min(100, max(0, int(bac["niveau_pct"] or 0))) / 100
    score = 0.60 * niveau
    score += 0.15 if bac["canal_proche"] else 0.0
    score += 0.15 if bac["ecole_proche"] else 0.0
    score += 0.10 * min(1.0, jours_depuis(bac["derniere_collecte"]) / 14)
    return round(score, 3)


def niveau_classe(niveau):
    try:
        value = int(niveau)
    except (TypeError, ValueError):
        value = 0
    if value >= 80:
        return "critique"
    if value >= 50:
        return "moyen"
    return "ok"


def build_mission_payload(tournee, bacs, robot_id="robot-01"):
    points = []
    for position, bac in enumerate(bacs, start=1):
        keys = bac.keys()
        ordre = bac["ordre"] if "ordre" in keys and bac["ordre"] is not None else position
        collecte = bool(bac["collecte"]) if "collecte" in keys else False
        points.append({
            "ordre": int(ordre),
            "bac_id": bac["id"],
            "code": bac["code"],
            "nom": bac["nom"],
            "quartier": bac["quartier"],
            "latitude": bac["latitude"],
            "longitude": bac["longitude"],
            "niveau_pct": bac["niveau_pct"],
            "priorite": priorite_bac(bac),
            "collecte": collecte,
        })
    return {
        "mission_id": "msn-" + uuid.uuid4().hex[:8],
        "type": "collecte",
        "robot_id": robot_id,
        "tournee_id": tournee["id"],
        "tournee_code": tournee["code"],
        "camion": tournee["camion"],
        "date": tournee["date_tournee"],
        "points": points,
        "parametres": {
            "vitesse_max_m_s": 1.5,
            "rayon_collecte_m": 2.0,
            "retour_depot": True,
        },
        "genere_le": now_iso(),
    }
