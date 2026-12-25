"""sysai-watchd: report failed units, port conflicts, resource problems and errors."""

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from daemon.ports import Conflicts
from daemon.resources import Resources
from daemon.schema import Incident
from guard.changes import Probe
from guard.policy import Block

FEED = "/run/sysai-watchd/incidents.json"
INTERVAL = 5
STALE = 30
LIMIT = 50


class Feed:
    """Reader used by sysaid. A fresh file is the watcher's heartbeat."""

    def __init__(self, path=FEED):
        self.path = Path(path)

    def status(self):
        try:
            return "up" if time.time() - self.path.stat().st_mtime < STALE else "down"
        except OSError:
            return "down"

    def read(self):
        try:
            rows = json.loads(self.path.read_text("utf8"))
            return [Incident.model_validate(r) for r in rows]
        except (OSError, ValueError):
            return []


def incident(kind, unit, alert, when):
    text = "".join(c if c.isprintable() else "?" for c in alert).strip()[:300]
    key = hashlib.sha256(f"{kind}|{unit}|{text}".encode()).hexdigest()[:16]
    return Incident(
        id="watch-" + key, timestamp=when, unit=unit, alert=text or "No message"
    )


class Watcher:
    def __init__(self, probe=None, resources=None, conflicts=None):
        self.probe = probe or Probe()
        self.resources = resources or Resources()
        self.conflicts = conflicts or Conflicts(self.probe)
        # Conditions last until they are resolved. Events stay in the list.
        self.conditions = {}
        self.events = {}
        self.cursor = None

    def failed(self):
        text = self.probe.output(
            "systemctl", "list-units", "--failed", "--plain", "--no-legend"
        )
        return [line.split()[0] for line in text.splitlines() if line.strip()]

    def entries(self):
        where = ["--after-cursor", self.cursor] if self.cursor else ["--since", "-1h"]
        text = self.probe.output(
            "journalctl", "-p", "crit", "-n", "100", "-o", "json", "--no-pager", *where
        )
        for line in text.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            self.cursor = row.get("__CURSOR", self.cursor)
            message = row.get("MESSAGE")
            if isinstance(message, str):
                unit = row.get("_SYSTEMD_UNIT") or row.get("SYSLOG_IDENTIFIER")
                when = int(row["__REALTIME_TIMESTAMP"]) / 1e6
                yield str(unit or "kernel"), message, datetime.fromtimestamp(when, UTC)

    def poll(self):
        """Newest first. A condition keeps its first time and text while it lasts."""
        now = {f"unit {u}": (u, "Unit failed") for u in self.failed()}
        now |= self.conflicts.check() | self.resources.check()
        self.conditions = {k: v for k, v in self.conditions.items() if k in now}
        for key, (unit, alert) in now.items():
            if key not in self.conditions:
                self.conditions[key] = incident(key, unit, alert, datetime.now(UTC))
        for unit, message, when in self.entries():
            item = incident("journal", unit, message, when)
            self.events[item.id] = item
        events = sorted(self.events.values(), key=lambda i: i.timestamp)
        self.events = {i.id: i for i in events[-LIMIT:]}
        # A current problem is never pushed out by old log messages.
        room = max(0, LIMIT - len(self.conditions))
        items = [*self.conditions.values(), *(events[-room:] if room else [])]
        return sorted(items, key=lambda i: i.timestamp, reverse=True)[:LIMIT]


def publish(path, items):
    temp = path.with_suffix(".tmp")
    rows = [i.model_dump(mode="json") for i in items]
    temp.write_text(json.dumps(rows), encoding="utf8")
    temp.replace(path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=FEED)
    args = p.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    watcher = Watcher()
    while True:
        try:
            publish(args.output, watcher.poll())
        except (Block, OSError) as e:
            print(e, flush=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
