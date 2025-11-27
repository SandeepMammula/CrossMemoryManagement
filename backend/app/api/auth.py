from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status

from app import models
from app.config import get_settings
from app.database import db
from app.deps import build_token_response, get_current_user
from app.services import calendar
from app.utils.security import (
    create_access_token,
    get_password_hash,
    verify_password,
)

router = APIRouter()


@router.post("/register")
async def register_user(payload: models.UserCreate):
    existing = await db.fetchrow("SELECT id FROM users WHERE email = $1", payload.email.lower())
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    record = await db.fetchrow(
        """
        INSERT INTO users (email, full_name, password_hash)
        VALUES ($1, $2, $3)
        RETURNING *
        """,
        payload.email.lower(),
        payload.full_name,
        get_password_hash(payload.password),
    )

    token = create_access_token(str(record["id"]))
    return {"user": models.UserBase.model_validate(dict(record)), "token": build_token_response(token)}


@router.post("/login")
async def login_user(payload: models.UserLogin):
    user = await db.fetchrow("SELECT * FROM users WHERE email = $1", payload.email.lower())
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    token = create_access_token(str(user["id"]))
    return {"user": models.UserBase.model_validate(dict(user)), "token": build_token_response(token)}


@router.get("/google/connect", response_model=models.GoogleConnectResponse)
async def google_connect(current_user: models.UserBase = Depends(get_current_user)):
    state = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    await db.fetchrow(
        """
        INSERT INTO auth_tokens (user_id, token, token_type, expires_at)
        VALUES ($1, $2, 'google_oauth_state', $3)
        RETURNING id
        """,
        current_user.id,
        state,
        expires_at,
    )

    auth_url = calendar.generate_authorization_url(state)
    return models.GoogleConnectResponse(authorization_url=auth_url)


@router.get("/google/callback")
async def google_callback(state: str, code: str):
    token_record = await db.fetchrow(
        "SELECT * FROM auth_tokens WHERE token = $1 AND token_type = 'google_oauth_state'",
        state,
    )
    if not token_record:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid state parameter")

    if token_record["expires_at"] and token_record["expires_at"] < datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="State expired")

    try:
        tokens = calendar.exchange_code_for_tokens(code)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    await db.execute(
        """
        UPDATE users
        SET google_access_token = $1,
            google_access_token_expires_at = $2,
            google_refresh_token = $3,
            google_refresh_token_iv = $4,
            calendar_connected = true,
            updated_at = NOW()
        WHERE id = $5
        """,
        tokens["access_token"],
        tokens["expires_at"],
        tokens["refresh_token_cipher"],
        tokens["refresh_token_iv"],
        token_record["user_id"],
    )

    await db.execute("DELETE FROM auth_tokens WHERE id = $1", token_record["id"])

    redirect_target = get_settings().GOOGLE_REDIRECT_URI
    return {
        "success": True,
        "message": "Google Calendar connected",
        "redirect_url": redirect_target,
    }


@router.get("/me", response_model=models.UserBase)
async def get_profile(current_user: models.UserBase = Depends(get_current_user)):
    return current_user

