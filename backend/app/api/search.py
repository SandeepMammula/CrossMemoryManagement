from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app import models
from app.database import db
from app.deps import ensure_project_member, get_current_user
from app.services import embeddings
from app.services.qdrant import search_project_chunks

router = APIRouter()


@router.post("", response_model=list[models.SearchResult])
async def search_meeting_chunks(payload: models.SearchRequest, current_user: models.UserBase = Depends(get_current_user)):
    await ensure_project_member(payload.project_id, current_user.id)

    embedding = embeddings.generate_embeddings([payload.query])
    if not embedding:
        raise HTTPException(status_code=400, detail="Unable to generate embedding for query")

    hits = search_project_chunks(embedding[0], str(payload.project_id), limit=payload.limit)
    if not hits:
        return []

    meeting_ids = list({UUID(hit.payload["meeting_id"]) for hit in hits if hit.payload})
    if not meeting_ids:
        return []

    params: list[Any] = [meeting_ids]
    conditions = ["m.id = ANY($1)"]

    if payload.date_range_start:
        params.append(payload.date_range_start)
        conditions.append(f"m.start_time >= ${len(params)}")

    if payload.date_range_end:
        params.append(payload.date_range_end)
        conditions.append(f"m.start_time <= ${len(params)}")

    query = f"""
        SELECT m.*,
               array_remove(array_agg(DISTINCT d.decision_text), NULL) AS decisions,
               array_remove(array_agg(DISTINCT a.task_description), NULL) AS action_items
        FROM meetings m
        LEFT JOIN decisions d ON d.meeting_id = m.id
        LEFT JOIN action_items a ON a.meeting_id = m.id
        WHERE {' AND '.join(conditions)}
        GROUP BY m.id
    """

    meetings = await db.fetch(query, *params)

    meeting_map = {str(row["id"]): dict(row) for row in meetings}

    results: list[models.SearchResult] = []
    for hit in hits:
        payload_data = hit.payload or {}
        meeting = meeting_map.get(payload_data.get("meeting_id"))
        if not meeting:
            continue

        results.append(
            models.SearchResult(
                meeting_id=meeting["id"],
                meeting_title=meeting.get("title", "Untitled Meeting"),
                meeting_date=meeting.get("start_time"),
                relevance_score=hit.score,
                snippet=payload_data.get("chunk_text", ""),
                decisions=meeting.get("decisions") or [],
                action_items=meeting.get("action_items") or [],
            )
        )

    return results

