# Distributed Robot Mission System: Demo Runbook

## 1. Project Summary

Our project is a fault-tolerant cloud system for scheduling missions for simulated robots.

A user submits a mission through the dashboard. The Mission Service stores the mission, the Scheduler Service assigns it to an available robot, and the Robot Simulator executes it. PostgreSQL stores shared data, while Prometheus collects performance measurements.

The main mission workflow is:

```text
QUEUED → ASSIGNED → COMPLETED
```

The robotics portion is simulated. We do not use physical robots, ROS2, cameras, or path planning. The main focus is distributed cloud computing, scaling, failure recovery, consistency, and monitoring.

---

## 2. Project Structure

```text
distributed-robot-mission-system/
├── services/
│   ├── mission-service/
│   ├── scheduler-service/
│   └── robot-simulator/
├── database/
├── scripts/
│   ├── smoke_test.py
│   ├── load_test.py
│   ├── metrics_snapshot.py
│   └── design_review_check.py
├── monitoring/
├── docs/
├── tests/
├── docker-compose.yml
├── README.md
└── .env.example
```

### Folder Responsibilities

- `services/`: Contains the application services.
- `mission-service/`: Creates missions and returns mission status.
- `scheduler-service/`: Assigns queued missions to available robots.
- `robot-simulator/`: Pretends to execute robot missions.
- `database/`: Contains database setup and seed data.
- `scripts/`: Contains smoke tests, load tests, and measurement tools.
- `monitoring/`: Contains Prometheus configuration.
- `docs/`: Contains architecture, API, consistency, security, and operations documentation.
- `tests/`: Contains unit, integration, and concurrency tests.
- `docker-compose.yml`: Starts all services together.
- `README.md`: Explains how to run the project.

---

## 3. Technology Explanation

### Docker

Docker packages each service with its code and dependencies. Each packaged service runs in a container.

### Docker Compose

Docker Compose starts and connects all containers using the `docker-compose.yml` file.

### PostgreSQL

PostgreSQL is the shared database. It stores missions, robots, assignments, telemetry, and results.

### Prometheus

Prometheus collects measurements such as request counts, errors, latency, and scheduler assignments.

### Dashboard

The dashboard allows the user to submit missions and view their status.

---

## 4. Starting the System

Open PowerShell and move to the project directory:

```powershell
cd "C:\path\to\distributed-robot-mission-system"
```

Pull the latest code:

```powershell
git switch main
git pull --ff-only origin main
```

Remove the old local containers and database:

```powershell
docker compose down -v
```

> Warning: `-v` removes the local database volume and resets local test data.

Start the system with one scheduler:

```powershell
docker compose up --build -d --scale scheduler-service=1
```

Check the running containers:

```powershell
docker compose ps
```

Expected services include:

- PostgreSQL
- Mission Service
- Scheduler Service
- Robot Simulator
- Prometheus
- Dashboard

---

## 5. Design Check

Run:

```powershell
py scripts/design_review_check.py
```

Expected result:

```text
DESIGN REVIEW CHECK PASSED
```

This checks that important project files and components exist.

---

## 6. Normal Workflow Demonstration

Open the dashboard:

```text
http://localhost:5000/
```

Submit a mission.

The expected status sequence is:

```text
QUEUED → ASSIGNED → COMPLETED
```

### Explanation

- `QUEUED`: The mission is waiting for a robot.
- `ASSIGNED`: The Scheduler Service assigned the mission to a robot.
- `COMPLETED`: The Robot Simulator finished the mission.

Run the smoke test:

```powershell
py scripts/smoke_test.py
```

Expected result:

```text
SMOKE TEST PASSED
```

The smoke test submits one mission and checks that it eventually completes.

---

## 7. Baseline Load Test

Run the load test:

```powershell
py scripts/load_test.py | Tee-Object evidence/baseline-load.txt
```

The load test sends many requests concurrently.

Record:

- Number of requests
- Successful requests
- Failed requests
- Average latency
- P95 latency
- P99 latency

Collect Prometheus measurements:

```powershell
Start-Sleep -Seconds 10
py scripts/metrics_snapshot.py --window 5m | Tee-Object evidence/baseline-metrics.txt
```

Our service-level objective is:

> At least 99% of mission-submission requests should complete in under 200 milliseconds.

P50 is the middle request latency. P95 means 95% of requests were faster than that value. P99 shows the slowest part of the request distribution.

---

## 8. Prometheus Monitoring

Open the Prometheus interface:

```text
http://localhost:9090/
```

Open the target health page:

```text
http://localhost:9090/targets
```

Before failure injection, the service targets should show:

```text
UP
```

Prometheus is used to observe:

- Request counts
- Error counts
- Latency
- Scheduler assignments
- Service health

---

## 9. Scaling Demonstration

Scale the Scheduler Service from one instance to two:

```powershell
docker compose up -d --scale scheduler-service=2
```

Check the containers:

```powershell
docker compose ps
```

There should be two scheduler containers.

Run the scaled load test:

```powershell
py scripts/load_test.py | Tee-Object evidence/scaled-load.txt
```

Collect scaled metrics:

```powershell
Start-Sleep -Seconds 10
py scripts/metrics_snapshot.py --window 5m | Tee-Object evidence/scaled-metrics.txt
```

### Explanation

We scaled the Scheduler Service horizontally. This means we started another copy of the scheduler instead of making one copy larger.

Both scheduler instances use PostgreSQL to coordinate mission assignments.

The scheduler uses database row locking with:

```sql
FOR UPDATE SKIP LOCKED
```

This prevents two scheduler instances from claiming the same mission at the same time.

---

## 10. Failure Demonstration

Find the scheduler container names:

```powershell
docker ps --filter "name=scheduler-service" --format "{{.ID}} {{.Names}}"
```

Start continuous load in another PowerShell window:

```powershell
while ($true) {
    py scripts/load_test.py
    Start-Sleep -Seconds 1
}
```

Leave this running.

Stop only one scheduler instance:

```powershell
docker stop CONTAINER_NAME
```

Replace `CONTAINER_NAME` with one scheduler container name.

Check the system:

```powershell
docker compose ps
```

Check Prometheus:

```text
http://localhost:9090/targets
```

Expected result:

- One scheduler instance is stopped.
- The other scheduler remains running.
- Requests continue being accepted.
- Missions continue being processed.
- Prometheus shows the failed scheduler instance.

Collect failure metrics:

```powershell
py scripts/metrics_snapshot.py --window 5m | Tee-Object evidence/during-failure-metrics.txt
```

Stop the continuous load:

```text
Ctrl + C
```

---

## 11. Recovery Demonstration

Restart two scheduler instances:

```powershell
docker compose up -d --scale scheduler-service=2
```

Check the services:

```powershell
docker compose ps
```

Wait for Prometheus to detect the recovered instance:

```powershell
Start-Sleep -Seconds 30
```

Collect recovery metrics:

```powershell
py scripts/metrics_snapshot.py --window 5m | Tee-Object evidence/after-recovery-metrics.txt
```

Check:

```text
http://localhost:9090/targets
```

Both scheduler targets should eventually return to:

```text
UP
```

---

## 12. Failure Hypothesis

Our failure hypothesis is:

> When one of two Scheduler Service instances is stopped during active workload, the remaining scheduler will continue processing missions. Users may see a temporary increase in latency, but requests should continue succeeding and no mission should receive two active assignments.

We will measure:

- Request success and failure rate
- P50 latency
- P99 latency
- Number of active assignments
- Number of completed missions
- Scheduler target health
- Duplicate assignment count

---

## 13. Questions We Expect

### What happens if one scheduler fails?

The other scheduler continues processing queued missions. Database row locking prevents duplicate mission claims.

### What happens with 1,000 robots?

We would divide the robots across multiple simulator instances and add scheduler instances. PostgreSQL would likely become the main bottleneck because it stores robot state and coordinates assignments. We would add indexes, partition robot ownership, batch telemetry updates, and possibly use a message broker for high-volume telemetry.

The current local demo is not claiming that it supports 1,000 robots without additional testing.

### What happens if PostgreSQL fails?

PostgreSQL is currently a shared dependency and a single point of failure. Mission creation and scheduling would stop until the database recovers. A production system would use a highly available managed database or primary-replica configuration.

### Why is this a cloud-computing project?

The project demonstrates distributed services, shared state, horizontal scaling, failure recovery, monitoring, consistency, and load testing.

### Why are the robots simulated?

The robotics behavior is intentionally simple so that the main focus remains cloud computing and distributed systems.

### Why can a load test succeed while a mission remains queued?

The load test measures whether mission requests were accepted. The missions still need to be processed by the available robot simulators, so a temporary backlog can exist.

---

## 14. Evidence Files

The following files should be saved for the report:

```text
evidence/
├── baseline-load.txt
├── baseline-metrics.txt
├── scaled-load.txt
├── scaled-metrics.txt
├── during-failure-metrics.txt
├── after-recovery-metrics.txt
├── dashboard-normal.png
├── prometheus-before-failure.png
├── prometheus-during-failure.png
├── prometheus-after-recovery.png
└── container-status.txt
```

---

## 15. Work Remaining Before Final Submission

Before submitting the report, we need to:

1. Add the final architecture diagram.
2. Record before, during, and after failure measurements.
3. Record one-scheduler versus two-scheduler measurements.
4. Show request counts for each scheduler instance.
5. Verify that duplicate active assignments do not occur.
6. Add or fix metrics for every service, especially the Scheduler Service.
7. Perform and measure a PostgreSQL backup and restore.
8. Document three specific security threats and controls.
9. Document CPU, memory, network usage, and estimated cost.
10. Confirm that a fresh clone starts with one command.
11. Update the runbook with working commands.
12. Add all team members, repository URL, final commit SHA, and Git tag.
13. Include contributions from every team member.
14. Keep the report body within six pages and place screenshots and logs in the appendix.
15. Add the required AI disclosure.

---

## 16. Final Conclusion

The project demonstrates how a cloud-based robot mission system can continue operating when one scheduler instance fails. The main result is not that the system can control physical robots. The main result is that multiple software services can coordinate missions, share state, scale horizontally, recover from failure, and provide measurable performance data.