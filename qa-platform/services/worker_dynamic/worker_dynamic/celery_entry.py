"""Celery entrypoint — imports tasks so they register with the app.

Also starts the self-healing ADB keep-alive so a rebooted emulator or a dropped
host link re-attaches on its own, instead of wedging every subsequent run.
"""

import os

from qa_core.celery_app import celery_app  # noqa: F401

from worker_dynamic import adb, calibrator, tasks  # noqa: F401

_adb_host = os.environ.get("ADB_HOST")
if _adb_host:
    _adb_port = int(os.environ.get("ADB_PORT", "5555"))
    try:
        adb.connect(_adb_host, _adb_port)
    except Exception:
        pass
    adb.start_keepalive(_adb_host, _adb_port)
