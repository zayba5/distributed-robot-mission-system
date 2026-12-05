# Dashboard manual verification

The repository has no JavaScript test framework (the `tests/unit`,
`tests/integration`, and `tests/concurrency` directories are empty
placeholders). The dashboard is plain HTML/CSS/JS served by the Mission
Service, so it is verified manually with the steps below.

## Prerequisites

```bash
docker compose up --build -d
docker compose ps        # all containers should be running
```

## 1. Static-file / route checks (no browser)

```bash
# Dashboard HTML is served at both / and /ui
curl -sS -o /dev/null -w "%{http_code}\n" http://localhost:5000/      # expect 200
curl -sS -o /dev/null -w "%{http_code}\n" http://localhost:5000/ui    # expect 200

# Static assets load
curl -sS -o /dev/null -w "%{http_code}\n" http://localhost:5000/static/app.js    # expect 200
curl -sS -o /dev/null -w "%{http_code}\n" http://localhost:5000/static/style.css # expect 200

# Existing API is unchanged
curl -sS http://localhost:5000/health                                 # {"status":"healthy"}
```

## 2. End-to-end API check (what the UI does)

```bash
# Create a mission (same call the form makes)
MID=$(curl -sS -X POST http://localhost:5000/missions \
  -H "Content-Type: application/json" \
  -d '{"start_x":0,"start_y":0,"destination_x":5,"destination_y":5,"priority":1}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['mission_id'])")

# Poll the single mission until COMPLETED
for i in $(seq 1 15); do
  sleep 2
  curl -sS http://localhost:5000/missions/$MID
  echo
done
```

Expected: status transitions QUEUED → ASSIGNED → COMPLETED and
`assigned_robot_id` becomes non-null.

## 3. Mission list endpoint check (`GET /missions`)

```bash
# Submit several missions
for i in 1 2 3; do
  curl -sS -X POST http://localhost:5000/missions \
    -H "Content-Type: application/json" \
    -d "{\"start_x\":0,\"start_y\":0,\"destination_x\":$i,\"destination_y\":$i,\"priority\":1}"
  echo
done

# Default list (limit 20), newest first
curl -sS "http://localhost:5000/missions" | python3 -m json.tool

# limit parameter
curl -sS "http://localhost:5000/missions?limit=2" | python3 -m json.tool

# limit is capped at 100 (should accept, not error)
curl -sS -o /dev/null -w "%{http_code}\n" "http://localhost:5000/missions?limit=100"  # expect 200
# over the max is rejected by validation
curl -sS -o /dev/null -w "%{http_code}\n" "http://localhost:5000/missions?limit=101"  # expect 422

# status filter
curl -sS "http://localhost:5000/missions?status=COMPLETED" | python3 -m json.tool
curl -sS "http://localhost:5000/missions?status=QUEUED" | python3 -m json.tool
```

Expected: response shape is `{"missions": [...]}`; each mission contains
`mission_id`, `start_x`, `start_y`, `destination_x`, `destination_y`,
`priority`, `status`, `assigned_robot_id`; the newest mission appears first;
the status filter returns only matching missions.

## 4. Browser check

1. Open <http://localhost:5000/> (or `/ui`).
2. Confirm the **Mission Service** health badge reads **HEALTHY**.
3. Submit several missions with different coordinates/priorities.
4. Confirm **all submitted missions appear** in the Recent missions table,
   newest first, each showing ID, status, robot, start, destination, priority.
5. Confirm the summary cards (Total / Queued / Assigned / Completed) update as
   statuses change, and that the counts add up to Total.
6. Confirm statuses update **automatically** (no page reload) roughly every
   2 seconds, with distinct colors for QUEUED, ASSIGNED, COMPLETED.
7. Confirm the "Last updated" time advances on each successful refresh.
8. Click a row and confirm the **Selected mission** detail panel updates and
   the row is highlighted; it keeps tracking that mission across refreshes.
9. Submit another mission and confirm the table refreshes immediately
   (before the next 2-second tick).
10. To check the error path: `docker stop` the mission-service container (or
    disconnect) and confirm a readable error message appears above the table;
    restart and confirm it clears.

## 5. Existing smoke test still passes

```bash
python3 scripts/smoke_test.py   # expect SMOKE TEST PASSED
```

## 6. Backend syntax check

```bash
python3 -m py_compile services/mission-service/app/app.py && echo "SYNTAX OK"
```

## Pass criteria

- `/` and `/ui` return 200 and render the dashboard.
- `/health`, `POST /missions`, `GET /missions/{id}` behave exactly as before.
- `GET /missions` returns recent missions newest-first with the documented
  fields, honors `limit` (default 20, max 100) and optional `status`.
- Multiple submitted missions all appear in the table; statuses and summary
  counts update automatically; the last-refresh time advances.
- Status badges use distinct colors for QUEUED, ASSIGNED, and COMPLETED.
- `scripts/smoke_test.py` still passes.
