"""Static analysis worker. Import tasks so Celery registers them."""

from worker_static import tasks  # noqa: F401
