# CrossMeeting Memory Backend

FastAPI backend providing project management, meeting intelligence, vector search, and Google Calendar synchronization.

## Prerequisites

- Python 3.11+
- PostgreSQL (Supabase or self-managed)
- Redis (for Celery broker/backend)
- Qdrant Cloud collection
- OpenAI API key (for LLM + embeddings)
- Google Cloud OAuth credentials with Calendar API enabled

## Getting Started

1. **Install dependencies**

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

2. **Configure environment**

```bash
cp .env.example .env
```

Fill in PostgreSQL, Qdrant, Redis, OpenAI, and Google settings. `GOOGLE_REDIRECT_URI` should point to `http://localhost:8000/api/auth/google/callback` for local testing.

3. **Run migrations**

```bash
alembic upgrade head
```

4. **Start services**

```bash
# API
uvicorn app.main:app --reload --env-file .env

# Celery worker
celery -A tasks.celery_app worker --loglevel=info

# Celery beat (scheduled jobs)
celery -A tasks.celery_app beat --loglevel=info
```

Ensure `PYTHONPATH` includes the `backend` directory when running commands (e.g., `PYTHONPATH=backend uvicorn ...` on Linux/macOS or `set PYTHONPATH=backend` on Windows).

## Key Modules

- `app/main.py`: FastAPI application with lifespan hooks.
- `app/api/`: Routers for auth, projects, meetings, and search.
- `app/services/`: Integrations (calendar, Qdrant, LLM, embeddings, chunking).
- `app/tasks/processing.py`: Celery tasks for meeting processing and calendar sync.
- `app/migrations/`: Alembic migrations creating all tables/indexes.

## Manual Testing Workflow

1. Register a user (`POST /api/auth/register`) and log in to obtain a JWT.
2. Connect Google Calendar via `/api/auth/google/connect` and `/api/auth/google/callback`.
3. Create a project (`POST /api/projects`) with the desired `calendar_id`.
4. Trigger calendar sync manually by calling `sync_calendars.delay()` via a Python shell or wait for Celery beat.
5. Identify a meeting by posting a Meet URL to `/api/meetings/identify`.
6. Stream transcript chunks to `/api/meetings/transcript/append`.
7. Finalize the meeting (`POST /api/meetings/{id}/finalize`) to start LLM + embedding processing.
8. Query `/api/search` with a project ID to validate semantic search responses.

Swagger UI is available at `http://localhost:8000/docs` and ReDoc at `/redoc`.

## Notes

- Qdrant collection (`meeting_chunks`) is created automatically on startup with cosine similarity and payload indexes for `project_id` and `meeting_id`.
- Refresh tokens from Google are encrypted with AES-256-GCM before storage.
- Meeting processing chunks transcripts (~700 tokens) with 100-token overlap before embedding + upsert.
- Action items automatically transition to `overdue` via the scheduled Celery task.

