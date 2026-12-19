"""Database layer.

Two modes, same code:
  * PostgreSQL + PostGIS  -> set DATABASE_URL=postgresql://user:pass@localhost/waterleak
  * SQLite (default)      -> no setup needed, file data/waterleak.db (good for quick demos/tests)

All SQL in the app uses "?" placeholders; for PostgreSQL they are changed to "%s".
"""
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)

DATABASE_URL = os.environ.get("DATABASE_URL", "")
USE_PG = DATABASE_URL.startswith("postgres")
SQLITE_PATH = os.environ.get("WATERLEAK_DB", str(DATA / "waterleak.db"))

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT,
    salt TEXT, role TEXT, name TEXT, email TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY, tracking_id TEXT UNIQUE,
    lat REAL, lon REAL, accuracy_m REAL, location_source TEXT, address TEXT, district TEXT, ds_division TEXT,
    leak_type TEXT, severity INTEGER, road_type TEXT, sensitive TEXT, context_source TEXT,
    status TEXT DEFAULT 'Pending', report_count INTEGER DEFAULT 1, score INTEGER, band TEXT, reasons TEXT,
    ml_band TEXT, needs_review INTEGER DEFAULT 0, review_reason TEXT, overridden INTEGER DEFAULT 0,
    summary TEXT, notes TEXT DEFAULT '', after_photo TEXT, verification TEXT,
    created_at TEXT, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, incident_id INTEGER, photo TEXT, photo_hash TEXT,
    description TEXT, language TEXT, contact TEXT, ai_result TEXT, exif_lat REAL, exif_lon REAL, created_at TEXT);
CREATE TABLE IF NOT EXISTS work_orders(id INTEGER PRIMARY KEY, incident_id INTEGER, crew_id INTEGER,
    assigned_by TEXT, status TEXT DEFAULT 'Assigned', created_at TEXT, completed_at TEXT);
CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY, incident_id INTEGER, severity INTEGER,
    road_main INTEGER, sensitive_score INTEGER, report_count INTEGER, days_pending REAL,
    rule_band TEXT, officer_band TEXT, reason TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, incident_id INTEGER, contact TEXT,
    channel TEXT, message TEXT, sent INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts TEXT, username TEXT, action TEXT, detail TEXT);
"""


def row_as_dict(cursor, row):
    """SQLite gives rows as tuples. Turn each row into a dict like {"id": 1, "status": "Pending"}."""
    result = {}
    for index, column in enumerate(cursor.description):
        column_name = column[0]
        result[column_name] = row[index]
    return result


class DB:
    """Tiny helper so the rest of the code does not care which database is used."""

    def __init__(self):
        if USE_PG:
            import psycopg
            from psycopg.rows import dict_row
            self.con = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        else:
            self.con = sqlite3.connect(SQLITE_PATH)
            self.con.row_factory = row_as_dict

    def _sql(self, sql):
        return sql.replace("?", "%s") if USE_PG else sql

    def all(self, sql, args=()):
        return list(self.con.execute(self._sql(sql), args).fetchall())

    def one(self, sql, args=()):
        return self.con.execute(self._sql(sql), args).fetchone()

    def run(self, sql, args=()):
        self.con.execute(self._sql(sql), args)

    def insert(self, sql, args=()):
        """Run an INSERT and return the new row id."""
        if USE_PG:
            return self.con.execute(self._sql(sql) + " RETURNING id", args).fetchone()["id"]
        return self.con.execute(sql, args).lastrowid

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type is None:
            self.con.commit()
        self.con.close()


def init_schema():
    with DB() as db:
        if USE_PG:
            db.con.execute((ROOT / "database" / "schema_postgis.sql").read_text())
        else:
            db.con.executescript(SQLITE_SCHEMA)


def set_point(db, incident_id, lat, lon):
    """PostGIS only: keep the geography column in step with lat/lon."""
    if USE_PG:
        db.run("UPDATE incidents SET geom = ST_SetSRID(ST_MakePoint(?, ?), 4326)::geography WHERE id = ?",
               (lon, lat, incident_id))
