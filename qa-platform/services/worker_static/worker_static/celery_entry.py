"""Celery entrypoint: `celery -A worker_static.celery_entry worker -Q q.static`."""

from qa_core.celery_app import celery_app as app

import worker_static.tasks  # noqa: F401  (registers the task)

__all__ = ["app"]
