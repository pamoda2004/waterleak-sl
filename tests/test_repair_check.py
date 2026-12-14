"""M3 - the after-repair photo must be taken at the leak's place (and show no leak)."""
from conftest import client, incident_id_for, login_as, make_photo, submit

from app import ai_service

LEAK = (8.7000, 80.6000)


def resolve(incident_id, headers, **gps):
    return client.post(f"/api/incidents/{incident_id}/resolve", headers=headers, data=gps,
                       files={"after_photo": ("after.jpg", make_photo(1), "image/jpeg")})


def test_location_check_rules():
    lat, lon = LEAK
    ok, text = ai_service.check_repair_location(lat, lon, photo_lat=lat + 0.0003, photo_lon=lon)   # ~33 m
    assert ok and "same place" in text
    ok, text = ai_service.check_repair_location(lat, lon, photo_lat=lat + 0.01, photo_lon=lon)     # ~1.1 km
    assert not ok and "away from the leak" in text
    ok, text = ai_service.check_repair_location(lat, lon, phone_lat=lat + 0.01, phone_lon=lon)
    assert ok and "officer to check" in text        # phone GPS alone never blocks (it can be inaccurate)
    ok, text = ai_service.check_repair_location(lat, lon, phone_lat=lat + 0.0005, phone_lon=lon)
    assert ok and "crew phone" in text
    ok, text = ai_service.check_repair_location(lat, lon)
    assert ok and "not checked" in text


def test_photo_taken_somewhere_else_is_refused():
    officer = login_as("officer", "officer123")
    incident_id = incident_id_for(submit(*LEAK).json()["tracking_id"], officer)
    far = resolve(incident_id, officer, photo_lat=LEAK[0] + 0.02, photo_lon=LEAK[1])
    assert far.status_code == 400 and "repair site" in far.json()["detail"]
    assert client.get(f"/api/incidents/{incident_id}", headers=officer).json()["status"] == "Pending"

    near = resolve(incident_id, officer, photo_lat=LEAK[0] + 0.0002, photo_lon=LEAK[1])
    assert near.status_code == 200 and "same place" in near.json()["verification"]
    incident = client.get(f"/api/incidents/{incident_id}", headers=officer).json()
    assert incident["status"] == "Resolved" and "same place" in incident["verification"]


def test_crew_phone_location_is_saved_with_the_repair():
    officer = login_as("officer", "officer123")
    incident_id = incident_id_for(submit(8.7500, 80.6000).json()["tracking_id"], officer)
    response = resolve(incident_id, officer, phone_lat=8.7501, phone_lon=80.6000)
    assert response.status_code == 200 and "crew phone" in response.json()["verification"]


def test_place_is_checked_before_the_ai(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_service, "check_after_photo", lambda image: calls.append(1))
    officer = login_as("officer", "officer123")
    incident_id = incident_id_for(submit(8.8000, 80.6000).json()["tracking_id"], officer)
    assert resolve(incident_id, officer, photo_lat=9.5, photo_lon=80.6).status_code == 400
    assert calls == []      # the wrong photo was not sent to the AI (saves the free Gemini quota)
