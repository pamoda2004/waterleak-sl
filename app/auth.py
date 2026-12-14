"""Login, sessions and role checks (FR-20)."""
import hashlib
import secrets
from datetime import datetime

from fastapi import HTTPException

ROLES = ("officer", "crew", "admin")


def now():
    return datetime.now().isoformat(timespec="seconds")


def hash_password(password, salt=None):
    """PBKDF2 with a random salt per user. Returns (hash, salt)."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return digest, salt


def create_user(db, username, password, role, name, email=""):
    if role not in ROLES:
        raise HTTPException(400, "Role must be officer, crew or admin")
    if len(username) < 3 or len(password) < 6:
        raise HTTPException(400, "Username needs 3+ characters and password 6+ characters")
    if db.one("SELECT id FROM users WHERE username = ?", (username,)):
        raise HTTPException(400, "Username already exists")
    digest, salt = hash_password(password)
    return db.insert("INSERT INTO users(username, password_hash, salt, role, name, email) VALUES(?,?,?,?,?,?)",
                     (username, digest, salt, role, name, email))


def seed_demo_users(db):
    if not db.one("SELECT id FROM users"):
        create_user(db, "officer", "officer123", "officer", "Area Officer")
        create_user(db, "crew", "crew123", "crew", "Repair Crew 1")
        create_user(db, "crew2", "crew123", "crew", "Repair Crew 2")
        create_user(db, "admin", "admin123", "admin", "Administrator")


def login(db, username, password):
    user = db.one("SELECT * FROM users WHERE username = ? AND active = 1", (username,))
    if not user or hash_password(password, user["salt"])[0] != user["password_hash"]:
        return None
    token = secrets.token_hex(24)
    db.run("INSERT INTO sessions(token, user_id, created_at) VALUES(?,?,?)", (token, user["id"], now()))
    return token, user


def current_user(db, token, roles=ROLES):
    """Return the logged-in user or raise 401 (not logged in) / 403 (wrong role)."""
    user = db.one("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
                  "WHERE s.token = ? AND u.active = 1", (token or "",))
    if not user:
        raise HTTPException(401, "Please log in")
    if user["role"] not in roles:
        raise HTTPException(403, "Your role cannot do this")
    return user
