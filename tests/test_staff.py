"""M7 - tests for the staff page and its API: roles, filters, crew limits, closed incidents, statistics."""
from conftest import client, incident_id_for, login_as, make_photo, new_user, submit


def test_staff_page_is_served():
    page = client.get("/staff.html")
    assert page.status_code == 200
    for element_id in ('id="loginBox"', 'id="queueTab"', 'id="statsTab"', 'id="adminTab"', 'id="accountTab"'):
        assert element_id in page.text
    assert client.get("/staff.js").status_code == 200


def test_every_staff_route_needs_login():
    for path in ("/api/incidents", "/api/incidents/1", "/api/crews", "/api/stats", "/api/admin/users",
                 "/api/admin/overview"):
        assert client.get(path).status_code == 401, path
    assert client.get("/api/incidents", headers={"token": "made-up-token"}).status_code == 401


def test_crew_cannot_use_officer_actions():
    crew = login_as("crew", "crew123")
    officer = login_as("officer", "officer123")
    incident_id = incident_id_for(submit(8.0000, 80.6000).json()["tracking_id"], officer)
    assert client.post(f"/api/incidents/{incident_id}/override", headers=crew,
                       json={"band": "Low", "reason": "x"}).status_code == 403
    assert client.post(f"/api/incidents/{incident_id}/assign", headers=crew, json={"crew_id": 1}).status_code == 403
    assert client.post(f"/api/incidents/{incident_id}/review", headers=crew, json={"valid": True}).status_code == 403
    assert client.get("/api/crews", headers=crew).status_code == 403
    assert client.get("/api/stats", headers=crew).status_code == 403
    assert client.get("/api/admin/users", headers=officer).status_code == 403


def test_crew_only_sees_their_own_jobs():
    officer = login_as("officer", "officer123")
    username, password, crew_id = new_user("crew")
    crew = login_as(username, password)
    assert client.get("/api/incidents", headers=crew).json() == []          # no jobs yet

    mine = incident_id_for(submit(8.1000, 80.6000).json()["tracking_id"], officer)
    not_mine = incident_id_for(submit(8.1100, 80.6000).json()["tracking_id"], officer)
    client.post(f"/api/incidents/{mine}/assign", headers=officer, json={"crew_id": crew_id})

    assert [row["id"] for row in client.get("/api/incidents", headers=crew).json()] == [mine]
    assert client.get(f"/api/incidents/{not_mine}", headers=crew).status_code == 403
    assert client.post(f"/api/incidents/{not_mine}/note", headers=crew, json={"text": "hi"}).status_code == 403


def test_reassigning_moves_the_job_to_the_new_crew():
    officer = login_as("officer", "officer123")
    first_name, first_password, first_id = new_user("crew")
    second_name, second_password, second_id = new_user("crew")
    incident_id = incident_id_for(submit(8.2000, 80.6000).json()["tracking_id"], officer)

    client.post(f"/api/incidents/{incident_id}/assign", headers=officer, json={"crew_id": first_id})
    client.post(f"/api/incidents/{incident_id}/assign", headers=officer, json={"crew_id": second_id})

    orders = client.get(f"/api/incidents/{incident_id}", headers=officer).json()["work_orders"]
    assert [order["status"] for order in orders] == ["Reassigned", "Assigned"]
    assert client.get(f"/api/incidents/{incident_id}", headers=login_as(first_name, first_password)).status_code == 403
    assert client.get(f"/api/incidents/{incident_id}", headers=login_as(second_name, second_password)).status_code == 200


def test_only_active_crews_can_be_assigned():
    officer = login_as("officer", "officer123")
    admin = login_as("admin", "admin123")
    _, _, crew_id = new_user("crew")
    _, _, officer_id = new_user("officer")
    incident_id = incident_id_for(submit(8.3000, 80.6000).json()["tracking_id"], officer)
    assert client.post(f"/api/incidents/{incident_id}/assign", headers=officer,
                       json={"crew_id": officer_id}).status_code == 400                # not a crew
    client.post(f"/api/admin/users/{crew_id}/active", headers=admin, json={"active": False})
    assert client.post(f"/api/incidents/{incident_id}/assign", headers=officer,
                       json={"crew_id": crew_id}).status_code == 400                   # switched off


def test_filters_by_band_type_and_date():
    officer = login_as("officer", "officer123")
    tracking_id = submit(8.4000, 80.6000, leak_type="overflow", severity=95, road_type="main",
                         sensitive="hospital").json()["tracking_id"]
    band = client.get(f"/api/incidents/{incident_id_for(tracking_id, officer)}", headers=officer).json()["band"]
    assert band == "High"                                                  # 28.5 + 20 + 20 + 2.5 = 71

    high = client.get("/api/incidents", headers=officer, params={"band": "High"}).json()
    assert high and all(row["band"] == "High" for row in high)
    overflow = client.get("/api/incidents", headers=officer, params={"leak_type": "overflow"}).json()
    assert overflow and all(row["leak_type"] == "overflow" for row in overflow)
    future = client.get("/api/incidents", headers=officer, params={"date_from": "2999-01-01"}).json()
    assert future == []
    today = client.get("/api/incidents", headers=officer, params={"date_to": "2999-01-01"}).json()
    assert len(today) >= len(overflow)


def test_status_rules_and_closed_incidents():
    officer = login_as("officer", "officer123")
    incident_id = incident_id_for(submit(8.5000, 80.6000).json()["tracking_id"], officer)
    assert client.post(f"/api/incidents/{incident_id}/status", headers=officer,
                       json={"status": "Finished"}).status_code == 400
    assert client.post(f"/api/incidents/{incident_id}/resolve", headers=officer,
                       files={"after_photo": ("a.jpg", make_photo(1), "image/jpeg")}).status_code == 200
    # once resolved, the incident cannot be moved or resolved again
    assert client.post(f"/api/incidents/{incident_id}/status", headers=officer,
                       json={"status": "In Progress"}).status_code == 400
    assert client.post(f"/api/incidents/{incident_id}/resolve", headers=officer,
                       files={"after_photo": ("a.jpg", make_photo(1), "image/jpeg")}).status_code == 400


def test_empty_note_is_refused_and_notes_keep_the_author():
    officer = login_as("officer", "officer123")
    incident_id = incident_id_for(submit(8.6000, 80.6000).json()["tracking_id"], officer)
    assert client.post(f"/api/incidents/{incident_id}/note", headers=officer, json={"text": "   "}).status_code == 400
    client.post(f"/api/incidents/{incident_id}/note", headers=officer, json={"text": "valve closed"})
    notes = client.get(f"/api/incidents/{incident_id}", headers=officer).json()["notes"]
    assert "officer] valve closed" in notes


def test_photo_names_cannot_leave_the_upload_folder():
    officer = login_as("officer", "officer123")
    response = client.get("/api/photo/..%2F..%2Fapp%2Fauth.py", params={"token": officer["token"]})
    assert response.status_code == 404


def test_statistics_count_every_incident():
    officer = login_as("officer", "officer123")
    rows = client.get("/api/incidents", headers=officer).json()
    stats = client.get("/api/stats", headers=officer).json()
    assert stats["total"] == len(rows)
    assert sum(stats["by_status"].values()) == stats["total"]
    assert sum(stats["by_band"].values()) == stats["total"]
    assert stats["audit"] and "action" in stats["audit"][0]
