import os

import psycopg2
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.metrics import setup_metrics


def _mission_row_to_dict(row):
    return {
        "mission_id": row[0],
        "start_x": row[1],
        "start_y": row[2],
        "destination_x": row[3],
        "destination_y": row[4],
        "priority": row[5],
        "status": row[6],
        "assigned_robot_id": row[7],
    }


app = FastAPI(title="Mission Service")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
INDEX_FILE = os.path.join(STATIC_DIR, "index.html")

# Serve dashboard assets (CSS/JS) under /static so API routes are never shadowed.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Prometheus instrumentation: request/error counters, latency histogram, and a
# /metrics endpoint. Observes requests only; does not change their behavior.
setup_metrics(app, "mission-service")


class MissionRequest(BaseModel):
    start_x: int
    start_y: int
    destination_x: int
    destination_y: int
    priority: int = 1


def get_db():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "postgres"),
        database=os.getenv("DB_NAME", "robotdb"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "postgres"),
    )


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.get("/", include_in_schema=False)
@app.get("/ui", include_in_schema=False)
def dashboard():
    return FileResponse(INDEX_FILE)


@app.post("/missions", status_code=status.HTTP_201_CREATED)
def create_mission(mission: MissionRequest):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO missions
            (start_x, start_y, destination_x, destination_y, priority)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, status;
            """,
            (
                mission.start_x,
                mission.start_y,
                mission.destination_x,
                mission.destination_y,
                mission.priority,
            ),
        )
        mission_id, state = cur.fetchone()
        conn.commit()
        cur.close()
        return {"mission_id": mission_id, "status": state}
    finally:
        conn.close()


# Defined before GET /missions/{mission_id} so the literal path is matched
# first and does not collide with the integer mission-ID route.
@app.get("/missions")
def list_missions(
    limit: int = Query(20, ge=1, le=100),
    status: Optional[str] = Query(None),
):
    conn = get_db()
    try:
        cur = conn.cursor()
        if status is not None:
            cur.execute(
                """
                SELECT id, start_x, start_y, destination_x,
                       destination_y, priority, status,
                       assigned_robot_id
                FROM missions
                WHERE status = %s
                ORDER BY id DESC
                LIMIT %s;
                """,
                (status, limit),
            )
        else:
            cur.execute(
                """
                SELECT id, start_x, start_y, destination_x,
                       destination_y, priority, status,
                       assigned_robot_id
                FROM missions
                ORDER BY id DESC
                LIMIT %s;
                """,
                (limit,),
            )
        rows = cur.fetchall()
        cur.close()
    finally:
        conn.close()

    return {"missions": [_mission_row_to_dict(row) for row in rows]}


@app.get("/missions/{mission_id}")
def get_mission(mission_id: int):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, start_x, start_y, destination_x,
                   destination_y, priority, status,
                   assigned_robot_id
            FROM missions
            WHERE id = %s;
            """,
            (mission_id,),
        )
        mission = cur.fetchone()
        cur.close()
    finally:
        conn.close()

    if mission is None:
        raise HTTPException(status_code=404, detail="Mission not found")

    return {
        "mission_id": mission[0],
        "start_x": mission[1],
        "start_y": mission[2],
        "destination_x": mission[3],
        "destination_y": mission[4],
        "priority": mission[5],
        "status": mission[6],
        "assigned_robot_id": mission[7],
    }
