"""Live host facts from /proc, systemd, ss, df and the journal. No remote calls."""

import os
import re
import time
from pathlib import Path

from daemon.context import clean, render
from daemon.schema import Telemetry
from guard.changes import Probe
from guard.policy import Block


UNIT = re.compile(r"[\w@.:\\-]+\.(?:service|timer|socket|mount|path)\b")
# Questions that look for a cause, and questions about a scarce resource.
TROUBLE = re.compile(
    r"\b(why|diagnos\w*|investigat\w*|cause|wrong|problem|fail\w*|crash\w*|error|"
    r"slow|stuck|hang\w*|cpu|load|busy|memory|ram|disk|space|full|inodes?|port)\b",
    re.IGNORECASE,
)


# The lines of a log that usually hold the reason.
REASON = re.compile(
    r"error|fail|denied|can(?:no|')t|unable|no such|not (?:found|set|allowed)|missing|"
    r"no space|in use|invalid|unknown|refused|timed? ?out|killed|fatal|exception",
    re.IGNORECASE,
)


def reasons(rows, limit=3):
    """The last lines that look like a reason, or else simply the last lines."""
    rows = [r for r in rows if re.search(r"\w", r)]
    return ([r for r in rows if REASON.search(r)] or rows)[-limit:]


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

    def named(self, prompt):
        """Units the question names in full, or failed units it names without a suffix."""
        words = set(re.findall(r"[\w@.:\\-]+", prompt.lower()))
        short = [
            u
            for u in self.telemetry().failed_units
            if u.rsplit(".", 1)[0].lower() in words
        ]
        return list(dict.fromkeys(UNIT.findall(prompt) + short))[:2]

    def unit_facts(self, unit):
        """How the unit ended, then its own last messages from that same run."""
        rows = self.lines(
            *("systemctl", "show", "-p"),
            "LoadState,ActiveState,Result,ExecMainCode,ExecMainStatus,InvocationID",
            *("--", unit),
        )
        facts = dict(r.split("=", 1) for r in rows if "=" in r)
        if facts.get("LoadState") == "not-found":
            return [f"{unit} does not exist on this system"]
        if facts.get("ActiveState") != "failed":
            return []
        text = f"{unit} failed with result {facts.get('Result', 'unknown')}"
        status = facts.get("ExecMainStatus", "0")
        if status != "0":
            # 1 means the program exited. 2 and 3 mean that a signal ended it.
            kind = "exit status" if facts.get("ExecMainCode") == "1" else "signal"
            text += f", {kind} {status}"
        run = facts.get("InvocationID")
        said = []
        # The program's own words first. systemd explains a program that never started.
        for field in ("_SYSTEMD_INVOCATION_ID", "INVOCATION_ID"):
            if run and not said:
                said = self.lines(
                    *("journalctl", f"{field}={run}"),
                    *("-n", "40", "-o", "cat", "--no-pager"),
                )
        return [text, *(f"{unit} logged: {clean(r, 300)}" for r in reasons(said))]

    def owner(self, alert):
        """Name the service behind a process that an alert mentions."""
        m = re.search(r"\(PID (\d+)\)", alert)
        try:
            group = Path(f"/proc/{m[1]}/cgroup").read_text() if m else ""
        except OSError:
            return ""
        found = re.search(r"/([^/\s]+\.(?:service|scope))\s*$", group)
        return f", part of {found[1]}" if found else ""

    def findings(self, prompt, incidents):
        """Facts for a troubleshooting question. Empty for ordinary questions."""
        units = self.named(prompt)
        if not units and not TROUBLE.search(prompt):
            return []
        facts = []
        for unit in units:
            facts += self.unit_facts(unit)
        for item in incidents:
            shared = item.unit in {"cpu", "memory"} or item.unit.startswith("disk ")
            if item.alert != "Unit failed" and (shared or item.unit in units):
                facts.append(f"Alert: {item.alert}{self.owner(item.alert)}")
        return [clean(f, 400) for f in dict.fromkeys(facts)][:12]
