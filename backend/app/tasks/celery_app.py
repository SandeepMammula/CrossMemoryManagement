import os

from celery import Celery
from celery.schedules import crontab

redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")

celery_app = Celery("meeting_intelligence", broker=redis_url, backend=redis_url, include=["app.tasks.processing"])

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
)

celery_app.conf.beat_schedule = {
    "sync-calendars": {
        "task": "app.tasks.processing.sync_calendars",
        "schedule": 900.0,
    },
    "check-overdue-actions": {
        "task": "app.tasks.processing.check_overdue_actions",
        "schedule": crontab(hour=9, minute=0),
    },
}

