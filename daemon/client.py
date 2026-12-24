"""Standard-library client for the sysai Unix socket."""

import json
import socket

SOCKET = "/run/sysai.sock"
LIMIT = 65536
WAIT = {"query": 200, "approve": 660, "rollback": 660}


class RequestError(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code
        self.reason = reason


def request(op, body=None, path=SOCKET):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(WAIT.get(op, 10))
        sock.connect(path)
        sock.sendall(json.dumps({"op": op, "body": body or {}}).encode() + b"\n")
        with sock.makefile("rb") as stream:
            line = stream.readline(LIMIT + 1)
    if not line.endswith(b"\n"):
        raise OSError("sysaid closed the connection")
    reply = json.loads(line)
    if not reply["ok"]:
        raise RequestError(reply.get("code", 500), reply["error"])
    return reply["body"]
