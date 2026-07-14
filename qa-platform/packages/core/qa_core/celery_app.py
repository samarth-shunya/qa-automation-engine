"""Celery app factory + queue routing (MASTERPLAN §8).

Queues have independent concurrency. q.dynamic concurrency is bounded by physical
device count, never by load — that rule lives in the worker launch command, not here.
"""

from __future__ import annotations

from celery import Celery

from qa_core.settings import get_settings

# Canonical task names. Workers register implementations under these names;
# the gateway and upstream workers enqueue by name so there is no import coupling.
TASK_STATIC = "qa.static.run_static_analysis"
TASK_AIGEN = "qa.aigen.generate_test_plan"
TASK_PARSE = "qa.parse.parse_test_cases"
TASK_DYNAMIC = "qa.dynamic.run_dynamic_execution"
TASK_REPORT = "qa.report.build_report"
TASK_CALIBRATE = "qa.dynamic.run_calibration"

QUEUE_STATIC = "q.static"
QUEUE_AIGEN = "q.aigen"
QUEUE_PARSE = "q.parse"
QUEUE_DYNAMIC = "q.dynamic"
QUEUE_REPORT = "q.report"

_TASK_QUEUE = {
    TASK_STATIC: QUEUE_STATIC,
    TASK_AIGEN: QUEUE_AIGEN,
    TASK_PARSE: QUEUE_PARSE,
    TASK_DYNAMIC: QUEUE_DYNAMIC,
    TASK_REPORT: QUEUE_REPORT,
    TASK_CALIBRATE: QUEUE_DYNAMIC,
}


def make_celery(name: str = "qa") -> Celery:
    s = get_settings()
    app = Celery(name, broker=s.redis_url, backend=s.redis_url)
    app.conf.update(
        task_routes={task: {"queue": q} for task, q in _TASK_QUEUE.items()},
        task_acks_late=False,          # ack on receipt, not completion — prevents recovery-mode on restart
        worker_prefetch_multiplier=1,  # critical for q.dynamic: one device, one task
        task_track_started=True,
        result_expires=3600,
        worker_cancel_long_running_tasks_on_connection_loss=True,
        # Self-healing broker: the Mac worker reaches cloud Redis over an SSH
        # tunnel that can drop ("Connection closed by server"). Keep retrying and
        # keep the socket alive so the worker reconnects instead of dying idle.
        broker_connection_retry_on_startup=True,
        broker_connection_retry=True,
        broker_connection_max_retries=None,   # retry forever
        broker_heartbeat=30,
        broker_transport_options={
            "socket_keepalive": True,
            "socket_timeout": 30.0,
            "socket_connect_timeout": 15.0,
            "retry_on_timeout": True,
            "health_check_interval": 30,
        },
        result_backend_transport_options={
            "retry_on_timeout": True,
            "health_check_interval": 30,
        },
    )
    return app


# Shared app instance used by the gateway to enqueue by name.
celery_app = make_celery()


def enqueue(task_name: str, **kwargs: object):
    """Enqueue a task by name (keeps services decoupled — no cross-imports).

    In production this dispatches to the broker via send_task. Under
    task_always_eager (tests), it resolves the registered task and runs it
    in-process so the full chain executes without a broker.
    """
    if celery_app.conf.task_always_eager:
        task = celery_app.tasks.get(task_name)
        if task is not None:
            return task.apply(kwargs=kwargs)
    return celery_app.send_task(task_name, kwargs=kwargs)
