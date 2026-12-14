"""Small helper functions used by the route files (citizen, staff and admin).

Nothing here is a web page or an API route - these are the building blocks the routes call.
"""
import io
import secrets
import time
from datetime import datetime

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from . import geo, ml_model
from .auth import now
from .database import DATA, DB
from .priority import priority

# Folder where uploaded photos are saved
UPLOADS = DATA / "uploads"
UPLOADS.mkdir(exist_ok=True)

MAX_UPLOAD_BYTES = 5_000_000        # 5 MB
LOW_ACCURACY_M = 100                 # GPS worse than this goes to manual review
OSM_RETRY_WAITS = (15, 45, 120)      # seconds to wait before asking the busy map servers again

# Who may use which staff routes
STAFF = ("officer", "crew", "admin")
MANAGERS = ("officer", "admin")
ADMIN_ONLY = ("admin",)


def log(db, username, action, detail=""):
    """Write one line to the audit log (FR-22)."""
    db.run("INSERT INTO audit(ts, username, action, detail) VALUES(?,?,?,?)",
           (now(), username, action, detail))


def save_photo(raw_bytes):
    """Check that the upload is a real photo, shrink it and save it.

    The photo is saved again as a new JPEG (max 1280 px). This also removes hidden
    EXIF data such as the phone model, which protects the citizen's privacy.
    Returns (jpeg_bytes, file_name).
    """
    # 1. Size check
    if not raw_bytes or len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(400, "Photo missing or larger than 5 MB")

    # 2. Is it really an image? Pillow fails if it is not.
    try:
        image = Image.open(io.BytesIO(raw_bytes))
        image.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "The file is not a photo")

    # 3. Shrink and save as JPEG with a random file name
    image = image.convert("RGB")
    image.thumbnail((1280, 1280))
    output = io.BytesIO()
    image.save(output, "JPEG", quality=80)
    jpeg_bytes = output.getvalue()

    file_name = secrets.token_hex(8) + ".jpg"
    (UPLOADS / file_name).write_bytes(jpeg_bytes)
    return jpeg_bytes, file_name


def days_since(iso_time):
    """How many days have passed since a time like '2026-12-14T08:00:00'."""
    seconds = (datetime.now() - datetime.fromisoformat(iso_time)).total_seconds()
    return seconds / 86400


def get_incident(db, incident_id):
    """Load one incident or stop with 'not found'."""
    incident = db.one("SELECT * FROM incidents WHERE id = ?", (incident_id,))
    if not incident:
        raise HTTPException(404, "Incident not found")
    incident.pop("geom", None)  # PostGIS location column - the browser does not need it
    return incident


def crew_must_own_job(db, user, incident_id):
    """A crew member may only work on incidents assigned to them."""
    if user["role"] != "crew":
        return
    work_order = db.one("SELECT id FROM work_orders WHERE incident_id = ? AND crew_id = ? "
                        "AND status != 'Reassigned'", (incident_id, user["id"]))
    if not work_order:
        raise HTTPException(403, "This job is not assigned to you")


def recompute(db, incident_id):
    """Calculate the Priority Score again and save it, with the ML suggestion and the officer summary."""
    incident = db.one("SELECT * FROM incidents WHERE id = ?", (incident_id,))
    days_pending = days_since(incident["created_at"])

    factors = (incident["severity"], incident["road_type"], incident["sensitive"],
               incident["report_count"], days_pending)

    # ML suggestion (advisory only)
    ml_band = ml_model.predict_band(*factors)

    # FR-07: one English summary for officers, whatever language the citizen used
    summary = (f"{incident['leak_type']}, severity {incident['severity']}/100, "
               f"{incident['road_type']} road, near: {incident['sensitive']}, "
               f"{incident['report_count']} report(s), district: {incident['district'] or '?'}")

    if incident["overridden"]:
        # An officer has set the band by hand - keep their band and score
        db.run("UPDATE incidents SET ml_band = ?, summary = ? WHERE id = ?",
               (ml_band, summary, incident_id))
    else:
        score, band, reasons = priority(*factors)
        db.run("UPDATE incidents SET score = ?, band = ?, reasons = ?, ml_band = ?, summary = ? WHERE id = ?",
               (score, band, reasons, ml_band, summary, incident_id))


def enrich_location(incident_id):
    """Look up the street address and the road / hospital / school data from OpenStreetMap.

    This runs in the background AFTER the citizen has their tracking ID, so slow map
    servers never make the citizen wait. The free servers are sometimes busy, so we
    try again a few times.
    """
    with DB() as db:
        incident = db.one("SELECT * FROM incidents WHERE id = ?", (incident_id,))
    lat, lon = incident["lat"], incident["lon"]

    address = geo.reverse_geocode(lat, lon)
    context = geo.osm_context(lat, lon)

    # Try again if the map servers were busy
    if geo.online():
        for wait_seconds in OSM_RETRY_WAITS:
            if context:
                break
            print(f"[Overpass] busy - trying again for {incident['tracking_id']} in {wait_seconds} s")
            time.sleep(wait_seconds)
            context = geo.osm_context(lat, lon)

    with DB() as db:
        if context:
            print(f"[Overpass] {incident['tracking_id']}: {context}")
            db.run("UPDATE incidents SET road_type = ?, sensitive = ?, context_source = 'OpenStreetMap' "
                   "WHERE id = ?", (context["road"], context["sensitive"], incident_id))
        if address:
            db.run("UPDATE incidents SET address = ? WHERE id = ?", (address, incident_id))
        recompute(db, incident_id)
