"""Celery worker entry point — import all tasks to register them."""

from qa_core.celery_app import celery_app  # noqa: F401

import worker_parser.tasks  # noqa: F401 — registers qa.parse.parse_test_cases
