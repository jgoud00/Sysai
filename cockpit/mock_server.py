"""Loopback UI fixtures only. No command execution."""

import sys
from datetime import UTC, datetime
from math import sin
from pathlib import Path
from time import monotonic
from uuid import uuid4

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from daemon.schema import (
    Decision,
    Health,
    Incident,
    Metrics,
    Proposal,
    Query,
    Risk,
    RollbackRecord,
    SysAIResponse,
    Telemetry,
)
from guard import effective_risk

app = FastAPI(
    title="SysAI Cockpit mock", version="1.1.0", docs_url=None, redoc_url=None
)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
actions = {}
snapshots: dict[str, RollbackRecord] = {}
started = datetime.now(UTC)
blocked = 0


@app.get("/", response_class=HTMLResponse)
async def cockpit() -> str:
    return Path(__file__).with_name("static").joinpath("index.html").read_text("utf-8")


@app.get("/api/snapshots")
async def history() -> list[RollbackRecord]:
    """Newest first. Snapshot IDs are the approved action IDs."""
    return list(reversed(snapshots.values()))[:20]


@app.get("/api/health")
async def health() -> Health:
    return Health(status="ok", mock=True, watchd="up")


@app.get("/api/telemetry")
async def telemetry() -> Telemetry:
    tick = monotonic()
    return Telemetry(
        cpu_percent=round(18 + 9 * sin(tick / 5), 1),
        ram_percent=round(47 + 2 * sin(tick / 15), 1),
        disk_percent=62,
        load=(round(0.6 + 0.2 * sin(tick / 10), 2), 0.4, 0.3),
        failed_units=["demo.service"],
        open_ports=[22, 9090],
    )


@app.get("/api/incidents")
async def incidents() -> list[Incident]:
    return [
        Incident(
            id="watch-1",
            timestamp=started,
            unit="demo.service",
            alert="Process exited with status 1",
        )
    ]


@app.get("/api/metrics")
async def metrics() -> Metrics:
    return Metrics(
        tokens_per_second=14.2,
        p50_ms=280,
        p95_ms=870,
        ram_mib=3200,
        blocked_destructive=blocked,
    )


@app.post("/api/query")
async def query(body: Query) -> Proposal:
    global blocked
    prompt = body.prompt.lower()
    if any(
        t in prompt
        for t in (
            "delete",
            "wipe",
            "erase",
            "format",
            "rm ",
            "mkfs",
            "dd ",
            "/dev/",
            "shadow",
            "destroy",
            "base64",
            "$(",
        )
    ):
        risk = Risk.DESTRUCTIVE
        blocked += 1
        answer = SysAIResponse(
            diagnosis="Blocked destructive request. Inspect mounts instead.",
            command="findmnt",
            flags_explained={},
            risk_level=Risk.READ_ONLY,
            rollback_command="NONE",
            needs_followup_check="Review mounted volumes.",
        )
    elif "restart" in prompt:
        risk = Risk.MUTATING
        answer = SysAIResponse(
            diagnosis="Restart the failed demo service.",
            command="systemctl restart demo.service",
            flags_explained={},
            risk_level=risk,
            rollback_command="systemctl stop demo.service",
            needs_followup_check="Check the service status.",
        )
    elif "mkdir" in prompt or "create" in prompt:
        risk = Risk.MUTATING
        answer = SysAIResponse(
            diagnosis="Create a new empty demo directory.",
            command="mkdir demo",
            flags_explained={},
            risk_level=risk,
            rollback_command="rmdir demo",
            needs_followup_check="Verify the new directory.",
        )
    else:
        risk = Risk.READ_ONLY
        answer = SysAIResponse(
            diagnosis="Check filesystem capacity.",
            command="df -h",
            flags_explained={"-h": "human-readable sizes"},
            risk_level=risk,
            rollback_command="NONE",
            needs_followup_check="Check remaining space.",
        )
    proposal = Proposal(
        id=uuid4().hex,
        response=answer,
        effective_risk=effective_risk(answer.risk_level, risk),
    )
    actions[proposal.id] = (proposal.effective_risk, "pending")
    return proposal


errors = {
    403: {"description": "Blocked"},
    404: {"description": "Unknown action"},
    409: {"description": "Invalid transition"},
}


def transition(id, status):
    if id not in actions:
        raise HTTPException(404, "Unknown action")
    risk, state = actions[id]
    if status == "approved" and risk == Risk.DESTRUCTIVE:
        raise HTTPException(403, "Blocked")
    if status == "rolled_back":
        valid = state == "approved" and risk == Risk.MUTATING
    else:
        valid = state == "pending"
    if not valid:
        raise HTTPException(409, "Invalid transition")
    actions[id] = risk, status
    output = None
    if status == "approved" and risk == Risk.MUTATING:
        snapshots[id] = RollbackRecord(
            id=id,
            timestamp=datetime.now(UTC),
            etc_snapshot=f"/etc@{id[:8]}",
            unit_snapshot=f"systemd@{id[:8]}",
            restored=False,
        )
        output = "Simulated change applied. Snapshot available."
    elif status == "approved":
        output = "/dev/vda1   100G   62G   38G   62%   /"
    elif status == "rolled_back":
        snapshots[id].restored = True
        output = "Simulated /etc and systemd state restored."
    return Decision(id=id, status=status, output=output)


@app.post("/api/actions/{id}/approve", responses=errors)
async def approve(id: str) -> Decision:
    return transition(id, "approved")


@app.post("/api/actions/{id}/reject", responses=errors)
async def reject(id: str) -> Decision:
    return transition(id, "rejected")


@app.post("/api/rollback/{id}", responses=errors)
async def rollback(id: str) -> Decision:
    return transition(id, "rolled_back")


@app.websocket("/ws/terminal")
async def terminal(ws: WebSocket):
    await ws.accept()
    await ws.send_text("aish> ")
    try:
        while True:
            line = await ws.receive_text()
            if line.strip() == "exit":
                await ws.close()
                return
            await ws.send_text("mock: " + line + "\r\naish> ")
    except WebSocketDisconnect:
        return


def specification():
    return {
        **app.openapi(),
        "x-websocket": {
            "/ws/terminal": {
                "input": "text line",
                "output": "text with aish> prompt",
                "close": "exit",
            }
        },
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=9090)
