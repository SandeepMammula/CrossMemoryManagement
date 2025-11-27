from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping
from uuid import UUID

from app.database import db
from app.utils.meetings import extract_meet_code, get_meet_url


async def create_meeting_from_event(event: Mapping[str, Any], project_id: UUID, meet_url: str) -> UUID:
    attendees = [att.get("email") for att in event.get("attendees", []) if att.get("email")]
    meet_code = extract_meet_code(meet_url)
    record = await db.fetchrow(
        """
        INSERT INTO meetings (
            project_id, calendar_event_id, calendar_id, meet_url, meet_code,
            title, start_time, end_time, attendees, status
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 'scheduled')
        RETURNING id
        """,
        project_id,
        event.get("id"),
        event.get("organizer", {}).get("email"),
        meet_url,
        meet_code,
        event.get("summary") or "Untitled Meeting",
        _parse_time(event.get("start")),
        _parse_time(event.get("end")),
        attendees,
    )

    await ensure_transcript_exists(record["id"])
    return record["id"]


async def update_meeting_from_event(meeting_id: UUID, event: Mapping[str, Any], project_id: UUID, meet_url: str) -> None:
    attendees = [att.get("email") for att in event.get("attendees", []) if att.get("email")]
    meet_code = extract_meet_code(meet_url)
    await db.execute(
        """
        UPDATE meetings
        SET project_id = $2,
            title = $3,
            start_time = $4,
            end_time = $5,
            meet_url = $6,
            meet_code = $7,
            attendees = $8,
            updated_at = NOW()
        WHERE id = $1
        """,
        meeting_id,
        project_id,
        event.get("summary") or "Untitled Meeting",
        _parse_time(event.get("start")),
        _parse_time(event.get("end")),
        meet_url,
        meet_code,
        attendees,
    )


async def ensure_transcript_exists(meeting_id: UUID) -> None:
    await db.execute(
        "INSERT INTO transcripts (meeting_id, content) VALUES ($1, '') ON CONFLICT (meeting_id) DO NOTHING",
        meeting_id,
    )


async def create_uncategorized_meeting(meet_url: str) -> UUID:
    meet_code = extract_meet_code(meet_url)
    record = await db.fetchrow(
        """
        INSERT INTO meetings (project_id, meet_url, meet_code, title, status)
        VALUES (NULL, $1, $2, 'Uncategorized Meeting', 'scheduled')
        RETURNING id
        """,
        meet_url,
        meet_code,
    )
    await ensure_transcript_exists(record["id"])
    return record["id"]


async def get_meeting_detail(meeting_id: UUID) -> Mapping[str, Any] | None:
    return await db.fetchrow(
        """
        SELECT m.*, p.name AS project_name
        FROM meetings m
        LEFT JOIN projects p ON p.id = m.project_id
        WHERE m.id = $1
        """,
        meeting_id,
    )


def _parse_time(value: Mapping[str, Any] | None) -> datetime | None:
    if not value:
        return None
    date_time = value.get("dateTime")
    if date_time:
        return datetime.fromisoformat(date_time.replace("Z", "+00:00"))
    date_only = value.get("date")
    if date_only:
        return datetime.fromisoformat(f"{date_only}T00:00:00+00:00")
    return None


