"""Live host facts from /proc, systemd, ss, df and the journal. No remote calls."""

import os
import re
import time
from pathlib import Path

from daemon.context import render
from daemon.schema import Telemetry
from guard.changes import Probe
from guard.policy import Block


def cpu_times():
    fields = Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]
    values = list(map(int, fields))
    return sum(values), values[3] + values[4]


class Host:
    def __init__(self, probe=None):
        self.probe = probe or Probe()
        self.last = (0, 0)
        self.cached = (0.0, None)

    def lines(self, *args):
        try:
            return self.probe.output(*args).splitlines()
        except Block:
            return []

    def cpu(self):
        total, idle = cpu_times()
        if total - self.last[0] < 10:
            self.last = total, idle
            time.sleep(0.2)
            total, idle = cpu_times()
        elapsed = max(1, total - self.last[0])
        busy = elapsed - (idle - self.last[1])
        self.last = total, idle
        return round(min(100, max(0, 100 * busy / elapsed)), 1)

    def telemetry(self):
        """Cached briefly so several clients do not multiply the work."""
        if time.monotonic() - self.cached[0] < 2 and self.cached[1]:
            return self.cached[1]
        memory = dict(
            re.findall(
                r"^(\w+):\s+(\d+)", Path("/proc/meminfo").read_text(), re.MULTILINE
            )
        )
        total = int(memory["MemTotal"])
        disk = os.statvfs("/")
        used = disk.f_blocks - disk.f_bfree
        ports = set()
        for line in self.lines("ss", "-Htuln"):
            port = line.split()[4].rsplit(":", 1)[-1]
            if port.isdigit() and int(port):
                ports.add(int(port))
        result = Telemetry(
            cpu_percent=self.cpu(),
            ram_percent=round(100 * (1 - int(memory["MemAvailable"]) / total), 1),
            disk_percent=round(100 * used / max(1, used + disk.f_bavail), 1),
            load=tuple(round(v, 2) for v in os.getloadavg()),
            failed_units=self.failed_units(),
            open_ports=sorted(ports),
        )
        self.cached = time.monotonic(), result
        return result

    def failed_units(self):
        rows = self.lines(
            "systemctl", "list-units", "--failed", "--plain", "--no-legend"
        )
        return [row.split()[0] for row in rows if row.strip()]

    def journal(self, unit, count=5):
        rows = self.lines(
            "journalctl", "-u", unit, "-n", str(count), "-o", "cat", "--no-pager"
        )
        return rows

    def describe(self, prompt):
        """Always give the host summary. Add logs only for a relevant failure."""
        telemetry = self.telemetry()
        failed = telemetry.failed_units
        named = [u for u in failed if u.rsplit(".", 1)[0].lower() in prompt.lower()]
        if not named and re.search(
            r"\b(fail|failed|failing|crash|wrong)", prompt, re.IGNORECASE
        ):
            named = failed
        logs = [(unit, self.journal(unit)) for unit in named[:2]]
        return render(telemetry.model_dump(), logs)
