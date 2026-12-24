"""Browser bridge. Runs as the operator and forwards to the sysai socket."""

import argparse
import secrets
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from daemon.client import SOCKET, RequestError, request
from daemon.schema import (
    Decision,
    Health,
    Incident,
    Metrics,
    Proposal,
    Query,
    RollbackRecord,
    Telemetry,
)

COOKIE = "sysai_session"


def create(token, port, call):
    """Other local users can reach loopback, so every request needs the token."""
    app = FastAPI(
        title="SysAI Cockpit", docs_url=None, redoc_url=None, openapi_url=None
    )
    origins = {f"http://{h}:{port}" for h in ("127.0.0.1", "localhost")}
    hosts = {o.removeprefix("http://") for o in origins}

    @app.middleware("http")
    async def protect(req: Request, forward):
        if req.headers.get("host") not in hosts:
            return JSONResponse({"detail": "Unknown host"}, 403)
        if req.headers.get("origin", next(iter(origins))) not in origins:
            return JSONResponse({"detail": "Unknown origin"}, 403)
        offered = req.query_params.get("token", "")
        if req.url.path == "/" and secrets.compare_digest(
            offered.encode(), token.encode()
        ):
            reply = RedirectResponse("/", 303)
            reply.set_cookie(COOKIE, token, httponly=True, samesite="strict")
            return reply
        cookie = req.cookies.get(COOKIE, "")
        if not secrets.compare_digest(cookie.encode(), token.encode()):
            return JSONResponse(
                {"detail": "Open the link printed by sysai-cockpit"}, 401
            )
        reply = await forward(req)
        reply.headers["X-Frame-Options"] = "DENY"
        reply.headers["Cache-Control"] = "no-store"
        return reply

    def ask(op, body=None):
        try:
            return call(op, body)
        except RequestError as e:
            raise HTTPException(e.code, e.reason) from e
        except (OSError, ValueError) as e:
            raise HTTPException(503, "sysaid is unreachable") from e

    @app.get("/", response_class=HTMLResponse)
    def page():
        return (
            Path(__file__).with_name("static").joinpath("index.html").read_text("utf-8")
        )

    @app.get("/api/health")
    def health() -> Health:
        return ask("health")

    @app.get("/api/telemetry")
    def telemetry() -> Telemetry:
        return ask("telemetry")

    @app.get("/api/metrics")
    def metrics() -> Metrics:
        return ask("metrics")

    @app.get("/api/incidents")
    def incidents() -> list[Incident]:
        return ask("incidents")

    @app.get("/api/snapshots")
    def snapshots() -> list[RollbackRecord]:
        return ask("snapshots")

    @app.post("/api/query")
    def query(body: Query) -> Proposal:
        return ask("query", body.model_dump(mode="json", exclude_none=True))

    @app.post("/api/actions/{id}/approve")
    def approve(id: str) -> Decision:
        return ask("approve", {"id": id})

    @app.post("/api/actions/{id}/reject")
    def reject(id: str) -> Decision:
        return ask("reject", {"id": id})

    @app.post("/api/rollback/{id}")
    def rollback(id: str) -> Decision:
        return ask("rollback", {"id": id})

    return app


def main():
    import uvicorn

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--socket", default=SOCKET)
    p.add_argument("--port", type=int, default=9090)
    args = p.parse_args()
    token = secrets.token_urlsafe(32)
    app = create(token, args.port, lambda op, body: request(op, body, args.socket))
    print(f"Open http://127.0.0.1:{args.port}/?token={token}", flush=True)
    # The access log would store the token.
    uvicorn.run(
        app, host="127.0.0.1", port=args.port, access_log=False, log_level="warning"
    )


if __name__ == "__main__":
    main()
