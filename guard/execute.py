"""Snapshots, isolated execution and rollback. The only module that runs commands."""

import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

from daemon.schema import RollbackRecord
from guard.changes import ENV, fingerprint, record
from guard.policy import Block

OUTPUT_LIMIT = 16384
KEEP = 50


def manifest(root):
    """Describe every entry below root without following links."""
    result = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(folder, name)
            try:
                s = os.lstat(path)
                facts = [s.st_mode, s.st_uid, s.st_gid]
                if stat.S_ISREG(s.st_mode):
                    with open(path, "rb") as f:
                        facts.append(hashlib.file_digest(f, "sha256").hexdigest())
                elif stat.S_ISLNK(s.st_mode):
                    facts.append(os.readlink(path))
            except FileNotFoundError:
                continue
            result[os.path.relpath(path, root)] = facts
    return result


def clean(data):
    text = data.decode("utf8", "replace")
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text).replace("\r\n", "\n")
    return "".join(c if c.isprintable() or c in "\n\t" else "?" for c in text)


def execute(script, caller, as_root, work, timeout):
    """Run the exact approved bytes from a private file, as the caller or as root."""
    if as_root and os.geteuid() != 0:
        raise Block("The daemon needs root for this command")
    if not as_root and os.geteuid() not in (0, caller.uid):
        raise Block("The daemon cannot act for this user")
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=work))
    try:
        folder.chmod(0o711)
        empty = folder / "cwd"
        empty.mkdir(mode=0o755)
        path = folder / "command.sh"
        path.write_text(script + "\n", encoding="ascii")
        path.chmod(0o500)
        identity = {}
        prefix = []
        if not as_root:
            prefix = ["setpriv", "--no-new-privs"]
            if os.geteuid() == 0 and caller.uid != 0:
                os.chown(path, caller.uid, caller.gid)
                identity = {
                    "user": caller.uid,
                    "group": caller.gid,
                    "extra_groups": os.getgrouplist(caller.name, caller.gid),
                }
        home = caller.home if os.path.isdir(caller.home) else "/"
        proc = subprocess.Popen(
            [*prefix, "/bin/bash", "--noprofile", "--norc", str(path)],
            cwd=empty if as_root else home,
            env=ENV | {"HOME": "/root" if as_root else home},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            umask=0o022,
            **identity,
        )
        kept = bytearray()
        cut = threading.Event()

        def drain():
            while chunk := proc.stdout.read1(65536):
                space = OUTPUT_LIMIT - len(kept)
                kept.extend(chunk[:space])
                if len(chunk) > space:
                    cut.set()

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        note = ""
        try:
            code = proc.wait(timeout)
        except subprocess.TimeoutExpired:
            note = f"\n[stopped after {timeout} seconds]"
            code = None
        # Also ends helpers left behind in the same session.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        if code is None:
            code = proc.wait()
        reader.join(5)
        if cut.is_set():
            note = "\n[output truncated]" + note
        if code:
            note += f"\n[exit status {code}]"
        return code, (clean(bytes(kept)).rstrip() + note).strip()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class Store:
    """One directory per change: a copy of /etc, unit states and the plan."""

    def __init__(self, root="/var/lib/sysai/snapshots", etc="/etc", probe=None):
        self.root = Path(root)
        self.etc = Path(etc)
        self.probe = probe
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        for partial in self.root.glob("*.partial"):
            shutil.rmtree(partial)

    def folder(self, id):
        if not re.fullmatch(r"[0-9a-f]{32}", id):
            raise KeyError(id)
        return self.root / id

    def write(self, folder, data):
        temp = folder / "record.tmp"
        with temp.open("w", encoding="utf8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(folder / "record.json")

    def load(self, id):
        try:
            return json.loads((self.folder(id) / "record.json").read_text("utf8"))
        except FileNotFoundError as e:
            raise KeyError(id) from e

    def save(self, id, data):
        self.write(self.folder(id), data)

    def all(self):
        """Newest first."""
        found = []
        for path in self.root.glob("*/record.json"):
            try:
                found.append(json.loads(path.read_text("utf8")))
            except ValueError:
                continue
        return sorted(found, key=lambda r: r["timestamp"], reverse=True)

    def snapshot(self, id, plan, caller):
        """Both copies exist and are on disk before the caller may continue."""
        final = self.folder(id)
        partial = final.with_name(id + ".partial")
        try:
            partial.mkdir(mode=0o700)
            subprocess.run(
                [
                    "cp",
                    "-a",
                    "--reflink=auto",
                    "--",
                    str(self.etc),
                    str(partial / "etc"),
                ],
                check=True,
                capture_output=True,
                timeout=120,
            )
            units = [
                self.probe.output(
                    "systemctl", command, "--all", "--plain", "--no-legend"
                )
                for command in ("list-units", "list-unit-files")
            ]
            (partial / "units.json").write_text(json.dumps(units), encoding="utf8")
            data = {
                "id": id,
                "timestamp": datetime.now(UTC).isoformat(),
                "uid": caller.uid,
                "restored": False,
                "plan": record(plan),
                "before": manifest(partial / "etc"),
                "changed": {},
                "after": {},
            }
            self.write(partial, data)
            subprocess.run(["sync", "-f", str(partial)], check=True, timeout=120)
            partial.replace(final)
        except (OSError, subprocess.SubprocessError, Block) as e:
            shutil.rmtree(partial, ignore_errors=True)
            raise Block("Snapshot failed, so nothing was changed") from e
        self.prune()
        return data

    def prune(self):
        for old in self.all()[KEEP:]:
            shutil.rmtree(self.folder(old["id"]))

    def finish(self, data):
        """Record what the command changed, for later conflict checks."""
        now = manifest(self.etc)
        before = data["before"]
        data["changed"] = {
            path: now.get(path)
            for path in before.keys() | now.keys()
            if before.get(path) != now.get(path)
        }
        plan = data["plan"]
        data["after"] = {p: fingerprint(p, plan["content"]) for p in plan["watch"]}
        self.save(data["id"], data)

    def conflicts(self, data):
        now = manifest(self.etc)
        return [p for p, facts in data["changed"].items() if now.get(p) != facts]

    def restore_etc(self, data):
        """Put back only entries this action changed and its undo left different."""
        saved = self.folder(data["id"]) / "etc"
        now = manifest(self.etc)
        paths = [p for p in data["changed"] if now.get(p) != data["before"].get(p)]
        for path in sorted(paths, reverse=True):
            target = self.etc / path
            if path not in data["before"] and os.path.lexists(target):
                if target.is_dir() and not target.is_symlink():
                    try:
                        target.rmdir()
                    except OSError as e:
                        raise Block(f"{target} is not empty") from e
                else:
                    target.unlink()
        for path in sorted(p for p in paths if p in data["before"]):
            source, target = saved / path, self.etc / path
            if source.is_dir() and not source.is_symlink():
                target.mkdir(exist_ok=True)
                shutil.copystat(source, target)
                info = source.stat()
                os.chown(target, info.st_uid, info.st_gid)
                continue
            temp = target.with_name(f".{target.name}.sysai")
            subprocess.run(
                ["cp", "-a", "-T", "--", str(source), str(temp)], check=True, timeout=60
            )
            os.replace(temp, target)

    def public(self, data):
        folder = self.folder(data["id"])
        return RollbackRecord(
            id=data["id"],
            timestamp=data["timestamp"],
            etc_snapshot=str(folder / "etc"),
            unit_snapshot=str(folder / "units.json"),
            restored=data["restored"],
        )
