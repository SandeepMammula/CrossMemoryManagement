from __future__ import annotations

import secrets
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app import models
from app.database import db
from app.deps import ensure_project_member, ensure_project_owner, get_current_user
from app.utils.security import get_password_hash

router = APIRouter()


@router.post("", response_model=models.ProjectBase)
async def create_project(payload: models.ProjectCreate, current_user: models.UserBase = Depends(get_current_user)):
    async with db.transaction():
        project = await db.fetchrow(
            """
            INSERT INTO projects (name, description, calendar_id, owner_id)
            VALUES ($1, $2, $3, $4)
            RETURNING *
            """,
            payload.name,
            payload.description,
            payload.calendar_id,
            current_user.id,
        )

        await db.execute(
            """
            INSERT INTO project_members (project_id, user_id, role)
            VALUES ($1, $2, 'owner')
            ON CONFLICT DO NOTHING
            """,
            project["id"],
            current_user.id,
        )

    return _project_response(project)


@router.get("", response_model=list[models.ProjectBase])
async def list_projects(current_user: models.UserBase = Depends(get_current_user)):
    rows = await db.fetch(
        """
        SELECT p.*,
               COUNT(DISTINCT pm2.id) AS member_count,
               COUNT(DISTINCT m.id) AS meeting_count
        FROM projects p
        JOIN project_members pm ON pm.project_id = p.id
        LEFT JOIN project_members pm2 ON pm2.project_id = p.id
        LEFT JOIN meetings m ON m.project_id = p.id
        WHERE pm.user_id = $1 AND p.deleted_at IS NULL
        GROUP BY p.id
        ORDER BY p.created_at DESC
        """,
        current_user.id,
    )
    return [_project_response(row) for row in rows]


@router.get("/{project_id}")
async def get_project(project_id: UUID, current_user: models.UserBase = Depends(get_current_user)):
    await ensure_project_member(project_id, current_user.id)
    project = await db.fetchrow("SELECT * FROM projects WHERE id = $1 AND deleted_at IS NULL", project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    members = await db.fetch(
        """
        SELECT pm.*, u.email, u.full_name
        FROM project_members pm
        JOIN users u ON u.id = pm.user_id
        WHERE pm.project_id = $1
        ORDER BY pm.created_at ASC
        """,
        project_id,
    )

    recent_meetings = await db.fetch(
        """
        SELECT id, title, start_time, status
        FROM meetings
        WHERE project_id = $1
        ORDER BY start_time DESC NULLS LAST
        LIMIT 5
        """,
        project_id,
    )

    return {
        "project": _project_response(project),
        "members": [
            models.ProjectMember(
                id=member["id"],
                project_id=member["project_id"],
                user_id=member["user_id"],
                email=member["email"],
                full_name=member["full_name"],
                role=member["role"],
            )
            for member in members
        ],
        "recent_meetings": [dict(m) for m in recent_meetings],
    }


@router.put("/{project_id}", response_model=models.ProjectBase)
async def update_project(project_id: UUID, payload: models.ProjectUpdate, current_user: models.UserBase = Depends(get_current_user)):
    await ensure_project_owner(project_id, current_user.id)
    project = await db.fetchrow(
        """
        UPDATE projects
        SET name = $1,
            description = $2,
            calendar_id = $3,
            updated_at = NOW()
        WHERE id = $4
        RETURNING *
        """,
        payload.name,
        payload.description,
        payload.calendar_id,
        project_id,
    )
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    return _project_response(project)


@router.delete("/{project_id}")
async def delete_project(project_id: UUID, current_user: models.UserBase = Depends(get_current_user)):
    await ensure_project_owner(project_id, current_user.id)
    await db.execute("UPDATE projects SET deleted_at = NOW() WHERE id = $1", project_id)
    return {"success": True}


@router.get("/{project_id}/meetings")
async def list_project_meetings(
    project_id: UUID,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = 20,
    offset: int = 0,
    current_user: models.UserBase = Depends(get_current_user),
):
    await ensure_project_member(project_id, current_user.id)
    params: list[Any] = [project_id]
    query = [
        """
        SELECT m.*,
               COUNT(DISTINCT d.id) AS decision_count,
               COUNT(DISTINCT a.id) AS action_count
        FROM meetings m
        LEFT JOIN decisions d ON d.meeting_id = m.id
        LEFT JOIN action_items a ON a.meeting_id = m.id
        WHERE m.project_id = $1
        """
    ]

    if status_filter:
        params.append(status_filter)
        query.append(f" AND m.status = ${len(params)}")

    params.extend([limit, offset])
    query.append(f" GROUP BY m.id ORDER BY m.start_time DESC NULLS LAST LIMIT ${len(params)-1} OFFSET ${len(params)}")

    rows = await db.fetch("".join(query), *params)
    return [dict(row) for row in rows]


@router.post("/{project_id}/members", response_model=models.ProjectMember)
async def add_member(
    project_id: UUID,
    payload: models.ProjectMemberAdd,
    current_user: models.UserBase = Depends(get_current_user),
):
    await ensure_project_owner(project_id, current_user.id)

    member = await db.fetchrow("SELECT * FROM users WHERE email = $1", payload.user_email.lower())
    if not member:
        random_password = secrets.token_urlsafe(16)
        member = await db.fetchrow(
            """
            INSERT INTO users (email, full_name, password_hash)
            VALUES ($1, $2, $3)
            RETURNING *
            """,
            payload.user_email.lower(),
            payload.user_email.split("@")[0],
            get_password_hash(random_password),
        )

    record = await db.fetchrow(
        """
        INSERT INTO project_members (project_id, user_id, role)
        VALUES ($1, $2, 'member')
        ON CONFLICT (project_id, user_id) DO UPDATE SET role = 'member'
        RETURNING *
        """,
        project_id,
        member["id"],
    )

    return models.ProjectMember(
        id=record["id"],
        project_id=project_id,
        user_id=member["id"],
        email=member["email"],
        full_name=member["full_name"],
        role=record["role"],
    )


@router.delete("/{project_id}/members/{user_id}")
async def remove_member(project_id: UUID, user_id: UUID, current_user: models.UserBase = Depends(get_current_user)):
    await ensure_project_owner(project_id, current_user.id)
    await db.execute("DELETE FROM project_members WHERE project_id = $1 AND user_id = $2", project_id, user_id)
    return {"success": True}


def _project_response(row: Any) -> models.ProjectBase:
    data = dict(row)
    data.setdefault("member_count", 0)
    data.setdefault("meeting_count", 0)
    return models.ProjectBase.model_validate(data)

