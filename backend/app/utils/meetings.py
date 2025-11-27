from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping


MEET_CODE_PATTERN = re.compile(r"meet\.google\.com/(?:lookup/)?([a-z0-9-]{10,})", re.IGNORECASE)


def extract_meet_code(meet_url: str) -> str | None:
    match = MEET_CODE_PATTERN.search(meet_url)
    if not match:
        return None
    code = match.group(1)
    return code.split("?")[0]


def meeting_time_window(days_ahead: int = 30) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    future = now + timedelta(days=days_ahead)
    return now.isoformat(), future.isoformat()


def today_window() -> tuple[str, str]:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1) - timedelta(seconds=1)
    return start.isoformat(), end.isoformat()


def event_has_meet_link(event: Mapping[str, Any], meet_code: str) -> bool:
    link = get_meet_url(event)
    if not link:
        return False
    return meet_code in link


def get_meet_url(event: Mapping[str, Any]) -> str | None:
    if "hangoutLink" in event:
        return event["hangoutLink"]
    conference = event.get("conferenceData")
    if conference:
        for entry_point in conference.get("entryPoints", []):
            if entry_point.get("entryPointType") == "video":
                return entry_point.get("uri")
    return None

