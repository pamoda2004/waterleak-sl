# WaterLeak SL

**AI-Powered Water Leakage Reporting & Smart Prioritization System** - Group 04, HD in AI & SE 26-01

Citizens report public water leaks with one photo. AI checks the photo, the system finds duplicates and
calculates an explainable Priority Score, and officers get a ranked **Fix First** queue. Repair crews update
their jobs and must upload an after-repair photo before a leak is marked Resolved. The final decision
always stays with a human officer. Pilot area: Colombo.

## Objectives
- Let citizens report a located leak in under 60 seconds, without logging in (FG1)
- Check each photo with AI and classify leak type and severity (FG2)
- Rank leaks with an explainable Priority Score and a Fix First queue (FG3)
- Merge duplicate reports within 50 m into one incident (FG4)
- Give officers a dashboard with filters, map, work orders and the Pending → In Progress → Resolved flow (FG5)
- Tracking ID + status page, notifications (FG6); English, Sinhala and Tamil (FG7)
- Heatmap and statistics (FG8); accurate location tools (FG9); after-repair photo check (FG10)

## Features
| Area | What it does |
|---|---|
| Citizen app (PWA) | Installable web app. Photo (compressed to < 500 KB in the browser), GPS pin with accuracy circle, drag the pin, address search, location from photo EXIF, nearby leaks, "same leak?" prompt, AI-drafted description you can edit, tracking ID. All text in English / සිංහල / தமிழ் |
| AI photo check | Google Gemini → optional local CLIP model → "Needs manual review" if no AI or AI unsure. Results cached |
| Duplicates | Open incident within 50 m (PostGIS `ST_DWithin` or Haversine) **and** similar photo / same type / citizen confirmed |
| Priority engine | Rule score from Appendix A (severity 30, road 20, hospital/school 20, duplicates 15, waiting time 15) with reasons; Random Forest ML suggestion (advisory) trained on synthetic data + officer overrides |
| Location data | OpenStreetMap Overpass (main road? hospital/school within 200 m?), Nominatim address, district / DS division, Sri Lanka check, EXIF-vs-pin check, low-accuracy check |
| Officer dashboard | Fix First queue with filters (status, priority, district, type, date), colour-coded map, incident detail with photos, reasons, notes, review (real leak / reject), priority override with reason, crew assignment (work orders), navigation link |
| Crew | Sees only their jobs, sets In Progress, uploads after-repair photo (AI checks no leak is left) |
| Admin | Statistics, heatmap, DBSCAN hotspots, AI performance, officer agreement %, override review, ML retrain, user management, notification outbox, audit log |
| Security & privacy | Roles, PBKDF2 passwords, sessions in DB, input validation, real-image check on upload (EXIF removed), XSS-safe pages, photos only for logged-in staff, contact details hidden from public and crews |

## Technologies
Python 3.10+, FastAPI, PostgreSQL + PostGIS (or SQLite for quick runs), HTML / CSS / JavaScript,
Leaflet + OpenStreetMap + Leaflet.heat, Google Gemini API, scikit-learn (Random Forest, DBSCAN),
Pillow, pytest. Optional: Hugging Face CLIP.

## Setup and installation
```
pip install -r requirements.txt
```

### Database
**Quick start (no setup):** nothing to do - the app uses SQLite in `data/waterleak.db`.

**PostgreSQL + PostGIS (as in the proposal):**
1. Install PostgreSQL 16 from postgresql.org. At the end, open **Stack Builder** → *Spatial Extensions* → install **PostGIS**.
2. Create the database (pgAdmin or `psql -U postgres`): `CREATE DATABASE waterleak;`
3. Add this line to `.env`:
   ```
   DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/waterleak
   ```
   The tables, PostGIS extension and spatial index are created automatically from `database/schema_postgis.sql`.
4. **If you get** `could not load library ".../postgis-3.dll": The specified module could not be found`:
   run `pip install pefile` and `python scripts/check_postgis_dlls.py` to see which DLL is missing.
   On our machine it was `libwinpthread-1.dll`, fixed by copying it from Git for Windows
   (in an Administrator Command Prompt):
   ```
   copy "C:\Program Files\Git\mingw64\bin\libwinpthread-1.dll" "C:\Program Files\PostgreSQL\17\bin\"
   net stop postgresql-x64-17
   net start postgresql-x64-17
   ```

### Settings file (.env)
Settings are kept in a file called `.env` in the project folder, so nothing has to be typed in the terminal.
Copy `.env.example` to `.env` (one is already there) and fill in the values. `.env` is in `.gitignore`, so keys never go to Git.

### AI (optional but recommended)
Get a free key at Google AI Studio (aistudio.google.com/app/apikey) and paste it into `.env`:
```
GEMINI_API_KEY=your-key
```
The default model is `gemini-3.5-flash-lite`; if Google retires it (the server window then shows a `[Gemini error] ... 404` line naming the new model), add `GEMINI_MODEL=new-name` to `.env`.
Without a key every report still works and goes to "Needs manual review".
Local fallback (large download): `pip install -r requirements-ai.txt`.

### Optional extras
- **Email notifications:** add `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` to `.env`. Without them (and for SMS) messages are kept in the admin's outbox.
- **DS divisions:** download the Sri Lanka admin level 3 boundaries (GeoJSON) from data.humdata.org and save as `data/lka_ds_divisions.geojson` (properties `ADM2_EN`, `ADM3_EN`). Without it the nearest district is used.

## Run the application
```
python -m uvicorn app.main:app --reload
```
- Citizen app: http://localhost:8000 (on a phone: install it from the browser menu → *Add to Home screen*)
- Staff dashboard: http://localhost:8000/staff.html

Demo logins: `officer / officer123`, `crew / crew123`, `crew2 / crew123`, `admin / admin123` (change them before real use).

Demo data: `python scripts/seed_sample_data.py` adds 12 sample reports around Colombo.

## Tests and evaluation
```
python -m pytest -q                 # 27 automated tests (API, priority, duplicates, roles, AI paths)
python scripts/evaluate_ai.py       # FG2 accuracy on eval_photos/leak and eval_photos/not_leak
```
Run the tests on PostgreSQL too by setting `DATABASE_URL` to an empty test database first.

## Project structure
```
app/
  main.py            starts the web server and puts the parts together (short)
  routes_citizen.py  citizen API: AI draft, send report, nearby leaks, tracking
  routes_staff.py    staff API: login, Fix First queue, repairs, review, override, statistics
  routes_admin.py    admin API: users, AI performance, ML retraining
  helpers.py         shared helpers: save photo, Priority Score update, map lookups
  database.py        SQLite / PostgreSQL+PostGIS connection
  auth.py            login, roles, sessions, passwords
  ai_service.py      Gemini + CLIP photo analysis, after-photo check
  priority.py        rule-based Priority Score (Appendix A)
  ml_model.py        Random Forest priority model (synthetic data + feedback)
  duplicates.py      50 m search + photo similarity
  geo.py             address, district, OpenStreetMap road / hospital / school, EXIF check
  notify.py          email / SMS outbox
  static/            citizen app (index.html, citizen.js, translations.js), staff app (staff.html, staff.js), PWA files, icons, vendor libraries
database/schema_postgis.sql   PostGIS initialisation script
scripts/                     sample data, AI evaluation
tests/test_api.py            automated tests
docs/DESIGN.md               architecture, workflow, ERD, requirement checklist, changes from the proposal
docs/USER_MANUAL.md          how citizens, officers, crews and admins use the system
```
