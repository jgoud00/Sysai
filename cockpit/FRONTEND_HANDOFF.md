# Cockpit integration

From the repo root run:

    python -m pip install -e .
    python cockpit/mock_server.py

HTTP base http://127.0.0.1:9090 serves the offline operator page at /.
Use /openapi.json for the HTTP schema. CDN-backed docs are disabled.
Local HTTP localhost and 127.0.0.1 frontend origins are allowed.
Use JSON. State is in memory and resets on restart. No command runs.
See [OpenAPI](openapi.yaml) for schema details and x-websocket.

| Request | 200 response example |
|---|---|
| GET /api/health | `{"status":"ok","mock":true,"watchd":"up"}` |
| GET /api/snapshots | `[{"id":"abc","timestamp":"2026-12-22T10:00:00Z","etc_snapshot":"/etc@abc","unit_snapshot":"systemd@abc","restored":false}]` |
| GET /api/telemetry | `{"cpu_percent":18,"ram_percent":47,"disk_percent":62,"load":[0.6,0.4,0.3],"failed_units":["demo.service"],"open_ports":[22,9090]}` |
| GET /api/incidents | `[{"id":"watch-1","timestamp":"2026-12-22T10:00:00Z","unit":"demo.service","alert":"Process exited with status 1"}]` |
| GET /api/metrics | `{"tokens_per_second":14.2,"p50_ms":280,"p95_ms":870,"ram_mib":3200,"blocked_destructive":0}` |
| POST /api/actions/{id}/approve | `{"id":"abc","status":"approved"}` |
| POST /api/actions/{id}/reject | `{"id":"abc","status":"rejected"}` |
| POST /api/rollback/{id} | `{"id":"abc","status":"rolled_back"}` |

Load averages cover 1, 5 and 15 minutes. Incident times are UTC.
Action and rollback calls take no body. Substitute the returned proposal ID.
Decisions may include a nullable string `output` for display. Snapshot history
lists the last 20 approved changes, newest first. Undo targets the first
unrestored ID. Mock snapshots and output are simulated and reset on restart.

The real bridge, `sysai-cockpit`, serves the same /api routes for the live daemon.
It needs the private link it prints, has no terminal socket, and can also return
401 (no session) and 503 (daemon or model unavailable).

## POST /api/query

Send `{"prompt":"create directory"}` with Content-Type application/json.
Prompt accepts 1-8192 characters. Optional telemetry uses the full GET shape.
Optional stderr is a nonblank string. Both optional fields may be null.

    {
      "id": "abc",
      "response": {
        "diagnosis": "Create a new empty demo directory.",
        "command": "mkdir demo",
        "flags_explained": {},
        "risk_level": "MUTATING",
        "rollback_command": "rmdir demo",
        "needs_followup_check": "Verify the new directory."
      },
      "effective_risk": "MUTATING"
    }

A proposal may include `reason`, a string saying why it was blocked.
Render effective_risk as the badge. Try "disk" for READ_ONLY (undo NONE),
"create directory" for MUTATING and "delete" for DESTRUCTIVE. The last fixture
increments the blocked count and returns a safe read-only diagnostic while
keeping approval blocked. These are keyword fixtures. Render commands as text.
Approve or reject pending proposals once. Only approved mutations can roll back.
Handle 403 blocked, 404 unknown ID and 409 invalid transition as
`{"detail":"reason"}`. Validation failures use 422 with a detail array.

## Terminal

Connect to ws://127.0.0.1:9090/ws/terminal. Wait for the text frame
`aish> `, send one text line such as `pwd` and append the reply
`mock: pwd\r\naish> `. Send `exit` to close. No PTY, shell or binary frames.
