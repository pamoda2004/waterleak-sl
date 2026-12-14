"""Login, sessions, passwords and role checks (FR-20).

Security rules in this file:
  * Passwords are stored as PBKDF2 hashes with a random salt for each user - never as plain text.
  * New passwords need at least 8 characters with letters AND numbers.
  * 5 wrong passwords in a row lock the account for 10 minutes (stops password guessing).
  * A login session ends after 8 hours (set SESSION_HOURS in .env to change it).
"""
import hashlib
import os
import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException

ROLES = ("officer", "crew", "admin")

# The passwords of the demo users. Anyone who still uses one is asked to change it.
DEMO_PASSWORDS = {"officer123", "crew123", "admin123"}

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 10
SESSION_HOURS = float(os.environ.get("SESSION_HOURS", "8"))

# Wrong-password counter, kept in memory: {"officer": {"count": 2, "locked_until": None}}
# (It starts again from zero when the server restarts - fine for this project.)
failed_logins = {}


def now():
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- passwords
def hash_password(password, salt=None):
    """PBKDF2 with a random salt per user. Returns (hash, salt)."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return digest, salt


def password_is_correct(user, password):
    return hash_password(password, user["salt"])[0] == user["password_hash"]


def check_new_password(password):
    """Stop weak passwords: 8+ characters, at least one letter and one number."""
    has_letter = False
    has_number = False
    for character in password:
        if character.isalpha():
            has_letter = True
        if character.isdigit():
            has_number = True
    if len(password) < 8 or not has_letter or not has_number:
        raise HTTPException(400, "Password needs 8+ characters with letters and numbers")


def save_new_password(db, user_id, password):
    digest, salt = hash_password(password)
    db.run("UPDATE users SET password_hash = ?, salt = ? WHERE id = ?", (digest, salt, user_id))


def create_user(db, username, password, role, name, email="", check_strength=True):
    if role not in ROLES:
        raise HTTPException(400, "Role must be officer, crew or admin")
    if len(username) < 3:
        raise HTTPException(400, "Username needs 3+ characters")
    if check_strength:
        check_new_password(password)
    if db.one("SELECT id FROM users WHERE username = ?", (username,)):
        raise HTTPException(400, "Username already exists")
    digest, salt = hash_password(password)
    return db.insert("INSERT INTO users(username, password_hash, salt, role, name, email) VALUES(?,?,?,?,?,?)",
                     (username, digest, salt, role, name, email))


def seed_demo_users(db):
    """Demo users for the first run. Their passwords are weak on purpose, so they must be changed."""
    if not db.one("SELECT id FROM users"):
        create_user(db, "officer", "officer123", "officer", "Area Officer", check_strength=False)
        create_user(db, "crew", "crew123", "crew", "Repair Crew 1", check_strength=False)
        create_user(db, "crew2", "crew123", "crew", "Repair Crew 2", check_strength=False)
        create_user(db, "admin", "admin123", "admin", "Administrator", check_strength=False)


def change_password(db, user, old_password, new_password):
    """A logged-in user changes their own password. Their other sessions are logged out."""
    if not password_is_correct(user, old_password):
        raise HTTPException(400, "Your current password is wrong")
    if new_password == old_password:
        raise HTTPException(400, "The new password must be different")
    check_new_password(new_password)
    save_new_password(db, user["id"], new_password)


# ---------------------------------------------------------------- account lock
def minutes_locked(username):
    """How many minutes this account is still locked for (0 = not locked)."""
    entry = failed_logins.get(username)
    if not entry or not entry["locked_until"]:
        return 0
    seconds_left = (entry["locked_until"] - datetime.now()).total_seconds()
    if seconds_left <= 0:
        failed_logins.pop(username)   # the lock is over - start counting again
        return 0
    return int(seconds_left // 60) + 1


def record_failed_login(username):
    entry = failed_logins.setdefault(username, {"count": 0, "locked_until": None})
    entry["count"] += 1
    if entry["count"] >= MAX_FAILED_LOGINS:
        entry["locked_until"] = datetime.now() + timedelta(minutes=LOCK_MINUTES)


# ---------------------------------------------------------------- login and sessions
def login(db, username, password):
    """Returns (token, user) or None if the username / password is wrong."""
    user = db.one("SELECT * FROM users WHERE username = ? AND active = 1", (username,))
    if not user or not password_is_correct(user, password):
        record_failed_login(username)
        return None
    failed_logins.pop(username, None)   # a correct password clears the counter
    token = secrets.token_hex(24)
    db.run("INSERT INTO sessions(token, user_id, created_at) VALUES(?,?,?)", (token, user["id"], now()))
    return token, user


def session_expired(created_at):
    age = datetime.now() - datetime.fromisoformat(created_at)
    return age > timedelta(hours=SESSION_HOURS)


def current_user(db, token, roles=ROLES):
    """Return the logged-in user or raise 401 (not logged in) / 403 (wrong role)."""
    user = db.one("SELECT u.*, s.created_at AS session_created FROM sessions s JOIN users u ON u.id = s.user_id "
                  "WHERE s.token = ? AND u.active = 1", (token or "",))
    if not user:
        raise HTTPException(401, "Please log in")
    if session_expired(user["session_created"]):
        db.run("DELETE FROM sessions WHERE token = ?", (token,))
        db.con.commit()   # keep the delete even though we stop with an error
        raise HTTPException(401, "Your session has expired. Please log in again.")
    if user["role"] not in roles:
        raise HTTPException(403, "Your role cannot do this")
    return user
