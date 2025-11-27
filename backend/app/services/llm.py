from __future__ import annotations

import json
from typing import Any, Dict

from openai import OpenAI

from app.config import get_settings

PROMPT_TEMPLATE = """You are an AI assistant analyzing a meeting transcript. Extract the following information in JSON format:

Transcript:
{transcript}

Extract:
1. Decisions: List all decisions made with context, reasoning, and participants
2. Action Items: List all tasks with assignee, deadline (if mentioned), and context
3. Topics: List main discussion topics with key points
4. Important Quotes: Notable statements with speaker and context

Format response as JSON with keys decisions, action_items, topics, quotes."""


def _client() -> OpenAI:
    settings = get_settings()
    return OpenAI(api_key=settings.OPENAI_API_KEY)


def extract_meeting_structured_data(transcript: str) -> Dict[str, Any]:
    prompt = PROMPT_TEMPLATE.format(transcript=transcript)
    response = _client().chat.completions.create(
        model="gpt-4o-mini",
        input=prompt,
        temperature=0.2,
    )

    try:
        content = response.output[0].content[0].text  # type: ignore[attr-defined]
    except (AttributeError, IndexError) as exc:
        raise RuntimeError("Unexpected LLM response format") from exc

    return json.loads(content)

