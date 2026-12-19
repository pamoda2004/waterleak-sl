"""Duplicate detection (FR-09, FR-24).

A new report joins an open incident when it is within 50 m AND
  * the citizen confirmed "same leak", or
  * the photos look alike (average-hash), or
  * the leak type is the same.
Distance uses PostGIS ST_DWithin when PostgreSQL is used, otherwise the Haversine formula.
"""
import io
import math

from PIL import Image

from .database import USE_PG

RADIUS_M = 50
SIMILAR_HASH_BITS = 10  # photos whose 64-bit hashes differ in 10 bits or fewer are "similar"


def haversine_m(lat1, lon1, lat2, lon2):
    """Distance in metres between two GPS points."""
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2 +
         math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


def photo_hash(image_bytes):
    """Average hash: shrink to 8x8 grey, each pixel brighter than the mean = 1. Returns 16 hex chars."""
    img = Image.open(io.BytesIO(image_bytes)).convert("L").resize((8, 8))
    pixels = list(img.tobytes())
    mean = sum(pixels) / 64
    bits = "".join("1" if p > mean else "0" for p in pixels)
    return f"{int(bits, 2):016x}"


def hash_distance(h1, h2):
    if not h1 or not h2:
        return 64
    return bin(int(h1, 16) ^ int(h2, 16)).count("1")


def nearest_first(incident):
    return incident["distance_m"]


def photos_look_alike(db, incident_id, new_hash):
    """True if any photo already in this incident looks like the new photo."""
    for row in db.all("SELECT photo_hash FROM reports WHERE incident_id = ?", (incident_id,)):
        if hash_distance(new_hash, row["photo_hash"]) <= SIMILAR_HASH_BITS:
            return True
    return False


def open_incidents_near(db, lat, lon, radius_m):
    """Open incidents within radius_m, nearest first, each with distance_m."""
    if USE_PG:
        rows = db.all(
            "SELECT *, ST_Distance(geom, ST_SetSRID(ST_MakePoint(?, ?), 4326)::geography) AS distance_m "
            "FROM incidents WHERE status NOT IN ('Resolved', 'Rejected') AND "
            "ST_DWithin(geom, ST_SetSRID(ST_MakePoint(?, ?), 4326)::geography, ?) ORDER BY distance_m",
            (lon, lat, lon, lat, radius_m))
    else:
        rows = []
        for i in db.all("SELECT * FROM incidents WHERE status NOT IN ('Resolved', 'Rejected')"):
            i["distance_m"] = haversine_m(lat, lon, i["lat"], i["lon"])
            if i["distance_m"] <= radius_m:
                rows.append(i)
        rows.sort(key=nearest_first)
    for i in rows:
        i["distance_m"] = round(float(i["distance_m"]))
    return rows


def find_duplicate(db, lat, lon, leak_type, new_hash, confirm_id=None):
    """Return (incident, reason) for the incident this report belongs to, or (None, None)."""
    nearby_incidents = open_incidents_near(db, lat, lon, RADIUS_M)

    # 1. The citizen pressed "Yes, same leak" on the map
    for incident in nearby_incidents:
        if confirm_id and incident["id"] == confirm_id:
            return incident, "citizen confirmed same leak"

    # 2. Otherwise: the same leak if the photo looks alike or the leak type is the same
    for incident in nearby_incidents:
        if photos_look_alike(db, incident["id"], new_hash):
            return incident, "similar photo within 50 m"
        if incident["leak_type"] == leak_type:
            return incident, "same leak type within 50 m"
    return None, None
