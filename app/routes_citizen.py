"""Routes for citizens. No login is needed for any of these.

  POST /api/analyse          AI looks at the photo and drafts the form (FR-04, FR-05, FR-06)
  POST /api/reports          send a leak report (FR-01, FR-03, FR-09, FR-21, FR-27)
  GET  /api/nearby           leaks near a point, for the map (FR-23)
  GET  /api/track/{id}       status of a report (FR-15)
"""
import json
import secrets
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile

from . import ai_service, geo
from .auth import now
from .database import DB, set_point
from .duplicates import find_duplicate, open_incidents_near, photo_hash
from .helpers import LOW_ACCURACY_M, UPLOADS, enrich_location, recompute, save_photo
from .priority import SENSITIVE_SCORE

router = APIRouter()

ROAD_TYPES = ("main", "side")
LOCATION_SOURCES = ("gps", "manual", "exif", "search")
LANGUAGES = ("en", "si", "ta")


@router.post("/api/analyse")
async def analyse(photo: UploadFile = File(...)):
    """Step 1 for the citizen: the AI looks at the photo and suggests type, severity and description."""
    jpeg, file_name = save_photo(await photo.read())
    (UPLOADS / file_name).unlink()  # this is only a preview - the real photo is saved when the report is sent
    result = ai_service.analyse_photo(jpeg)
    return {"ai_available": result is not None, "result": result}


def check_form_values(lat, lon, leak_type, road_type, sensitive, location_source, language):
    """Input validation - stop bad or made-up values before they reach the database."""
    if not geo.in_sri_lanka(lat, lon):
        raise HTTPException(400, "Location must be inside Sri Lanka")
    if leak_type not in ai_service.LEAK_TYPES:
        raise HTTPException(400, "Invalid form value")
    if road_type not in ROAD_TYPES or sensitive not in SENSITIVE_SCORE:
        raise HTTPException(400, "Invalid form value")
    if location_source not in LOCATION_SOURCES or language not in LANGUAGES:
        raise HTTPException(400, "Invalid form value")


def reasons_for_review(ai, accuracy_m, gps_gap_m):
    """List the reasons an officer should check this report by hand. Empty list = no review needed."""
    reasons = []
    # AI checks (FR-21)
    if ai is None:
        reasons.append("AI not available")
    elif not ai["is_leak"]:
        reasons.append("AI thinks this may not be a leak")
    elif ai["confidence"] < ai_service.MIN_CONFIDENCE:
        reasons.append("AI not confident")
    # Location checks (FR-03, FR-27)
    if accuracy_m and accuracy_m > LOW_ACCURACY_M:
        reasons.append(f"low GPS accuracy (±{accuracy_m:.0f} m)")
    if gps_gap_m is not None and gps_gap_m > geo.EXIF_MAX_GAP_M:
        reasons.append(f"photo GPS is {gps_gap_m} m from the pin")
    return reasons


def create_incident(db, lat, lon, accuracy_m, location_source, leak_type, severity,
                    road_type, sensitive, review_reasons):
    """Save a new incident and return (incident_id, tracking_id)."""
    district, ds_division = geo.area_for(lat, lon)
    tracking_id = "WL-" + secrets.token_hex(3).upper()   # e.g. WL-3F9A1C
    needs_review = 1 if review_reasons else 0
    incident_id = db.insert(
        "INSERT INTO incidents(tracking_id, lat, lon, accuracy_m, location_source, district, ds_division, "
        "leak_type, severity, road_type, sensitive, context_source, needs_review, review_reason, created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (tracking_id, lat, lon, accuracy_m, location_source, district, ds_division, leak_type, severity,
         road_type, sensitive, "citizen", needs_review, "; ".join(review_reasons), now()))
    set_point(db, incident_id, lat, lon)   # PostGIS location (only when PostgreSQL is used)
    return incident_id, tracking_id


@router.post("/api/reports")
async def create_report(background: BackgroundTasks,
                        photo: UploadFile = File(...), lat: float = Form(...), lon: float = Form(...),
                        accuracy_m: Optional[float] = Form(None), location_source: str = Form("gps"),
                        leak_type: str = Form("small leak"), severity: int = Form(40),
                        road_type: str = Form("side"), sensitive: str = Form("none"),
                        description: str = Form(""), language: str = Form("en"), contact: str = Form(""),
                        exif_lat: Optional[float] = Form(None), exif_lon: Optional[float] = Form(None),
                        confirm_incident_id: Optional[int] = Form(None), force_new: int = Form(0)):
    """A citizen sends a leak report."""
    # Step 1: check the form and the photo
    check_form_values(lat, lon, leak_type, road_type, sensitive, location_source, language)
    severity = max(0, min(100, severity))
    description = description.strip()[:500]
    contact = contact.strip()[:100]
    jpeg, file_name = save_photo(await photo.read())

    # Step 2: AI photo check. If the AI is sure it is a leak, its type and severity are used.
    ai = ai_service.analyse_photo(jpeg)
    if ai_service.is_trusted(ai):
        leak_type = ai["type"]
        severity = ai["severity"]
        if not description:
            description = ai["description"]

    # Step 3: does an officer need to check this report?
    gps_gap_m = geo.exif_gap_m(lat, lon, exif_lat, exif_lon)
    review_reasons = reasons_for_review(ai, accuracy_m, gps_gap_m)

    # Step 4: join an existing incident (duplicate, FR-09) or create a new one
    fingerprint = photo_hash(jpeg)
    with DB() as db:
        duplicate, duplicate_reason = None, None
        if not force_new:
            duplicate, duplicate_reason = find_duplicate(db, lat, lon, leak_type, fingerprint, confirm_incident_id)

        if duplicate:
            incident_id = duplicate["id"]
            tracking_id = duplicate["tracking_id"]
            db.run("UPDATE incidents SET report_count = report_count + 1, severity = ? WHERE id = ?",
                   (max(severity, duplicate["severity"]), incident_id))
        else:
            incident_id, tracking_id = create_incident(db, lat, lon, accuracy_m, location_source, leak_type,
                                                       severity, road_type, sensitive, review_reasons)

        # Step 5: save the report itself (one incident can have many reports)
        db.run("INSERT INTO reports(incident_id, photo, photo_hash, description, language, contact, ai_result, "
               "exif_lat, exif_lon, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (incident_id, file_name, fingerprint, description, language, contact, json.dumps(ai),
                exif_lat, exif_lon, now()))

        # Step 6: calculate the Priority Score
        recompute(db, incident_id)

    # Step 7: address and map data are looked up in the background (slow internet services)
    if not duplicate:
        background.add_task(enrich_location, incident_id)

    return {"tracking_id": tracking_id,
            "merged": duplicate is not None,
            "merge_reason": duplicate_reason,
            "needs_review": bool(review_reasons) and duplicate is None,
            "review_reason": "; ".join(review_reasons)}


@router.get("/api/nearby")
def nearby(lat: float, lon: float, radius: int = 300):
    """Leaks near a point, for the citizen map. Only public data - never photos or contact details."""
    with DB() as db:
        incidents = open_incidents_near(db, lat, lon, min(radius, 2000))

    result = []
    for incident in incidents:
        if incident["status"] == "Rejected":
            continue
        result.append({"id": incident["id"], "lat": incident["lat"], "lon": incident["lon"],
                       "type": incident["leak_type"], "status": incident["status"],
                       "distance_m": incident["distance_m"]})
    return result


@router.get("/api/track/{tracking_id}")
def track(tracking_id: str):
    """Citizen checks the status of a report with the tracking ID."""
    with DB() as db:
        incident = db.one("SELECT tracking_id, leak_type, status, report_count, district, verification, "
                          "created_at, resolved_at FROM incidents WHERE tracking_id = ?",
                          (tracking_id.strip().upper(),))
    if not incident:
        raise HTTPException(404, "Tracking ID not found")
    return incident
