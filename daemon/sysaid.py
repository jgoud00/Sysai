"""sysaid: the root daemon behind /run/sysai.sock."""

import argparse
import json
import logging
import os
import socket
import socketserver
import struct
from pathlib import Path
from threading import BoundedSemaphore

from pydantic import BaseModel, ValidationError

from daemon.client import LIMIT, SOCKET
from daemon.engine import Engine, Refused
from daemon.evidence import Host
from daemon.inference import DEFAULT, Model, ModelError
from daemon.watchd import FEED, Feed
from guard.changes import Caller, Probe
from guard.execute import Store

log = logging.getLogger("sysaid")
READS = {"health", "telemetry", "metrics", "incidents", "snapshots"}
DECISIONS = {"approve", "reject", "rollback"}


def encode(value):
    if isinstance(value, list):
        return [encode(v) for v in value]
    return value.model_dump(mode="json") if isinstance(value, BaseModel) else value


def identify(sock, group):
    """The kernel reports the peer, so a client cannot claim another identity."""
    import grp
    import pwd

    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _, uid, _ = struct.unpack("3i", raw)
    try:
        user = pwd.getpwuid(uid)
    except KeyError as e:
        raise Refused(403, "Unknown user") from e
    if uid not in (0, os.geteuid()):
        try:
            allowed = grp.getgrnam(group).gr_gid
        except KeyError as e:
            raise Refused(403, f"Group {group} does not exist") from e
        if allowed not in os.getgrouplist(user.pw_name, user.pw_gid):
            raise Refused(403, f"Only members of group {group} may use sysai")
    return Caller(uid, user.pw_gid, user.pw_name, user.pw_dir)


class Handler(socketserver.StreamRequestHandler):
    timeout = 30

    def handle(self):
        if not self.server.slots.acquire(blocking=False):
            return self.reply(error="Too many connections", code=503)
        try:
            caller = identify(self.connection, self.server.group)
            while line := self.rfile.readline(LIMIT + 1):
                if len(line) > LIMIT or not line.endswith(b"\n"):
                    return self.reply(error="Request is too long", code=400)
                self.serve(line, caller)
        except Refused as e:
            self.reply(error=str(e), code=e.code)
        except (TimeoutError, ConnectionError):
            pass
        finally:
            self.server.slots.release()

    def serve(self, line, caller):
        try:
            body = self.dispatch(json.loads(line), caller)
        except Refused as e:
            self.reply(error=str(e), code=e.code)
        except ModelError as e:
            self.reply(error=str(e), code=503)
        except ValidationError as e:
            self.reply(error=e.errors()[0]["msg"], code=422)
        except (ValueError, RecursionError):
            self.reply(error="Invalid request", code=400)
        except ConnectionError:
            raise
        except Exception:
            log.exception("Request failed")
            self.reply(error="Internal error. See journalctl -u sysai", code=500)
        else:
            self.reply(body=encode(body))

    def dispatch(self, message, caller):
        if not isinstance(message, dict) or not isinstance(message.get("op"), str):
            raise Refused(400, "Invalid request")
        op, body = message["op"], message.get("body") or {}
        engine = self.server.engine
        if op == "query":
            if not self.server.queries.acquire(blocking=False):
                raise Refused(503, "The model is busy. Try again")
            try:
                result = engine.query(body, caller)
            finally:
                self.server.queries.release()
            log.info(
                "query uid=%d id=%s risk=%s command=%r",
                caller.uid,
                result.id,
                result.effective_risk,
                result.response.command,
            )
            return result
        if op in READS:
            return getattr(engine, op)(caller)
        if op in DECISIONS:
            id = body.get("id") if isinstance(body, dict) else None
            if not isinstance(id, str):
                raise ValueError("id")
            log.info("%s uid=%d id=%.32r", op, caller.uid, id)
            return getattr(engine, op)(id, caller)
        raise Refused(404, "Unknown operation")

    def reply(self, body=None, error=None, code=None):
        message = {"ok": True, "body": body}
        if error is not None:
            message = {"ok": False, "error": error, "code": code}
        data = json.dumps(message, ensure_ascii=False).encode() + b"\n"
        if len(data) > LIMIT:
            data = b'{"ok":false,"error":"Reply is too large","code":500}\n'
        self.wfile.write(data)


class Server(getattr(socketserver, "ThreadingUnixStreamServer", object)):
    daemon_threads = True

    def __init__(self, path, engine, group="sysai"):
        self.engine = engine
        self.group = group
        self.slots = BoundedSemaphore(32)
        self.queries = BoundedSemaphore(4)
        Path(path).unlink(missing_ok=True)
        old = os.umask(0o177)
        try:
            super().__init__(str(path), Handler)
        finally:
            os.umask(old)
        if os.geteuid() == 0:
            import grp

            try:
                os.chown(path, 0, grp.getgrnam(group).gr_gid)
                os.chmod(path, 0o660)
            except KeyError:
                log.warning("Group %s is missing. Only root can connect", group)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--socket", default=SOCKET)
    p.add_argument("--state", default="/var/lib/sysai")
    p.add_argument("--work", default="/run/sysai")
    p.add_argument("--model-url", default=DEFAULT, help="unix:PATH or loopback HTTP")
    p.add_argument("--incidents", default=FEED)
    p.add_argument("--etc", default="/etc", help="Snapshot source, for tests")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    Path(args.work).mkdir(parents=True, exist_ok=True, mode=0o711)
    probe = Probe()
    engine = Engine(
        Model(args.model_url),
        Store(Path(args.state) / "snapshots", args.etc, probe),
        Host(probe),
        args.work,
        Feed(args.incidents),
        probe,
    )
    with Server(args.socket, engine) as server:
        log.info("Listening on %s", args.socket)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
