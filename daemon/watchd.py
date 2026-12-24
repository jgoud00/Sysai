"""sysai-watchd: turn failed units and serious journal entries into incidents."""

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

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
    def __init__(self, probe=None):
        self.probe = probe or Probe()
        self.found = {}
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
        """Failed units clear once they recover. Journal entries stay listed."""
        failed = self.failed()
        for key in [
            k for k, (unit, _) in self.found.items() if unit and unit not in failed
        ]:
            del self.found[key]
        known = {unit for unit, _ in self.found.values()}
        for unit in failed:
            if unit not in known:
                item = incident("unit", unit, "Unit failed", datetime.now(UTC))
                self.found[item.id] = unit, item
        for unit, message, when in self.entries():
            item = incident("journal", unit, message, when)
            self.found[item.id] = None, item
        items = sorted((i for _, i in self.found.values()), key=lambda i: i.timestamp)
        keep = {i.id for i in items[-LIMIT:]}
        self.found = {k: v for k, v in self.found.items() if k in keep}
        return items[-LIMIT:][::-1]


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
        except Block as e:
            print(e, flush=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
