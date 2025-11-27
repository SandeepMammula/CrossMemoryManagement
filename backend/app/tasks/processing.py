from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID

from app.tasks.celery_app import celery_app as app

from app.database import db
from app.services import calendar as calendar_service, embeddings, llm
from app.services.chunker import chunk_transcript
from app.services.meetings import create_meeting_from_event, update_meeting_from_event
from app.services.qdrant import delete_meeting_points, upload_chunks_to_qdrant
from app.utils.meetings import get_meet_url, meeting_time_window

logger = logging.getLogger(__name__)


def queue_process_meeting(meeting_id: str) -> None:
    process_meeting_transcript.delay(str(meeting_id))


@app.task(name="app.tasks.processing.process_meeting_transcript")
def process_meeting_transcript(meeting_id: str) -> None:
    asyncio.run(_process_meeting_transcript(meeting_id))


@app.task(name="app.tasks.processing.sync_calendars")
def sync_calendars() -> None:
    asyncio.run(_sync_calendars())


@app.task(name="app.tasks.processing.check_overdue_actions")
def check_overdue_actions() -> None:
    asyncio.run(_check_overdue_actions())


async def _process_meeting_transcript(meeting_id: str) -> None:
    await db.connect()
    try:
        meeting = await db.fetchrow("SELECT * FROM meetings WHERE id = $1", UUID(meeting_id))
        if not meeting:
            logger.warning("Meeting %s not found for processing", meeting_id)
            return

        transcript = await db.fetchrow("SELECT content FROM transcripts WHERE meeting_id = $1", UUID(meeting_id))
        transcript_text = transcript["content"] if transcript else ""
        if not transcript_text:
            chunks = await db.fetch(
                "SELECT text FROM transcript_chunks WHERE meeting_id = $1 ORDER BY sequence",
                UUID(meeting_id),
            )
            transcript_text = "\n".join(row["text"] for row in chunks)

        if not transcript_text:
            logger.warning("No transcript text to process for meeting %s", meeting_id)
            return

        structured = llm.extract_meeting_structured_data(transcript_text)
        await _store_structured_data(UUID(meeting_id), structured)

        if meeting["project_id"]:
            await _index_transcript_chunks(meeting, transcript_text)

        await db.execute(
            "UPDATE meetings SET status = 'ready', completed_at = NOW(), updated_at = NOW() WHERE id = $1",
            UUID(meeting_id),
        )
    finally:
        await db.disconnect()


async def _store_structured_data(meeting_id: UUID, structured: Mapping[str, Any]) -> None:
    await db.execute("DELETE FROM decisions WHERE meeting_id = $1", meeting_id)
    for decision in structured.get("decisions", []):
        await db.execute(
            """
            INSERT INTO decisions (meeting_id, decision_text, context, reasoning, participants, timestamp_seconds)
            VALUES ($1, $2, $3, $4, $5, $6)
            """,
            meeting_id,
            decision.get("decision_text"),
            decision.get("context"),
            decision.get("reasoning"),
            decision.get("participants"),
            decision.get("timestamp_seconds"),
        )

    await db.execute("DELETE FROM action_items WHERE meeting_id = $1", meeting_id)
    for action in structured.get("action_items", []):
        deadline = _parse_datetime(action.get("deadline"))
        await db.execute(
            """
            INSERT INTO action_items (
                meeting_id, task_description, assignee_email, assignee_name,
                deadline, context, status, timestamp_seconds
            ) VALUES ($1, $2, $3, $4, $5, $6, COALESCE($7, 'pending'), $8)
            """,
            meeting_id,
            action.get("task_description"),
            action.get("assignee_email"),
            action.get("assignee_name"),
            deadline,
            action.get("context"),
            action.get("status"),
            action.get("timestamp_seconds"),
        )

    await db.execute("DELETE FROM topics WHERE meeting_id = $1", meeting_id)
    for topic in structured.get("topics", []):
        await db.execute(
            """
            INSERT INTO topics (meeting_id, topic_name, key_points, duration_seconds, start_time_seconds)
            VALUES ($1, $2, $3, $4, $5)
            """,
            meeting_id,
            topic.get("topic_name"),
            topic.get("key_points", []),
            topic.get("duration_seconds"),
            topic.get("start_time_seconds"),
        )

    await db.execute("DELETE FROM quotes WHERE meeting_id = $1", meeting_id)
    for quote in structured.get("quotes", []):
        await db.execute(
            """
            INSERT INTO quotes (meeting_id, speaker_name, quote_text, context, timestamp_seconds)
            VALUES ($1, $2, $3, $4, $5)
            """,
            meeting_id,
            quote.get("speaker_name"),
            quote.get("quote_text"),
            quote.get("context"),
            quote.get("timestamp_seconds"),
        )


async def _index_transcript_chunks(meeting: Mapping[str, Any], transcript_text: str) -> None:
    chunks = chunk_transcript(transcript_text)
    embeddings_list = embeddings.generate_embeddings([chunk["text"] for chunk in chunks])
    if not chunks or not embeddings_list:
        return
    meeting_id = str(meeting["id"])
    project_id = str(meeting["project_id"])
    meeting_date = (meeting.get("start_time") or datetime.now(timezone.utc)).isoformat()

    delete_meeting_points(meeting_id)
    await db.execute("DELETE FROM meeting_chunk_metadata WHERE meeting_id = $1", meeting["id"])

    point_ids = upload_chunks_to_qdrant(meeting_id, project_id, meeting_date, chunks, embeddings_list)

    for chunk, point_id in zip(chunks, point_ids):
        await db.execute(
            """
            INSERT INTO meeting_chunk_metadata (meeting_id, project_id, chunk_index, token_count, qdrant_point_id)
            VALUES ($1, $2, $3, $4, $5::uuid)
            """,
            meeting["id"],
            meeting["project_id"],
            chunk["chunk_index"],
            chunk["token_count"],
            point_id,
        )


async def _sync_calendars() -> None:
    await db.connect()
    try:
        users = await db.fetch("SELECT * FROM users WHERE calendar_connected = true")
        for user in users:
            try:
                await _sync_user_calendar(dict(user))
            except Exception as exc:
                logger.exception("Calendar sync failed for user %s: %s", user["id"], exc)
    finally:
        await db.disconnect()


async def _sync_user_calendar(user: Mapping[str, Any]) -> None:
    creds, refreshed = calendar_service.refresh_credentials_if_needed(user)
    if not creds:
        return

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
            user["id"],
        )

    service = await asyncio.to_thread(calendar_service.build_calendar_service, creds)
    time_min, time_max = meeting_time_window()

    projects = await db.fetch(
        """
        SELECT * FROM projects
        WHERE id IN (
            SELECT project_id FROM project_members WHERE user_id = $1
        ) AND deleted_at IS NULL
        """,
        user["id"],
    )

    for project in projects:
        calendar_id = project["calendar_id"]
        if not calendar_id:
            continue

        events = await asyncio.to_thread(_list_events, service, calendar_id, time_min, time_max)
        for event in events:
            meet_url = get_meet_url(event)
            if not meet_url:
                continue

            existing = await db.fetchrow("SELECT id FROM meetings WHERE calendar_event_id = $1", event.get("id"))
            if existing:
                await update_meeting_from_event(existing["id"], event, project["id"], meet_url)
            else:
                await create_meeting_from_event(event, project["id"], meet_url)


async def _check_overdue_actions() -> None:
    await db.connect()
    try:
        await db.execute(
            """
            UPDATE action_items
            SET status = 'overdue', updated_at = NOW()
            WHERE status != 'completed'
              AND deadline IS NOT NULL
              AND deadline < NOW()
            """
        )
    finally:
        await db.disconnect()


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _list_events(service, calendar_id: str, time_min: str, time_max: str) -> Sequence[Mapping[str, Any]]:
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

