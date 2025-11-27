from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserBase(BaseModel):
    id: UUID
    email: EmailStr
    full_name: str
    calendar_connected: bool = False


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str
    password: str = Field(min_length=8)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class GoogleConnectResponse(BaseModel):
    authorization_url: str


class GoogleCallbackRequest(BaseModel):
    state: str
    code: str


class ProjectBase(BaseModel):
    id: UUID
    name: str
    description: Optional[str] = None
    calendar_id: Optional[str] = None
    owner_id: UUID
    member_count: int = 0
    meeting_count: int = 0


class ProjectCreate(BaseModel):
    name: str
    description: Optional[str] = None
    calendar_id: Optional[str] = None


class ProjectUpdate(ProjectCreate):
    pass


class ProjectMember(BaseModel):
    id: UUID
    project_id: UUID
    user_id: UUID
    email: EmailStr
    full_name: str
    role: Literal["owner", "member"] = "member"


class ProjectMemberAdd(BaseModel):
    user_email: EmailStr


class MeetingIdentifyRequest(BaseModel):
    meet_url: str


class TranscriptChunk(BaseModel):
    speaker: Optional[str] = None
    text: str
    timestamp: Optional[float] = None
    sequence: int


class TranscriptAppendRequest(BaseModel):
    meeting_id: UUID
    transcript_chunks: list[TranscriptChunk]


class MeetingFinalizeResponse(BaseModel):
    success: bool
    processing_started: bool


class MeetingSummary(BaseModel):
    meeting_id: UUID
    project_id: UUID | None = None
    project_name: str | None = None
    meeting_title: str


class MeetingAssignRequest(BaseModel):
    project_id: UUID


class SearchRequest(BaseModel):
    query: str
    project_id: UUID
    limit: int = 10
    date_range_start: Optional[datetime] = None
    date_range_end: Optional[datetime] = None


class SearchResult(BaseModel):
    meeting_id: UUID
    meeting_title: str
    meeting_date: datetime
    relevance_score: float
    snippet: str
    decisions: list[Optional[str]]
    action_items: list[Optional[str]]

