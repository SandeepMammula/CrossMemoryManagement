from __future__ import annotations

from openai import OpenAI

from app.config import get_settings


def _client() -> OpenAI:
    settings = get_settings()
    return OpenAI(api_key=settings.OPENAI_API_KEY)


def generate_embeddings(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    response = _client().embeddings.create(model="text-embedding-3-small", input=texts)
    return [item.embedding for item in response.data]

