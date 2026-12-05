"""Lightweight Prometheus instrumentation shared by the FastAPI services.

This module is intentionally self-contained so the same file can be copied into
each service image. It provides:

- http_requests_total           (Counter)   request + error counting
- http_request_duration_seconds (Histogram) latency, p50/p99 source
- app_info                      (Gauge)      one series per running instance

The instance id is the container hostname (socket.gethostname()), which Docker
sets to the container id, so scaled replicas are distinguishable.

Usage in a FastAPI app:

    from metrics import setup_metrics
    setup_metrics(app, "mission-service")

`setup_metrics` installs a request-timing middleware and a GET /metrics route.
It only observes requests; it never changes their behavior.
"""

import socket
import time

from fastapi import Request
from fastapi.responses import Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

# Buckets tuned around the 200 ms SLO; the explicit 0.2 boundary makes the
# "under 200 ms" SLO query exact.
_LATENCY_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0)

INSTANCE_ID = socket.gethostname()


def build_registry(service_name):
    """Create an isolated registry and the three app metrics for a service."""
    registry = CollectorRegistry()

    requests_total = Counter(
        "http_requests_total",
        "Total HTTP requests handled by the service.",
        ["service", "instance_id", "method", "path", "status_code"],
        registry=registry,
    )
    request_duration = Histogram(
        "http_request_duration_seconds",
        "HTTP request latency in seconds.",
        ["service", "instance_id", "method", "path"],
        buckets=_LATENCY_BUCKETS,
        registry=registry,
    )
    app_info = Gauge(
        "app_info",
        "Static info series; value is always 1 for a running instance.",
        ["service", "instance_id"],
        registry=registry,
    )
    app_info.labels(service=service_name, instance_id=INSTANCE_ID).set(1)

    return registry, requests_total, request_duration


def setup_metrics(app, service_name):
    """Install the timing middleware and the /metrics route on `app`."""
    registry, requests_total, request_duration = build_registry(service_name)

    @app.middleware("http")
    async def _metrics_middleware(request: Request, call_next):
        # Never instrument the scrape endpoint itself.
        if request.url.path == "/metrics":
            return await call_next(request)

        start = time.perf_counter()
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception:
            # Count the failure as a 500 before re-raising so error rate is
            # observed even when a handler throws.
            status_code = 500
            path = _route_template(request)
            elapsed = time.perf_counter() - start
            requests_total.labels(
                service=service_name,
                instance_id=INSTANCE_ID,
                method=request.method,
                path=path,
                status_code=str(status_code),
            ).inc()
            request_duration.labels(
                service=service_name,
                instance_id=INSTANCE_ID,
                method=request.method,
                path=path,
            ).observe(elapsed)
            raise

        elapsed = time.perf_counter() - start
        path = _route_template(request)
        requests_total.labels(
            service=service_name,
            instance_id=INSTANCE_ID,
            method=request.method,
            path=path,
            status_code=str(status_code),
        ).inc()
        request_duration.labels(
            service=service_name,
            instance_id=INSTANCE_ID,
            method=request.method,
            path=path,
        ).observe(elapsed)
        return response

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(
            content=generate_latest(registry),
            media_type=CONTENT_TYPE_LATEST,
        )

    # Expose the registry/collectors for callers that need custom metrics
    # (e.g. the scheduler assignment counter).
    return registry


def _route_template(request: Request):
    """Return the matched route template (e.g. /missions/{mission_id}).

    Falls back to the raw path only when no route matched (e.g. 404), so
    unmatched paths do not create unbounded label cardinality for known
    routes.
    """
    route = request.scope.get("route")
    if route is not None and getattr(route, "path", None):
        return route.path
    # Unmatched request (404 etc.); bucket under a single label.
    return "__unmatched__"
