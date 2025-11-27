from __future__ import annotations

import asyncio
from typing import Any, Dict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app import models
from app.database import db
from app.deps import ensure_project_member, ensure_project_owner, get_current_user
from app.services import calendar
from app.services.meetings import (
    create_meeting_from_event,
    create_uncategorized_meeting,
    ensure_transcript_exists,
    get_meeting_detail,
    update_meeting_from_event,
)
from app.tasks.processing import queue_process_meeting
from app.utils.meetings import extract_meet_code, get_meet_url, today_window

router = APIRouter()


@router.post("/identify", response_model=models.MeetingSummary)
async def identify_meeting(payload: models.MeetingIdentifyRequest, current_user: models.UserBase = Depends(get_current_user)):
    meet_code = extract_meet_code(payload.meet_url)
    if not meet_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Meet URL")

    existing = await db.fetchrow(
        """
        SELECT m.*, p.name AS project_name
        FROM meetings m
        LEFT JOIN projects p ON p.id = m.project_id
        WHERE m.meet_code = $1
        """,
        meet_code,
    )
    if existing:
        return _meeting_summary(existing)

    calendar_match = await _search_calendar_for_meeting(meet_code, current_user)
    if calendar_match:
        return calendar_match

    meeting_id = await create_uncategorized_meeting(payload.meet_url)
    meeting_id = await create_uncategorized_meeting(payload.meet_url)
    return models.MeetingSummary(
        meeting_id=meeting_id,
        project_id=None,
        project_name="Uncategorized",
        meeting_title="Untitled Meeting",
    )


@router.post("/transcript/append")
async def append_transcript(payload: models.TranscriptAppendRequest, current_user: models.UserBase = Depends(get_current_user)):
    meeting = await db.fetchrow("SELECT * FROM meetings WHERE id = $1", payload.meeting_id)
    if not meeting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found")

    project_id = meeting["project_id"]
    if project_id:
        await ensure_project_member(project_id, current_user.id)

    await ensure_transcript_exists(payload.meeting_id)

    async with db.transaction():
        for chunk in payload.transcript_chunks:
            await db.execute(
                """
                INSERT INTO transcript_chunks (meeting_id, speaker, text, timestamp_seconds, sequence)
                VALUES ($1, $2, $3, $4, $5)
                """,
                payload.meeting_id,
                chunk.speaker,
                chunk.text,
                int(chunk.timestamp) if chunk.timestamp is not None else None,
                chunk.sequence,
            )
            formatted_line = _format_chunk_line(chunk)
            await db.execute(
                """
                INSERT INTO transcripts (meeting_id, content)
                VALUES ($1, $2)
                ON CONFLICT (meeting_id) DO UPDATE
                SET content = transcripts.content || E'\n' || EXCLUDED.content,
                    updated_at = NOW()
                """,
                payload.meeting_id,
                formatted_line,
            )

        await db.execute(
            "UPDATE meetings SET status = 'in_progress', updated_at = NOW() WHERE id = $1",
            payload.meeting_id,
        )

    last_sequence = max(chunk.sequence for chunk in payload.transcript_chunks) if payload.transcript_chunks else 0
    return {"success": True, "last_sequence_received": last_sequence}


@router.post("/{meeting_id}/finalize", response_model=models.MeetingFinalizeResponse)
async def finalize_meeting(meeting_id: UUID, current_user: models.UserBase = Depends(get_current_user)):
    meeting = await db.fetchrow("SELECT * FROM meetings WHERE id = $1", meeting_id)
    if not meeting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found")

    if meeting["project_id"]:
        await ensure_project_member(meeting["project_id"], current_user.id)

    await db.execute(
        "UPDATE meetings SET status = 'processing', processing_started_at = NOW() WHERE id = $1",
        meeting_id,
    )

    queue_process_meeting(str(meeting_id))
    return models.MeetingFinalizeResponse(success=True, processing_started=True)


@router.get("/{meeting_id}")
async def get_meeting(meeting_id: UUID, current_user: models.UserBase = Depends(get_current_user)):
    meeting = await get_meeting_detail(meeting_id)
    if not meeting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found")

    if meeting["project_id"]:
        await ensure_project_member(meeting["project_id"], current_user.id)

    decisions = await db.fetch("SELECT * FROM decisions WHERE meeting_id = $1", meeting_id)
    action_items = await db.fetch("SELECT * FROM action_items WHERE meeting_id = $1", meeting_id)
    topics = await db.fetch("SELECT * FROM topics WHERE meeting_id = $1", meeting_id)
    quotes = await db.fetch("SELECT * FROM quotes WHERE meeting_id = $1", meeting_id)
    transcript = await db.fetchrow("SELECT content FROM transcripts WHERE meeting_id = $1", meeting_id)

    return {
        "meeting": dict(meeting),
        "transcript": transcript["content"] if transcript else "",
        "decisions": [dict(d) for d in decisions],
        "action_items": [dict(a) for a in action_items],
        "topics": [dict(t) for t in topics],
        "quotes": [dict(q) for q in quotes],
    }


@router.post("/{meeting_id}/assign-project")
async def assign_project(
    meeting_id: UUID,
    payload: models.MeetingAssignRequest,
    current_user: models.UserBase = Depends(get_current_user),
):
    await ensure_project_owner(payload.project_id, current_user.id)
    meeting = await db.fetchrow("SELECT * FROM meetings WHERE id = $1", meeting_id)
    if not meeting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found")

    await db.execute(
        "UPDATE meetings SET project_id = $1, updated_at = NOW() WHERE id = $2",
        payload.project_id,
        meeting_id,
    )

    queue_process_meeting(str(meeting_id))
    return {"success": True}


async def _search_calendar_for_meeting(meet_code: str, current_user: models.UserBase) -> models.MeetingSummary | None:
    user_record = await db.fetchrow("SELECT * FROM users WHERE id = $1", current_user.id)
    if not user_record:
        return None

    creds, refreshed = calendar.refresh_credentials_if_needed(dict(user_record))
    if not creds:
        return None

    if refreshed:
        await db.execute(
            """
            UPDATE users
            SET google_access_token = $1,
                google_access_token_expires_at = $2,
                updated_at = NOW()
            WHERE id = $3
            """,
            creds.token,
            creds.expiry,
            current_user.id,
        )

    service = await asyncio.to_thread(calendar.build_calendar_service, creds)

    projects = await db.fetch(
        """
        SELECT p.*
        FROM projects p
        JOIN project_members pm ON pm.project_id = p.id
        WHERE pm.user_id = $1
        """,
        current_user.id,
    )

    today_min, today_max = today_window()

    for project in projects:
        if not project["calendar_id"]:
            continue

        events = await asyncio.to_thread(
            _list_events,
            service,
            project["calendar_id"],
            today_min,
            today_max,
        )

        for event in events:
            meet_url = get_meet_url(event)
            if meet_url and meet_code in meet_url:
                meeting_id = await create_meeting_from_event(event, project["id"], meet_url)
                return models.MeetingSummary(
                    meeting_id=meeting_id,
                    project_id=project["id"],
                    project_name=project["name"],
                    meeting_title=event.get("summary", "Untitled Meeting"),
                )

    return None


def _list_events(service, calendar_id: str, time_min: str, time_max: str):
    events_result = (
        service.events()
        .list(
            calendarId=calendar_id,
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy="startTime",
        )
        .execute()
    )
    return events_result.get("items", [])


def _format_chunk_line(chunk: models.TranscriptChunk) -> str:
    prefix = f"[{chunk.speaker}] " if chunk.speaker else ""
    return prefix + chunk.text


def _meeting_summary(row: Dict[str, Any]) -> models.MeetingSummary:
    return models.MeetingSummary(
        meeting_id=row["id"],
        project_id=row.get("project_id"),
        project_name=row.get("project_name"),
        meeting_title=row.get("title") or "Untitled Meeting",
    )

