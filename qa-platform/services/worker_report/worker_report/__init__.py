"""Report builder worker. Import tasks so Celery registers them."""

from worker_report import tasks  # noqa: F401
