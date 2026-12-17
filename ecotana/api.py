import hmac
import json
import uuid
from functools import wraps

from flask import Blueprint, current_app, jsonify, request

from .db import execute, query
from .domain import now_iso
from .routing import DEPOT, get_route
from .security import is_secure, log_action

bp = Blueprint("api", __name__, url_prefix="/api/v1")

STATUTS_MISSION = ("planifiee", "en_cours", "terminee", "annulee")


def require_api_key(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        supplied = request.headers.get("X-API-Key", "")
        expected = current_app.config["API_KEY"]
        if not hmac.compare_digest(supplied, expected):
            log_action("api.unauthorized", "", f"clé API invalide depuis {request.remote_addr}")
            return jsonify({"erreur": "Clé API invalide ou absente."}), 401
        return view(*args, **kwargs)

    return wrapped


@bp.get("/bacs")
@require_api_key
def api_bacs():
    rows = query("SELECT * FROM bacs ORDER BY code")
    data = [dict(row) for row in rows]
    seuil = request.args.get("seuil")
    if seuil is not None:
        try:
            minimum = int(seuil)
            data = [bac for bac in data if bac["niveau_pct"] >= minimum]
        except ValueError:
            pass
    return jsonify({"mode": current_app.config["MODE"], "count": len(data), "bacs": data})


@bp.get("/tournees")
@require_api_key
def api_tournees():
    rows = query("SELECT * FROM tournees ORDER BY date_tournee, id")
    data = []
    for tournee in rows:
        bacs = query(
            "SELECT b.*, tb.ordre, tb.collecte FROM tournee_bacs tb JOIN bacs b ON b.id = tb.bac_id "
            "WHERE tb.tournee_id = ? ORDER BY tb.ordre",
            (tournee["id"],),
        )
        item = dict(tournee)
        item["bacs"] = [dict(bac) for bac in bacs]
        data.append(item)
    return jsonify({"count": len(data), "tournees": data})


@bp.get("/missions")
@require_api_key
def api_missions():
    statut = request.args.get("statut")
    if statut:
        if is_secure():
            rows = query("SELECT * FROM missions WHERE statut = ? ORDER BY id", (statut,))
        else:
            rows = query(f"SELECT * FROM missions WHERE statut = '{statut}' ORDER BY id")
    else:
        rows = query("SELECT * FROM missions ORDER BY id")
    data = []
    for row in rows:
        item = dict(row)
        try:
            item["payload"] = json.loads(item["payload"])
        except (TypeError, ValueError):
            pass
        data.append(item)
    return jsonify({"count": len(data), "missions": data})


@bp.get("/missions/<mission_uid>")
@require_api_key
def api_mission(mission_uid):
    row = query("SELECT * FROM missions WHERE mission_uid = ?", (mission_uid,), one=True)
    if row is None:
        return jsonify({"erreur": "Mission introuvable."}), 404
    item = dict(row)
    try:
        item["payload"] = json.loads(item["payload"])
    except (TypeError, ValueError):
        pass
    return jsonify(item)


@bp.get("/missions/<mission_uid>/itineraire")
@require_api_key
def api_mission_itineraire(mission_uid):
    row = query("SELECT * FROM missions WHERE mission_uid = ?", (mission_uid,), one=True)
    if row is None:
        return jsonify({"erreur": "Mission introuvable."}), 404
    try:
        payload = json.loads(row["payload"])
    except (TypeError, ValueError):
        payload = {}
    points = payload.get("points") if isinstance(payload, dict) else None
    arrets = []
    if isinstance(points, list):
        for index, point in enumerate(points, start=1):
            if not isinstance(point, dict):
                continue
            try:
                latitude = float(point["latitude"])
                longitude = float(point["longitude"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
                continue
            try:
                ordre = int(point.get("ordre", index))
            except (TypeError, ValueError):
                ordre = index
            arrets.append(
                {
                    "ordre": ordre,
                    "code": str(point.get("code") or "point-{}".format(index))[:40],
                    "latitude": latitude,
                    "longitude": longitude,
                }
            )
    arrets.sort(key=lambda item: item["ordre"])
    if not arrets:
        return jsonify({"erreur": "La mission ne contient aucun point exploitable."}), 400
    depart = None
    depart_lat = request.args.get("depart_lat")
    depart_lon = request.args.get("depart_lon")
    if depart_lat is not None and depart_lon is not None:
        try:
            candidate = (float(depart_lat), float(depart_lon))
        except ValueError:
            candidate = None
        if candidate and -90.0 <= candidate[0] <= 90.0 and -180.0 <= candidate[1] <= 180.0:
            depart = candidate
    if depart is None:
        last = query(
            "SELECT latitude, longitude FROM robot_telemetrie WHERE robot_id = ? ORDER BY id DESC LIMIT 1",
            (row["robot_id"],),
            one=True,
        )
        depart = (float(last["latitude"]), float(last["longitude"])) if last is not None else DEPOT
    waypoints = [depart] + [(arret["latitude"], arret["longitude"]) for arret in arrets]
    itineraire = get_route(waypoints)
    return jsonify(
        {
            "mission_id": mission_uid,
            "source": itineraire["source"],
            "distance_km": itineraire["distance_km"],
            "duration_min": itineraire["duration_min"],
            "depart": {"latitude": depart[0], "longitude": depart[1]},
            "arrets": arrets,
            "geometry": itineraire["geometry"],
        }
    )


@bp.post("/missions")
@require_api_key
def api_mission_create():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"erreur": "Corps JSON invalide."}), 400
    points = data.get("points")
    if not isinstance(points, list) or not points:
        return jsonify({"erreur": "La mission doit contenir une liste 'points' non vide."}), 400
    mission_uid = str(data.get("mission_id") or f"msn-{uuid.uuid4().hex[:8]}")[:64]
    if query("SELECT id FROM missions WHERE mission_uid = ?", (mission_uid,), one=True) is not None:
        return jsonify({"erreur": "mission_id déjà utilisé."}), 409
    tournee_id = data.get("tournee_id")
    if tournee_id is not None and query("SELECT id FROM tournees WHERE id = ?", (tournee_id,), one=True) is None:
        tournee_id = None
    robot_id = str(data.get("robot_id") or "robot-01")[:40]
    payload = dict(data)
    payload["mission_id"] = mission_uid
    payload.setdefault("robot_id", robot_id)
    execute(
        "INSERT INTO missions (mission_uid, tournee_id, robot_id, statut, payload) VALUES (?, ?, ?, 'planifiee', ?)",
        (mission_uid, tournee_id, robot_id, json.dumps(payload, ensure_ascii=False, indent=2)),
    )
    log_action("api.mission.create", f"mission:{mission_uid}", f"créée depuis {request.remote_addr}")
    return jsonify({"mission_id": mission_uid, "statut": "planifiee"}), 201


@bp.post("/missions/<mission_uid>/statut")
@require_api_key
def api_mission_statut(mission_uid):
    data = request.get_json(silent=True) or {}
    statut = str(data.get("statut", ""))
    if statut not in STATUTS_MISSION:
        return jsonify({"erreur": "statut invalide"}), 400
    row = query("SELECT * FROM missions WHERE mission_uid = ?", (mission_uid,), one=True)
    if row is None:
        return jsonify({"erreur": "Mission introuvable."}), 404
    execute(
        "UPDATE missions SET statut = ?, updated_at = ? WHERE mission_uid = ?",
        (statut, now_iso(), mission_uid),
    )
    if statut == "terminee" and row["tournee_id"]:
        execute(
            "UPDATE tournees SET statut = 'terminee', updated_at = ? WHERE id = ?",
            (now_iso(), row["tournee_id"]),
        )
    log_action("api.mission.statut", f"mission:{mission_uid}", statut)
    return jsonify({"mission_id": mission_uid, "statut": statut})


@bp.post("/telemetrie")
@require_api_key
def api_telemetrie():
    data = request.get_json(silent=True) or {}
    try:
        robot_id = str(data.get("robot_id", "robot-01"))[:40]
        latitude = float(data["latitude"])
        longitude = float(data["longitude"])
        batterie = int(data.get("batterie", 100))
    except (KeyError, TypeError, ValueError):
        return jsonify({"erreur": "Champs requis : robot_id, latitude, longitude."}), 400
    statut = str(data.get("statut", "en_mission"))[:40]
    execute(
        "INSERT INTO robot_telemetrie (robot_id, latitude, longitude, batterie, statut, ts) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (robot_id, latitude, longitude, batterie, statut, now_iso()),
    )
    return jsonify({"ok": True}), 201


@bp.get("/telemetrie/<robot_id>")
@require_api_key
def api_telemetrie_robot(robot_id):
    row = query(
        "SELECT * FROM robot_telemetrie WHERE robot_id = ? ORDER BY id DESC LIMIT 1",
        (robot_id,),
        one=True,
    )
    if row is None:
        return jsonify({"erreur": "Aucune télémétrie pour ce robot."}), 404
    return jsonify(dict(row))
