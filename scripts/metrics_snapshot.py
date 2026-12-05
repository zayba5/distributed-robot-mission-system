"""Terminal metrics snapshot for the demo.

Queries the Prometheus HTTP API and prints a compact summary per service
instance: request and error counts, p50/p99 latency, and the POST /missions
SLO attainment plus error-budget consumption.

Standard library only (urllib); no extra dependency. Prometheus must be
running (docker compose up brings it up on :9090).

Usage:
    python3 scripts/metrics_snapshot.py
    python3 scripts/metrics_snapshot.py --window 10m
    python3 scripts/metrics_snapshot.py --prometheus http://localhost:9090
"""

import argparse
import json
import sys
import urllib.parse
import urllib.request


SERVICES = ("mission-service", "scheduler-service", "robot-simulator")

# SLO: 99% of POST /missions requests complete within 200 ms during the demo
# workload. Error budget = 1% of ALL POST /missions requests.
SLO_TARGET = 0.99
SLO_BUCKET = "0.2"  # 200 ms bucket boundary
MISSION_SELECTOR = 'service="mission-service",path="/missions",method="POST"'


def query_result(prom_url, expr):
    """Run an instant query and return the Prometheus result list."""
    url = prom_url.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode(
        {"query": expr}
    )
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # network / Prometheus down
        print(f"  query failed: {exc}", file=sys.stderr)
        return None

    if payload.get("status") != "success":
        return None
    result = payload["data"]["result"]
    if not result:
        return None
    return result


def query(prom_url, expr):
    """Run an instant query and return the first scalar, or None."""
    result = query_result(prom_url, expr)
    if not result:
        return None
    try:
        return float(result[0]["value"][1])
    except (KeyError, IndexError, ValueError):
        return None


def vector_by_instance(prom_url, expr):
    """Return {instance_id: value} for an instant vector query."""
    values = {}
    for sample in query_result(prom_url, expr) or []:
        labels = sample.get("metric", {})
        instance = labels.get("instance_id", "unknown")
        try:
            values[instance] = float(sample["value"][1])
        except (KeyError, IndexError, ValueError):
            values[instance] = None
    return values


def fmt(value, suffix="", scale=1.0):
    if value is None:
        return "n/a"
    return f"{value * scale:.2f}{suffix}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prometheus", default="http://localhost:9090")
    parser.add_argument(
        "--window",
        default="5m",
        help="rate/increase window, e.g. 1m, 5m, 10m (default 5m)",
    )
    args = parser.parse_args()
    prom = args.prometheus
    w = args.window

    print("=" * 64)
    print("METRICS SNAPSHOT")
    print(f"Prometheus: {prom}   window: {w}")
    print("=" * 64)

    # Per-service totals and latency.
    print(f"\n{'service':<20}{'instance':<16}{'requests':>10}{'errors':>8}"
          f"{'p50 ms':>10}{'p99 ms':>10}")
    print("-" * 80)
    for svc in SERVICES:
        sel = f'service="{svc}"'
        requests_by_instance = vector_by_instance(
            prom, f"sum by (instance_id) (increase(http_requests_total{{{sel}}}[{w}]))"
        )
        errors_by_instance = vector_by_instance(
            prom,
            f'sum by (instance_id) (increase(http_requests_total{{{sel},status_code=~"5.."}}[{w}]))',
        )
        p50_by_instance = vector_by_instance(
            prom,
            f"histogram_quantile(0.5, sum by (instance_id, le) "
            f"(rate(http_request_duration_seconds_bucket{{{sel}}}[{w}])))",
        )
        p99_by_instance = vector_by_instance(
            prom,
            f"histogram_quantile(0.99, sum by (instance_id, le) "
            f"(rate(http_request_duration_seconds_bucket{{{sel}}}[{w}])))",
        )
        instances = sorted(set(requests_by_instance) | set(errors_by_instance))
        if not instances:
            print(f"{svc:<20}{'n/a':<16}{'n/a':>10}{'n/a':>8}{'n/a':>10}{'n/a':>10}")
            continue
        for instance in instances:
            print(f"{svc:<20}{instance[:15]:<16}"
                  f"{fmt(requests_by_instance.get(instance)):>10}"
                  f"{fmt(errors_by_instance.get(instance, 0)):>8}"
                  f"{fmt(p50_by_instance.get(instance), scale=1000):>10}"
                  f"{fmt(p99_by_instance.get(instance), scale=1000):>10}")

    # Scheduler assignment counter.
    assigns = query(prom, "sum(scheduler_assignments_total)")
    print(f"\nscheduler assignments total: {fmt(assigns or 0)}")

    # SLO: POST /missions latency.
    print("\n" + "-" * 64)
    print("SLO: 99% of POST /missions requests complete within 200 ms")
    print("-" * 64)

    attainment = query(
        prom,
        f"sum(rate(http_request_duration_seconds_bucket"
        f'{{{MISSION_SELECTOR},le="{SLO_BUCKET}"}}[{w}]))'
        f" / sum(rate(http_request_duration_seconds_count"
        f"{{{MISSION_SELECTOR}}}[{w}]))",
    )
    total_reqs = query(
        prom,
        f"sum(increase(http_request_duration_seconds_count"
        f"{{{MISSION_SELECTOR}}}[{w}]))",
    )
    under_slo = query(
        prom,
        f"sum(increase(http_request_duration_seconds_bucket"
        f'{{{MISSION_SELECTOR},le="{SLO_BUCKET}"}}[{w}]))',
    )

    if attainment is not None:
        meets = attainment >= SLO_TARGET
        print(f"attainment (fraction < 200 ms): {attainment:.4f} "
              f"(target {SLO_TARGET:.2f}) -> {'MEETS' if meets else 'BELOW'} SLO")
    else:
        print("attainment: n/a (no POST /missions traffic in window yet)")

    if total_reqs is not None and under_slo is not None:
        slow = max(total_reqs - under_slo, 0.0)
        budget = total_reqs * (1.0 - SLO_TARGET)
        print(f"POST /missions requests (window): {total_reqs:.1f}")
        print(f"slow requests (>= 200 ms):        {slow:.1f}")
        print(f"error budget (1% of total):       {budget:.1f}")
        if budget > 0:
            print(f"error budget consumed:            "
                  f"{(slow / budget) * 100:.1f}%")

    # HTTP errors reported separately from latency violations.
    http_errors = query(
        prom,
        f"sum(increase(http_requests_total"
        f'{{{MISSION_SELECTOR},status_code=~"5.."}}[{w}]))',
    )
    print(f"\nHTTP 5xx on POST /missions (separate from latency): "
          f"{fmt(http_errors or 0)}")
    print("=" * 64)


if __name__ == "__main__":
    main()
