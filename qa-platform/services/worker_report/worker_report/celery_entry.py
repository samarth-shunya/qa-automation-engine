"""Celery entrypoint: `celery -A worker_report.celery_entry worker -Q q.report`."""

from qa_core.celery_app import celery_app as app

import worker_report.tasks  # noqa: F401

__all__ = ["app"]
