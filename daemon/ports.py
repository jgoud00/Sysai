"""Port conflicts: a service could not start because its port was taken."""

import json
import re
import time

PATTERN = "address already in use|EADDRINUSE"
# Forget a conflict that has not come back for this long.
EXPIRY = 600


def port_in(message):
    """Find the port next to an address or the word port."""
    for pattern in (
        r"\bport[ =:]+(\d{1,5})\b",
        r"(?:\d+\.\d+\.\d+\.\d+|\]|\*|localhost|::):(\d{1,5})\b",
        r"(?<![\d:]):(\d{2,5})\b",
    ):
        m = re.search(pattern, message, re.IGNORECASE)
        if m and 0 < int(m[1]) < 65536:
            return int(m[1])
    return None


def owner(probe, port):
    """The kernel reports the service behind a socket without extra rights."""
    for option in ("-ltnH", "-lunH"):
        result = probe.run("ss", option, "--cgroup", f"sport = :{port}")
        m = re.search(r"cgroup:\S*?/([^/\s]+\.(?:service|scope|socket))", result.stdout)
        if m:
            return m[1]
        if result.stdout.strip():
            return "another program"
    return None


class Conflicts:
    def __init__(self, probe, clock=time.monotonic):
        self.probe = probe
        self.clock = clock
        self.cursor = None
        self.found = {}

    def entries(self):
        where = (
            ["--after-cursor", self.cursor] if self.cursor else ["--since", "-10min"]
        )
        # Exit status 1 only means that nothing matched. "+50" reads the oldest matches
        # first. A plain "50" with -g and --after-cursor finds nothing in systemd 257.
        result = self.probe.run(
            *("journalctl", "-g", PATTERN, "--case-sensitive=no", "-n", "+50"),
            *("-o", "json", "--no-pager", *where),
        )
        for line in result.stdout.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            self.cursor = row.get("__CURSOR", self.cursor)
            message = row.get("MESSAGE")
            unit = row.get("_SYSTEMD_UNIT") or row.get("SYSLOG_IDENTIFIER")
            if isinstance(message, str) and unit:
                yield str(unit), message

    def active(self, unit):
        result = self.probe.run("systemctl", "is-active", "--", unit)
        return result.stdout.strip() == "active"

    def check(self):
        """Return {key: (subject, message)} for every current conflict."""
        now = self.clock()
        for unit, message in self.entries():
            port = port_in(message)
            key = f"port {unit} {port}"
            if key in self.found:
                self.found[key][0] = now
                continue
            holder = owner(self.probe, port) if port else None
            text = (
                f"Port {port} is already in use"
                if port
                else "Its port is already in use"
            )
            if holder and holder != unit:
                text += f" by {holder}"
            self.found[key] = [now, unit, text]
        for key, (seen, unit, _) in list(self.found.items()):
            if now - seen > EXPIRY or (unit.endswith(".service") and self.active(unit)):
                del self.found[key]
        return {key: (unit, text) for key, (_, unit, text) in self.found.items()}
