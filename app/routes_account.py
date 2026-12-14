"""Routes for signing in and for each user's own account (officer / crew / admin).

  POST /api/login              sign in (FR-20) - 5 wrong passwords lock the account for 10 minutes
  POST /api/logout             sign out
  POST /api/account/password   change your own password
"""
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from . import auth
from .database import DB
from .helpers import STAFF, log

router = APIRouter()


class LoginForm(BaseModel):
    username: str
    password: str


@router.post("/api/login")
def login(form: LoginForm):
    username = form.username.strip()

    # Step 1: is the account locked after too many wrong passwords?
    minutes = auth.minutes_locked(username)
    if minutes:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {minutes} minute(s).")

    # Step 2: check the password
    with DB() as db:
        result = auth.login(db, username, form.password)
        if result:
            token, user = result
            log(db, user["username"], "login")
        else:
            log(db, username, "login failed")
            if auth.minutes_locked(username):
                log(db, username, "account locked", f"{auth.MAX_FAILED_LOGINS} wrong passwords")
    # (the error is raised after the "with" block, so the audit lines above are saved)
    if not result:
        raise HTTPException(401, "Wrong username or password")

    # Step 3: send back who logged in. The page warns users who still have a demo password.
    return {"token": token, "id": user["id"], "username": user["username"],
            "role": user["role"], "name": user["name"],
            "uses_demo_password": form.password in auth.DEMO_PASSWORDS}


@router.post("/api/logout")
def logout(token: str = Header(None)):
    with DB() as db:
        db.run("DELETE FROM sessions WHERE token = ?", (token or "",))
    return {"done": True}


class PasswordForm(BaseModel):
    old_password: str
    new_password: str


@router.post("/api/account/password")
def change_my_password(form: PasswordForm, token: str = Header(None)):
    with DB() as db:
        user = auth.current_user(db, token, STAFF)
        auth.change_password(db, user, form.old_password, form.new_password)
        # Log out every other device of this user, keep only this session
        db.run("DELETE FROM sessions WHERE user_id = ? AND token != ?", (user["id"], token))
        log(db, user["username"], "password changed")
    return {"done": True}
