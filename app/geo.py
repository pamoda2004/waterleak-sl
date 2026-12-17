"""Location helpers (FR-08, FR-26, FR-27 and Appendix A road / hospital / school factors).

Online services (both free, OpenStreetMap):
  * Nominatim  - street address and district for a GPS point
  * Overpass   - road type near the leak and hospitals / schools within 200 m
If the internet or a service is down, the app keeps working with what the citizen selected.
Set WATERLEAK_OFFLINE=1 to switch the online calls off (used by the tests).
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .duplicates import haversine_m

USER_AGENT = "WaterLeakSL-student-project/1.0"
BOUNDARY_FILE = Path(__file__).resolve().parent.parent / "data" / "lka_ds_divisions.geojson"
# Free public Overpass servers - if one is busy the next one is tried
OVERPASS_SERVERS = ["https://overpass-api.de/api/interpreter",
                    "https://overpass.private.coffee/api/interpreter",
                    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
                    "https://overpass.kumi.systems/api/interpreter"]
MAIN_ROADS = {"motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link", "primary_link"}

# Approximate centre of each of the 25 districts - used when no boundary file / internet.
DISTRICTS = {
    "Colombo": (6.93, 79.86), "Gampaha": (7.09, 80.00), "Kalutara": (6.58, 79.96), "Kandy": (7.29, 80.63),
    "Matale": (7.47, 80.62), "Nuwara Eliya": (6.97, 80.77), "Galle": (6.05, 80.22), "Matara": (5.95, 80.54),
    "Hambantota": (6.12, 81.12), "Jaffna": (9.66, 80.02), "Kilinochchi": (9.38, 80.40),
    "Mannar": (8.98, 79.90), "Vavuniya": (8.75, 80.50), "Mullaitivu": (9.27, 80.81),
    "Batticaloa": (7.71, 81.69), "Ampara": (7.30, 81.67), "Trincomalee": (8.57, 81.23),
    "Kurunegala": (7.49, 80.36), "Puttalam": (8.04, 79.83), "Anuradhapura": (8.31, 80.40),
    "Polonnaruwa": (7.94, 81.00), "Badulla": (6.99, 81.06), "Monaragala": (6.87, 81.35),
    "Ratnapura": (6.68, 80.40), "Kegalle": (7.25, 80.35),
}


def online():
    return os.environ.get("WATERLEAK_OFFLINE", "") != "1"


def in_sri_lanka(lat, lon):
    return 5.8 <= lat <= 9.9 and 79.4 <= lon <= 82.0


def _get_json(url, data=None, timeout=8):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ---------- district / DS division ----------
def _point_in_ring(lat, lon, ring):
    """Ray-casting test. ring = list of [lon, lat]."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


_boundaries = None


def property_value(properties, *names):
    """Read a property whatever its letter case (HDX files use ADM3_EN or adm3_en)."""
    for name in names:
        for key, value in properties.items():
            if key.lower() == name.lower() and value:
                return str(value)
    return ""


def _load_boundaries():
    """Read the DS division file once. For each area we keep its names, polygons and a
    bounding box (min/max lat and lon) so most areas can be skipped quickly."""
    global _boundaries
    if _boundaries is not None:
        return _boundaries
    _boundaries = []
    if not BOUNDARY_FILE.exists():
        return _boundaries
    for feature in json.loads(BOUNDARY_FILE.read_text(encoding="utf-8"))["features"]:
        geometry = feature.get("geometry") or {}
        if geometry.get("type") == "Polygon":
            polygons = [geometry["coordinates"]]
        elif geometry.get("type") == "MultiPolygon":
            polygons = geometry["coordinates"]
        else:
            continue
        lons = [point[0] for polygon in polygons for point in polygon[0]]
        lats = [point[1] for polygon in polygons for point in polygon[0]]
        properties = feature.get("properties") or {}
        _boundaries.append({
            "district": property_value(properties, "district", "ADM2_EN", "adm2_name").replace(" District", ""),
            "ds_division": property_value(properties, "ds_division", "ADM3_EN", "adm3_name"),
            "polygons": polygons,
            "box": (min(lats), max(lats), min(lons), max(lons)),
        })
    print(f"[geo] DS division boundaries loaded: {len(_boundaries)} areas")
    return _boundaries


def area_for(lat, lon):
    """Returns (district, ds_division).
    With the HDX boundary file (data/lka_ds_divisions.geojson) we find the exact DS division.
    Without it we use the district whose centre is closest and leave the DS division empty."""
    for area in _load_boundaries():
        min_lat, max_lat, min_lon, max_lon = area["box"]
        if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
            continue   # the point is outside this area's box - no need for the slow test
        for polygon in area["polygons"]:
            if _point_in_ring(lat, lon, polygon[0]):   # polygon[0] is the outer edge
                return area["district"], area["ds_division"]
    # No boundary file (or the point is in the sea): use the district whose centre is closest
    nearest, nearest_distance = None, None
    for district, (centre_lat, centre_lon) in DISTRICTS.items():
        distance = haversine_m(lat, lon, centre_lat, centre_lon)
        if nearest is None or distance < nearest_distance:
            nearest, nearest_distance = district, distance
    return nearest, ""


# ---------- address (Nominatim) ----------
def reverse_geocode(lat, lon):
    """Street address for a point, or '' if unavailable."""
    if not online():
        return ""
    try:
        q = urllib.parse.urlencode({"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 18})
        return _get_json("https://nominatim.openstreetmap.org/reverse?" + q).get("display_name", "")
    except Exception as e:
        print(f"[Nominatim error] {type(e).__name__}: {e}")
        return ""


# ---------- road type, hospitals, schools (Overpass) ----------
def osm_context(lat, lon):
    """Returns {"road": "main"|"side", "sensitive": "hospital"|"school"|"none"} or None if unavailable."""
    if not online():
        return None
    query = f"""[out:json][timeout:10];
(way(around:30,{lat},{lon})["highway"];
 nwr(around:200,{lat},{lon})["amenity"~"^(hospital|clinic|school)$"];);
out tags center;"""
    data = None
    for server in OVERPASS_SERVERS:  # main server first, then a mirror if it is busy
        try:
            data = _get_json(server, urllib.parse.urlencode({"data": query}).encode(), timeout=10)
            break
        except urllib.error.HTTPError as e:
            print(f"[Overpass error] {server} HTTP {e.code} (server busy)")
        except Exception as e:
            print(f"[Overpass error] {server}: {type(e).__name__} (server busy or sent a non-JSON page)")
    if data is None:
        return nominatim_context(lat, lon)  # Overpass busy -> try Nominatim instead
    road, sensitive = "side", "none"
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        if tags.get("highway") in MAIN_ROADS:
            road = "main"
        amenity = tags.get("amenity")
        if amenity in ("hospital", "clinic"):
            sensitive = "hospital"
        elif amenity == "school" and sensitive == "none":
            sensitive = "school"
    return {"road": road, "sensitive": sensitive}


def nominatim_context(lat, lon):
    """Backup for Overpass, using the Nominatim service (3 small requests, 1 per second as its rules ask).
    Road: the street at the point.  Hospital / school: searched in a box of about 200 m around the point."""
    try:
        q = urllib.parse.urlencode({"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 17, "layer": "address"})
        street = _get_json("https://nominatim.openstreetmap.org/reverse?" + q)
        road = "main" if street.get("category") == "highway" and street.get("type") in MAIN_ROADS else "side"
        d = 0.0018  # about 200 m in degrees
        box = f"{lon - d},{lat + d},{lon + d},{lat - d}"
        sensitive = "none"
        for word, kinds, label in (("hospital", ("hospital", "clinic"), "hospital"), ("school", ("school",), "school")):
            time.sleep(1)
            q = urllib.parse.urlencode({"q": word, "format": "jsonv2", "viewbox": box, "bounded": 1, "limit": 10})
            for place in _get_json("https://nominatim.openstreetmap.org/search?" + q):
                if place.get("type") in kinds and haversine_m(lat, lon, float(place["lat"]), float(place["lon"])) <= 200:
                    sensitive = label
                    break
            if sensitive != "none":
                break
        return {"road": road, "sensitive": sensitive}
    except Exception as e:
        print(f"[Nominatim error] {type(e).__name__}: {e}")
        return None


# ---------- photo EXIF check (FR-27) ----------
EXIF_MAX_GAP_M = 500


def exif_gap_m(lat, lon, exif_lat, exif_lon):
    """Distance between the photo's own GPS and the pin, or None if the photo had no GPS."""
    if exif_lat is None or exif_lon is None:
        return None
    return round(haversine_m(lat, lon, exif_lat, exif_lon))
