# WaterLeak SL - Design

## 1. Architecture
```mermaid
flowchart LR
  C[Citizen PWA<br>index.html] -->|REST / JSON| API[FastAPI<br>app/main.py]
  S[Staff dashboard<br>staff.html] -->|REST + token| API
  API --> AUTH[auth.py]
  API --> AI[ai_service.py] --> G[(Google Gemini)]
  AI -. fallback .-> CLIP[(Local CLIP)]
  API --> PR[priority.py] --> ML[ml_model.py<br>Random Forest]
  API --> DUP[duplicates.py]
  API --> GEO[geo.py] --> OSM[(Nominatim / Overpass)]
  API --> NOT[notify.py] --> SMTP[(Email)]
  API --> DB[(PostgreSQL + PostGIS<br>or SQLite)]
```

## 2. Incident workflow
```mermaid
flowchart TD
  A[Citizen takes photo] --> B[Browser compresses photo, reads EXIF GPS]
  B --> C[AI draft: leak? type, severity, description]
  C --> D[Citizen checks pin, details, sends]
  D --> E{Inside Sri Lanka & valid?}
  E -- no --> X[Rejected with message]
  E -- yes --> F{AI trusted?}
  F -- no --> R[Flag: Needs manual review]
  F -- yes --> G
  R --> G{Open incident within 50 m<br>and similar?}
  G -- yes --> H[Add to incident, report count +1]
  G -- no --> I[New incident + tracking ID]
  I --> J[Background: address, district, OSM road / hospital / school]
  H --> K[Priority Score + reasons, ML suggestion]
  J --> K
  K --> L[Officer Fix First queue]
  L --> M[Review / override / assign crew]
  M --> N[Crew: In Progress]
  N --> O[After-repair photo, AI check]
  O --> P[Resolved + citizen notified]
```

## 3. Database (ERD)
```mermaid
erDiagram
  USERS ||--o{ SESSIONS : has
  USERS ||--o{ WORK_ORDERS : "crew does"
  INCIDENTS ||--|{ REPORTS : groups
  INCIDENTS ||--o{ WORK_ORDERS : has
  INCIDENTS ||--o{ FEEDBACK : "overrides of"
  INCIDENTS ||--o{ NOTIFICATIONS : sends
  USERS {
    int id PK
    text username
    text password_hash
    text salt
    text role
    text name
    text email
    int active
  }
  SESSIONS {
    text token PK
    int user_id FK
    text created_at
  }
  INCIDENTS {
    int id PK
    text tracking_id
    float lat
    float lon
    geography geom
    float accuracy_m
    text location_source
    text address
    text district
    text ds_division
    text leak_type
    int severity
    text road_type
    text sensitive
    text status
    int report_count
    int score
    text band
    text reasons
    text ml_band
    int needs_review
    text review_reason
    int overridden
    text summary
    text notes
    text after_photo
    text verification
    text created_at
    text resolved_at
  }
  REPORTS {
    int id PK
    int incident_id FK
    text photo
    text photo_hash
    text description
    text language
    text contact
    text ai_result
    float exif_lat
    float exif_lon
    text created_at
  }
  WORK_ORDERS {
    int id PK
    int incident_id FK
    int crew_id FK
    text assigned_by
    text status
    text created_at
    text completed_at
  }
  FEEDBACK {
    int id PK
    int incident_id FK
    int severity
    int road_main
    int sensitive_score
    int report_count
    float days_pending
    text rule_band
    text officer_band
    text reason
  }
  NOTIFICATIONS {
    int id PK
    int incident_id FK
    text contact
    text channel
    text message
    int sent
  }
  AUDIT {
    int id PK
    text ts
    text username
    text action
    text detail
  }
```
`geom` exists only in PostgreSQL (GiST index). In SQLite the same queries use the Haversine formula.

## 4. Priority Score (Appendix A)
`score = 0.30·severity + 0.20·road + 0.20·hospital/school + 0.15·duplicates + 0.15·time`

| Factor | 0-100 value |
|---|---|
| Severity | from AI (or citizen if AI is unavailable) |
| Road | main road 100, side road 30 (OpenStreetMap highway class) |
| Hospital / school within 200 m | hospital 100, school 80, none 0 |
| Duplicate reports | 6 or more reports = 100 |
| Time pending | 7 or more days = 100 (recalculated every time the queue loads) |

Bands: 75-100 Critical, 50-74 High, 25-49 Medium, below 25 Low.
The ML model (Random Forest, 100 trees) learns the same bands from 800 synthetic rows, then from officer
overrides (each counted 5 times). Its band is shown as "ML suggests" and never replaces the rule score.

## 5. Requirement checklist
| ID | Requirement | Where |
|---|---|---|
| FR-01 | Report with photo, no login | `POST /api/reports`, index.html |
| FR-02 | Compress < 500 KB | `compress()` in citizen.js |
| FR-03 | GPS + accuracy, drag pin, address search, EXIF, source stored | citizen.js, `location_source`, `accuracy_m` |
| FR-04 | AI leak / not-leak + confidence | `ai_service.analyse_photo` |
| FR-05 | Type + severity | same |
| FR-06 | AI description, editable | `POST /api/analyse` fills the form |
| FR-07 | 3 languages, normalised officer summary | `T` in citizen.js, `summary` column |
| FR-08 | Reverse geocoding | `geo.reverse_geocode` |
| FR-09 | Duplicates within 50 m + similar content | `duplicates.find_duplicate` |
| FR-10 | Priority score + reasons | `priority.py` |
| FR-11 | Fix First queue + filters (area, type, status, date) | `GET /api/incidents` |
| FR-12 | Override with reason → ML feedback | `/override`, `feedback` table, `/admin/retrain` |
| FR-13 | Status flow, logged | `/status`, `/resolve`, `audit` |
| FR-14 | Work orders | `/assign`, `work_orders` |
| FR-15 | Tracking | `GET /api/track/{id}` |
| FR-16 | Notifications | `notify.py` |
| FR-17 | After-photo verification (no leak left + taken within 100 m of the leak) | `POST /api/incidents/{id}/resolve`, `ai_service.check_repair_location` |
| FR-18 | Colour-coded map | staff.js |
| FR-19 | Statistics + heatmap | `GET /api/stats`, Statistics tab |
| FR-20 | Login + roles, password rules, account lock, session expiry, password change / reset | `auth.py`, `routes_account.py`, `/api/admin/users/{id}/password` |
| FR-21 | AI fallback → manual review | `create_report`, `/review` |
| FR-22 | Audit log | `audit` table |
| FR-23 | Nearby leaks, no personal data | `GET /api/nearby` |
| FR-24 | "Same leak?" prompt | citizen.js `loadNearby` |
| FR-25 | Navigate | Google Maps link in incident detail |
| FR-26 | Sri Lanka check + district / DS division | `geo.in_sri_lanka`, `geo.area_for`, `scripts/prepare_ds_boundaries.py` |
| FR-27 | EXIF vs pin check | `geo.exif_gap_m` (> 500 m → review) |
| FR-28 | PostgreSQL / PostGIS | `database.py`, `database/schema_postgis.sql` |

## 6. Differences from the proposal (to explain in the viva)
- **SQLite is kept as a second option** so anyone can run the project without installing PostgreSQL. The same code uses PostGIS when `DATABASE_URL` is set.
- **CLIP fallback is optional** (it needs a 1-2 GB download), so it is in `requirements-ai.txt`, not the main requirements.
- **Image similarity** uses a simple average-hash of the photo instead of neural image embeddings.
- **SMS** needs a paid gateway, so SMS messages are stored in the outbox; email works with SMTP settings.
- **Face / number-plate blurring** is not done; instead photos are never shown on public pages - only to logged-in staff.
- **District** comes from the HDX boundary file when it is added, otherwise from the nearest district centre (approximate).
- **Measured targets** (FG1-FG4, FG9 field tests) need real photos and user tests by the team; `scripts/evaluate_ai.py` and the admin "officer agreement %" help collect them.
