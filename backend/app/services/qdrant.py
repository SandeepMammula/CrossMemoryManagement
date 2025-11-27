from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any, Iterable, Sequence

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    ScoredPoint,
    VectorParams,
)

from app.config import get_settings

COLLECTION_NAME = "meeting_chunks"


@lru_cache
def get_qdrant_client() -> QdrantClient:
    settings = get_settings()
    return QdrantClient(url=settings.QDRANT_URL, api_key=settings.QDRANT_API_KEY)


def ensure_meeting_chunks_collection(vector_size: int = 1536) -> None:
    client = get_qdrant_client()
    try:
        client.get_collection(COLLECTION_NAME)
    except UnexpectedResponse:
        client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )

    for field_name in ("project_id", "meeting_id"):
        client.create_payload_index(
            COLLECTION_NAME,
            field_name=field_name,
            field_schema=PayloadSchemaType.KEYWORD,
        )


def project_filter(project_id: str) -> FieldCondition:
    return FieldCondition(key="project_id", match=MatchValue(value=project_id))


def upload_chunks_to_qdrant(meeting_id: str, project_id: str, meeting_date: str, chunks: Sequence[dict[str, Any]], embeddings: Sequence[Sequence[float]]) -> list[str]:
    client = get_qdrant_client()
    points: list[PointStruct] = []
    for chunk, embedding in zip(chunks, embeddings):
        point_id = str(uuid.uuid4())
        points.append(
            PointStruct(
                id=point_id,
                vector=list(embedding),
                payload={
                    "chunk_id": str(uuid.uuid4()),
                    "meeting_id": str(meeting_id),
                    "project_id": str(project_id),
                    "chunk_text": chunk["text"],
                    "chunk_index": chunk["chunk_index"],
                    "meeting_date": meeting_date,
                },
            )
        )

    if points:
        client.upsert(collection_name=COLLECTION_NAME, points=points)

    return [point.id for point in points]


def delete_meeting_points(meeting_id: str) -> None:
    client = get_qdrant_client()
    client.delete(
        collection_name=COLLECTION_NAME,
        points_selector=FilterSelector(
            filter=Filter(must=[FieldCondition(key="meeting_id", match=MatchValue(value=str(meeting_id)))])
        ),
    )


def search_project_chunks(query_embedding: Sequence[float], project_id: str, limit: int = 10, score_threshold: float | None = 0.7) -> list[ScoredPoint]:
    client = get_qdrant_client()
    query_filter = Filter(must=[project_filter(project_id)])
    return client.search(
        collection_name=COLLECTION_NAME,
        query_vector=list(query_embedding),
        query_filter=query_filter,
        limit=limit,
        score_threshold=score_threshold,
    )

