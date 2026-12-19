"""Routes for staff: officers, repair crews and admins. Every route needs a login token
(sign in / out is in routes_account.py).

  GET  /api/incidents                              Fix First queue with filters (FR-11)
  GET  /api/incidents/{id}                         one incident with its reports and work orders
  GET  /api/photo/{name}                           photos, only for logged-in staff
  POST /api/incidents/{id}/status                  Pending -> In Progress (FR-13)
  POST /api/incidents/{id}/resolve                 Resolved, needs an after-repair photo (FR-17)
  POST /api/incidents/{id}/review                  real leak / not a leak (FR-21)
  POST /api/incidents/{id}/override                change the priority with a reason (FR-12)
  POST /api/incidents/{id}/assign                  work order for a crew (FR-14)
  POST /api/incidents/{id}/refresh-location        ask OpenStreetMap again
  POST /api/incidents/{id}/note                    add a note
  GET  /api/crews, /api/districts                  lists for the dropdowns
  GET  /api/stats                                  statistics, heatmap and hotspots (FR-19)
"""
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import ai_service, geo
from .auth import current_user, now
from .database import DB
from .helpers import (MANAGERS, STAFF, UPLOADS, crew_must_own_job, days_since, enrich_location,
                      get_incident, log, recompute, save_photo)
from .notify import notify_reporters
from .priority import BANDS, SENSITIVE_SCORE

router = APIRouter()

# Score saved when an officer overrides the band (the middle of each band)
OVERRIDE_SCORES = {"Critical": 85, "High": 62, "Medium": 37, "Low": 12}


# ---------------------------------------------------------------- Fix First queue
@router.get("/api/incidents")
def list_incidents(token: str = Header(None), status: str = "", band: str = "", district: str = "",
                   leak_type: str = "", date_from: str = "", date_to: str = ""):
    """The Fix First queue: open incidents first, highest Priority Score first."""
    with DB() as db:
        user = current_user(db, token, STAFF)

        # The "time pending" factor grows every day, so open incidents are scored again
        for row in db.all("SELECT id FROM incidents WHERE status IN ('Pending', 'In Progress')"):
            recompute(db, row["id"])

        # Build the SQL query step by step. Values always go in as ? parameters (safe from SQL injection).
        sql = "SELECT * FROM incidents WHERE 1=1"
        values = []
        if user["role"] == "crew":   # crews only see their own jobs
            sql += " AND id IN (SELECT incident_id FROM work_orders WHERE crew_id = ? AND status != 'Reassigned')"
            values.append(user["id"])
        if status:
            sql += " AND status = ?"
            values.append(status)
        if band:
            sql += " AND band = ?"
            values.append(band)
        if district:
            sql += " AND district = ?"
            values.append(district)
        if leak_type:
            sql += " AND leak_type = ?"
            values.append(leak_type)
        if date_from:
            sql += " AND created_at >= ?"
            values.append(date_from)
        if date_to:
            sql += " AND created_at <= ?"
            values.append(date_to + "T23:59:59")
        sql += " ORDER BY CASE WHEN status IN ('Resolved', 'Rejected') THEN 1 ELSE 0 END, score DESC"

        incidents = db.all(sql, values)

        # Add the crew name for each incident
        for incident in incidents:
            incident.pop("geom", None)
            work_order = db.one("SELECT w.status, u.name FROM work_orders w JOIN users u ON u.id = w.crew_id "
                                "WHERE w.incident_id = ? AND w.status != 'Reassigned' ORDER BY w.id DESC",
                                (incident["id"],))
            incident["crew"] = work_order["name"] if work_order else None
            incident["work_order_status"] = work_order["status"] if work_order else None
    return incidents


@router.get("/api/incidents/{incident_id}")
def incident_detail(incident_id: int, token: str = Header(None)):
    """One incident with all its reports and work orders."""
    with DB() as db:
        user = current_user(db, token, STAFF)
        crew_must_own_job(db, user, incident_id)
        incident = get_incident(db, incident_id)

        incident["reports"] = db.all("SELECT id, photo, description, language, contact, ai_result, created_at "
                                     "FROM reports WHERE incident_id = ? ORDER BY id", (incident_id,))
        # Privacy: only officers and admins see the citizen's contact details
        if user["role"] == "crew":
            for report in incident["reports"]:
                report["contact"] = ""

        incident["work_orders"] = db.all("SELECT w.*, u.name AS crew_name FROM work_orders w "
                                         "JOIN users u ON u.id = w.crew_id WHERE w.incident_id = ? ORDER BY w.id",
                                         (incident_id,))
    return incident


@router.get("/api/photo/{name}")
def photo(name: str, token: str = ""):
    """Photos are only shown to logged-in staff (privacy), never on public pages."""
    with DB() as db:
        current_user(db, token, STAFF)
    path = UPLOADS / Path(name).name   # Path(name).name stops tricks like ../../secret.txt
    if not path.exists():
        raise HTTPException(404, "No such photo")
    return FileResponse(path)


# ---------------------------------------------------------------- status and repair
class StatusForm(BaseModel):
    status: str


@router.post("/api/incidents/{incident_id}/status")
def set_status(incident_id: int, form: StatusForm, token: str = Header(None)):
    """Pending <-> In Progress. 'Resolved' uses the /resolve route because it needs a photo."""
    if form.status not in ("Pending", "In Progress"):
        raise HTTPException(400, "Use Pending or In Progress. To resolve, upload an after-repair photo.")
    with DB() as db:
        user = current_user(db, token, STAFF)
        crew_must_own_job(db, user, incident_id)
        incident = get_incident(db, incident_id)
        if incident["status"] in ("Resolved", "Rejected"):
            raise HTTPException(400, "This incident is already closed")

        db.run("UPDATE incidents SET status = ? WHERE id = ?", (form.status, incident_id))
        if form.status == "In Progress":
            db.run("UPDATE work_orders SET status = 'In Progress' WHERE incident_id = ? AND status = 'Assigned'",
                   (incident_id,))
        log(db, user["username"], "status", f"{incident['tracking_id']}: {incident['status']} -> {form.status}")
        notify_reporters(db, incident, form.status)
    return {"done": True}


@router.post("/api/incidents/{incident_id}/resolve")
async def resolve(incident_id: int, after_photo: UploadFile = File(...), token: str = Header(None),
                  photo_lat: Optional[float] = Form(None), photo_lon: Optional[float] = Form(None),
                  phone_lat: Optional[float] = Form(None), phone_lon: Optional[float] = Form(None)):
    """Mark as Resolved. An after-repair photo is required (FR-17).
    Two checks: (1) the AI sees no leak left, (2) the photo was taken at the leak's place.
    photo_lat/lon come from the photo's own GPS, phone_lat/lon from the crew's phone."""
    raw_bytes = await after_photo.read()
    with DB() as db:
        user = current_user(db, token, STAFF)
        crew_must_own_job(db, user, incident_id)
        incident = get_incident(db, incident_id)
        if incident["status"] in ("Resolved", "Rejected"):
            raise HTTPException(400, "This incident is already closed")

        # Check 1: same place? (done first, so a wrong photo is not even saved)
        place_ok, place_text = ai_service.check_repair_location(
            incident["lat"], incident["lon"], photo_lat, photo_lon, phone_lat, phone_lon)
        if not place_ok:
            raise HTTPException(400, f"The {place_text}. Please take the photo at the repair site.")

        # Check 2: does the AI still see a leak?
        jpeg, file_name = save_photo(raw_bytes)
        check = ai_service.check_after_photo(jpeg)
        if check and check["still_leaking"] and check["confidence"] >= ai_service.MIN_CONFIDENCE:
            (UPLOADS / file_name).unlink()
            raise HTTPException(400, "AI still sees a leak in the after-photo. Please check the repair.")

        if check:
            verification = "AI verified: no leak visible"
        else:
            verification = "After-photo saved; AI unavailable - officer to confirm"
        verification += "; location: " + place_text

        db.run("UPDATE incidents SET status = 'Resolved', resolved_at = ?, after_photo = ?, verification = ? "
               "WHERE id = ?", (now(), file_name, verification, incident_id))
        db.run("UPDATE work_orders SET status = 'Completed', completed_at = ? WHERE incident_id = ? "
               "AND status != 'Reassigned'", (now(), incident_id))
        log(db, user["username"], "resolve", f"{incident['tracking_id']}: {verification}")
        notify_reporters(db, incident, "Resolved")
    return {"done": True, "verification": verification}


# ---------------------------------------------------------------- officer decisions
class ReviewForm(BaseModel):
    valid: bool
    reason: str = ""


@router.post("/api/incidents/{incident_id}/review")
def review(incident_id: int, form: ReviewForm, token: str = Header(None)):
    """Officer checks a 'Needs manual review' report: keep it, or reject it as not a leak."""
    with DB() as db:
        user = current_user(db, token, MANAGERS)
        incident = get_incident(db, incident_id)
        if form.valid:
            db.run("UPDATE incidents SET needs_review = 0 WHERE id = ?", (incident_id,))
            decision = "valid"
        else:
            db.run("UPDATE incidents SET needs_review = 0, status = 'Rejected' WHERE id = ?", (incident_id,))
            notify_reporters(db, incident, "Rejected - not a public water leak")
            decision = "rejected"
        log(db, user["username"], "review", f"{incident['tracking_id']}: {decision} {form.reason}")
    return {"done": True}


class OverrideForm(BaseModel):
    band: str
    reason: str


@router.post("/api/incidents/{incident_id}/override")
def override(incident_id: int, form: OverrideForm, token: str = Header(None)):
    """Officer changes the priority band with a reason. Saved as feedback for the ML model (FR-12)."""
    reason = form.reason.strip()
    if form.band not in BANDS or not reason:
        raise HTTPException(400, "Choose a band and give a reason")
    with DB() as db:
        user = current_user(db, token, MANAGERS)
        incident = get_incident(db, incident_id)

        # 1. Save the officer's decision as a training example for the ML model
        road_main = 1 if incident["road_type"] == "main" else 0
        sensitive_score = SENSITIVE_SCORE.get(incident["sensitive"], 0)
        db.run("INSERT INTO feedback(incident_id, severity, road_main, sensitive_score, report_count, "
               "days_pending, rule_band, officer_band, reason, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (incident_id, incident["severity"], road_main, sensitive_score, incident["report_count"],
                days_since(incident["created_at"]), incident["band"], form.band, reason, now()))

        # 2. Change the incident's band
        new_reasons = f"Officer override ({incident['band']} -> {form.band}): {reason}"
        db.run("UPDATE incidents SET band = ?, score = ?, overridden = 1, reasons = ? WHERE id = ?",
               (form.band, OVERRIDE_SCORES[form.band], new_reasons, incident_id))
        log(db, user["username"], "override", f"{incident['tracking_id']}: {incident['band']} -> {form.band}: {reason}")
    return {"done": True}


class AssignForm(BaseModel):
    crew_id: int


@router.post("/api/incidents/{incident_id}/assign")
def assign(incident_id: int, form: AssignForm, token: str = Header(None)):
    """Create a work order for a repair crew (FR-14). An older open work order becomes 'Reassigned'."""
    with DB() as db:
        user = current_user(db, token, MANAGERS)
        incident = get_incident(db, incident_id)
        crew = db.one("SELECT * FROM users WHERE id = ? AND role = 'crew' AND active = 1", (form.crew_id,))
        if not crew:
            raise HTTPException(400, "Not a crew member")

        db.run("UPDATE work_orders SET status = 'Reassigned' WHERE incident_id = ? "
               "AND status IN ('Assigned', 'In Progress')", (incident_id,))
        db.insert("INSERT INTO work_orders(incident_id, crew_id, assigned_by, created_at) VALUES(?,?,?,?)",
                  (incident_id, crew["id"], user["username"], now()))
        log(db, user["username"], "assign", f"{incident['tracking_id']} -> {crew['name']}")
    return {"done": True}


@router.post("/api/incidents/{incident_id}/refresh-location")
def refresh_location(incident_id: int, background: BackgroundTasks, token: str = Header(None)):
    """Officer asks again for address / road / hospital data if the map servers were busy."""
    with DB() as db:
        current_user(db, token, MANAGERS)
        get_incident(db, incident_id)
    background.add_task(enrich_location, incident_id)
    return {"done": True}


class NoteForm(BaseModel):
    text: str


@router.post("/api/incidents/{incident_id}/note")
def add_note(incident_id: int, form: NoteForm, token: str = Header(None)):
    text = form.text.strip()
    if not text:
        raise HTTPException(400, "Empty note")
    with DB() as db:
        user = current_user(db, token, STAFF)
        crew_must_own_job(db, user, incident_id)
        incident = get_incident(db, incident_id)
        notes = (incident["notes"] or "") + f"[{now()} {user['username']}] {text[:500]}\n"
        db.run("UPDATE incidents SET notes = ? WHERE id = ?", (notes, incident_id))
    return {"done": True}


@router.get("/api/crews")
def crews(token: str = Header(None)):
    with DB() as db:
        current_user(db, token, MANAGERS)
        return db.all("SELECT id, name FROM users WHERE role = 'crew' AND active = 1 ORDER BY name")


@router.get("/api/districts")
def districts():
    return sorted(geo.DISTRICTS)


# ---------------------------------------------------------------- statistics (FR-19)
def find_hotspots(points):
    """DBSCAN clustering: groups of 3 or more leaks within about 300 m of each other."""
    if len(points) < 3:
        return []
    import numpy as np
    from sklearn.cluster import DBSCAN

    coordinates = np.radians([[p["lat"], p["lon"]] for p in points])
    earth_radius_m = 6371000
    labels = DBSCAN(eps=300 / earth_radius_m, min_samples=3, metric="haversine").fit(coordinates).labels_

    # Group the points by cluster label. Label -1 means "not in any cluster".
    clusters = {}
    for point, label in zip(points, labels):
        if label == -1:
            continue
        clusters.setdefault(label, []).append(point)

    hotspots = []
    for members in clusters.values():
        hotspots.append({"lat": sum(p["lat"] for p in members) / len(members),
                         "lon": sum(p["lon"] for p in members) / len(members),
                         "count": len(members)})
    hotspots.sort(key=lambda h: h["count"], reverse=True)
    return hotspots


def count_by(rows, column):
    """Count how many rows have each value, e.g. {'Pending': 5, 'Resolved': 2}, biggest first."""
    counts = {}
    for row in rows:
        value = row[column] or "?"
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: item[1], reverse=True))


@router.get("/api/stats")
def stats(token: str = Header(None)):
    with DB() as db:
        current_user(db, token, MANAGERS)
        incidents = db.all("SELECT * FROM incidents")
        audit = db.all("SELECT * FROM audit ORDER BY id DESC LIMIT 20")

    # Average hours from report to repair
    repair_hours = []
    for incident in incidents:
        if incident["resolved_at"]:
            start = datetime.fromisoformat(incident["created_at"])
            end = datetime.fromisoformat(incident["resolved_at"])
            repair_hours.append((end - start).total_seconds() / 3600)
    average_hours = round(sum(repair_hours) / len(repair_hours), 1) if repair_hours else None

    # Points for the heatmap (rejected reports are not leaks, so they are left out)
    heat_points = []
    for incident in incidents:
        if incident["status"] != "Rejected":
            heat_points.append({"lat": incident["lat"], "lon": incident["lon"], "weight": incident["report_count"]})

    return {"total": len(incidents),
            "by_status": count_by(incidents, "status"),
            "by_type": count_by(incidents, "leak_type"),
            "by_band": count_by(incidents, "band"),
            "by_district": count_by(incidents, "district"),
            "avg_resolution_hours": average_hours,
            "heat_points": heat_points,
            "hotspots": find_hotspots(heat_points),
            "audit": audit}
