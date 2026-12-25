"""Sustained resource problems, read from /proc and the mounted filesystems."""

import os
import time
from pathlib import Path

# (raise at, clear below, seconds it must last). The gap prevents flapping.
CPU = 90, 75, 60
PROCESS = 90, 60, 300
MEMORY = 90, 85, 30
DISK = 90, 85, 0

# Read-only images are always full and are not a problem.
FILESYSTEMS = {
    "ext2",
    "ext3",
    "ext4",
    "xfs",
    "btrfs",
    "f2fs",
    "vfat",
    "tmpfs",
    "overlay",
}
SKIP = (
    "/proc",
    "/sys",
    "/dev",
    "/run/credentials",
    "/var/lib/docker",
    "/var/lib/containers",
)


class Sustained:
    """Becomes active after a limit held long enough, clears below a lower one."""

    def __init__(self, high, low, seconds):
        self.high, self.low, self.seconds = high, low, seconds
        self.since = None
        self.active = False

    def update(self, value, now):
        if self.active:
            self.active = value >= self.low
            if not self.active:
                self.since = None
        elif value >= self.high:
            self.since = now if self.since is None else self.since
            self.active = now - self.since >= self.seconds
        else:
            self.since = None
        return self.active


def mounts(text):
    """One mount point per real filesystem, preferring the shortest path."""
    found = {}
    for line in text.splitlines():
        left, _, right = line.partition(" - ")
        fields, extra = left.split(), right.split()
        if len(fields) < 5 or len(extra) < 3 or extra[0] not in FILESYSTEMS:
            continue
        # The watcher's own sandbox is read-only, so ask the filesystem itself.
        if "ro" in extra[2].split(","):
            continue
        point = fields[4].replace("\\040", " ")
        if point.startswith(SKIP):
            continue
        if fields[2] not in found or len(point) < len(found[fields[2]]):
            found[fields[2]] = point
    return sorted(found.values())


class Resources:
    def __init__(self, proc="/proc", clock=time.monotonic, statvfs=None):
        self.proc = Path(proc)
        self.clock = clock
        self.statvfs = statvfs or os.statvfs
        self.states = {}
        self.cpu = None
        self.seen = {}
        self.when = None

    def state(self, key, limits):
        return self.states.setdefault(key, Sustained(*limits))

    def cpu_percent(self):
        line = (self.proc / "stat").read_text().split("\n", 1)[0]
        values = list(map(int, line.split()[1:9]))
        total, idle = sum(values), values[3] + values[4]
        before, self.cpu = self.cpu, (total, idle)
        if not before or total <= before[0]:
            return 0
        return 100 * (1 - (idle - before[1]) / (total - before[0]))

    def processes(self):
        """Yield pid, start time, name, CPU ticks and resident pages."""
        for folder in self.proc.iterdir():
            if folder.name.isdigit():
                try:
                    text = (folder / "stat").read_text(errors="replace")
                except OSError:
                    continue
                name = text[text.index("(") + 1 : text.rindex(")")]
                rest = text[text.rindex(")") + 2 :].split()
                yield (
                    int(folder.name),
                    rest[19],
                    name,
                    int(rest[11]) + int(rest[12]),
                    int(rest[21]),
                )

    def check(self):
        """Return {key: (subject, message)} for every active problem."""
        now = self.clock()
        elapsed = now - self.when if self.when is not None else 0
        self.when = now
        found = {}
        tick = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        busiest, largest, current = (0, ""), (0, ""), {}
        for pid, start, name, ticks, pages in self.processes():
            key = f"process {pid} {start}"
            current[key] = ticks
            largest = max(largest, (pages, f"{name} (PID {pid})"))
            if not elapsed or key not in self.seen:
                continue
            percent = 100 * (ticks - self.seen[key]) / tick / elapsed
            busiest = max(busiest, (percent, f"{name} (PID {pid})"))
            if self.state(key, PROCESS).update(percent, now):
                found[key] = (
                    "cpu",
                    (
                        f"{name} (PID {pid}) has kept a full CPU core busy for "
                        f"{PROCESS[2] // 60} minutes"
                    ),
                )
        self.seen = current
        for key in [
            k for k in self.states if k.startswith("process ") and k not in current
        ]:
            del self.states[key]

        if self.state("cpu", CPU).update(self.cpu_percent(), now):
            who = f". Busiest process: {busiest[1]}" if busiest[1] else ""
            found["cpu"] = "cpu", f"CPU use has stayed above {CPU[0]}%{who}"

        rows = (self.proc / "meminfo").read_text().splitlines()
        memory = {r.split(":")[0]: int(r.split()[1]) for r in rows if ":" in r}
        used = 100 * (1 - memory["MemAvailable"] / memory["MemTotal"])
        if self.state("memory", MEMORY).update(used, now):
            found["memory"] = (
                "memory",
                (
                    f"Less than {100 - MEMORY[0]}% of memory is free. "
                    f"Largest process: {largest[1]}"
                ),
            )

        for point in mounts((self.proc / "self/mountinfo").read_text()):
            try:
                s = self.statvfs(point)
            except OSError:
                continue
            space = s.f_blocks - s.f_bfree
            # Reserved blocks count as used, as df does.
            size = space + s.f_bavail
            if size and self.state("disk " + point, DISK).update(
                100 * space / size, now
            ):
                found["disk " + point] = (
                    "disk " + point,
                    f"{point} is over {DISK[0]}% full",
                )
            if s.f_files:
                files = 100 * (1 - s.f_ffree / s.f_files)
                if self.state("inodes " + point, DISK).update(files, now):
                    found["inodes " + point] = (
                        "disk " + point,
                        f"{point} has used over {DISK[0]}% of its inodes",
                    )
        return found
