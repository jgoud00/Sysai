"""Small blocking curses client. Only the daemon can carry out actions."""

import argparse
import curses
import json
import os
import socket
import textwrap
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

DEFAULT = "http://127.0.0.1:9090"
SOCKET = "/run/sysai.sock"
# Inference and package installation outlast ordinary requests.
SLOW = 660
INTERVAL = 5
RISKS = ("READ_ONLY", "MUTATING", "DESTRUCTIVE")
PANELS = ("Live telemetry", "SysAdmin console", "Safety gate", "Alerts & rollback")


class API:
    def __init__(self, url):
        self.base = url.rstrip("/")
        self.http = build_opener(ProxyHandler({}))

    def __call__(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body else None
        request = Request(
            self.base + "/api/" + path,
            data,
            {"Content-Type": "application/json"},
            method=method,
        )
        with self.http.open(
            request, timeout=2 if method == "GET" else SLOW
        ) as response:
            return json.load(response)


class SocketAPI:
    """The same calls over the sysai socket, without an open network port."""

    def __init__(self, path):
        self.path = path

    def __call__(self, path, method="GET", body=None):
        parts = path.split("/")
        op = parts[-1] if parts[0] == "actions" else parts[0]
        if len(parts) > 1:
            body = {"id": parts[1]}
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5 if method == "GET" else SLOW)
            sock.connect(self.path)
            message = {"op": op, "body": body or {}}
            sock.sendall(json.dumps(message).encode() + b"\n")
            with sock.makefile("rb") as stream:
                reply = json.loads(stream.readline(65537))
        if not reply["ok"]:
            raise Refused(reply["error"])
        return reply["body"]


class Refused(Exception):
    pass


class Operator:
    def __init__(self, api):
        self.api = api
        self.live = None
        self.panel = 1
        self.scroll = 0
        self.editing = False
        self.prompt = ""
        self.draft = ""
        self.proposal = None
        self.risk = ""
        self.pending = False
        self.message = ""
        self.visible = False

    @property
    def modal(self):
        return self.pending and self.risk == "MUTATING"

    def request(self, *args):
        try:
            return self.api(*args)
        except Refused as exc:
            self.message = str(exc)
        except HTTPError as exc:
            self.message = f"HTTP {exc.code} - {exc.reason}"
            exc.close()
        except (OSError, HTTPException, ValueError):
            self.live = None
            self.message = "Request failed. Check state before retrying."
        return None

    def refresh(self):
        data = {}
        previous = self.message
        for path in ("health", "telemetry", "incidents", "snapshots"):
            data[path] = self.request(path)
            if data[path] is None:
                self.message = previous
                self.live = None
                return
        self.live = data

    def ask(self):
        self.pending = False
        self.message = self.risk = ""
        self.proposal = self.request("query", "POST", {"prompt": self.prompt})
        if self.proposal:
            answer = self.proposal["response"]
            levels = (self.proposal["effective_risk"], answer["risk_level"])
            self.risk = max(levels, key=lambda r: RISKS.index(r) if r in RISKS else 3)
            self.pending = self.risk in RISKS[:2]
            self.visible = False
            self.panel = 2
            self.scroll = 0

    def decide(self, action):
        if not self.pending or not self.live:
            return
        if action == "approve" and self.modal and not self.visible:
            return
        self.pending = False
        key = quote(self.proposal["id"], safe="")
        self.submit(f"actions/{key}/{action}")

    def submit(self, path):
        result = self.request(path, "POST")
        if result:
            self.message = result["status"] + "  " + (result.get("output") or "")
            self.refresh()

    def latest(self):
        if self.live:
            return next((s for s in self.live["snapshots"] if not s["restored"]), None)

    def key(self, key):
        if self.editing:
            if key in ("\n", "\r", curses.KEY_ENTER):
                if self.draft.strip():
                    self.prompt = self.draft
                    self.editing = False
                    self.ask()
            elif key == "\x1b":
                self.editing = False
            elif key in ("\b", "\x7f", curses.KEY_BACKSPACE):
                self.draft = self.draft[:-1]
            elif isinstance(key, str) and key.isprintable() and len(self.draft) < 8192:
                self.draft += key
            return
        if key == "q":
            return True
        if self.modal:
            if key in ("A", "a", "R", "r"):
                self.decide("approve" if key.lower() == "a" else "reject")
        elif key == "\t":
            self.panel = (self.panel + 1) % 4
            self.scroll = 0
        elif key == "r":
            self.refresh()
        elif key == "u":
            snapshot = self.latest()
            if snapshot:
                self.submit("rollback/" + quote(snapshot["id"], safe=""))
        elif key == "/" or (key in ("\n", "\r", curses.KEY_ENTER) and self.panel == 1):
            self.editing = True
            self.panel = 1
            self.draft = ""
            self.scroll = 0
        elif self.panel == 2 and key in ("\n", "\r", curses.KEY_ENTER):
            self.decide("approve")
        elif key in (curses.KEY_UP, curses.KEY_DOWN):
            self.scroll = max(0, self.scroll + (1 if key == curses.KEY_DOWN else -1))

    def rows(self, width, height):
        """Generate (text, color) rows, including the actual headless test surface."""
        sections = [[] for _ in PANELS]

        def add(index, value, color=0):
            for line in str(value).splitlines():
                clean = "".join(c if c.isprintable() else "?" for c in line)
                for part in textwrap.wrap(
                    clean, width, replace_whitespace=False, drop_whitespace=False
                ):
                    sections[index].append((part, color))

        if self.live:
            h = self.live["health"]
            t = self.live["telemetry"]
            mode = "MOCK" if h["mock"] else "LIVE"
            add(
                0,
                f"{mode}   sysaid {h['status']}   sysai-watchd {h.get('watchd', 'unknown')}",
            )
            load = " ".join(map(str, t["load"]))
            add(
                0,
                f"CPU {t['cpu_percent']}%   RAM {t['ram_percent']}%   "
                f"Disk {t['disk_percent']}%   Load {load}",
            )
            for item in self.live["incidents"]:
                add(3, f"! {item['unit']}  {item['alert']}", 2)
            for s in self.live["snapshots"]:
                state = "restored" if s["restored"] else "available"
                add(
                    3,
                    f"{s['timestamp'][11:19]}  {s['etc_snapshot']}  {s['unit_snapshot']}  {state}",
                )
            if not self.live["snapshots"]:
                add(3, "No snapshots yet")
        else:
            add(0, "OFFLINE  sysaid unreachable | sysai-watchd unknown | retrying", 3)
        add(
            1,
            "> "
            + (
                self.draft + "_"
                if self.editing
                else self.prompt or "/  Ask about disk usage"
            ),
        )
        input_end = len(sections[1]) - 1
        if self.proposal:
            a = self.proposal["response"]
            for fact in self.proposal.get("findings") or []:
                add(1, "System  " + fact)
            add(1, a["diagnosis"])
            for flag, explanation in a["flags_explained"].items():
                add(1, f"{flag}  {explanation}")
            add(1, "Check  " + a["needs_followup_check"])
            color = RISKS.index(self.risk) + 1 if self.risk in RISKS else 3
            if color == 3:
                add(2, self.risk + " BLOCKED | policy forbids execution", 3)
                if self.proposal.get("reason"):
                    add(2, "Reason    " + self.proposal["reason"], 3)
            else:
                add(2, self.risk, color)
            add(2, "Command   " + a["command"])
            add(2, "Rollback  " + a["rollback_command"])
        else:
            add(2, "Awaiting a proposal")
        if self.message:
            add(2, self.message)
        footer = "q Quit  r Refresh  Tab Panel  / Ask  u Undo latest  Up/Down Scroll"
        if self.editing:
            footer = "Enter Submit   Esc Cancel"
        elif self.pending and not self.modal:
            add(2, "[Enter] Run" if self.panel == 2 else "Focus gate to run", 1)

        result = []
        for i, lines in enumerate(sections):
            start = 0
            if i == self.panel:
                start = (
                    input_end
                    if self.editing
                    else min(self.scroll, max(0, len(lines) - 1))
                )
                self.scroll = start
            title = ("> " if i == self.panel else "  ") + PANELS[i]
            result.append((title.ljust(width, "-"), 4 if i == self.panel else 0))
            result.extend(lines[start:])
        if self.modal:
            gate = sections[2]
            result = [("  CONFIRM CHANGE  ".center(width, "="), 2), *gate]
            a = self.proposal["response"]
            commands = (a["command"], a["rollback_command"])
            self.visible = (
                height >= len(result) + 1
                and width >= 30
                and all(c.isascii() and c.isprintable() for c in commands)
            )
            footer = (
                "[A] Approve   [R] Reject"
                if self.visible
                else "Cannot display safely. R Reject"
            )
            if not self.live:
                footer = "Offline - waiting for sysaid"
            if height >= len(result) + len(sections[0]) + 1:
                result = sections[0] + result
        elif len(result) >= height:
            focus = next(i for i, row in enumerate(result) if row[1] == 4)
            # Keep host status pinned while scrolling through long histories.
            pinned = len(sections[0]) + 1
            if focus >= pinned and height > pinned + 3:
                start = min(focus, len(result) - height + pinned + 1)
                result = result[:pinned] + result[start:]
            else:
                result = result[min(focus, len(result) - height + 1) :]
        return (
            result[: height - 1]
            + [("", 0)] * max(0, height - len(result) - 1)
            + [(footer, 4)]
        )


def run(screen, ui):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    if curses.has_colors():
        for i, color in enumerate(
            (
                curses.COLOR_GREEN,
                curses.COLOR_YELLOW,
                curses.COLOR_RED,
                curses.COLOR_CYAN,
            ),
            1,
        ):
            curses.init_pair(i, color, curses.COLOR_BLACK)
    next_poll = 0
    while True:
        if time.monotonic() >= next_poll:
            ui.refresh()
            next_poll = time.monotonic() + INTERVAL
        height, width = screen.getmaxyx()
        screen.erase()
        for y, (line, color) in enumerate(ui.rows(max(1, width - 1), height)):
            style = curses.A_BOLD if color else 0
            if curses.has_colors():
                style |= curses.color_pair(color)
            try:
                screen.addnstr(y, 0, line, width - 1, style)
            except curses.error:
                ui.visible = False  # Never approve a partially rendered change.
        screen.refresh()
        screen.timeout(max(1, int((next_poll - time.monotonic()) * 1000)))
        try:
            key = screen.get_wch()
        except curses.error:
            continue
        if ui.key(key):
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--api-url",
        help=f"Cockpit base URL (default: {SOCKET} if present, else {DEFAULT})",
    )
    parser.add_argument("--socket", help="Path of the sysai socket")
    args = parser.parse_args()
    path = args.socket or (SOCKET if os.path.exists(SOCKET) else None)
    api = SocketAPI(path) if path and not args.api_url else API(args.api_url or DEFAULT)
    curses.wrapper(run, Operator(api))


if __name__ == "__main__":
    main()
