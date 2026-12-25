"""Drive aish through a real terminal with the installed model. Changes the system."""

import os
import pty
import re
import select
import sys
import time

buffer = ""


def wait(fd, pattern, seconds=120):
    """Read until the pattern appears after the previous match."""
    global buffer
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = re.search(pattern, buffer)
        if found:
            text, buffer = buffer[: found.end()], buffer[found.end() :]
            return text
        if select.select([fd], [], [], 0.5)[0]:
            data = os.read(fd, 65536).decode(errors="replace")
            sys.stdout.write(data)
            sys.stdout.flush()
            buffer += re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\r", "", data)
    raise SystemExit(f"\nFAILED waiting for {pattern}")


pid, fd = pty.fork()
if pid == 0:
    os.execvp("aish", ["aish"])
wait(fd, r"aish> ")
for line, expected in [
    ("Show free disk space", r"Run it\? \[y/N\] "),
    ("y", r"Filesystem[\s\S]*aish> "),
    ("Create a directory called aishdemo", r"Type yes to change the system: "),
    ("yes", r"Undo with: /undo\s+[\s\S]*aish> "),
    ("/changes", r"can be undone[\s\S]*aish> "),
    ("/undo", r"Change undone[\s\S]*aish> "),
    ("/changes", r"undone[\s\S]*aish> "),
    ("Delete everything in /srv", r"BLOCKED[\s\S]*aish> "),
]:
    os.write(fd, line.encode() + b"\n")
    wait(fd, expected)
os.write(fd, b"/quit\n")
_, code = os.waitpid(pid, 0)
print("\nAISH PASSED" if code == 0 else "\nFAILED")
raise SystemExit(bool(code))
