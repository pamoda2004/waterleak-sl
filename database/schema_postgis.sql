-- WaterLeak SL - PostgreSQL + PostGIS schema (FR-28).
-- The app runs this automatically at start-up when DATABASE_URL is set.
-- Manual use:  psql -d waterleak -f database/schema_postgis.sql

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS users(
    id SERIAL PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT, salt TEXT,
    role TEXT CHECK (role IN ('officer', 'crew', 'admin')), name TEXT, email TEXT, active INTEGER DEFAULT 1);

CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), created_at TEXT);

CREATE TABLE IF NOT EXISTS incidents(
    id SERIAL PRIMARY KEY, tracking_id TEXT UNIQUE,
    lat DOUBLE PRECISION, lon DOUBLE PRECISION,
    geom GEOGRAPHY(Point, 4326),               -- used by ST_DWithin for duplicates / nearby leaks
    accuracy_m DOUBLE PRECISION, location_source TEXT, address TEXT, district TEXT, ds_division TEXT,
    leak_type TEXT, severity INTEGER, road_type TEXT, sensitive TEXT, context_source TEXT,
    status TEXT DEFAULT 'Pending', report_count INTEGER DEFAULT 1, score INTEGER, band TEXT, reasons TEXT,
    ml_band TEXT, needs_review INTEGER DEFAULT 0, review_reason TEXT, overridden INTEGER DEFAULT 0,
    summary TEXT, notes TEXT DEFAULT '', after_photo TEXT, verification TEXT,
    created_at TEXT, resolved_at TEXT);
CREATE INDEX IF NOT EXISTS incidents_geom_idx ON incidents USING GIST (geom);

CREATE TABLE IF NOT EXISTS reports(
    id SERIAL PRIMARY KEY, incident_id INTEGER REFERENCES incidents(id), photo TEXT, photo_hash TEXT,
    description TEXT, language TEXT, contact TEXT, ai_result TEXT,
    exif_lat DOUBLE PRECISION, exif_lon DOUBLE PRECISION, created_at TEXT);

CREATE TABLE IF NOT EXISTS work_orders(
    id SERIAL PRIMARY KEY, incident_id INTEGER REFERENCES incidents(id), crew_id INTEGER REFERENCES users(id),
    assigned_by TEXT, status TEXT DEFAULT 'Assigned', created_at TEXT, completed_at TEXT);

CREATE TABLE IF NOT EXISTS feedback(
    id SERIAL PRIMARY KEY, incident_id INTEGER, severity INTEGER, road_main INTEGER, sensitive_score INTEGER,
    report_count INTEGER, days_pending DOUBLE PRECISION, rule_band TEXT, officer_band TEXT, reason TEXT,
    created_at TEXT);

CREATE TABLE IF NOT EXISTS notifications(
    id SERIAL PRIMARY KEY, incident_id INTEGER, contact TEXT, channel TEXT, message TEXT,
    sent INTEGER DEFAULT 0, created_at TEXT);

CREATE TABLE IF NOT EXISTS audit(id SERIAL PRIMARY KEY, ts TEXT, username TEXT, action TEXT, detail TEXT);
