from __future__ import annotations

import threading
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any

import psycopg
import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from config import settings

GREETING = "Добро пожаловать в гостевую книгу!"
HISTOGRAM_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


def connect():
    """Create a PostgreSQL connection using the application settings."""
    return psycopg.connect(settings.database_url)


structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.add_log_level,
        structlog.processors.JSONRenderer(ensure_ascii=False),
    ],
    logger_factory=structlog.PrintLoggerFactory(),
    cache_logger_on_first_use=True,
)
logger = structlog.get_logger("guestbook")


class RequestMetrics:
    """Expose request Counter and Histogram metrics in Prometheus text format."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: defaultdict[tuple[str, str, int], int] = defaultdict(int)
        self._histograms: dict[tuple[str, str], dict[str, Any]] = {}

    def observe(self, method: str, path: str, status: int, duration: float) -> None:
        key = (method, path, status)
        histogram_key = (method, path)
        with self._lock:
            self._requests[key] += 1
            histogram = self._histograms.setdefault(
                histogram_key,
                {"count": 0, "sum": 0.0, "buckets": [0] * (len(HISTOGRAM_BUCKETS) + 1)},
            )
            histogram["count"] += 1
            histogram["sum"] += duration
            for index, upper_bound in enumerate(HISTOGRAM_BUCKETS):
                if duration <= upper_bound:
                    histogram["buckets"][index] += 1
            histogram["buckets"][-1] += 1

    @staticmethod
    def _escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    def render(self) -> str:
        lines = [
            "# HELP http_requests_total Total number of HTTP requests.",
            "# TYPE http_requests_total counter",
        ]
        with self._lock:
            requests = dict(self._requests)
            histograms = {
                key: {
                    "count": value["count"],
                    "sum": value["sum"],
                    "buckets": list(value["buckets"]),
                }
                for key, value in self._histograms.items()
            }

        for (method, path, status), count in sorted(requests.items()):
            labels = (
                f'method="{self._escape(method)}",'
                f'path="{self._escape(path)}",status="{status}"'
            )
            lines.append(f"http_requests_total{{{labels}}} {count}")

        lines.extend(
            [
                "# HELP http_request_duration_seconds HTTP request duration in seconds.",
                "# TYPE http_request_duration_seconds histogram",
            ]
        )
        for (method, path), histogram in sorted(histograms.items()):
            base_labels = f'method="{self._escape(method)}",path="{self._escape(path)}"'
            for index, upper_bound in enumerate(HISTOGRAM_BUCKETS):
                lines.append(
                    f'http_request_duration_seconds_bucket{{{base_labels},le="{upper_bound:g}"}} '
                    f'{histogram["buckets"][index]}'
                )
            lines.append(
                f'http_request_duration_seconds_bucket{{{base_labels},le="+Inf"}} '
                f'{histogram["buckets"][-1]}'
            )
            lines.append(
                f"http_request_duration_seconds_sum{{{base_labels}}} {histogram['sum']:.9f}"
            )
            lines.append(
                f"http_request_duration_seconds_count{{{base_labels}}} {histogram['count']}"
            )
        return "\n".join(lines) + "\n"


metrics = RequestMetrics()


@asynccontextmanager
async def lifespan(app: FastAPI):
    with connect() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS messages ("
            "id SERIAL PRIMARY KEY, author TEXT, text TEXT)"
        )
    logger.info("application_started")
    yield
    logger.info("application_stopped")


app = FastAPI(
    title="Guestbook API",
    description="Guestbook service with health checks and Prometheus metrics.",
    version="0.2.0",
    lifespan=lifespan,
)


class Message(BaseModel):
    author: str
    text: str


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    started_at = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        duration = time.perf_counter() - started_at
        path = request.url.path
        metrics.observe(request.method, path, status_code, duration)
        # Do not log query strings, request bodies, cookies, authorization headers,
        # or connection details: they may contain secrets or personal data.
        logger.info(
            "http_request",
            method=request.method,
            path=path,
            status_code=status_code,
            duration_ms=round(duration * 1000, 3),
        )


@app.get("/")
def index():
    return {"message": GREETING}


@app.get("/health")
def health():
    """Liveness probe: confirms that the process and HTTP handler are alive."""
    return {"status": "ok"}


@app.get("/ready")
def ready():
    """Readiness probe: checks that PostgreSQL accepts a lightweight query."""
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
    except psycopg.Error as exc:
        logger.warning("readiness_check_failed", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail={"status": "not_ready", "database": "unavailable"},
        ) from None
    return {"status": "ok", "database": "ok"}


@app.get("/metrics", response_class=Response, include_in_schema=False)
def prometheus_metrics():
    return Response(
        content=metrics.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@app.get("/messages")
def list_messages():
    with connect() as conn:
        rows = conn.execute(
            "SELECT author, text FROM messages ORDER BY id DESC"
        ).fetchall()

    return [{"author": author, "text": text} for author, text in rows]


@app.post("/messages")
def add_message(message: Message):
    with connect() as conn:
        conn.execute(
            "INSERT INTO messages (author, text) VALUES (%s, %s)",
            (message.author, message.text),
        )

    return {"ok": True}


@app.post("/alerts/webhook", include_in_schema=False)
def receive_alert(payload: dict[str, Any]):
    """Receive Alertmanager notifications and log a safe summary of the payload."""
    raw_alerts = payload.get("alerts", [])
    alert_summaries = []
    for alert in raw_alerts if isinstance(raw_alerts, list) else []:
        if not isinstance(alert, dict):
            continue
        labels = alert.get("labels") if isinstance(alert.get("labels"), dict) else {}
        annotations = (
            alert.get("annotations")
            if isinstance(alert.get("annotations"), dict)
            else {}
        )
        alert_summaries.append(
            {
                "status": alert.get("status"),
                "alertname": labels.get("alertname"),
                "severity": labels.get("severity"),
                "summary": annotations.get("summary"),
            }
        )

    logger.warning(
        "alert_received",
        alertmanager_status=payload.get("status"),
        alert_count=len(alert_summaries),
        alerts=alert_summaries,
    )
    return {"received": len(alert_summaries)}
