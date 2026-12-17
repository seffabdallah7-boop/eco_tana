#!/usr/bin/env python3
import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "http://localhost:5000"
DEFAULT_API_KEY = "ecotana-robot-key-2026"
DEPOT = (-18.8992, 47.5231)


class ApiError(RuntimeError):
    pass


def haversine_km(first, second):
    lat1, lon1 = math.radians(first[0]), math.radians(first[1])
    lat2, lon2 = math.radians(second[0]), math.radians(second[1])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(value)))


def interpolate(start, end, fraction):
    return (
        start[0] + (end[0] - start[0]) * fraction,
        start[1] + (end[1] - start[1]) * fraction,
    )


def build_polyline(points):
    cleaned = []
    for item in points or []:
        try:
            latitude = float(item[0])
            longitude = float(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        if -90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0:
            cleaned.append((latitude, longitude))
    return cleaned


def cumulative_distances(geometry):
    distances = [0.0]
    for first, second in zip(geometry, geometry[1:]):
        distances.append(distances[-1] + haversine_km(first, second) * 1000.0)
    return distances


def point_at_distance(geometry, distances, target_m):
    total = distances[-1]
    if total <= 0:
        return geometry[0]
    target_m = max(0.0, min(total, target_m))
    low, high = 0, len(distances) - 1
    while high - low > 1:
        mid = (low + high) // 2
        if distances[mid] <= target_m:
            low = mid
        else:
            high = mid
    span = distances[high] - distances[low]
    ratio = (target_m - distances[low]) / span if span > 0 else 0.0
    return interpolate(geometry[low], geometry[high], ratio)


def distance_fraction(geometry, distances, target):
    if not geometry or distances[-1] <= 0:
        return 0.0
    best = min(range(len(geometry)), key=lambda index: haversine_km(geometry[index], target))
    return distances[best] / distances[-1]


class RobotClient:
    def __init__(self, base_url, api_key):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def request(self, method, path, body=None):
        data = None
        headers = {"X-API-Key": self.api_key, "Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                raw = response.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(detail)
                if isinstance(parsed, dict) and "erreur" in parsed:
                    detail = parsed["erreur"]
            except (TypeError, ValueError):
                pass
            raise ApiError("{} {} -> HTTP {} : {}".format(method, path, exc.code, detail)) from exc
        except urllib.error.URLError as exc:
            raise ApiError("Impossible de joindre {} : {}".format(self.base_url, exc.reason)) from exc

    def missions(self, statut="planifiee"):
        query = urllib.parse.urlencode({"statut": statut})
        return self.request("GET", "/api/v1/missions?" + query).get("missions", [])

    def mission(self, mission_uid):
        safe_uid = urllib.parse.quote(mission_uid, safe="")
        return self.request("GET", "/api/v1/missions/" + safe_uid)

    def mission_itinerary(self, mission_uid, depart=None):
        safe_uid = urllib.parse.quote(mission_uid, safe="")
        path = "/api/v1/missions/{}/itineraire".format(safe_uid)
        if depart is not None:
            path += "?" + urllib.parse.urlencode(
                {"depart_lat": round(depart[0], 6), "depart_lon": round(depart[1], 6)}
            )
        return self.request("GET", path)

    def set_status(self, mission_uid, statut):
        safe_uid = urllib.parse.quote(mission_uid, safe="")
        return self.request("POST", "/api/v1/missions/{}/statut".format(safe_uid), {"statut": statut})

    def publish_telemetry(self, robot_id, latitude, longitude, battery, statut):
        return self.request(
            "POST",
            "/api/v1/telemetrie",
            {
                "robot_id": robot_id,
                "latitude": round(latitude, 6),
                "longitude": round(longitude, 6),
                "batterie": int(battery),
                "statut": statut,
            },
        )

    def last_telemetry(self, robot_id):
        safe_robot = urllib.parse.quote(robot_id, safe="")
        try:
            return self.request("GET", "/api/v1/telemetrie/" + safe_robot)
        except ApiError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise


def choose_mission(client, robot_id, mission_uid):
    if mission_uid:
        mission = client.mission(mission_uid)
        if mission.get("statut") not in ("planifiee", "en_cours"):
            raise ApiError("La mission {} a déjà le statut « {} ».".format(mission_uid, mission.get("statut")))
        return mission
    missions = client.missions("planifiee")
    for mission in missions:
        if mission.get("robot_id") == robot_id:
            return mission
    if missions:
        return missions[0]
    raise ApiError(
        "Aucune mission planifiée. Générez-en une depuis /tournees/<id> ou via POST /api/v1/missions."
    )


def mission_points(mission):
    payload = mission.get("payload") or {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}
    points = payload.get("points") if isinstance(payload, dict) else None
    if not isinstance(points, list):
        return []
    cleaned = []
    for index, point in enumerate(points, start=1):
        if not isinstance(point, dict):
            continue
        try:
            latitude = float(point["latitude"])
            longitude = float(point["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        cleaned.append(
            {
                "ordre": point.get("ordre", index),
                "code": point.get("code") or "point-{}".format(point.get("bac_id", index)),
                "niveau_pct": point.get("niveau_pct"),
                "latitude": latitude,
                "longitude": longitude,
            }
        )
    cleaned.sort(key=lambda item: item["ordre"])
    return cleaned


def parse_args():
    parser = argparse.ArgumentParser(
        description="Simulateur de robot EcoTanà : exécute une mission via l'API et publie sa télémétrie."
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("ECOTANA_URL", DEFAULT_BASE_URL),
        help="URL de la plateforme (défaut : %(default)s)",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("ECOTANA_API_KEY", DEFAULT_API_KEY),
        help="clé API X-API-Key (défaut : variable ECOTANA_API_KEY ou clé de démo)",
    )
    parser.add_argument("--robot-id", default="robot-01", help="identifiant du robot (défaut : %(default)s)")
    parser.add_argument(
        "--mission",
        default=None,
        help="mission_uid à exécuter (défaut : première mission planifiée du robot)",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=80.0,
        help="vitesse simulée en m/s pour une démo rapide (défaut : %(default)s)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.5,
        help="secondes entre deux télémesures (défaut : %(default)s ; 0 = sans attente)",
    )
    parser.add_argument(
        "--battery",
        type=int,
        default=None,
        help="batterie de départ en %% (défaut : dernière télémesure ou 90)",
    )
    parser.add_argument(
        "--drain",
        type=float,
        default=0.1,
        help="baisse de batterie en %% par télémesure (défaut : %(default)s)",
    )
    parser.add_argument(
        "--ligne-directe",
        action="store_true",
        help="ignorer le tracé routier OSRM et relier les points en ligne droite",
    )
    return parser.parse_args()


def run(args, client):
    mission = choose_mission(client, args.robot_id, args.mission)
    mission_uid = mission["mission_uid"]
    points = mission_points(mission)
    if not points:
        raise ApiError("La mission {} ne contient aucun point exploitable (latitude/longitude).".format(mission_uid))

    last = client.last_telemetry(args.robot_id)
    if last is not None:
        position = (float(last["latitude"]), float(last["longitude"]))
        default_battery = int(last.get("batterie", 90))
    else:
        position = DEPOT
        default_battery = 90
    battery = float(args.battery if args.battery is not None else default_battery)

    interval = max(0.0, args.interval)
    speed = max(0.1, args.speed)
    tick = interval if interval > 0 else 0.05

    geometry = []
    route_source = "ligne_directe"
    if not args.ligne_directe:
        try:
            itinerary = client.mission_itinerary(mission_uid, depart=position)
        except ApiError as exc:
            print("[robot] Itinéraire routier indisponible ({}) — trajet en ligne droite.".format(exc), flush=True)
            itinerary = None
        if itinerary and isinstance(itinerary.get("geometry"), list) and len(itinerary["geometry"]) >= 2:
            geometry = build_polyline(itinerary["geometry"])
            if len(geometry) >= 2:
                route_source = str(itinerary.get("source") or "osrm")
            else:
                geometry = []
    if len(geometry) < 2:
        geometry = build_polyline([position] + [(point["latitude"], point["longitude"]) for point in points])
        route_source = "ligne_directe"
    if len(geometry) < 2:
        raise ApiError("Impossible de construire un trajet exploitable pour la mission {}.".format(mission_uid))

    distances = cumulative_distances(geometry)
    total_m = distances[-1]
    total_km = total_m / 1000.0
    estimate = total_m / speed
    print(
        "[robot] Mission {} · {} points · {:.1f} km ({}) · ~{:.0f} s à {:.0f} m/s".format(
            mission_uid,
            len(points),
            total_km,
            "routier OSRM" if route_source == "osrm" else "direct",
            estimate,
            speed,
        ),
        flush=True,
    )

    stops = []
    previous_distance = 0.0
    for index, point in enumerate(points, start=1):
        target = (point["latitude"], point["longitude"])
        stop_m = max(previous_distance, distance_fraction(geometry, distances, target) * total_m)
        previous_distance = stop_m
        stops.append({"index": index, "point": point, "target": target, "distance_m": stop_m})
    stops[-1]["distance_m"] = total_m

    if mission.get("statut") != "en_cours":
        client.set_status(mission_uid, "en_cours")
        print("[robot] Statut mission -> en_cours", flush=True)

    step_m = speed * tick
    total_steps = max(1, int(math.ceil(total_m / step_m)))
    collected = 0
    for step in range(1, total_steps + 1):
        traveled = total_m * step / total_steps
        while collected < len(stops) and traveled >= stops[collected]["distance_m"] - 0.001:
            stop = stops[collected]
            point = stop["point"]
            level = "{} %".format(point["niveau_pct"]) if point["niveau_pct"] is not None else "niveau ?"
            print(
                "[robot] Point {}/{} : {} ({}) — {:.0f} m".format(
                    stop["index"], len(points), point["code"], level, stop["distance_m"]
                ),
                flush=True,
            )
            battery = max(5.0, battery - args.drain)
            client.publish_telemetry(
                args.robot_id, stop["target"][0], stop["target"][1], int(round(battery)), "collecte"
            )
            print("[robot]   arrivé à {} · batterie {} %".format(point["code"], int(round(battery))), flush=True)
            collected += 1
            if interval > 0:
                time.sleep(interval)
        latitude, longitude = point_at_distance(geometry, distances, traveled)
        battery = max(5.0, battery - args.drain)
        client.publish_telemetry(args.robot_id, latitude, longitude, int(round(battery)), "en_mission")
        if interval > 0 and step < total_steps:
            time.sleep(interval)

    client.set_status(mission_uid, "terminee")
    print("[robot] Mission {} terminée · batterie {} %".format(mission_uid, int(round(battery))), flush=True)
    print(
        "[robot] Pensez à « Valider et clôturer » la tournée dans l'interface pour remettre les bacs à 0 %.",
        flush=True,
    )


def main():
    args = parse_args()
    client = RobotClient(args.base_url, args.api_key)
    try:
        run(args, client)
        return 0
    except ApiError as exc:
        print("[robot] Erreur : {}".format(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "\n[robot] Interrompu. La mission reste « en_cours » ; relancez le simulateur pour la reprendre.",
            file=sys.stderr,
        )
        return 130


if __name__ == "__main__":
    sys.exit(main())
