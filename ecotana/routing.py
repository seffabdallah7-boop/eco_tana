import json
import math
import os
import threading
import urllib.error
import urllib.parse
import urllib.request

DEPOT = (-18.8992, 47.5231)
OSRM_DEFAULT_URL = "https://router.project-osrm.org"
TRUCK_SPEED_KMH = 25.0
_MAX_CACHE = 128

_cache = {}
_lock = threading.Lock()


def haversine_km(first, second):
    lat1, lon1 = math.radians(first[0]), math.radians(first[1])
    lat2, lon2 = math.radians(second[0]), math.radians(second[1])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(value)))


def _straight_line(points):
    total = sum(haversine_km(first, second) for first, second in zip(points, points[1:]))
    duration = (total / TRUCK_SPEED_KMH) * 60.0 if total else 0.0
    return {
        "source": "ligne_directe",
        "distance_km": round(total, 2),
        "duration_min": round(duration, 1),
        "geometry": [[float(lat), float(lon)] for lat, lon in points],
    }


def osrm_enabled():
    return os.environ.get("ECOTANA_OSRM", "1").strip().lower() not in ("0", "false", "no", "off")


def _osrm_base_url():
    return os.environ.get("ECOTANA_OSRM_URL", OSRM_DEFAULT_URL).strip().rstrip("/")


def _fetch_osrm(points):
    base = _osrm_base_url()
    if not base:
        return None
    coordinates = ";".join("{:.6f},{:.6f}".format(float(lon), float(lat)) for lat, lon in points)
    query = urllib.parse.urlencode(
        {"overview": "full", "geometries": "geojson", "steps": "false", "alternatives": "false"}
    )
    url = "{}/route/v1/driving/{}?{}".format(base, coordinates, query)
    request = urllib.request.Request(
        url, headers={"User-Agent": "EcoTana-Hackathon/1.0", "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=4) as response:
        payload = json.loads(response.read().decode("utf-8"))
    routes = payload.get("routes") or []
    if payload.get("code") != "Ok" or not routes:
        return None
    geometry = [
        [round(float(lat), 6), round(float(lon), 6)]
        for lon, lat in routes[0].get("geometry", {}).get("coordinates", [])
    ]
    if len(geometry) < 2:
        return None
    return {
        "source": "osrm",
        "distance_km": round(float(routes[0].get("distance", 0.0)) / 1000.0, 2),
        "duration_min": round(float(routes[0].get("duration", 0.0)) / 60.0, 1),
        "geometry": geometry,
    }


def get_route(points):
    cleaned = []
    for point in points or []:
        try:
            latitude = float(point[0])
            longitude = float(point[1])
        except (TypeError, ValueError, IndexError):
            continue
        if -90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0:
            cleaned.append((latitude, longitude))
    if len(cleaned) < 2:
        return _straight_line(cleaned)

    key = tuple((round(lat, 5), round(lon, 5)) for lat, lon in cleaned)
    with _lock:
        cached = _cache.get(key)
    if cached is not None:
        return dict(cached)

    route = None
    if osrm_enabled():
        try:
            route = _fetch_osrm(cleaned)
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            route = None
    if route is None:
        return _straight_line(cleaned)

    with _lock:
        if len(_cache) >= _MAX_CACHE:
            _cache.pop(next(iter(_cache)))
        _cache[key] = route
    return dict(route)
