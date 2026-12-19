"""Shared set-up for all test files (pytest reads this file first).

The tests use a temporary SQLite database and switch the internet look-ups and Gemini off.
To run them against PostgreSQL + PostGIS instead, set DATABASE_URL first.
"""
import io
import os
import secrets
import sys
import tempfile

os.environ.setdefault("WATERLEAK_DB", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ["WATERLEAK_OFFLINE"] = "1"
os.environ["GEMINI_API_KEY"] = ""
os.environ.setdefault("DATABASE_URL", "")  # tests use SQLite unless DATABASE_URL is set in the terminal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app import database  # noqa: E402

# PostgreSQL keeps its data between test runs, so empty the TEST database first.
# (Only a database with "test" in its name is emptied, so the real data is never touched.)
if database.USE_PG and "test" in database.DATABASE_URL.rsplit("/", 1)[-1]:
    database.init_schema()
    with database.DB() as db:
        db.run("TRUNCATE users, sessions, incidents, reports, work_orders, feedback, notifications, audit "
               "RESTART IDENTITY")

from app.main import app  # noqa: E402

client = TestClient(app)


def make_photo(pattern=0):
    """A small real JPEG. Different patterns give different photo hashes."""
    img = Image.new("RGB", (200, 200), "white")
    draw = ImageDraw.Draw(img)
    if pattern == 0:
        draw.rectangle([0, 0, 100, 200], fill="black")
    elif pattern == 1:
        draw.rectangle([0, 0, 200, 100], fill="black")
    else:
        draw.ellipse([50, 50, 150, 150], fill="black")
    out = io.BytesIO()
    img.save(out, "JPEG")
    return out.getvalue()


def submit(lat, lon, pattern=0, **extra):
    """Send a citizen report and return the response."""
    data = {"lat": lat, "lon": lon, **extra}
    return client.post("/api/reports", files={"photo": ("leak.jpg", make_photo(pattern), "image/jpeg")}, data=data)


def login_as(username, password):
    """Sign in and return the header the API needs: {"token": "..."}."""
    response = client.post("/api/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"token": response.json()["token"]}


def new_user(role="crew", password="Start1234"):
    """Create a fresh user with a random name (so tests never change the demo users)."""
    admin = login_as("admin", "admin123")
    username = f"test_{role}_{secrets.token_hex(3)}"
    response = client.post("/api/admin/users", headers=admin,
                           json={"username": username, "password": password, "role": role, "name": username})
    assert response.status_code == 200, response.text
    user_id = [u for u in client.get("/api/admin/users", headers=admin).json() if u["username"] == username][0]["id"]
    return username, password, user_id


def incident_id_for(tracking_id, headers):
    rows = client.get("/api/incidents", headers=headers).json()
    return [r for r in rows if r["tracking_id"] == tracking_id][0]["id"]
