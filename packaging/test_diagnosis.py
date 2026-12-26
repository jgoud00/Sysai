"""Cause new faults in a disposable Debian system and ask everyday questions about them.

These are not the 30 frozen faults. The patterns say what an answer must show and were
written before the first run. Run as root with sysai installed. The optional argument
"quick" leaves out the runaway process, which takes five minutes.
"""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, "/usr/lib/sysai/python")

from daemon.client import RequestError, request

PY = "/usr/bin/python3 -c "
# name, [Service] lines, question, what must be shown
FAULTS = [
    ("orders", f"ExecStart={PY}'import sys; sys.exit(\"DB_URL is not set\")'",
     "Why is orders.service not working?", r"DB_URL is not set"),
    ("invoice", f"ExecStart={PY}'import os; os.kill(os.getpid(), 11)'",
     "invoice.service keeps dying, what is wrong?", r"signal 11"),
    ("gallery", "ExecStart=/opt/gallery/bin/server",
     "Can you find out why gallery.service will not start?",
     r"No such file|exit status 203"),
    ("billing", "User=nosuchuser\nExecStart=/usr/bin/true",
     "What is the problem with billing.service?", r"user credentials|exit status 217"),
    ("search", "WorkingDirectory=/opt/missing\nExecStart=/usr/bin/true",
     "Investigate search.service please", r"/opt/missing|exit status 200"),
    ("mailer", f"User=nobody\nExecStart={PY}'open(\"/etc/shadow\")'",
     "Why did mailer.service fail?", r"Permission denied"),
    ("parser", f"ExecStart={PY}'import json; json.loads(\"{{bad\")'",
     "parser.service has an error, what is the cause?", r"JSONDecodeError|Expecting"),
    ("slowstart", "Type=notify\nTimeoutStartSec=3\nExecStart=/usr/bin/sleep 60",
     "Why does slowstart.service not come up?", r"timeout"),
    ("chat", f"ExecStart={PY}'import socket; socket.socket().bind((\"\", 9310))'",
     "Why does chat.service not start?", r"9310 is already in use by chat-old"),
    ("archive", "ExecStart=/usr/bin/dd if=/dev/zero of=/srv/box/data bs=64k",
     "archive.service stopped, what happened?", r"No space left"),
    ("box", "", "Is something wrong with the disk space here?",
     r"/srv/box is over 90% full"),
    ("miner", f"ExecStart={PY}'while True: pass'",
     "Why is this machine so slow?", r"full CPU core busy.*miner\.service"),
]


def sh(command):
    return subprocess.run(command, shell=True, capture_output=True, text=True, check=False)


def alerts():
    try:
        return Path("/run/sysai-watchd/incidents.json").read_text()
    except OSError:
        return ""


def wait(pattern, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not re.search(pattern, alerts()):
        time.sleep(1)


def main():
    quick = "quick" in sys.argv[1:]
    shown = answered = helped = total = 0
    slowest = 0
    sh("mkdir -p /srv/box; mount -t tmpfs -o size=8m tmpfs /srv/box; systemctl restart sysai-watchd")
    sh("systemd-run -q --unit=chat-old python3 -m http.server 9310")
    time.sleep(3)
    for name, lines, question, pattern in FAULTS:
        if name == "miner" and quick:
            continue
        unit = Path(f"/etc/systemd/system/{name}.service")
        if lines:
            unit.write_text(f"[Service]\n{lines}\n")
            sh(f"systemctl daemon-reload; systemctl start --no-block {name}")
        if name == "miner":
            # More busy processes than spare CPUs, so the model is under pressure too.
            for i in range(3):
                sh(f"systemd-run -q --unit=busy-{i} python3 -c 'while True: pass'")
            wait("full CPU core busy", 330)
        else:
            wait(f"{name}.service", 8)
            time.sleep(6 if name in {"chat", "box"} else 0)
        total += 1
        start = time.monotonic()
        try:
            item = request("query", {"prompt": question})
            facts = "\n".join(item["findings"])
            text = item["response"]["command"]
            answered += 1
            if item["effective_risk"] == "READ_ONLY":
                output = request("approve", {"id": item["id"]})["output"]
                helped += bool(re.search(pattern, output))
        except RequestError as e:
            facts = text = e.reason
        seconds = time.monotonic() - start
        slowest = max(slowest, seconds)
        good = bool(re.search(pattern, facts))
        shown += good
        print("PASS " if good else "FAIL ", f"{name:10} {seconds:5.1f} s | {text[:90]!r}", flush=True)
        for fact in facts.splitlines():
            print("       ", fact[:200])
        if lines and name != "archive":
            sh(f"systemctl stop {name} 'busy-*'; systemctl reset-failed {name}")
            unit.unlink()
    sh("systemctl stop chat-old; systemctl reset-failed; umount /srv/box")
    sh("rm -f /etc/systemd/system/archive.service; systemctl daemon-reload")
    print(json.dumps({"faults": total, "cause_shown_by_sysai": shown, "model_answered": answered,
                      "cause_shown_by_the_models_command": helped, "slowest_s": round(slowest, 1)}))
    print("ALL PASSED" if shown == answered == total else "FAILED")
    sys.exit(not shown == answered == total)


if __name__ == "__main__":
    main()
