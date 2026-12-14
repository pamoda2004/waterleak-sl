"""WaterLeak SL - the web server. Start it with:   python -m uvicorn app.main:app --reload

This file only puts the parts together. The work is done in the other files:

  routes_citizen.py   pages/API for citizens (report a leak, track it)       - no login
  routes_account.py   sign in / out, change your own password               - all staff
  routes_staff.py     Fix First queue, repairs, statistics                   - officer / crew / admin
  routes_admin.py     users, AI performance, ML retraining                   - admin only
  helpers.py          shared helpers: save photo, Priority Score update, map lookups

  database.py   SQLite or PostgreSQL + PostGIS       auth.py        login, roles, passwords
  ai_service.py Gemini / CLIP photo checks           priority.py    rule-based Priority Score
  ml_model.py   Random Forest (advisory)             duplicates.py  50 m + photo-similarity duplicates
  geo.py        address, district, OpenStreetMap     notify.py      email / SMS outbox
"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import routes_account, routes_admin, routes_citizen, routes_staff
from .auth import seed_demo_users
from .database import DB, init_schema

app = FastAPI(title="WaterLeak SL")

# 1. Create the tables (if they do not exist yet) and the demo users
init_schema()
with DB() as db:
    seed_demo_users(db)

# 2. Add the API routes
app.include_router(routes_citizen.router)
app.include_router(routes_account.router)
app.include_router(routes_staff.router)
app.include_router(routes_admin.router)

# 3. Serve the web pages (index.html, staff.html, ...) from the static folder.
#    This must be last, because "/" would otherwise catch the /api routes.
STATIC_FOLDER = Path(__file__).resolve().parent / "static"
app.mount("/", StaticFiles(directory=STATIC_FOLDER, html=True), name="static")
