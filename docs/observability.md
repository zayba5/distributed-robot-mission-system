# Observability and Service-Level Objective (Part D)

This phase adds lightweight metrics to every FastAPI service, a Prometheus
container that scrapes them, and a terminal snapshot script for the demo.
Grafana is intentionally not included yet.

## Metrics

Each service (`mission-service`, `scheduler-service`, `robot-simulator`)
exposes `GET /metrics` in Prometheus text format with these series:

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `http_requests_total` | Counter | `service`, `instance_id`, `method`, `path`, `status_code` | Request count; errors are the `status_code=~"5.."` subset |
| `http_request_duration_seconds` | Histogram | `service`, `instance_id`, `method`, `path` | Request latency; source for p50/p99 |
| `app_info` | Gauge (=1) | `service`, `instance_id` | One series per running instance |
| `scheduler_assignments_total` | Counter | `service`, `instance_id` | Missions assigned (scheduler only) |

Histogram buckets (seconds): `0.01, 0.025, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 1,
2, 5`. The explicit `0.2` boundary makes the 200 ms SLO query exact.

Implementation notes:

- Instrumentation is a FastAPI HTTP middleware plus a `/metrics` route
  (`services/mission-service/app/metrics.py`, copied into each service image).
  It observes requests only and does not change any existing behavior.
- **`instance_id` is the container hostname** (`socket.gethostname()`), which
  Docker sets to the container id, so scaled replicas are distinguishable.
- **`path` is the FastAPI route template**, e.g. `/missions/{mission_id}`, not
  `/missions/9`. This keeps label cardinality bounded. Unmatched requests are
  bucketed as `__unmatched__`.
- **`/metrics` requests are excluded** from `http_requests_total` and the
  latency histogram, so scraping does not inflate the application metrics.

## Collection: Prometheus with DNS service discovery

`monitoring/prometheus/prometheus.yml` defines one scrape job per service using
**DNS service discovery** against the Compose service name. Docker's embedded
DNS returns one A record per running container, so scaling a service adds
scrape targets automatically with no config change and no load balancer.

```bash
docker compose up --build -d
# Prometheus UI:
open http://localhost:9090           # macOS; otherwise browse to the URL
# Targets page shows one target per service, two when scheduler is scaled to 2:
open http://localhost:9090/targets
```

Only Prometheus publishes a host port (`9090`). The scheduler (`5001`) and
simulator (`5002`) are scraped over the internal Compose network, so no new
host ports are added and scaling stays clean.

## p50 and p99

Computed with `histogram_quantile` over the bucket rate, summing across all
replicas before taking the quantile:

```promql
# p50 POST /missions latency (seconds)
histogram_quantile(0.5,  sum by (le) (rate(http_request_duration_seconds_bucket{service="mission-service",path="/missions",method="POST"}[5m])))
# p99
histogram_quantile(0.99, sum by (le) (rate(http_request_duration_seconds_bucket{service="mission-service",path="/missions",method="POST"}[5m])))
```

## SLO and error budget

**SLO:** *99% of `POST /missions` requests complete within 200 ms during the
demo workload.*

The error budget is **1% of all `POST /missions` requests** (not just
successful ones). HTTP errors are reported **separately** from latency
violations.

**Attainment (fraction under 200 ms):**

```promql
sum(rate(http_request_duration_seconds_bucket{service="mission-service",path="/missions",method="POST",le="0.2"}[5m]))
/
sum(rate(http_request_duration_seconds_count{service="mission-service",path="/missions",method="POST"}[5m]))
```

Target: `>= 0.99`.

**Error budget consumption (counts over a window):**

```promql
# total POST /missions requests
sum(increase(http_request_duration_seconds_count{service="mission-service",path="/missions",method="POST"}[1h]))
# requests under 200 ms
sum(increase(http_request_duration_seconds_bucket{service="mission-service",path="/missions",method="POST",le="0.2"}[1h]))
# slow requests = total - under-200ms; budget = 0.01 * total
```

**HTTP errors (reported separately):**

```promql
sum(increase(http_requests_total{service="mission-service",path="/missions",method="POST",status_code=~"5.."}[1h]))
```

An HTTP 5xx on the creation path is an availability failure, counted on its own
rather than folded into the latency budget.

## Terminal snapshot

`scripts/metrics_snapshot.py` (standard library only) queries the Prometheus
HTTP API and prints per-service request/error counts, p50/p99, SLO attainment,
error-budget consumption, and HTTP 5xx count.

```bash
python3 scripts/metrics_snapshot.py
python3 scripts/metrics_snapshot.py --window 10m
python3 scripts/metrics_snapshot.py --prometheus http://localhost:9090
```

## Demo: before, during, and after the failure test

1. **Before (baseline).** Start the stack, generate load, snapshot:
   ```bash
   docker compose up --build -d
   python3 scripts/load_test.py
   python3 scripts/metrics_snapshot.py
   ```
   Record request count, p50/p99, and SLO attainment.

2. **During failure.** Scale the scheduler and kill one replica under load:
   ```bash
   docker compose up -d --scale scheduler-service=2
   # http://localhost:9090/targets now shows two scheduler targets
   python3 scripts/load_test.py &
   docker ps --filter name=scheduler-service        # pick one container
   docker stop <one-scheduler-container>
   ```
   In Prometheus, one scheduler target goes `DOWN` while the survivor keeps
   incrementing `http_requests_total` and `scheduler_assignments_total`.
   Mission-service request flow and SLO attainment should hold.

3. **After (recovery/compare).** Final snapshot:
   ```bash
   python3 scripts/metrics_snapshot.py --window 10m
   ```
   Compare p99 and SLO attainment to baseline and report error-budget consumed.

## Known limitations

- `/metrics` and the Prometheus UI are unauthenticated and local-only
  (consistent with the current security posture; auth is a later phase).
- Metrics are per-process and reset when a container restarts; Prometheus
  retains the scraped history, so use Prometheus (not a single `/metrics`
  scrape) for before/after comparisons across a restart.
