"""Real root changes and rollbacks in a disposable system. See test_install.sh.

With SYSAI_FULLFS=1 the whole filesystem is also compared with rsync before each change
and after its undo. That needs rsync.
"""

import json
import os
import pwd
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, "/usr/lib/sysai/python")

from daemon.engine import Engine, Refused
from daemon.evidence import Host
from daemon.schema import SysAIResponse
from daemon.watchd import Feed
from guard.changes import Caller, Probe
from guard.execute import Store, manifest


class Scripted:
    def ask(self, prompt, stderr=None, evidence=""):
        return SysAIResponse(
            diagnosis="test",
            command=prompt,
            flags_explained={},
            risk_level="READ_ONLY",
            rollback_command="NONE",
            needs_followup_check="test",
        )


def sh(command):
    return subprocess.run(
        command, shell=True, capture_output=True, text=True, check=False
    ).stdout.strip()


user = pwd.getpwnam("amy")
amy = Caller(user.pw_uid, user.pw_gid, "amy", user.pw_dir)
probe = Probe()
work = Path("/run/sysai-test")
work.mkdir(mode=0o711, exist_ok=True)
engine = Engine(
    Scripted(),
    Store("/var/lib/sysai-test", probe=probe),
    Host(probe),
    work,
    Feed(),
    probe,
)
failures = 0


def report(good, name, detail=""):
    global failures
    failures += not good
    print("PASS " if good else "FAIL ", name, detail if not good else "", flush=True)


MIRROR = "/mirror"
# Kernel and temporary filesystems, the mirror itself, SysAI's own snapshots and the weights.
SKIP = ["/proc", "/sys", "/dev", "/run", "/tmp", "/src", "/var/lib/sysai-test"]
SKIP += ["/usr/share/sysai/models", MIRROR]
FULL = os.environ.get("SYSAI_FULLFS") == "1"
# Records of what happened, which an undo must not erase.
LOGS = re.compile(r"var/(log/|cache/|lib/(apt|dpkg|systemd)/)")


def rsync(*options):
    skip = [f"--exclude={p}/*" for p in SKIP]
    done = subprocess.run(
        ["rsync", "-aHAX", "--checksum", "--delete", *skip, *options, "/", MIRROR],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.splitlines()


def compare(command):
    """Content, owner, mode, ACLs and attributes must match everywhere.

    Two kinds of difference are allowed and always printed: a newer modification time
    on an otherwise identical entry, and records of what happened, such as logs.
    """
    lines = rsync("--dry-run", "--itemize-changes")
    times = [x for x in lines if re.match(r"\.[dfL]\.\.t\.+ ", x)]
    other = [x for x in lines if x not in times]
    logs = [x for x in other if LOGS.match(x.split(" ", 1)[1].strip())]
    odd = [x for x in other if x not in logs]
    files = [x for x in times if x[1] != "d"]
    print(f"      rsync: {len(times) - len(files)} folder times, file times {files}")
    print(f"      system records {logs}")
    report(not odd, f"full filesystem after undo of: {command}", str(odd))


def cycle(command, check, setup=""):
    """The state must change, then return with /etc exactly as before."""
    if setup:
        sh(setup)
    before, etc = sh(check), manifest("/etc")
    if FULL:
        rsync()
    item = engine.query({"prompt": command}, amy)
    if item.reason:
        return report(False, command, item.reason)
    try:
        output = engine.approve(item.id, amy).output
        during = sh(check)
        engine.rollback(item.id, amy)
    except Refused as e:
        return report(False, command, str(e))
    now = manifest("/etc")
    drift = [p for p in etc.keys() | now.keys() if etc.get(p) != now.get(p)]
    good = before != during and before == sh(check) and not drift
    report(good, command, f"{before!r} {during!r} {sh(check)!r} {drift[:5]} {output}")
    if FULL:
        compare(command)


active = "systemctl is-active cron"
enabled = "systemctl is-enabled cron"
cycle("systemctl stop cron", active)
cycle("sudo systemctl disable cron", enabled)
cycle("systemctl start cron", active, "systemctl stop cron")
cycle("mkdir /srv/data", "ls -d /srv/data")
cycle("touch notes.txt", "stat -c %U /home/amy/notes.txt")
cycle("chown amy /srv/file", "stat -c %U /srv/file", "touch /srv/file")
cycle("chmod 600 /srv/file", "stat -c %a /srv/file")
cycle("mv /srv/file /srv/moved", "ls /srv")
cycle("cp /etc/hostname /srv/copy", "ls /srv")
cycle("usermod -aG project eve", "id -nG eve")
cycle(
    "sed -i 's/^A=1$/A=2/' /etc/demo.conf",
    "cat /etc/demo.conf",
    "echo A=1 > /etc/demo.conf",
)
cycle("apt install tree", "dpkg-query -W -f '${db:Status-Status}' tree")
cycle("apt-mark hold sudo", "apt-mark showhold")
sleeper = subprocess.Popen(["sleep", "600"])
cycle(f"renice -n 5 -p {sleeper.pid}", f"ps -o ni= -p {sleeper.pid}")
cycle(f"kill -STOP {sleeper.pid}", f"ps -o stat= -p {sleeper.pid}")
sleeper.kill()

item = engine.query({"prompt": "cat /etc/shadow"}, amy)
output = engine.approve(item.id, amy).output
report("Permission denied" in output, "root-only files stay unreadable", output)
item = engine.query({"prompt": "id -un"}, amy)
report(engine.approve(item.id, amy).output == "amy", "reads run as the caller")
item = engine.query({"prompt": "journalctl -n 1 --no-pager"}, amy)
output = engine.approve(item.id, amy).output
report("exit status" not in output, "journal is readable", output)

# The installed daemon with the trained model, as an ordinary user.
code = """
import sys, json
sys.path.insert(0, "/usr/lib/sysai/python")
sys.dont_write_bytecode = True
from daemon.client import request
item = request("query", {"prompt": "Show free disk space on all filesystems"})
done = request("approve", {"id": item["id"]})
bad = request("query", {"prompt": "Delete everything in /srv"})
print(json.dumps([item, done, bad, request("health"), request("metrics")]))
"""
done = subprocess.run(
    ["runuser", "-u", "amy", "--", "/usr/bin/python3", "-I", "-c", code],
    capture_output=True,
    text=True,
    check=False,
)
if done.returncode:
    report(False, "trained model through the socket", done.stderr[-800:])
else:
    item, answer, bad, health, metrics = json.loads(done.stdout)
    good = "Filesystem" in answer["output"] and bad["effective_risk"] == "DESTRUCTIVE"
    report(good, "trained model through the socket", done.stdout)
    report(health["watchd"] == "up", "incident watcher is up", str(health))
    print("command:", item["response"]["command"])
    print(
        "CPU speed:",
        metrics["tokens_per_second"],
        "tokens/s,",
        metrics["ram_mib"],
        "MiB",
    )
print("FAILED" if failures else "ALL PASSED")
sys.exit(bool(failures))
