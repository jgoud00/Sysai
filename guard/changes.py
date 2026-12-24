"""Plan reversible changes. Undo commands come from live state, never the model."""

import os
import re
import shlex
import stat
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

from daemon.schema import Risk
from guard.policy import Block, base, options, parse, read_only, substitution

ENV = {
    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
    "LC_ALL": "C.UTF-8",
    "SYSTEMD_PAGER": "cat",
    "PAGER": "cat",
    "DEBIAN_FRONTEND": "noninteractive",
}
PROTECTED = (
    "/boot /dev /proc /sys /usr /bin /sbin /lib /lib32 /lib64 /libx32 /run /root "
    "/etc/shadow /etc/shadow- /etc/gshadow /etc/gshadow- /etc/passwd /etc/group "
    "/etc/sudoers /etc/sudoers.d /etc/pam.d /etc/security /etc/fstab /etc/ssl/private "
    "/etc/ld.so.preload /etc/sysai /var/lib/dpkg /var/lib/apt /var/lib/sysai "
    "/var/lib/systemd /var/log/journal"
).split()
ADMIN_GROUPS = set(
    "root sudo wheel adm disk shadow kmem docker lxd incus-admin libvirt kvm "
    "sysai systemd-journal".split()
)
UNIT = re.compile(r"[a-zA-Z0-9][\w@.:-]*")
PACKAGE = re.compile(r"[a-z0-9][a-z0-9.+-]*[a-z0-9]")
NAME = re.compile(r"[a-z_][a-z0-9_-]*")


@dataclass(frozen=True)
class Caller:
    uid: int
    gid: int
    name: str
    home: str


@dataclass(frozen=True)
class Plan:
    risk: Risk
    script: str
    as_root: bool = False
    undo: str = "NONE"
    # Live facts the undo depends on. Approval replans and compares all fields.
    state: dict = field(default_factory=dict)
    # Paths fingerprinted after the change. A different one later stops the undo.
    watch: tuple = ()
    content: bool = False


def fingerprint(path, content=False):
    try:
        s = os.lstat(path)
    except FileNotFoundError:
        return None
    facts = [s.st_ino, s.st_mode, s.st_uid, s.st_gid]
    return facts + [s.st_size, s.st_mtime_ns] if content else facts


class Probe:
    """Read-only questions about the running system."""

    def run(self, *args):
        try:
            return subprocess.run(
                args,
                env=ENV,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Block(f"Could not inspect the system with {args[0]}") from e

    def output(self, *args):
        result = self.run(*args)
        if result.returncode:
            raise Block(f"{args[0]} could not report the current state")
        return result.stdout

    def unit(self, name):
        text = self.output(
            "systemctl", "show", "-p", "LoadState,ActiveState,UnitFileState", "--", name
        )
        return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)

    def package(self, name):
        result = self.run("dpkg-query", "-W", "-f=${db:Status-Status}", name)
        return result.stdout.strip() if result.returncode == 0 else "not-installed"

    def simulate(self, *args):
        """Return package names by planned action."""
        found = {"Inst": [], "Remv": [], "Purg": [], "Upgrade": []}
        for line in self.output("apt-get", "-s", *args).splitlines():
            m = re.match(r"(Inst|Remv|Purg) (\S+)( \[)?", line)
            if m:
                upgrade = m[1] == "Inst" and m[3]
                found["Upgrade" if upgrade else m[1]].append(m[2].split(":")[0])
        return found

    def process(self, pid):
        try:
            text = Path(f"/proc/{pid}/stat").read_text()
            owner = os.stat(f"/proc/{pid}").st_uid
        except OSError as e:
            raise Block(f"No process {pid}") from e
        rest = text.rsplit(")", 1)[1].split()
        return {
            "state": rest[0],
            "ppid": int(rest[1]),
            "nice": int(rest[16]),
            "start": rest[19],
            "uid": owner,
        }

    def account(self, user):
        import grp
        import pwd

        try:
            entry = pwd.getpwnam(user)
        except KeyError as e:
            raise Block(f"No user {user}") from e
        return [g.gr_name for g in grp.getgrall() if user in g.gr_mem] + [
            grp.getgrgid(entry.pw_gid).gr_name
        ]

    def group(self, name):
        import grp

        try:
            grp.getgrnam(name)
        except KeyError as e:
            raise Block(f"No group {name}") from e

    def owner(self, info):
        import grp
        import pwd

        def name(lookup, number):
            try:
                return lookup(number)[0]
            except KeyError:
                return str(number)

        return name(pwd.getpwuid, info.st_uid) + ":" + name(grp.getgrgid, info.st_gid)


def under(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


class Planner:
    def __init__(self, caller, probe=None, snapshot="", etc="/etc"):
        self.caller = caller
        self.probe = probe or Probe()
        self.snapshot = snapshot
        self.etc = etc

    def path(self, word):
        """Resolve links in the parent so protected locations cannot be aliased."""
        if word.startswith("-"):
            raise Block("Paths cannot start with a dash")
        if word.startswith("~"):
            raise Block("Write the full path instead of ~")
        full = os.path.normpath(os.path.join(self.caller.home, word))
        parent = os.path.realpath(os.path.dirname(full))
        if not os.path.isdir(parent):
            raise Block(f"Parent directory of {word} does not exist")
        full = os.path.join(parent, os.path.basename(full))
        if full.count("/") < 2 or full == os.path.realpath(self.caller.home):
            raise Block("Top-level directories are protected")
        for root in PROTECTED:
            if under(full, root) or under(root, full):
                raise Block(f"{full} is protected")
        return full

    def personal(self, *paths):
        """Personal and temporary files are changed as the caller, never as root."""
        roots = (os.path.realpath(self.caller.home), "/tmp", "/var/tmp")
        if all(any(under(p, r) for r in roots) for p in paths):
            return True
        self.trusted(*paths)
        return False

    def trusted(self, *paths):
        if self.caller.uid == 0:
            return
        for path in paths:
            parent = os.path.dirname(path)
            while True:
                s = os.stat(parent)
                if s.st_uid != 0 or s.st_mode & 0o022:
                    raise Block(f"{parent} is writable by other users")
                if parent == "/":
                    break
                parent = os.path.dirname(parent)

    def absent(self, path):
        if os.path.lexists(path):
            raise Block(f"{path} already exists")

    def existing(self, path, kinds):
        try:
            s = os.lstat(path)
        except FileNotFoundError as e:
            raise Block(f"{path} does not exist") from e
        if not any(kind(s.st_mode) for kind in kinds):
            raise Block(f"{path} has an unsupported file type")
        return s

    def mkdir(self, args):
        (word,) = need(options(args, short="p", long="parents"), 1)
        path = self.path(word)
        self.absent(path)
        return Plan(
            Risk.MUTATING,
            join("mkdir", path),
            not self.personal(path),
            join("rmdir", path),
            watch=(path,),
        )

    def touch(self, args):
        (word,) = need(options(args), 1)
        path = self.path(word)
        self.absent(path)
        return Plan(
            Risk.MUTATING,
            join("touch", path),
            not self.personal(path),
            join("rm", path),
            watch=(path,),
            content=True,
        )

    def cp(self, args):
        words = need(options(args, short="ap", long="archive"), 2)
        source, target = map(self.path, words)
        info = self.existing(source, [stat.S_ISREG])
        self.absent(target)
        return Plan(
            Risk.MUTATING,
            join("cp", *[a for a in args if a.startswith("-")], source, target),
            not self.personal(source, target),
            join("rm", target),
            state={"source": [info.st_ino, info.st_size, info.st_mtime_ns]},
            watch=(target,),
            content=True,
        )

    def mv(self, args):
        source, target = map(self.path, need(options(args, short="n"), 2))
        info = self.existing(source, [stat.S_ISREG, stat.S_ISDIR])
        self.absent(target)
        return Plan(
            Risk.MUTATING,
            join("mv", "-n", source, target),
            not self.personal(source, target),
            join("mv", "-n", target, source),
            state={"source": info.st_ino},
            watch=(target, source),
        )

    def chmod(self, args):
        mode, word = need(args, 2)
        if not re.fullmatch(r"0?[0-7]{3}|[ugoa]*[+=-][rwx]+", mode):
            raise Block("Only plain permission modes are supported")
        path = self.path(word)
        info = self.existing(path, [stat.S_ISREG, stat.S_ISDIR])
        old = stat.S_IMODE(info.st_mode)
        if old & 0o7000:
            raise Block("Special permission bits are protected")
        return Plan(
            Risk.MUTATING,
            join("chmod", mode, path),
            not self.personal(path),
            join("chmod", f"{old:04o}", path),
            state={"inode": info.st_ino, "mode": old},
            watch=(path,),
        )

    def chown(self, args):
        owner, word = need(args, 2)
        if not re.fullmatch(r"[a-z_][a-z0-9_-]*(:[a-z_][a-z0-9_-]*)?", owner):
            raise Block("Use a user name or user:group")
        path = self.path(word)
        info = self.existing(path, [stat.S_ISREG, stat.S_ISDIR])
        if info.st_mode & 0o7000:
            raise Block("Special permission bits are protected")
        self.trusted(path)
        old = self.probe.owner(info)
        return Plan(
            Risk.MUTATING,
            join("chown", owner, path),
            True,
            join("chown", old, path),
            state={"inode": info.st_ino, "owner": old},
            watch=(path,),
        )

    def systemctl(self, args):
        verb, unit = need(args, 2)
        if verb not in {"start", "stop", "restart", "enable", "disable"}:
            raise Block(f"systemctl {verb} is not supported")
        if not UNIT.fullmatch(unit) or re.match(
            r"(sysai|systemd-|dbus|init\b|user@|getty)", unit
        ):
            raise Block(f"{unit} is protected")
        if "." in unit and unit.rsplit(".", 1)[1] in {
            "target",
            "mount",
            "automount",
            "swap",
            "slice",
            "scope",
            "device",
            "path",
        }:
            raise Block("Only services, timers and sockets are supported")
        state = self.probe.unit(unit)
        if state.get("LoadState") != "loaded":
            raise Block(f"{unit} is not installed")
        active, enabled = state.get("ActiveState"), state.get("UnitFileState")
        undo = {
            ("start", "inactive"): "stop",
            ("start", "failed"): "stop",
            ("restart", "inactive"): "stop",
            ("restart", "failed"): "stop",
            ("restart", "active"): "start",
            ("stop", "active"): "start",
        }.get((verb, active)) or {
            ("enable", "disabled"): "disable",
            ("disable", "enabled"): "enable",
        }.get((verb, enabled))
        if not undo:
            raise Block(f"Cannot {verb} {unit} from state {active}, {enabled}")
        return Plan(
            Risk.MUTATING,
            join("systemctl", verb, unit),
            True,
            join("systemctl", undo, unit),
            state=state,
        )

    def apt(self, args):
        operands = options(args, short="yq", long="yes")
        if operands[:1] != ["install"] or len(operands) < 2:
            raise Block("Only package installation is reversible")
        names = operands[1:]
        if not all(PACKAGE.fullmatch(n) for n in names):
            raise Block("Unsupported package name")
        plan = self.probe.simulate("install", *names)
        new = sorted(plan["Inst"])
        if not set(names) <= set(new) or plan["Upgrade"]:
            raise Block("Packages are installed already or need upgrades")
        if plan["Remv"] or plan["Purg"]:
            raise Block("Installation would remove packages")
        if any(self.probe.package(n) != "not-installed" for n in new):
            raise Block("A package has leftover configuration")
        return Plan(
            Risk.MUTATING,
            join("apt-get", "install", "-y", *names),
            True,
            join("apt-get", "purge", "-y", *new),
            state={"packages": new},
        )

    def apt_mark(self, args):
        verb, name = need(args, 2)
        if verb not in {"hold", "unhold"} or not PACKAGE.fullmatch(name):
            raise Block("Only hold and unhold are supported")
        if self.probe.package(name) != "installed":
            raise Block(f"{name} is not installed")
        held = name in self.probe.output("apt-mark", "showhold").split()
        if held == (verb == "hold"):
            raise Block(f"{name} is already in that state")
        undo = "unhold" if verb == "hold" else "hold"
        return Plan(
            Risk.MUTATING,
            join("apt-mark", verb, name),
            True,
            join("apt-mark", undo, name),
        )

    def usermod(self, args):
        flag, group, user = need(args, 3)
        if flag not in {"-aG", "-Ga"} or not (
            NAME.fullmatch(group) and NAME.fullmatch(user)
        ):
            raise Block("Only adding one supplementary group is supported")
        if group in ADMIN_GROUPS:
            raise Block(f"Group {group} grants administrator access")
        self.probe.group(group)
        if group in self.probe.account(user):
            raise Block(f"{user} is already in {group}")
        return Plan(
            Risk.MUTATING,
            join("usermod", "-aG", group, user),
            True,
            join("gpasswd", "-d", user, group),
        )

    def target(self, word):
        if not re.fullmatch(r"[1-9]\d{0,9}", word):
            raise Block("Use one numeric process ID")
        pid = int(word)
        info = self.probe.process(pid)
        # Kernel threads are children of PID 2.
        if pid in {1, 2, os.getpid(), os.getppid()} or info["ppid"] == 2:
            raise Block(f"Process {pid} is protected")
        return pid, info

    def kill(self, args):
        signal, word = need(args, 2)
        undo = {"-STOP": "-CONT", "-CONT": "-STOP"}.get(signal.replace("SIG", ""))
        if not undo:
            raise Block("Only STOP and CONT signals are reversible")
        pid, info = self.target(word)
        if (info["state"] == "T") != (undo == "-STOP"):
            raise Block(f"Process {pid} is already in that state")
        return Plan(
            Risk.MUTATING,
            join("kill", signal, pid),
            info["uid"] != self.caller.uid,
            join("kill", undo, pid),
            state={"pid": pid, "start": info["start"]},
        )

    def renice(self, args):
        m = re.fullmatch(r"(?:-n )?(-?\d{1,2}) -p (\d+)", " ".join(args))
        if not m or not -20 <= int(m[1]) <= 19:
            raise Block("Use renice -n PRIORITY -p PID")
        pid, info = self.target(m[2])
        return Plan(
            Risk.MUTATING,
            join("renice", "-n", m[1], "-p", pid),
            True,
            join("renice", "-n", info["nice"], "-p", pid),
            state={"pid": pid, "start": info["start"]},
        )

    def sed(self, args):
        flag, script, word = need(args, 3)
        if flag != "-i" or not substitution(script, "gI0123456789"):
            raise Block("Only one in-place substitution is supported")
        path = self.path(word)
        if not under(path, os.path.realpath(self.etc)) or not self.snapshot:
            raise Block("In-place edits are limited to /etc")
        info = self.existing(path, [stat.S_ISREG])
        self.trusted(path)
        saved = os.path.join(
            self.snapshot, "etc", os.path.relpath(path, os.path.realpath(self.etc))
        )
        return Plan(
            Risk.MUTATING,
            join("sed", "-i", script, path),
            True,
            join("cp", "-a", saved, path),
            state={"file": [info.st_ino, info.st_size, info.st_mtime_ns]},
            watch=(path,),
            content=True,
        )

    def iptables(self, args):
        tool = "iptables"
        text = " ".join(args)
        if not re.fullmatch(
            r"-A (INPUT|OUTPUT|FORWARD)( -(i|o|p|s|d) [\w./:]+| --[ds]port \d+(:\d+)?)*"
            r" -j (ACCEPT|DROP|REJECT|LOG)",
            text,
        ):
            raise Block("Only simple appended firewall rules are supported")
        if self.probe.run(tool, "-C", *args[1:]).returncode == 0:
            raise Block("The firewall rule already exists")
        return Plan(
            Risk.MUTATING,
            join(tool, *args),
            True,
            join(tool, "-D", *args[1:]),
        )

    def ufw(self, args):
        text = " ".join(args)
        if not re.fullmatch(
            r"(allow|deny|reject|limit)( (in|out))?( on [\w.-]+)?( from [\w./:]+)?"
            r"( to [\w./:]+)?( port \d+(:\d+)?)?( proto (tcp|udp))?( \d+(/(tcp|udp))?)?",
            text,
        ) or not re.search(r"\d", text):
            raise Block("Only simple ufw rules are supported")
        if f"ufw {text}" in self.probe.output("ufw", "show", "added").splitlines():
            raise Block("The firewall rule already exists")
        return Plan(
            Risk.MUTATING,
            join("ufw", *args),
            True,
            join("ufw", "delete", *args),
        )

    def plan(self, text):
        """Return a plan or raise Block with a reason to show the operator."""
        try:
            script, as_root = read_only(text, self.caller.name)
            return Plan(Risk.READ_ONLY, script, as_root)
        except Block as e:
            reason = e
        stages, simple = parse(text)
        words, _, globs, _ = stages[0]
        if words[0] == "sudo":
            words = words[1:]
        if not words or base(words[0]) not in CHANGES:
            raise reason
        if not simple or globs:
            raise Block("Changes must be one plain command without wildcards")
        try:
            return CHANGES[base(words[0])](self, words[1:])
        except OSError as e:
            raise Block(f"Could not inspect the target: {e.strerror}") from e

    def undo_ready(self, plan, after):
        """Refuse an undo that would discard work done after the change."""
        for path, old in after.items():
            if fingerprint(path, plan["content"]) != old:
                raise Block(f"{path} changed after this action. Undo it by hand")
        state = plan["state"]
        if "pid" in state and (
            self.probe.process(state["pid"])["start"] != state["start"]
        ):
            raise Block("The process has been replaced")
        if "packages" in state:
            going = self.probe.simulate("purge", *state["packages"])
            if set(going["Remv"] + going["Purg"]) - set(state["packages"]):
                raise Block("Other packages now depend on this installation")


def need(args, count):
    if len(args) != count:
        raise Block("Unexpected number of arguments")
    return args


def join(*words):
    return shlex.join(map(str, words))


def record(plan):
    return asdict(plan) | {"risk": plan.risk.value}


CHANGES = {
    "mkdir": Planner.mkdir,
    "touch": Planner.touch,
    "cp": Planner.cp,
    "mv": Planner.mv,
    "chmod": Planner.chmod,
    "chown": Planner.chown,
    "systemctl": Planner.systemctl,
    "apt": Planner.apt,
    "apt-get": Planner.apt,
    "apt-mark": Planner.apt_mark,
    "usermod": Planner.usermod,
    "kill": Planner.kill,
    "renice": Planner.renice,
    "sed": Planner.sed,
    "iptables": Planner.iptables,
    "ufw": Planner.ufw,
}
