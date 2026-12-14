"""M2 - login security tests: password rules, password change, admin reset, account lock, session expiry."""
from datetime import datetime, timedelta

from conftest import client, login_as, new_user

from app import auth
from app.database import DB


def test_weak_passwords_are_refused():
    admin = login_as("admin", "admin123")
    for weak in ("short1", "onlyletters", "12345678"):
        response = client.post("/api/admin/users", headers=admin,
                               json={"username": "weakuser", "password": weak, "role": "crew", "name": "W"})
        assert response.status_code == 400 and "8+ characters" in response.json()["detail"]


def test_demo_password_is_flagged_at_login():
    response = client.post("/api/login", json={"username": "officer", "password": "officer123"})
    assert response.json()["uses_demo_password"] is True
    username, password, _ = new_user()
    response = client.post("/api/login", json={"username": username, "password": password})
    assert response.json()["uses_demo_password"] is False


def test_user_can_change_own_password():
    username, password, _ = new_user()
    phone = login_as(username, password)
    laptop = login_as(username, password)

    # wrong current password / weak new password / same password are refused
    assert client.post("/api/account/password", headers=laptop,
                       json={"old_password": "wrong", "new_password": "NewPass123"}).status_code == 400
    assert client.post("/api/account/password", headers=laptop,
                       json={"old_password": password, "new_password": "weak"}).status_code == 400
    assert client.post("/api/account/password", headers=laptop,
                       json={"old_password": password, "new_password": password}).status_code == 400

    assert client.post("/api/account/password", headers=laptop,
                       json={"old_password": password, "new_password": "NewPass123"}).status_code == 200
    # the old password no longer works, the new one does
    assert client.post("/api/login", json={"username": username, "password": password}).status_code == 401
    assert login_as(username, "NewPass123")["token"]
    # this device stays signed in, the other device is signed out
    assert client.get("/api/incidents", headers=laptop).status_code == 200
    assert client.get("/api/incidents", headers=phone).status_code == 401


def test_password_change_needs_login():
    response = client.post("/api/account/password", json={"old_password": "a", "new_password": "NewPass123"})
    assert response.status_code == 401


def test_admin_can_reset_a_password():
    username, password, user_id = new_user()
    old_session = login_as(username, password)
    officer = login_as("officer", "officer123")
    admin = login_as("admin", "admin123")

    assert client.post(f"/api/admin/users/{user_id}/password", headers=officer,
                       json={"password": "Reset1234"}).status_code == 403          # only admins
    assert client.post(f"/api/admin/users/{user_id}/password", headers=admin,
                       json={"password": "weak"}).status_code == 400
    assert client.post(f"/api/admin/users/{user_id}/password", headers=admin,
                       json={"password": "Reset1234"}).status_code == 200
    assert client.get("/api/incidents", headers=old_session).status_code == 401  # signed out
    assert login_as(username, "Reset1234")["token"]
    assert client.post("/api/admin/users/999999/password", headers=admin,
                       json={"password": "Reset1234"}).status_code == 404


def test_account_locks_after_5_wrong_passwords():
    username, password, _ = new_user()
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert client.post("/api/login", json={"username": username, "password": "guess"}).status_code == 401
    # now even the right password is refused for a while
    locked = client.post("/api/login", json={"username": username, "password": password})
    assert locked.status_code == 429 and "Try again" in locked.json()["detail"]
    # the wrong passwords and the lock are written to the audit log
    with DB() as db:
        actions = [row["action"] for row in db.all("SELECT action FROM audit WHERE username = ?", (username,))]
    assert actions.count("login failed") == auth.MAX_FAILED_LOGINS and "account locked" in actions

    # when the lock time is over, the right password works again
    auth.failed_logins[username]["locked_until"] = datetime.now() - timedelta(seconds=1)
    assert login_as(username, password)["token"]


def test_correct_password_resets_the_counter():
    username, password, _ = new_user()
    for _ in range(auth.MAX_FAILED_LOGINS - 1):
        client.post("/api/login", json={"username": username, "password": "guess"})
    login_as(username, password)                       # counter goes back to 0
    client.post("/api/login", json={"username": username, "password": "guess"})
    assert login_as(username, password)["token"]       # still not locked


def test_old_sessions_expire():
    username, password, _ = new_user()
    headers = login_as(username, password)
    too_old = (datetime.now() - timedelta(hours=auth.SESSION_HOURS + 1)).isoformat(timespec="seconds")
    with DB() as db:
        db.run("UPDATE sessions SET created_at = ? WHERE token = ?", (too_old, headers["token"]))
    response = client.get("/api/incidents", headers=headers)
    assert response.status_code == 401 and "expired" in response.json()["detail"]
    with DB() as db:   # the expired session was deleted
        assert db.one("SELECT token FROM sessions WHERE token = ?", (headers["token"],)) is None


def test_passwords_are_not_stored_as_plain_text():
    username, password, user_id = new_user()
    with DB() as db:
        row = db.one("SELECT password_hash, salt FROM users WHERE id = ?", (user_id,))
    assert password not in row["password_hash"] and len(row["salt"]) == 32
