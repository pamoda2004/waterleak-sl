"""Routes for the admin only.

  GET  /api/admin/users                 list users
  POST /api/admin/users                 add a user
  POST /api/admin/users/{id}/active     switch a user on / off
  POST /api/admin/users/{id}/password   set a new password for a user (e.g. a forgotten password)
  GET  /api/admin/overview              AI performance, officer agreement (FG3), notification outbox
  POST /api/admin/retrain               train the ML model again with officer feedback
"""
import json

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from . import ai_service, ml_model
from .auth import check_new_password, create_user, current_user, save_new_password
from .database import DB, USE_PG
from .helpers import ADMIN_ONLY, log, recompute

router = APIRouter()


class NewUserForm(BaseModel):
    username: str
    password: str
    role: str
    name: str
    email: str = ""


class ActiveForm(BaseModel):
    active: bool


class ResetPasswordForm(BaseModel):
    password: str


@router.get("/api/admin/users")
def list_users(token: str = Header(None)):
    with DB() as db:
        current_user(db, token, ADMIN_ONLY)
        return db.all("SELECT id, username, role, name, email, active FROM users ORDER BY id")


@router.post("/api/admin/users")
def add_user(form: NewUserForm, token: str = Header(None)):
    with DB() as db:
        admin = current_user(db, token, ADMIN_ONLY)
        create_user(db, form.username.strip(), form.password, form.role, form.name.strip(), form.email.strip())
        log(db, admin["username"], "create user", f"{form.username} ({form.role})")
    return {"done": True}


@router.post("/api/admin/users/{user_id}/active")
def set_active(user_id: int, form: ActiveForm, token: str = Header(None)):
    with DB() as db:
        admin = current_user(db, token, ADMIN_ONLY)
        if user_id == admin["id"]:
            raise HTTPException(400, "You cannot switch yourself off")
        db.run("UPDATE users SET active = ? WHERE id = ?", (int(form.active), user_id))
        db.run("DELETE FROM sessions WHERE user_id = ?", (user_id,))   # log the user out everywhere
        log(db, admin["username"], "user active", f"user {user_id} -> {form.active}")
    return {"done": True}


@router.post("/api/admin/users/{user_id}/password")
def reset_password(user_id: int, form: ResetPasswordForm, token: str = Header(None)):
    """The admin gives a user a new password, e.g. when a crew member forgot theirs."""
    with DB() as db:
        admin = current_user(db, token, ADMIN_ONLY)
        user = db.one("SELECT id, username FROM users WHERE id = ?", (user_id,))
        if not user:
            raise HTTPException(404, "No such user")
        check_new_password(form.password)
        save_new_password(db, user_id, form.password)
        db.run("DELETE FROM sessions WHERE user_id = ?", (user_id,))   # the old password's sessions end
        log(db, admin["username"], "reset password", user["username"])
    return {"done": True}


def ai_summary(reports, incidents):
    """Numbers for the 'AI performance' card."""
    # Read the saved AI answers (some reports have none because the AI was not available)
    answers = []
    for report in reports:
        if report["ai_result"]:
            answer = json.loads(report["ai_result"])
            if answer:
                answers.append(answer)

    gemini, clip, not_leak, total_confidence = 0, 0, 0, 0.0
    for answer in answers:
        if answer.get("source") == "gemini":
            gemini += 1
        if answer.get("source") == "clip":
            clip += 1
        if not answer["is_leak"]:
            not_leak += 1
        total_confidence += answer["confidence"]

    rejected, waiting = 0, 0
    for incident in incidents:
        if incident["status"] == "Rejected":
            rejected += 1
        if incident["needs_review"]:
            waiting += 1

    return {"reports": len(reports),
            "analysed_by_ai": len(answers),
            "by_source": {"gemini": gemini, "clip": clip},
            "said_not_leak": not_leak,
            "avg_confidence": round(total_confidence / len(answers), 2) if answers else None,
            "rejected_by_officer": rejected,
            "waiting_manual_review": waiting}


@router.get("/api/admin/overview")
def admin_overview(token: str = Header(None)):
    with DB() as db:
        current_user(db, token, ADMIN_ONLY)
        reports = db.all("SELECT ai_result FROM reports")
        incidents = db.all("SELECT needs_review, status FROM incidents")
        feedback = db.all("SELECT f.*, i.tracking_id FROM feedback f LEFT JOIN incidents i "
                          "ON i.id = f.incident_id ORDER BY f.id DESC")
        outbox = db.all("SELECT * FROM notifications ORDER BY id DESC LIMIT 30")

    # FG3: how often officers agree with the Priority Score (each override = one disagreement)
    queue_size = 0
    for incident in incidents:
        if incident["status"] != "Rejected":
            queue_size += 1
    agreement = round(100 * (1 - len(feedback) / queue_size), 1) if queue_size else None

    return {"ai": ai_summary(reports, incidents),
            "priority": {"incidents": queue_size, "overrides": len(feedback), "officer_agreement_pct": agreement},
            "feedback": feedback,
            "outbox": outbox,
            "database": "PostgreSQL + PostGIS" if USE_PG else "SQLite",
            "gemini_configured": bool(ai_service.GEMINI_KEY)}


@router.post("/api/admin/retrain")
def retrain(token: str = Header(None)):
    """Train the ML model again: synthetic data + every officer override saved so far."""
    with DB() as db:
        admin = current_user(db, token, ADMIN_ONLY)
        report = ml_model.train(db.all("SELECT * FROM feedback"))
        # Update the ML suggestion on all open incidents
        for row in db.all("SELECT id FROM incidents WHERE status IN ('Pending', 'In Progress')"):
            recompute(db, row["id"])
        log(db, admin["username"], "retrain ML", json.dumps(report))
    return report
