"""AI test-generation worker. Import tasks so Celery registers them."""

from worker_aigen import tasks  # noqa: F401
