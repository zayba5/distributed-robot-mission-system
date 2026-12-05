# Parts B, D, and K experiment guide

This document is the reproducible procedure for the failure, observability,
and optional extra-credit evidence. Run all commands from the repository root.
The report must use the values produced by the experiment, not example values
from the design documents.

## Part D: baseline observability

Start the stack and create two scheduler instances:

```bash
docker compose up --build -d
docker compose up -d --scale scheduler-service=2
python3 scripts/smoke_test.py
python3 scripts/metrics_snapshot.py --window 1m
```

The snapshot reports request count, 5xx count, p50, and p99 latency for each
service instance. Prometheus discovers the second scheduler through Docker DNS
at `http://localhost:9090/targets`.

The SLO used by Parts B and D is:

> 99% of `POST /missions` requests complete within 200 ms during the demo
> workload, measured over the experiment window.

The latency error budget is 1% of all `POST /missions` requests. HTTP 5xx
responses are reported separately because an unavailable request is different
from a slow successful request. Save the terminal output as an appendix item.

## Part B: scheduler failure

Run the experiment while two scheduler instances are available:

```bash
python3 scripts/failure_injection.py --mode scheduler-stop \
  --output-dir artifacts/part-b-scheduler-failure
```

The script generates requests, saves a baseline snapshot, stops one scheduler,
saves a during-failure snapshot, starts the same container again, and saves an
after-recovery snapshot. It also writes timestamps and every generated request
to `events.json`.

The report should include the original proposal hypothesis; baseline,
during-failure, and after-recovery request/error, p50, and p99 values; mission
creation and completion counts; the failure timeline; and whether the SLO and
its error budget were maintained.

## Part K: second failure

The optional extra-credit experiment uses a different failure mechanism: a
network partition between the scheduler path and the Robot Simulator.

```bash
python3 scripts/failure_injection.py --mode simulator-partition \
  --output-dir artifacts/part-k-simulator-partition
```

The script disconnects the simulator from its Docker network, keeps the load
running, records the failure window, reconnects the simulator, and records the
recovery window. This tests the known limitation documented in
`docs/consistency.md`: missions already marked `ASSIGNED` do not currently
have a lease or reaper, so some in-flight work may remain stale after the
network is restored. That observed limitation is valid evidence; Part K does
not require the prediction to be correct.

## Evidence checklist

For each experiment, keep these files in the appendix or attach them to the
final report:

1. `01-baseline.txt`
2. `02-during-failure.txt`
3. `03-after-recovery.txt`
4. `events.json`
5. a screenshot of Prometheus targets showing active instances
6. a database query or smoke-test output checking mission status and counts
