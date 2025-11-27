from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import Depends, HTTPException, status
from jose import JWTError, jwt

from app.config import get_settings
from app.database import db
from app.models import UserBase
from app.utils.security import token_expiry_seconds

from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

oauth2_scheme = HTTPBearer()


async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(oauth2_scheme)) -> UserBase:
    token = credentials.credentials
    settings = get_settings()
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
        user_id: str | None = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    record = await db.fetchrow("SELECT * FROM users WHERE id = $1", UUID(user_id))
    if not record:
        raise credentials_exception

    return UserBase.model_validate(dict(record))


async def ensure_project_member(project_id: UUID, user_id: UUID) -> dict[str, Any]:
    member = await db.fetchrow(
        "SELECT pm.*, u.email, u.full_name FROM project_members pm "
        "JOIN users u ON u.id = pm.user_id "
        "WHERE pm.project_id = $1 AND pm.user_id = $2",
        project_id,
        user_id,
    )
    if not member:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return dict(member)


async def ensure_project_owner(project_id: UUID, user_id: UUID) -> None:
    project = await db.fetchrow("SELECT owner_id FROM projects WHERE id = $1", project_id)
    if not project or project["owner_id"] != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Owner access required")


def build_token_response(token: str) -> dict[str, Any]:
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": token_expiry_seconds(),
    }

