"""Watcher rules with made-up hosts. Runs on every system."""

import json
from types import SimpleNamespace

from daemon import resources
from daemon.ports import EXPIRY, Conflicts, port_in
from daemon.resources import Resources, Sustained, mounts
from daemon.watchd import LIMIT, Watcher

MOUNTS = """\
22 1 8:1 / / ro,relatime shared:1 - ext4 /dev/sda1 rw,errors=remount-ro
23 22 8:1 /tmp/x /tmp ro,relatime - ext4 /dev/sda1 rw
24 22 0:30 / /tmp/data\\040disk rw - tmpfs tmpfs rw,size=1000k
25 22 7:0 / /snap/core ro - squashfs /dev/loop0 ro
26 22 11:0 / /run/live/medium ro - iso9660 /dev/sr0 ro
27 22 8:2 / /archive ro - ext4 /dev/sdb1 ro
28 22 0:4 / /proc rw - proc proc rw
29 22 0:50 / /var/lib/docker/overlay2/a/merged rw - overlay overlay rw
"""


class Host:
    """A fake /proc whose clock and counters the test controls."""

    def __init__(self, root):
        self.root = root
        self.now = 0.0
        self.busy = self.idle = 0
        self.free = 800
        self.used = {}
        self.procs = {}
        (root / "self").mkdir()
        (root / "self/mountinfo").write_text(MOUNTS)
        self.watch = Resources(root, lambda: self.now, self.statvfs)
        self.write()

    def statvfs(self, point):
        used, files = self.used.get(point, (10, 10))
        return SimpleNamespace(
            f_blocks=100,
            f_bfree=100 - used,
            f_bavail=100 - used,
            f_files=100,
            f_ffree=100 - files,
        )

    def write(self):
        (self.root / "stat").write_text(f"cpu {self.busy} 0 0 {self.idle} 0 0 0 0\n")
        (self.root / "meminfo").write_text(
            f"MemTotal: 1000 kB\nMemAvailable: {self.free} kB\n"
        )
        for pid, (name, ticks) in self.procs.items():
            folder = self.root / str(pid)
            folder.mkdir(exist_ok=True)
            fields = ["S", *["0"] * 10, str(ticks), *["0"] * 7, "77", "0", "500", "0"]
            (folder / "stat").write_text(f"{pid} ({name}) " + " ".join(fields))

    def step(self, seconds=5, cpu=10, core=None):
        """Advance time with the given total CPU use and per-process core use."""
        self.now += seconds
        self.busy += cpu
        self.idle += 100 - cpu
        for pid, percent in (core or {}).items():
            name, ticks = self.procs[pid]
            self.procs[pid] = name, ticks + int(percent * seconds)
        self.write()
        return self.watch.check()


def test_sustained():
    s = Sustained(90, 75, 60)
    assert not s.update(95, 0) and not s.update(95, 59)
    assert s.update(95, 60) and s.update(80, 65)
    assert not s.update(70, 70) and not s.update(95, 75)


def test_mounts():
    assert mounts(MOUNTS) == ["/", "/tmp/data disk"]


def test_cpu(tmp_path, monkeypatch):
    monkeypatch.setattr(resources.os, "sysconf", lambda _: 100, raising=False)
    host = Host(tmp_path)
    host.procs = {50: ("a (b) c", 0), 51: ("calm", 0)}
    host.step()
    assert host.step(cpu=99, core={50: 100}) == {}
    # A short spike is not reported.
    host.step(cpu=10)
    for _ in range(12):
        assert "cpu" not in host.step(cpu=99, core={50: 100})
    found = host.step(cpu=99, core={50: 100})
    assert found["cpu"] == (
        "cpu",
        "CPU use has stayed above 90%. Busiest process: a (b) c (PID 50)",
    )
    assert "cpu" in host.step(cpu=80, core={50: 100})
    assert "cpu" not in host.step(cpu=20)


def test_runaway_process(tmp_path, monkeypatch):
    monkeypatch.setattr(resources.os, "sysconf", lambda _: 100, raising=False)
    host = Host(tmp_path)
    host.procs = {50: ("spin", 0)}
    host.step()
    results = [host.step(cpu=15, core={50: 100}) for _ in range(62)]
    first = next(i for i, r in enumerate(results) if r)
    assert first == 60
    assert "spin (PID 50)" in results[-1]["process 50 77"][1]
    (tmp_path / "50/stat").unlink()
    host.procs = {}
    assert host.step() == {}
    assert not any(k.startswith("process") for k in host.watch.states)


def test_memory_and_disk(tmp_path):
    host = Host(tmp_path)
    host.free = 50
    assert host.step() == {}
    for _ in range(6):
        found = host.step()
    assert found["memory"][1].startswith("Less than 10% of memory is free")
    host.free = 500
    host.used = {"/": (95, 10), "/tmp/data disk": (10, 99)}
    found = host.step()
    assert found == {
        "disk /": ("disk /", "/ is over 90% full"),
        "inodes /tmp/data disk": (
            "disk /tmp/data disk",
            "/tmp/data disk has used over 90% of its inodes",
        ),
    }
    host.used = {"/": (87, 10)}
    assert list(host.step()) == ["disk /"]
    host.used = {}
    assert host.step() == {}


def test_port_in():
    for text, port in [
        ("bind() to 0.0.0.0:80 failed (98: Address already in use)", 80),
        ("listen tcp :8080: bind: address already in use", 8080),
        ("Error: listen EADDRINUSE: address already in use :::3000", 3000),
        ("listen tcp [::]:443: bind: address already in use", 443),
        ("could not bind port 5432: Address already in use", 5432),
        ("OSError: [Errno 98] Address already in use", None),
        ("12:30:45 bind failed: Address already in use", None),
    ]:
        assert port_in(text) == port, text


class Services:
    """Answers journalctl, ss and systemctl."""

    def __init__(self):
        self.rows = []
        self.states = {}
        self.failed = ""
        self.sockets = "LISTEN 0 5 *:80 *:* ino:1 cgroup:/system.slice/apache2.service"

    def add(self, unit, message, number):
        row = {
            "__CURSOR": str(number),
            "__REALTIME_TIMESTAMP": "1700000000000000",
            "MESSAGE": message,
            "_SYSTEMD_UNIT": unit,
        }
        self.rows.append(json.dumps(row))

    def run(self, *args):
        text = ""
        if args[0] == "journalctl":
            text, self.rows = "\n".join(self.rows), []
        elif args[0] == "ss":
            text = self.sockets if args[1] == "-ltnH" else ""
        elif args[0] == "systemctl":
            text = self.states.get(args[-1], "failed")
        return SimpleNamespace(stdout=text, returncode=0)

    def output(self, *args):
        return self.failed if args[0] == "systemctl" else ""


def test_conflict_until_resolved():
    probe = Services()
    now = [0.0]
    ports = Conflicts(probe, lambda: now[0])
    message = "bind() to 0.0.0.0:80 failed (98: Address already in use)"
    probe.add("web.service", message, 1)
    probe.add("web.service", message, 2)
    expected = {
        "port web.service 80": (
            "web.service",
            "Port 80 is already in use by apache2.service",
        )
    }
    assert ports.check() == expected and ports.cursor == "2"
    assert ports.check() == expected
    probe.states["web.service"] = "active"
    assert ports.check() == {}
    probe.add("run.scope", "Address already in use", 3)
    assert list(ports.check().values()) == [("run.scope", "Its port is already in use")]
    now[0] = EXPIRY + 1
    assert ports.check() == {}


def test_watcher_keeps_current_problems():
    probe = Services()
    probe.failed = "web.service loaded failed failed Web\n"
    quiet = SimpleNamespace(check=dict)
    full = SimpleNamespace(check=lambda: {"disk /": ("disk /", "/ is over 90% full")})
    watcher = Watcher(probe, full, quiet)
    first = watcher.poll()
    assert {i.unit for i in first} == {"web.service", "disk /"}
    assert [i.id for i in watcher.poll()] == [i.id for i in first]
    lines = []
    for n in range(LIMIT + 20):
        probe.add("app.service", f"critical {n}", n)
    lines, probe.rows = probe.rows, []
    probe.output = lambda *a: probe.failed if a[0] == "systemctl" else "\n".join(lines)
    items = watcher.poll()
    assert len(items) == LIMIT and {"web.service", "disk /"} <= {i.unit for i in items}
    watcher.resources = quiet
    probe.failed = ""
    assert {i.unit for i in watcher.poll()} == {"app.service"}
