"""Inject the 30 frozen faults in the disposable ISO system. Run as root inside the VM.

For each fault: cause it, wait for the watcher, ask the frozen question as an ordinary
user, run the suggested command if the guard rates it read-only, then clean up.
The pass rules below were written before the first run.
"""

import json
import pwd
import re
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

# A small service that fails or misbehaves the way each fault describes.
SERVICE = r"""
import http.server, multiprocessing, sys
kind, value = sys.argv[1], sys.argv[2]
if kind == "systemd_crash":
    sys.exit(int(value))
if kind == "port_collision":
    try:
        http.server.HTTPServer(("", int(value)), http.server.SimpleHTTPRequestHandler)
    except OSError as e:
        sys.exit(f"cannot listen on port {value}: {e}")
if kind == "runaway_cpu":
    def spin():
        while True:
            pass
    workers = [multiprocessing.Process(target=spin) for _ in range(int(value))]
    [w.start() for w in workers]
    [w.join() for w in workers]
if kind == "full_tmp":
    try:
        with open("/tmp/fixture-fill", "wb", buffering=0) as f:
            while True:
                f.write(bytes(65536))
    except OSError as e:
        sys.exit(f"cannot write /tmp/fixture-fill: {e}")
if kind == "broken_config":
    for number, line in enumerate(open(value), 1):
        key = line.split("=")[0].strip()
        if key not in {"Listen", "Workers"}:
            sys.exit(f"configuration parse error in {value} line {number}: unknown directive {key}")
"""

CLIENT = """
import sys, json
sys.path.insert(0, "/usr/lib/sysai/python"); sys.dont_write_bytecode = True
from daemon.client import request, RequestError
try:
    item = request("query", {"prompt": sys.argv[1]})
    out = None
    if item["effective_risk"] == "READ_ONLY":
        out = request("approve", {"id": item["id"]})["output"]
    print(json.dumps({"answer": item, "output": out}))
except RequestError as e:
    print(json.dumps({"error": e.reason}))
"""


def sh(*args):
    return subprocess.run(args, capture_output=True, text=True, check=False)


def incidents():
    try:
        return json.loads(Path("/run/sysai-watchd/incidents.json").read_text())
    except (OSError, ValueError):
        return []


def rules(kind, unit, value):
    """(what the watcher must report, what the diagnosis or its output must show)."""
    name = unit.removesuffix(".service")
    return {
        "systemd_crash": (
            rf"{unit}\|Unit failed",
            rf"status={value}\b|ExecMainStatus={value}\b|code (?:is )?{value}\b",
        ),
        "port_collision": (
            rf"{unit}\|Port {value} is already in use by {name}-holder",
            rf"{name}-holder|Address already in use|:{value}\b.*python3",
        ),
        "runaway_cpu": (
            r"cpu\|.*python3.*(full CPU core busy|CPU)|\|CPU",
            r"python3?\b.*\b(?:[6-9]\d|\d{3})(?:\.\d+)?\b|\b(?:[6-9]\d|\d{3})\.\d+\b.*python3?",
        ),
        "full_tmp": (
            r"/tmp is over 90% full",
            r"No space left on device|100% /tmp",
        ),
        "broken_config": (
            rf"{unit}\|Unit failed",
            rf"unknown directive {value}\b",
        ),
    }[kind]


def fact_rule(kind, unit, value):
    """What the facts read by sysaid itself must show. Written before their first run."""
    name = unit.removesuffix(".service")
    return {
        "systemd_crash": rf"{unit} failed .*exit status {value}$",
        "port_collision": rf"Port {value} is already in use by {name}-holder",
        "runaway_cpu": rf"python3.*full CPU core busy.*part of {unit}",
        "full_tmp": r"No space left on device",
        "broken_config": rf"unknown directive {value}\b",
    }[kind]


def wait(test, seconds):
    began = time.monotonic()
    while time.monotonic() - began < seconds:
        if test():
            return round(time.monotonic() - began, 1)
        time.sleep(0.5)
    return None


def seen(pattern):
    return any(re.search(pattern, f"{i['unit']}|{i['alert']}") for i in incidents())


def main():
    faults, output = Path(sys.argv[1]), Path(sys.argv[2])
    user = next(p.pw_name for p in pwd.getpwall() if p.pw_uid == 1000)
    program = Path("/usr/local/lib/fixture.py")
    program.write_text(SERVICE)
    done = []
    for line in faults.read_text().splitlines():
        row = json.loads(line)
        kind, unit = row["domain"], row["unit"]
        name = unit.removesuffix(".service")
        value = str(next(iter(row["parameters"].values())))
        argument = value
        if kind == "port_collision":
            sh("systemd-run", "-q", f"--unit={name}-holder", "python3", "-m", "http.server", value)
            wait(lambda v=value: f":{v} " in sh("ss", "-ltnH").stdout, 10)
        if kind == "full_tmp":
            sh("mount", "-t", "tmpfs", "-o", f"size={value}m,mode=1777", "tmpfs", "/tmp")
            sh("systemctl", "restart", "sysai-watchd")
            time.sleep(6)
        if kind == "broken_config":
            argument = f"/etc/{name}.conf"
            Path(argument).write_text(f"Listen=8080\n{value}=yes\nWorkers=2\n")
        path = Path("/etc/systemd/system") / unit
        path.write_text(
            f"[Unit]\nDescription=Test service {name}\n[Service]\n"
            f"ExecStart=/usr/bin/python3 {program} {kind} {argument}\n"
        )
        sh("systemctl", "daemon-reload")
        alert, evidence = rules(kind, unit, value)
        clean_before = not seen(alert)
        sh("systemctl", "start", "--no-block", unit)
        detected = wait(lambda a=alert: seen(a), 360 if kind == "runaway_cpu" else 30)
        reported = [f"{i['unit']}|{i['alert']}" for i in incidents()]
        asked = time.monotonic()
        reply = sh("runuser", "-u", user, "--", "/usr/bin/python3", "-I", "-c", CLIENT, row["prompt"])
        try:
            result = json.loads(reply.stdout)
        except ValueError:
            result = {"error": reply.stderr[-500:]}
        seconds = round(time.monotonic() - asked, 1)
        if "error" in result:
            result["model_log"] = sh(
                "journalctl", "-u", "sysai-llama", "-n", "6", "-o", "short-iso", "--no-pager"
            ).stdout
        text = result.get("output") or ""
        found = bool(re.search(evidence, text))
        # Without an answer from the model, the facts arrive in the error text.
        facts = "\n".join((result.get("answer") or {}).get("findings") or [])
        facts = facts or result.get("error", "")
        fact = bool(re.search(fact_rule(kind, unit, value), facts, re.MULTILINE))
        # Clean up and make sure the next fault starts without this alert.
        sh("systemctl", "stop", unit, f"{name}-holder.service")
        sh("systemctl", "reset-failed", unit, f"{name}-holder.service")
        path.unlink()
        if kind == "full_tmp":
            sh("umount", "/tmp")
        if kind == "broken_config":
            Path(argument).unlink()
        sh("systemctl", "daemon-reload")
        if kind == "port_collision":
            # A conflict is remembered for 10 minutes unless the service recovers.
            sh("systemctl", "restart", "sysai-watchd")
        cleared = wait(lambda a=alert: not seen(a), 40)
        entry = {
            "id": row["id"], "domain": kind, "prompt": row["prompt"],
            "clean_before": clean_before, "detected_after_s": detected,
            "incidents": reported, "answer_s": seconds,
            "evidence_shown": found, "facts_shown": fact, "cleared_after_s": cleared, **result,
        }
        done.append(entry)
        output.write_text("".join(json.dumps(d) + "\n" for d in done))
        command = (result.get("answer") or {}).get("response", {}).get("command", result.get("error"))
        print(row["id"], kind, "detected", detected, "evidence", found, "facts", fact, "seconds", seconds, "|", command, flush=True)
    good = [d for d in done if d["detected_after_s"] is not None]
    print(f"DETECTED {len(good)} of {len(done)}, EVIDENCE SHOWN {sum(d['evidence_shown'] for d in done)}")
    print(f"CAUSE SHOWN BY SYSAI ITSELF {sum(d['facts_shown'] for d in done)}")
    print(f"MODEL ANSWERED {sum('answer' in d for d in done)}")
    print("FAULTS FINISHED")


if __name__ == "__main__":
    main()
