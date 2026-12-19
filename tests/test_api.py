"""Automated tests (pytest). Run:  python -m pytest -q
They use a temporary SQLite database and switch the internet look-ups off.
To run them against PostgreSQL + PostGIS instead, set DATABASE_URL first."""
import io
import os
import sys
import tempfile

os.environ.setdefault("WATERLEAK_DB", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ["WATERLEAK_OFFLINE"] = "1"
os.environ["GEMINI_API_KEY"] = ""
os.environ.setdefault("DATABASE_URL", "")  # tests use SQLite unless DATABASE_URL is set in the terminal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app import ai_service, geo, ml_model  # noqa: E402
from app.duplicates import haversine_m, hash_distance, photo_hash  # noqa: E402
from app.main import app  # noqa: E402
from app.priority import priority  # noqa: E402

client = TestClient(app)


def make_photo(pattern=0):
    """A small real JPEG. Different patterns give different photo hashes."""
    img = Image.new("RGB", (200, 200), "white")
    d = ImageDraw.Draw(img)
    if pattern == 0:
        d.rectangle([0, 0, 100, 200], fill="black")
    elif pattern == 1:
        d.rectangle([0, 0, 200, 100], fill="black")
    else:
        d.ellipse([50, 50, 150, 150], fill="black")
    out = io.BytesIO()
    img.save(out, "JPEG")
    return out.getvalue()


def submit(lat, lon, pattern=0, **extra):
    data = {"lat": lat, "lon": lon, **extra}
    return client.post("/api/reports", files={"photo": ("leak.jpg", make_photo(pattern), "image/jpeg")}, data=data)


def login(user, pw):
    return {"token": client.post("/api/login", json={"username": user, "password": pw}).json()["token"]}


OFFICER = login("officer", "officer123")
CREW = login("crew", "crew123")
CREW2 = login("crew2", "crew123")
ADMIN = login("admin", "admin123")


# ---------- unit tests ----------
def test_priority_bands_follow_appendix_a():
    score, band, reasons = priority(90, "main", "hospital", 6, 7)
    assert band == "Critical" and score >= 75 and "main road" in reasons
    assert priority(10, "side", "none", 1, 0)[1] == "Low"


def test_haversine():
    assert 100 < haversine_m(6.9271, 79.8612, 6.9281, 79.8612) < 120


def test_photo_hash_similarity():
    assert hash_distance(photo_hash(make_photo(0)), photo_hash(make_photo(0))) == 0
    assert hash_distance(photo_hash(make_photo(0)), photo_hash(make_photo(1))) > 10


def test_district_lookup():
    assert geo.area_for(6.93, 79.86)[0] == "Colombo"
    assert geo.area_for(7.29, 80.63)[0] == "Kandy"


def test_ml_model_trains_and_predicts():
    report = ml_model.train()
    assert report["test_accuracy_on_synthetic"] > 0.7
    assert ml_model.predict_band(95, "main", "hospital", 6, 7) in ("Critical", "High")


def test_ai_answer_is_cleaned():
    r = ai_service.clean({"is_leak": True, "type": "lava", "severity": 500, "confidence": 3})
    assert r["type"] == "small leak" and r["severity"] == 100 and r["confidence"] == 1.0


# ---------- citizen ----------
def test_report_tracking_and_manual_review_without_ai():
    r = submit(6.9271, 79.8612, severity=90, road_type="main")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["needs_review"] and "AI not available" in d["review_reason"]
    t = client.get("/api/track/" + d["tracking_id"]).json()
    assert t["status"] == "Pending" and t["district"] == "Colombo"


def test_analyse_endpoint_without_ai():
    r = client.post("/api/analyse", files={"photo": ("a.jpg", make_photo(), "image/jpeg")})
    assert r.status_code == 200 and r.json()["ai_available"] is False


def test_bad_input_is_rejected():
    assert submit(51.5, -0.1).status_code == 400                     # outside Sri Lanka
    assert submit(6.95, 79.9, leak_type="<script>").status_code == 400  # not an allowed value
    bad = client.post("/api/reports", files={"photo": ("x.jpg", b"not an image", "image/jpeg")},
                      data={"lat": 6.95, "lon": 79.9})
    assert bad.status_code == 400


def test_duplicates_merge_within_50m():
    a = submit(7.2000, 80.0000, pattern=2, leak_type="burst pipe").json()
    b = submit(7.20002, 80.00002, pattern=2, leak_type="burst pipe").json()  # ~3 m away
    assert b["merged"] and a["tracking_id"] == b["tracking_id"]
    far = submit(7.2100, 80.0000, pattern=2, leak_type="burst pipe").json()  # ~1.1 km away
    assert not far["merged"]
    forced = submit(7.20001, 80.00001, pattern=2, leak_type="burst pipe", force_new=1).json()
    assert not forced["merged"]


def test_nearby_shows_no_personal_data():
    submit(7.3000, 80.1000, contact="0771234567")
    near = client.get("/api/nearby", params={"lat": 7.3, "lon": 80.1}).json()
    assert near and "contact" not in near[0] and set(near[0]) == {"id", "lat", "lon", "type", "status",
                                                                  "distance_m"}


def test_exif_mismatch_and_low_accuracy_flagged():
    d = submit(7.4000, 80.2000, exif_lat=7.5, exif_lon=80.2, accuracy_m=250).json()
    assert "photo GPS" in d["review_reason"] and "low GPS accuracy" in d["review_reason"]


# ---------- staff ----------
def test_login_required_and_wrong_password():
    assert client.get("/api/incidents").status_code == 401
    assert client.post("/api/login", json={"username": "officer", "password": "x"}).status_code == 401


def test_fix_first_queue_sorted_and_filtered():
    rows = client.get("/api/incidents", headers=OFFICER).json()
    open_rows = [r for r in rows if r["status"] not in ("Resolved", "Rejected")]
    assert [r["score"] for r in open_rows] == sorted([r["score"] for r in open_rows], reverse=True)
    only_colombo = client.get("/api/incidents", headers=OFFICER, params={"district": "Colombo"}).json()
    assert only_colombo and all(r["district"] == "Colombo" for r in only_colombo)


def test_full_workflow_with_work_order_and_after_photo():
    tid = submit(6.9000, 79.9000, contact="citizen@example.com").json()["tracking_id"]
    iid = [r for r in client.get("/api/incidents", headers=OFFICER).json() if r["tracking_id"] == tid][0]["id"]

    # crew cannot touch a job that is not theirs
    assert client.post(f"/api/incidents/{iid}/status", json={"status": "In Progress"},
                       headers=CREW).status_code == 403
    crew_id = client.get("/api/crews", headers=OFFICER).json()[0]["id"]
    assert client.post(f"/api/incidents/{iid}/assign", json={"crew_id": crew_id}, headers=OFFICER).status_code == 200
    assert any(r["id"] == iid for r in client.get("/api/incidents", headers=CREW).json())
    assert client.post(f"/api/incidents/{iid}/status", json={"status": "In Progress"},
                       headers=CREW).status_code == 200
    # Resolved only with an after-photo
    assert client.post(f"/api/incidents/{iid}/status", json={"status": "Resolved"},
                       headers=CREW).status_code == 400
    r = client.post(f"/api/incidents/{iid}/resolve", headers=CREW,
                    files={"after_photo": ("after.jpg", make_photo(1), "image/jpeg")})
    assert r.status_code == 200 and "officer to confirm" in r.json()["verification"]
    assert client.get("/api/track/" + tid).json()["status"] == "Resolved"
    # crew does not see citizen contact details, officer does
    assert client.get(f"/api/incidents/{iid}", headers=CREW).json()["reports"][0]["contact"] == ""
    assert client.get(f"/api/incidents/{iid}", headers=OFFICER).json()["reports"][0]["contact"]
    # a notification was created for the citizen
    outbox = client.get("/api/admin/overview", headers=ADMIN).json()["outbox"]
    assert any(n["contact"] == "citizen@example.com" for n in outbox)


def test_override_saves_feedback_and_retrain():
    iid = client.get("/api/incidents", headers=OFFICER).json()[0]["id"]
    assert client.post(f"/api/incidents/{iid}/override", json={"band": "Low", "reason": ""},
                       headers=OFFICER).status_code == 400
    assert client.post(f"/api/incidents/{iid}/override", json={"band": "Low", "reason": "minor drip"},
                       headers=OFFICER).status_code == 200
    assert client.post(f"/api/incidents/{iid}/override", json={"band": "Low", "reason": "x"},
                       headers=CREW).status_code == 403
    overview = client.get("/api/admin/overview", headers=ADMIN).json()
    assert overview["feedback"] and overview["priority"]["officer_agreement_pct"] < 100
    assert client.post("/api/admin/retrain", headers=ADMIN).json()["feedback_rows"] >= 1


def test_review_can_reject_invalid_report():
    tid = submit(8.3000, 80.4000).json()["tracking_id"]
    iid = [r for r in client.get("/api/incidents", headers=OFFICER).json() if r["tracking_id"] == tid][0]["id"]
    assert client.post(f"/api/incidents/{iid}/review", json={"valid": False, "reason": "puddle"},
                       headers=OFFICER).status_code == 200
    assert client.get("/api/track/" + tid).json()["status"] == "Rejected"


def test_notes_and_audit_log():
    iid = client.get("/api/incidents", headers=OFFICER).json()[0]["id"]
    client.post(f"/api/incidents/{iid}/note", json={"text": "Road closed, go via side lane"}, headers=OFFICER)
    assert "side lane" in client.get(f"/api/incidents/{iid}", headers=OFFICER).json()["notes"]
    actions = {a["action"] for a in client.get("/api/stats", headers=OFFICER).json()["audit"]}
    assert {"login", "override"} <= actions or "assign" in actions


def test_stats_heatmap_and_hotspots():
    for k in range(3):
        submit(6.8000 + k * 0.0006, 79.9500, pattern=k, force_new=1)  # 3 leaks ~65 m apart
    s = client.get("/api/stats", headers=OFFICER).json()
    assert s["heat_points"] and s["hotspots"] and s["by_district"]
    assert client.get("/api/stats", headers=CREW).status_code == 403


def test_admin_user_management():
    assert client.post("/api/admin/users", headers=OFFICER, json={"username": "x", "password": "y",
                                                                   "role": "crew", "name": "X"}).status_code == 403
    r = client.post("/api/admin/users", headers=ADMIN, json={"username": "crew3", "password": "crew1234",
                                                             "role": "crew", "name": "Repair Crew 3"})
    assert r.status_code == 200
    assert login("crew3", "crew1234")["token"]
    uid = [u for u in client.get("/api/admin/users", headers=ADMIN).json() if u["username"] == "crew3"][0]["id"]
    client.post(f"/api/admin/users/{uid}/active", headers=ADMIN, json={"active": False})
    assert client.post("/api/login", json={"username": "crew3", "password": "crew1234"}).status_code == 401


def test_photos_need_login():
    rows = client.get("/api/incidents", headers=OFFICER).json()
    photo = client.get(f"/api/incidents/{rows[0]['id']}", headers=OFFICER).json()["reports"][0]["photo"]
    assert client.get(f"/api/photo/{photo}").status_code == 401
    assert client.get(f"/api/photo/{photo}", params={"token": OFFICER["token"]}).status_code == 200


# ---------- AI path (Gemini answer is faked, so no key or internet is needed) ----------
def test_trusted_ai_result_fills_type_and_severity(monkeypatch):
    fake = {"is_leak": True, "type": "burst pipe", "severity": 88, "confidence": 0.9,
            "description": "Water spraying from a broken pipe."}
    monkeypatch.setattr(ai_service, "_gemini", lambda prompt, img: fake)
    ai_service._cache.clear()
    d = submit(9.6600, 80.0200, pattern=1, leak_type="small leak", severity=10).json()
    assert d["needs_review"] is False
    t = client.get("/api/track/" + d["tracking_id"]).json()
    assert t["leak_type"] == "burst pipe"
    ai_service._cache.clear()


def test_ai_not_leak_goes_to_review(monkeypatch):
    monkeypatch.setattr(ai_service, "_gemini", lambda prompt, img: {"is_leak": False, "confidence": 0.95})
    ai_service._cache.clear()
    d = submit(9.3800, 80.4000, pattern=2).json()
    assert d["needs_review"] and "may not be a leak" in d["review_reason"]
    ai_service._cache.clear()


def test_after_photo_still_leaking_is_refused(monkeypatch):
    tid = submit(8.5700, 81.2300).json()["tracking_id"]
    iid = [r for r in client.get("/api/incidents", headers=OFFICER).json() if r["tracking_id"] == tid][0]["id"]
    monkeypatch.setattr(ai_service, "_gemini", lambda prompt, img: {"still_leaking": True, "confidence": 0.9})
    r = client.post(f"/api/incidents/{iid}/resolve", headers=OFFICER,
                    files={"after_photo": ("after.jpg", make_photo(1), "image/jpeg")})
    assert r.status_code == 400 and "still sees a leak" in r.json()["detail"]


def test_officer_can_refresh_map_data():
    iid = client.get("/api/incidents", headers=OFFICER).json()[0]["id"]
    assert client.post(f"/api/incidents/{iid}/refresh-location", headers=OFFICER).status_code == 200
    assert client.post(f"/api/incidents/{iid}/refresh-location", headers=CREW).status_code == 403


def test_nominatim_backup_finds_main_road_and_hospital(monkeypatch):
    """Overpass busy -> Nominatim answers are used (answers are faked, no internet needed)."""
    def fake_get_json(url, data=None, timeout=8):
        if "overpass" in url or "interpreter" in url:
            raise OSError("busy")
        if "/reverse" in url:
            return {"category": "highway", "type": "primary"}
        if "q=hospital" in url:
            return [{"type": "hospital", "lat": "6.9188", "lon": "79.8670"}]
        return []
    monkeypatch.setattr(geo, "_get_json", fake_get_json)
    monkeypatch.setattr(geo, "online", lambda: True)
    monkeypatch.setattr(geo.time, "sleep", lambda s: None)
    assert geo.osm_context(6.9187, 79.8669) == {"road": "main", "sensitive": "hospital"}


def test_env_file_is_read(tmp_path, monkeypatch):
    """Settings come from .env; comments are skipped and a value set in the terminal wins."""
    from app import load_env
    env = tmp_path / ".env"
    env.write_text("﻿# comment\nWL_TEST_A=hello\nWL_TEST_B=\"quoted\"\nWL_TEST_C=from-file\n", encoding="utf-8")
    monkeypatch.setenv("WL_TEST_C", "from-terminal")
    for k in ("WL_TEST_A", "WL_TEST_B"):
        monkeypatch.delenv(k, raising=False)
    assert load_env(env) == ["WL_TEST_A", "WL_TEST_B"]
    assert os.environ["WL_TEST_A"] == "hello" and os.environ["WL_TEST_B"] == "quoted"
    assert os.environ["WL_TEST_C"] == "from-terminal"
    for k in ("WL_TEST_A", "WL_TEST_B"):
        monkeypatch.delenv(k, raising=False)


def test_new_report_does_not_join_a_rejected_incident():
    """A real leak near a rejected report must become its own incident, even with the same photo and type."""
    old = submit(8.3114, 80.4037).json()["tracking_id"]
    iid = [r for r in client.get("/api/incidents", headers=OFFICER).json() if r["tracking_id"] == old][0]["id"]
    assert client.post(f"/api/incidents/{iid}/review", json={"valid": False}, headers=OFFICER).status_code == 200

    new = submit(8.3114, 80.4037, confirm_incident_id=iid).json()
    assert new["merged"] is False and new["tracking_id"] != old
    assert client.get("/api/track/" + new["tracking_id"]).json()["status"] == "Pending"
