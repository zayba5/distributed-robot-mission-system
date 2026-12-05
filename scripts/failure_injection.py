"""Run the Part B failure experiment or the Part K network-partition experiment.

Examples (run from the repository root):
    python3 scripts/failure_injection.py --mode scheduler-stop
    python3 scripts/failure_injection.py --mode simulator-partition

The script generates requests continuously, records a Prometheus snapshot
before/during/after the injection, and restores the injected dependency. It is
deliberately explicit so the commands and timestamps can be cited in the
appendix of the report.
"""

import argparse
import datetime as dt
import json
import os
import subprocess
import statistics
import sys
import threading
import time


def post_missions(stop_event, base_url, results):
    import requests

    number = 0
    while not stop_event.is_set():
        started = time.perf_counter()
        try:
            response = requests.post(
                f"{base_url}/missions",
                json={
                    "start_x": 0,
                    "start_y": 0,
                    "destination_x": number % 10,
                    "destination_y": number % 10,
                    "priority": 1,
                },
                timeout=5,
            )
            status = response.status_code
        except Exception:
            status = 0
        results.append({"time": time.time(), "status": status,
                        "latency_ms": (time.perf_counter() - started) * 1000})
        number += 1
        time.sleep(0.05)


def docker(*args, capture=True):
    command = ["docker", *args]
    completed = subprocess.run(command, check=True, text=True,
                               capture_output=capture)
    return (completed.stdout or "").strip()


def snapshot(prometheus, window, path):
    command = [sys.executable, "scripts/metrics_snapshot.py",
               "--prometheus", prometheus, "--window", window]
    with open(path, "w", encoding="utf-8") as output:
        subprocess.run(command, check=False, stdout=output, stderr=subprocess.STDOUT)


def timestamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def phase_summary(requests, start, end):
    samples = [item for item in requests if start <= item["time"] <= end]
    successful = [item["latency_ms"] for item in samples if item["status"] == 201]
    failed = len(samples) - len(successful)
    successful.sort()
    if not successful:
        return {"requests": len(samples), "successful": 0, "failed": failed}
    p99_index = min(len(successful) - 1, max(0, int(0.99 * len(successful)) - 1))
    return {
        "requests": len(samples),
        "successful": len(successful),
        "failed": failed,
        "p50_ms": statistics.median(successful),
        "p99_ms": successful[p99_index],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("scheduler-stop", "simulator-partition"),
                        required=True)
    parser.add_argument("--duration", type=int, default=20,
                        help="seconds spent in the injected-failure phase")
    parser.add_argument("--prometheus", default="http://localhost:9090")
    parser.add_argument("--mission-url", default="http://localhost:5000")
    parser.add_argument("--window", default="1m")
    parser.add_argument("--output-dir", default="artifacts/failure-experiment")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    results = []
    stop_event = threading.Event()
    load_thread = threading.Thread(target=post_missions,
                                   args=(stop_event, args.mission_url, results),
                                   daemon=True)
    load_thread.start()

    events = [{"phase": "baseline-start", "time": timestamp()}]
    time.sleep(8)
    snapshot(args.prometheus, args.window,
             os.path.join(args.output_dir, "01-baseline.txt"))
    events.append({"phase": "baseline-end", "time": timestamp()})

    restored = False
    target = None
    network = None
    try:
        if args.mode == "scheduler-stop":
            containers = [line for line in docker("ps", "-q", "--filter",
                          "name=scheduler-service") .splitlines() if line]
            if len(containers) < 2:
                raise RuntimeError("Start with --scale scheduler-service=2 before Part B.")
            target = containers[0]
            docker("stop", target)
            events.append({"phase": "failure-injected", "kind": "scheduler-stop",
                           "target": target, "time": timestamp()})
        else:
            containers = [line for line in docker("ps", "-q", "--filter",
                          "name=robot-simulator") .splitlines() if line]
            if not containers:
                raise RuntimeError("robot-simulator is not running.")
            target = containers[0]
            networks = docker("inspect", "-f",
                              "{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{\"\\n\"}}{{end}}",
                              target).splitlines()
            if not networks:
                raise RuntimeError("Could not find the simulator's Docker network.")
            network = networks[0]
            docker("network", "disconnect", network, target)
            events.append({"phase": "failure-injected", "kind": "simulator-network-partition",
                           "target": target, "network": network, "time": timestamp()})

        time.sleep(args.duration)
        snapshot(args.prometheus, args.window,
                 os.path.join(args.output_dir, "02-during-failure.txt"))
        events.append({"phase": "failure-observed", "time": timestamp()})
    finally:
        if target:
            if args.mode == "scheduler-stop":
                docker("start", target, capture=False)
            elif network:
                docker("network", "connect", network, target, capture=False)
            restored = True

    time.sleep(8)
    snapshot(args.prometheus, args.window,
             os.path.join(args.output_dir, "03-after-recovery.txt"))
    events.append({"phase": "recovery-observed", "time": timestamp(),
                   "restored": restored})
    stop_event.set()
    load_thread.join(timeout=2)

    # The event timestamps are ISO strings; request timestamps are Unix seconds,
    # so use the known phase boundaries captured immediately around each action.
    event_seconds = [dt.datetime.fromisoformat(item["time"]).timestamp()
                     for item in events]
    failure_at = event_seconds[2]
    failure_observed_at = event_seconds[3]
    recovery_at = event_seconds[4]
    summary = {
        "baseline": phase_summary(results, event_seconds[0], event_seconds[1]),
        "during_failure": phase_summary(results, failure_at, failure_observed_at),
        "after_recovery": phase_summary(results, failure_observed_at, recovery_at),
    }

    with open(os.path.join(args.output_dir, "events.json"), "w", encoding="utf-8") as output:
        json.dump({"mode": args.mode, "events": events, "summary": summary,
                   "requests": results},
                  output, indent=2)
    print(f"Experiment complete. Evidence saved in {args.output_dir}")


if __name__ == "__main__":
    main()
