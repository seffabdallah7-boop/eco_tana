import json
import os
import sqlite3
from datetime import date, datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from .db import execute, query
from .domain import build_mission_payload, haversine_km, md5_hex, niveau_classe, now_iso, priorite_bac
from .routing import DEPOT, get_route
from .security import admin_required, hash_password, is_secure, log_action, login_required, strip_tags

bp = Blueprint("views", __name__)

ROLES = ("agent", "responsable", "admin")
TYPES_SIGNALEMENT = ("depot_sauvage", "bac_deborde", "canal_bouche", "autre")


def _stats():
    return {
        "total_bacs": query("SELECT COUNT(*) AS n FROM bacs", one=True)["n"],
        "bacs_critiques": query("SELECT COUNT(*) AS n FROM bacs WHERE niveau_pct >= 80", one=True)["n"],
        "tournees_actives": query(
            "SELECT COUNT(*) AS n FROM tournees WHERE statut IN ('planifiee', 'en_cours')", one=True
        )["n"],
        "signalements_ouverts": query(
            "SELECT COUNT(*) AS n FROM signalements WHERE statut != 'traite'", one=True
        )["n"],
    }


def _priorites(limit=8):
    rows = query("SELECT * FROM bacs ORDER BY niveau_pct DESC")
    ranked = [{"bac": row, "score": priorite_bac(row)} for row in rows]
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked[:limit]


def _robots():
    return query(
        "SELECT * FROM robot_telemetrie WHERE id IN (SELECT MAX(id) FROM robot_telemetrie GROUP BY robot_id)"
    )


def _carte(bacs=None, robots=None):
    bacs = list(bacs if bacs is not None else query("SELECT * FROM bacs"))
    robots = list(robots if robots is not None else _robots())
    width, height, padding = 640, 400, 28
    if not bacs:
        return {"width": width, "height": height, "points": [], "robots": []}
    latitudes = [float(row["latitude"]) for row in bacs]
    longitudes = [float(row["longitude"]) for row in bacs]
    min_lat, max_lat = min(latitudes), max(latitudes)
    min_lon, max_lon = min(longitudes), max(longitudes)
    if max_lat == min_lat:
        max_lat += 0.001
    if max_lon == min_lon:
        max_lon += 0.001

    def project(latitude, longitude):
        x = padding + (float(longitude) - min_lon) / (max_lon - min_lon) * (width - 2 * padding)
        y = height - padding - (float(latitude) - min_lat) / (max_lat - min_lat) * (height - 2 * padding)
        return round(x, 1), round(y, 1)

    points = []
    for row in bacs:
        x, y = project(row["latitude"], row["longitude"])
        points.append(
            {
                "x": x,
                "y": y,
                "latitude": float(row["latitude"]),
                "longitude": float(row["longitude"]),
                "classe": niveau_classe(row["niveau_pct"]),
                "code": row["code"],
                "nom": row["nom"],
                "niveau": row["niveau_pct"],
                "id": row["id"],
            }
        )
    robot_points = []
    for row in robots:
        x, y = project(row["latitude"], row["longitude"])
        robot_points.append(
            {
                "x": x,
                "y": y,
                "latitude": float(row["latitude"]),
                "longitude": float(row["longitude"]),
                "robot": row["robot_id"],
                "batterie": row["batterie"],
                "statut": row["statut"],
            }
        )
    return {"width": width, "height": height, "points": points, "robots": robot_points}


def _distance_points(points):
    total = 0.0
    for first, second in zip(points, points[1:]):
        total += haversine_km(first["latitude"], first["longitude"], second["latitude"], second["longitude"])
    return round(total * 1.25, 1)


def _peut_gerer_tournee(tournee):
    if not is_secure():
        return True
    if g.user["role"] in ("admin", "responsable"):
        return True
    return tournee["agent_id"] == g.user["id"]


@bp.route("/")
def index():
    bacs = query("SELECT * FROM bacs ORDER BY niveau_pct DESC")
    signalements = query(
        "SELECT s.*, a.nom AS auteur FROM signalements s LEFT JOIN agents a ON a.id = s.agent_id "
        "ORDER BY s.created_at DESC, s.id DESC LIMIT 6"
    )
    return render_template("index.html", stats=_stats(), signalements=signalements, carte=_carte(bacs))


@bp.route("/dashboard")
@login_required
def dashboard():
    bacs = query("SELECT * FROM bacs ORDER BY niveau_pct DESC")
    tournees = query(
        "SELECT t.*, a.nom AS agent_nom FROM tournees t LEFT JOIN agents a ON a.id = t.agent_id "
        "WHERE t.statut IN ('planifiee', 'en_cours') ORDER BY t.date_tournee, t.id LIMIT 8"
    )
    return render_template(
        "dashboard.html",
        stats=_stats(),
        carte=_carte(bacs),
        priorites=_priorites(8),
        tournees=tournees,
    )


@bp.route("/bacs")
@login_required
def bacs():
    term = request.args.get("q", "").strip()
    if term:
        if is_secure():
            like = f"%{term}%"
            rows = query(
                "SELECT * FROM bacs WHERE code LIKE ? OR nom LIKE ? OR quartier LIKE ? "
                "ORDER BY niveau_pct DESC",
                (like, like, like),
            )
        else:
            rows = query(
                f"SELECT * FROM bacs WHERE code LIKE '%{term}%' OR nom LIKE '%{term}%' "
                f"OR quartier LIKE '%{term}%' ORDER BY niveau_pct DESC"
            )
    else:
        rows = query("SELECT * FROM bacs ORDER BY niveau_pct DESC")
    return render_template("bacs.html", bacs=rows, q=term, carte=_carte(rows))


@bp.route("/bacs/<int:bac_id>")
@login_required
def bac_detail(bac_id):
    bac = query("SELECT * FROM bacs WHERE id = ?", (bac_id,), one=True)
    if bac is None:
        abort(404)
    tournees = query(
        "SELECT t.*, tb.ordre, tb.collecte FROM tournee_bacs tb JOIN tournees t ON t.id = tb.tournee_id "
        "WHERE tb.bac_id = ? ORDER BY t.date_tournee DESC",
        (bac_id,),
    )
    return render_template("bac_detail.html", bac=bac, tournees=tournees, priorite=priorite_bac(bac))


@bp.route("/bacs/<int:bac_id>/niveau", methods=["POST"])
@login_required
def bac_niveau(bac_id):
    bac = query("SELECT * FROM bacs WHERE id = ?", (bac_id,), one=True)
    if bac is None:
        abort(404)
    try:
        niveau = int(request.form.get("niveau_pct", ""))
    except (TypeError, ValueError):
        flash("Niveau invalide.", "error")
        return redirect(url_for("views.bac_detail", bac_id=bac_id))
    if niveau < 0 or niveau > 100:
        flash("Le niveau doit être compris entre 0 et 100.", "error")
        return redirect(url_for("views.bac_detail", bac_id=bac_id))
    if niveau <= 5:
        execute("UPDATE bacs SET niveau_pct = ?, derniere_collecte = date('now') WHERE id = ?", (niveau, bac_id))
    else:
        execute("UPDATE bacs SET niveau_pct = ? WHERE id = ?", (niveau, bac_id))
    log_action("bac.niveau", f"bac:{bac_id}", f"niveau={niveau}")
    flash("Niveau du bac mis à jour.", "success")
    return redirect(url_for("views.bac_detail", bac_id=bac_id))


@bp.route("/tournees")
@login_required
def tournees():
    if is_secure() and g.user["role"] == "agent":
        rows = query(
            "SELECT t.*, a.nom AS agent_nom FROM tournees t LEFT JOIN agents a ON a.id = t.agent_id "
            "WHERE t.agent_id = ? ORDER BY t.date_tournee DESC, t.id DESC",
            (g.user["id"],),
        )
    else:
        rows = query(
            "SELECT t.*, a.nom AS agent_nom FROM tournees t LEFT JOIN agents a ON a.id = t.agent_id "
            "ORDER BY t.date_tournee DESC, t.id DESC"
        )
    return render_template("tournees.html", tournees=rows)


@bp.route("/tournees/nouvelle", methods=["GET", "POST"])
@login_required
def tournee_nouvelle():
    agents = query("SELECT id, nom, username, zone FROM agents ORDER BY nom")
    if is_secure() and g.user["role"] == "agent":
        agents = [agent for agent in agents if agent["id"] == g.user["id"]]
    if request.method == "POST":
        date_tournee = request.form.get("date_tournee") or date.today().isoformat()
        try:
            datetime.strptime(date_tournee, "%Y-%m-%d")
        except ValueError:
            date_tournee = date.today().isoformat()
        camion = strip_tags(request.form.get("camion", ""), 40)
        zone = strip_tags(request.form.get("zone", ""), 80)
        agent_id = request.form.get("agent_id", type=int) or g.user["id"]
        if is_secure() and g.user["role"] == "agent":
            agent_id = g.user["id"]
        if query("SELECT id FROM agents WHERE id = ?", (agent_id,), one=True) is None:
            agent_id = g.user["id"]
        year = date.today().year
        sequence = 1
        for row in query("SELECT code FROM tournees WHERE code LIKE ?", (f"T-{year}-%",)):
            try:
                sequence = max(sequence, int(row["code"].rsplit("-", 1)[1]) + 1)
            except (ValueError, IndexError):
                continue
        code = f"T-{year}-{sequence:03d}"
        cursor = execute(
            "INSERT INTO tournees (code, agent_id, date_tournee, heure_debut, zone, camion, statut) "
            "VALUES (?, ?, ?, ?, ?, ?, 'planifiee')",
            (code, agent_id, date_tournee, "06:30", zone, camion),
        )
        tournee_id = cursor.lastrowid
        for ordre, bac_id in enumerate(request.form.getlist("bacs"), start=1):
            try:
                execute(
                    "INSERT OR IGNORE INTO tournee_bacs (tournee_id, bac_id, ordre) VALUES (?, ?, ?)",
                    (tournee_id, int(bac_id), ordre),
                )
            except (ValueError, sqlite3.Error):
                continue
        points = query(
            "SELECT b.* FROM tournee_bacs tb JOIN bacs b ON b.id = tb.bac_id "
            "WHERE tb.tournee_id = ? ORDER BY tb.ordre",
            (tournee_id,),
        )
        execute("UPDATE tournees SET distance_km = ? WHERE id = ?", (_distance_points(points), tournee_id))
        log_action("tournee.create", f"tournee:{tournee_id}", code)
        flash(f"Tournée {code} créée.", "success")
        return redirect(url_for("views.tournee_detail", tournee_id=tournee_id))
    return render_template("tournee_form.html", agents=agents, bacs=query("SELECT * FROM bacs ORDER BY quartier, code"))


@bp.route("/tournees/<int:tournee_id>")
@login_required
def tournee_detail(tournee_id):
    tournee = query(
        "SELECT t.*, a.nom AS agent_nom, a.username AS agent_username FROM tournees t "
        "LEFT JOIN agents a ON a.id = t.agent_id WHERE t.id = ?",
        (tournee_id,),
        one=True,
    )
    if tournee is None:
        abort(404)
    if not _peut_gerer_tournee(tournee) and is_secure():
        abort(403)
    bacs = query(
        "SELECT b.*, tb.ordre, tb.collecte FROM tournee_bacs tb JOIN bacs b ON b.id = tb.bac_id "
        "WHERE tb.tournee_id = ? ORDER BY tb.ordre",
        (tournee_id,),
    )
    mission = query(
        "SELECT * FROM missions WHERE tournee_id = ? ORDER BY id DESC LIMIT 1",
        (tournee_id,),
        one=True,
    )
    return render_template("tournee_detail.html", tournee=tournee, bacs=bacs, mission=mission)


DEPOT_NOM = "Dépôt central"
ROBOT_DEFAUT = "robot-01"


def _tournees_visibles():
    if is_secure() and g.user["role"] == "agent":
        return query(
            "SELECT t.*, a.nom AS agent_nom FROM tournees t LEFT JOIN agents a ON a.id = t.agent_id "
            "WHERE t.agent_id = ? ORDER BY t.date_tournee DESC, t.id DESC",
            (g.user["id"],),
        )
    return query(
        "SELECT t.*, a.nom AS agent_nom FROM tournees t LEFT JOIN agents a ON a.id = t.agent_id "
        "ORDER BY t.date_tournee DESC, t.id DESC"
    )


def _itineraire_donnees(tournee):
    bacs = query(
        "SELECT b.*, tb.ordre, tb.collecte FROM tournee_bacs tb JOIN bacs b ON b.id = tb.bac_id "
        "WHERE tb.tournee_id = ? ORDER BY tb.ordre",
        (tournee["id"],),
    )
    depart = {"nom": DEPOT_NOM, "latitude": DEPOT[0], "longitude": DEPOT[1]}
    arrets = []
    for index, bac in enumerate(bacs, start=1):
        latitude = float(bac["latitude"])
        longitude = float(bac["longitude"])
        arrets.append(
            {
                "ordre": index,
                "bac_id": bac["id"],
                "code": bac["code"],
                "nom": bac["nom"],
                "quartier": bac["quartier"],
                "niveau_pct": bac["niveau_pct"],
                "classe": niveau_classe(bac["niveau_pct"]),
                "latitude": latitude,
                "longitude": longitude,
            }
        )
    if arrets:
        waypoints = [(depart["latitude"], depart["longitude"])] + [
            (arret["latitude"], arret["longitude"]) for arret in arrets
        ]
        itineraire = get_route(waypoints)
        last = arrets[-1]
        arrivee = {
            "code": last["code"],
            "nom": last["nom"],
            "latitude": last["latitude"],
            "longitude": last["longitude"],
        }
    else:
        itineraire = {
            "source": "ligne_directe",
            "distance_km": 0.0,
            "duration_min": 0.0,
            "geometry": [[depart["latitude"], depart["longitude"]]],
        }
        arrivee = None
    mission = query(
        "SELECT robot_id FROM missions WHERE tournee_id = ? ORDER BY id DESC LIMIT 1",
        (tournee["id"],),
        one=True,
    )
    robot_id = mission["robot_id"] if mission is not None else ROBOT_DEFAUT
    telemetrie = query(
        "SELECT * FROM robot_telemetrie WHERE robot_id = ? ORDER BY id DESC LIMIT 1",
        (robot_id,),
        one=True,
    )
    robot = None
    if telemetrie is not None:
        robot = {
            "robot_id": telemetrie["robot_id"],
            "latitude": float(telemetrie["latitude"]),
            "longitude": float(telemetrie["longitude"]),
            "batterie": telemetrie["batterie"],
            "statut": telemetrie["statut"],
            "ts": telemetrie["ts"],
        }
    return {
        "tournee": {
            "id": tournee["id"],
            "code": tournee["code"],
            "zone": tournee["zone"],
            "camion": tournee["camion"],
            "date_tournee": tournee["date_tournee"],
            "heure_debut": tournee["heure_debut"],
            "statut": tournee["statut"],
        },
        "depart": depart,
        "arrivee": arrivee,
        "arrets": arrets,
        "itineraire": itineraire,
        "robot": robot,
    }


def _tournee_accessible(tournee_id):
    tournee = query(
        "SELECT t.*, a.nom AS agent_nom FROM tournees t LEFT JOIN agents a ON a.id = t.agent_id WHERE t.id = ?",
        (tournee_id,),
        one=True,
    )
    if tournee is None:
        abort(404)
    if not _peut_gerer_tournee(tournee) and is_secure():
        abort(403)
    return tournee


@bp.route("/itineraire")
@login_required
def itineraire():
    rows = _tournees_visibles()
    if not rows:
        abort(404)
    for statut in ("en_cours", "planifiee"):
        for row in rows:
            if row["statut"] == statut:
                return redirect(url_for("views.itineraire_detail", tournee_id=row["id"]))
    return redirect(url_for("views.itineraire_detail", tournee_id=rows[0]["id"]))


@bp.route("/itineraire/<int:tournee_id>")
@login_required
def itineraire_detail(tournee_id):
    tournee = _tournee_accessible(tournee_id)
    bacs = query(
        "SELECT b.*, tb.ordre, tb.collecte FROM tournee_bacs tb JOIN bacs b ON b.id = tb.bac_id "
        "WHERE tb.tournee_id = ? ORDER BY tb.ordre",
        (tournee_id,),
    )
    return render_template(
        "itineraire.html",
        tournee=tournee,
        bacs=bacs,
        tournees=_tournees_visibles(),
    )


@bp.route("/itineraire/<int:tournee_id>/donnees")
@login_required
def itineraire_donnees(tournee_id):
    tournee = _tournee_accessible(tournee_id)
    return jsonify(_itineraire_donnees(tournee))


@bp.route("/tournees/<int:tournee_id>/valider", methods=["POST"])
@login_required
def tournee_valider(tournee_id):
    tournee = query("SELECT * FROM tournees WHERE id = ?", (tournee_id,), one=True)
    if tournee is None:
        abort(404)
    if not _peut_gerer_tournee(tournee):
        abort(403)
    execute("UPDATE tournees SET statut = 'terminee', updated_at = ? WHERE id = ?", (now_iso(), tournee_id))
    execute("UPDATE tournee_bacs SET collecte = 1 WHERE tournee_id = ?", (tournee_id,))
    for row in query("SELECT bac_id FROM tournee_bacs WHERE tournee_id = ?", (tournee_id,)):
        execute(
            "UPDATE bacs SET niveau_pct = 0, derniere_collecte = date('now') WHERE id = ?",
            (row["bac_id"],),
        )
    log_action("tournee.validate", f"tournee:{tournee_id}", tournee["code"])
    flash("Tournée validée et bacs collectés.", "success")
    return redirect(url_for("views.tournee_detail", tournee_id=tournee_id))


@bp.route("/tournees/<int:tournee_id>/supprimer", methods=["POST"])
@login_required
def tournee_supprimer(tournee_id):
    tournee = query("SELECT * FROM tournees WHERE id = ?", (tournee_id,), one=True)
    if tournee is None:
        abort(404)
    if not _peut_gerer_tournee(tournee):
        abort(403)
    if is_secure() and request.form.get("confirmation") != "oui":
        flash("Confirmation requise pour supprimer une tournée.", "error")
        return redirect(url_for("views.tournee_detail", tournee_id=tournee_id))
    execute("DELETE FROM tournees WHERE id = ?", (tournee_id,))
    log_action("tournee.delete", f"tournee:{tournee_id}", tournee["code"])
    flash("Tournée supprimée.", "success")
    return redirect(url_for("views.tournees"))


@bp.route("/tournees/<int:tournee_id>/mission", methods=["POST"])
@login_required
def tournee_mission(tournee_id):
    tournee = query("SELECT * FROM tournees WHERE id = ?", (tournee_id,), one=True)
    if tournee is None:
        abort(404)
    if not _peut_gerer_tournee(tournee):
        abort(403)
    bacs = query(
        "SELECT b.*, tb.ordre, tb.collecte FROM tournee_bacs tb JOIN bacs b ON b.id = tb.bac_id "
        "WHERE tb.tournee_id = ? ORDER BY tb.ordre",
        (tournee_id,),
    )
    if not bacs:
        flash("Ajoutez des bacs à la tournée avant de générer une mission.", "error")
        return redirect(url_for("views.tournee_detail", tournee_id=tournee_id))
    payload = build_mission_payload(tournee, bacs)
    execute(
        "INSERT INTO missions (mission_uid, tournee_id, robot_id, statut, payload) VALUES (?, ?, ?, 'planifiee', ?)",
        (payload["mission_id"], tournee_id, payload["robot_id"], json.dumps(payload, ensure_ascii=False, indent=2)),
    )
    log_action("mission.create", f"tournee:{tournee_id}", payload["mission_id"])
    flash(f"Mission {payload['mission_id']} générée pour le robot.", "success")
    return redirect(url_for("views.missions"))


@bp.route("/signalements", methods=["GET", "POST"])
@login_required
def signalements():
    if request.method == "POST":
        type_signalement = request.form.get("type", "autre")
        description = request.form.get("description", "").strip()
        quartier = request.form.get("quartier", "").strip()
        latitude = request.form.get("latitude") or None
        longitude = request.form.get("longitude") or None
        if not description:
            flash("La description est obligatoire.", "error")
            return redirect(url_for("views.signalements"))
        if is_secure():
            type_signalement = type_signalement if type_signalement in TYPES_SIGNALEMENT else "autre"
            description = strip_tags(description, 1000)
            quartier = strip_tags(quartier, 80)
        try:
            latitude = float(latitude) if latitude is not None else None
        except (TypeError, ValueError):
            latitude = None
        try:
            longitude = float(longitude) if longitude is not None else None
        except (TypeError, ValueError):
            longitude = None
        cursor = execute(
            "INSERT INTO signalements (agent_id, type, description, quartier, latitude, longitude) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (g.user["id"], type_signalement, description, quartier, latitude, longitude),
        )
        log_action("signalement.create", f"signalement:{cursor.lastrowid}", type_signalement)
        flash("Signalement enregistré.", "success")
        return redirect(url_for("views.signalements"))
    rows = query(
        "SELECT s.*, a.nom AS auteur FROM signalements s LEFT JOIN agents a ON a.id = s.agent_id "
        "ORDER BY s.created_at DESC, s.id DESC"
    )
    return render_template("signalements.html", signalements=rows)


@bp.route("/signalements/<int:signalement_id>/statut", methods=["POST"])
@login_required
def signalement_statut(signalement_id):
    signalement = query("SELECT * FROM signalements WHERE id = ?", (signalement_id,), one=True)
    if signalement is None:
        abort(404)
    if is_secure() and g.user["role"] not in ("admin", "responsable"):
        abort(403)
    statut = request.form.get("statut", "traite")
    if statut not in ("nouveau", "en_cours", "traite"):
        abort(400)
    execute("UPDATE signalements SET statut = ? WHERE id = ?", (statut, signalement_id))
    log_action("signalement.statut", f"signalement:{signalement_id}", statut)
    flash("Statut du signalement mis à jour.", "success")
    return redirect(url_for("views.signalements"))


@bp.route("/agents")
@login_required
def agents():
    if is_secure() and g.user["role"] != "admin":
        abort(403)
    rows = query("SELECT * FROM agents ORDER BY role, nom")
    return render_template("agents.html", agents=rows)


@bp.route("/agents/<int:agent_id>")
@login_required
def agent_detail(agent_id):
    agent = query("SELECT * FROM agents WHERE id = ?", (agent_id,), one=True)
    if agent is None:
        abort(404)
    if is_secure() and not (g.user["id"] == agent_id or g.user["role"] == "admin"):
        log_action("access.denied", f"agent:{agent_id}", "consultation non autorisée")
        abort(403)
    tournees = query(
        "SELECT * FROM tournees WHERE agent_id = ? ORDER BY date_tournee DESC", (agent_id,)
    )
    return render_template("agent_detail.html", agent=agent, tournees=tournees)


@bp.route("/agents/nouveau", methods=["GET", "POST"])
@admin_required
def agent_nouveau():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        nom = strip_tags(request.form.get("nom", ""), 120)
        role = request.form.get("role", "agent")
        zone = strip_tags(request.form.get("zone", ""), 80)
        email = strip_tags(request.form.get("email", ""), 120)
        telephone = strip_tags(request.form.get("telephone", ""), 40)
        password = request.form.get("password", "")
        if role not in ROLES:
            role = "agent"
        if not username or not nom or not password:
            flash("Identifiant, nom et mot de passe sont obligatoires.", "error")
            return render_template("agent_form.html", agent=None)
        if not username.replace(".", "").replace("_", "").replace("-", "").isalnum() or len(username) < 3:
            flash("Identifiant invalide (3 caractères minimum, lettres, chiffres, . _ -).", "error")
            return render_template("agent_form.html", agent=None)
        if query("SELECT id FROM agents WHERE username = ?", (username,), one=True) is not None:
            flash("Cet identifiant est déjà utilisé.", "error")
            return render_template("agent_form.html", agent=None)
        if is_secure():
            errors = password_policy_errors(password)
            if errors:
                flash("Mot de passe trop faible : " + ", ".join(errors) + ".", "error")
                return render_template("agent_form.html", agent=None)
            execute(
                "INSERT INTO agents (username, password_plain, password_hash, nom, role, zone, email, telephone) "
                "VALUES (?, NULL, ?, ?, ?, ?, ?, ?)",
                (username, hash_password(password), nom, role, zone, email, telephone),
            )
        else:
            execute(
                "INSERT INTO agents (username, password_plain, password_hash, nom, role, zone, email, telephone) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (username, password, md5_hex(password), nom, role, zone, email, telephone),
            )
        log_action("agent.create", f"username:{username}", role)
        flash(f"Agent {username} créé.", "success")
        return redirect(url_for("views.agents"))
    return render_template("agent_form.html", agent=None)


@bp.route("/agents/<int:agent_id>/modifier", methods=["GET", "POST"])
@admin_required
def agent_modifier(agent_id):
    agent = query("SELECT * FROM agents WHERE id = ?", (agent_id,), one=True)
    if agent is None:
        abort(404)
    if request.method == "POST":
        nom = strip_tags(request.form.get("nom", ""), 120)
        role = request.form.get("role", "agent")
        zone = strip_tags(request.form.get("zone", ""), 80)
        email = strip_tags(request.form.get("email", ""), 120)
        telephone = strip_tags(request.form.get("telephone", ""), 40)
        password = request.form.get("password", "")
        if role not in ROLES:
            role = "agent"
        if not nom:
            flash("Le nom est obligatoire.", "error")
            return render_template("agent_form.html", agent=agent)
        if is_secure() and password:
            errors = password_policy_errors(password)
            if errors:
                flash("Mot de passe trop faible : " + ", ".join(errors) + ".", "error")
                return render_template("agent_form.html", agent=agent)
        execute(
            "UPDATE agents SET nom = ?, role = ?, zone = ?, email = ?, telephone = ? WHERE id = ?",
            (nom, role, zone, email, telephone, agent_id),
        )
        if password:
            if is_secure():
                execute(
                    "UPDATE agents SET password_hash = ?, password_plain = NULL WHERE id = ?",
                    (hash_password(password), agent_id),
                )
            else:
                execute(
                    "UPDATE agents SET password_plain = ?, password_hash = ? WHERE id = ?",
                    (password, md5_hex(password), agent_id),
                )
        log_action("agent.update", f"agent:{agent_id}", role)
        flash("Agent mis à jour.", "success")
        return redirect(url_for("views.agent_detail", agent_id=agent_id))
    return render_template("agent_form.html", agent=agent)


@bp.route("/agents/<int:agent_id>/supprimer", methods=["POST"])
@admin_required
def agent_supprimer(agent_id):
    agent = query("SELECT * FROM agents WHERE id = ?", (agent_id,), one=True)
    if agent is None:
        abort(404)
    if agent_id == g.user["id"]:
        flash("Vous ne pouvez pas supprimer votre propre compte.", "error")
        return redirect(url_for("views.agent_detail", agent_id=agent_id))
    if is_secure() and request.form.get("confirmation") != "oui":
        flash("Confirmation requise pour supprimer un agent.", "error")
        return redirect(url_for("views.agent_detail", agent_id=agent_id))
    execute("DELETE FROM agents WHERE id = ?", (agent_id,))
    log_action("agent.delete", f"agent:{agent_id}", agent["username"])
    flash("Agent supprimé.", "success")
    return redirect(url_for("views.agents"))


@bp.route("/missions")
@login_required
def missions():
    rows = query(
        "SELECT m.*, t.code AS tournee_code FROM missions m LEFT JOIN tournees t ON t.id = m.tournee_id "
        "ORDER BY m.id DESC"
    )
    payloads = {}
    for row in rows:
        try:
            payloads[row["id"]] = json.dumps(json.loads(row["payload"]), ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            payloads[row["id"]] = row["payload"]
    return render_template("missions.html", missions=rows, payloads=payloads)


@bp.route("/journal")
@admin_required
def journal():
    entries = query(
        "SELECT j.*, a.username FROM journal j LEFT JOIN agents a ON a.id = j.agent_id "
        "ORDER BY j.id DESC LIMIT 200"
    )
    return render_template("journal.html", entries=entries)


@bp.route("/guide")
def guide():
    return render_template("guide.html")


@bp.route("/debug")
def debug():
    if is_secure():
        abort(404)
    return render_template(
        "debug.html",
        config=dict(current_app.config),
        environ=sorted(os.environ.items()),
    )


@bp.route("/backup/")
@bp.route("/backup/<path:filename>")
def backup(filename=None):
    if is_secure():
        abort(404)
    directory = current_app.config["BACKUP_DIR"]
    if filename:
        return send_from_directory(directory, filename)
    files = sorted(os.listdir(directory)) if os.path.isdir(directory) else []
    return render_template("backup_listing.html", files=files)


@bp.route("/healthz")
def healthz():
    return jsonify({"status": "ok", "app": "EcoTana", "mode": current_app.config["MODE"]})
