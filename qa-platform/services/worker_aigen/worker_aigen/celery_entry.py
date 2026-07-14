"""Celery entrypoint: `celery -A worker_aigen.celery_entry worker -Q q.aigen`."""

from qa_core.celery_app import celery_app as app

import worker_aigen.tasks  # noqa: F401

__all__ = ["app"]
