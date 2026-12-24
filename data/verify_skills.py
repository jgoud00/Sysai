"""Run commands inside the fixture container and report what happened.

Reads JSON lines of {"key", "command", "expect", "empty", "kind"} on standard input.
kind "read" runs through the guard. kind "change" is approved, then rolled back.
Never run this on a real machine.
"""

import json
import os
import pwd
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, "/src")
sys.path.append("/usr/lib/sysai/python")
sys.dont_write_bytecode = True

from daemon.engine import Engine, Refused
from daemon.evidence import Host
from daemon.schema import SysAIResponse
from daemon.watchd import Feed
from guard.changes import Caller, Probe
from guard.execute import Store, execute, manifest
from guard.policy import Block, read_only

ERRORS = re.compile(
    r"invalid option|unrecogni[sz]ed|unknown (option|operation|column|verb)|command not found"
    r"|syntax error|usage:|bad usage|cannot access|no such file|could not be found"
    r"|unexpected|illegal|failed to parse|error: ",
    re.IGNORECASE,
)


class Scripted:
    def ask(self, prompt, stderr=None, evidence=""):
        return SysAIResponse(
            diagnosis="x",
            command=prompt,
            flags_explained={},
            risk_level="READ_ONLY",
            rollback_command="NONE",
            needs_followup_check="x",
        )


def main():
    if not Path("/fixture/svc.c").exists():
        raise SystemExit("Only run this in the fixture container")
    user = pwd.getpwnam("amy")
    amy = Caller(user.pw_uid, user.pw_gid, "amy", user.pw_dir)
    root = Caller(0, 0, "root", "/root")
    probe = Probe()
    work = Path("/run/verify")
    work.mkdir(mode=0o711, exist_ok=True)

    def read(row):
        try:
            script, as_root = read_only(row["command"], "amy")
        except Block as e:
            return {"ok": False, "why": f"guard: {e}", "output": ""}
        code, output = execute(script, amy, as_root, work, 20)
        body = re.sub(r"\n?\[exit status \d+\]$", "", output)
        good = code == 0 or (code == 1 and row.get("empty")) or not row.get("expect")
        why = "" if good else f"exit {code}"
        if good and ERRORS.search(body) and not row.get("lenient"):
            good, why = False, "error text"
        if (
            good
            and row.get("expect")
            and not re.search(row["expect"], body, re.MULTILINE)
        ):
            good, why = False, "unexpected output"
        return {"ok": good, "why": why, "output": body[:1500]}

    engine = Engine(
        Scripted(),
        Store("/var/lib/verify", probe=probe),
        Host(probe),
        work,
        Feed(),
        probe,
    )

    def change(row):
        before = manifest("/etc")
        item = engine.query({"prompt": row["command"]}, root)
        if item.reason:
            return {"ok": False, "why": item.reason, "output": ""}
        try:
            output = engine.approve(item.id, root).output
            engine.rollback(item.id, root)
        except Refused as e:
            return {"ok": False, "why": str(e), "output": ""}
        same = before == manifest("/etc")
        good = same and "exit status" not in output
        return {
            "ok": good,
            "why": "" if good else "failed or /etc differs",
            "output": output[:300],
            "undo": item.response.rollback_command,
        }

    rows = [json.loads(line) for line in sys.stdin]
    # Changes run alone, after the reads, because reads watch shared state.
    reads = [r for r in rows if r["kind"] == "read"]
    with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
        for row, result in zip(reads, pool.map(read, reads)):
            print(json.dumps({"key": row["key"], **result}), flush=True)
    for row in rows:
        if row["kind"] == "change":
            print(json.dumps({"key": row["key"], **change(row)}), flush=True)


if __name__ == "__main__":
    main()
