"""aish: an interactive shell for questions, approvals and undo."""

import argparse
import os
import re
import sys
from pathlib import Path

from app.cli import blocked, decide, show, status
from daemon.client import SOCKET, RequestError, request

PROMPT = "aish> "
HISTORY = 1000
HELP = """\
Type a question in plain language, for example: show disk usage

  /incidents   list current problems
  /why N       ask about problem N from that list
  /fix         ask again after a command failed, with its error message
  /changes     list your changes
  /undo [ID]   undo your latest change, or the one that starts with ID
  /status      show whether everything is ready
  /help        show this text
  /quit        leave (or press Ctrl+D)

Nothing runs without your approval."""
FAILED = re.compile(r"\n?\[exit status \d+\]$")


class Shell:
    def __init__(self, path):
        self.path = path
        self.seen = set()
        self.listed = []
        # The last question, command and error text, used by /fix.
        self.failure = None

    def call(self, op, body=None):
        return request(op, body, self.path)

    def announce(self):
        """Show each problem once, when it appears."""
        self.listed = self.call("incidents")
        new = [i for i in self.listed if i["id"] not in self.seen]
        self.seen = {i["id"] for i in self.listed}
        for item in new[:5]:
            number = self.listed.index(item) + 1
            print(f"! {item['unit']}: {item['alert']}   (/why {number})")
        if len(new) > 5:
            print(f"! and {len(new) - 5} more, see /incidents")

    def ask(self, prompt):
        proposal = self.call("query", {"prompt": prompt})
        if blocked(proposal):
            return
        show(proposal)
        result = decide(proposal, self.path)
        output = result.get("output") or ""
        if result["status"] != "approved":
            return
        # Declining keeps the last failure, so /fix can be tried again.
        self.failure = None
        if FAILED.search(output):
            # Keep the original question when several attempts fail.
            first = re.match(r"User: (.*)\nAssistant: ", prompt)
            question = first[1] if first else prompt
            error = FAILED.sub("", output).strip()[-600:] or "no error message"
            self.failure = question, proposal["response"]["command"], error
            print("The command failed. Type /fix to try another way.")
        if proposal["effective_risk"] == "MUTATING":
            print("Undo with: /undo")

    def do_incidents(self, _):
        self.listed = self.call("incidents")
        for number, item in enumerate(self.listed, 1):
            when = item["timestamp"][:16].replace("T", " ")
            print(f"{number:3}  {when} UTC  {item['unit']}: {item['alert']}")
        if not self.listed:
            print("No problems found")

    def do_why(self, argument):
        if not argument.isdigit() or not 0 < int(argument) <= len(self.listed):
            print("Give a number from /incidents, for example: /why 1")
            return
        item = self.listed[int(argument) - 1]
        self.ask(f"{item['unit']} reports: {item['alert']}. How do I find the cause?")

    def do_fix(self, _):
        if not self.failure:
            print("No failed command to fix")
            return
        question, command, error = self.failure
        # The same transcript format as in the training data.
        self.ask(
            f"User: {question}\nAssistant: {command}\nstderr: {error}\n"
            "User: Adapt the previous attempt."
        )

    def do_changes(self, _):
        rows = self.call("snapshots")
        for row in rows:
            state = "undone" if row["restored"] else "can be undone"
            when = row["timestamp"][:16].replace("T", " ")
            print(f"{row['id'][:8]}  {when} UTC  {state}")
        if not rows:
            print("No changes yet")

    def do_undo(self, argument):
        rows = [r for r in self.call("snapshots") if not r["restored"]]
        rows = [r for r in rows if r["id"].startswith(argument)]
        if not rows or (argument and len(rows) > 1):
            print("No single matching change. See /changes")
            return
        result = self.call("rollback", {"id": rows[0]["id"]})
        print(result.get("output") or result["status"])

    def do_status(self, _):
        status(self.path)

    def do_help(self, _):
        print(HELP)

    def handle(self, line):
        """Return False to leave."""
        line = line.strip()
        if line in {"/quit", "/exit", "exit", "quit"}:
            return False
        try:
            if line.startswith("/") and not line[1:].partition(" ")[0].count("/"):
                name, _, argument = line[1:].partition(" ")
                command = getattr(self, "do_" + name, None)
                if command:
                    command(argument.strip())
                else:
                    print("Unknown command. See /help")
            elif line:
                self.ask(line)
        except RequestError as e:
            print("sysai:", e.reason)
        except (OSError, ValueError) as e:
            print("sysai: cannot reach sysaid:", e)
        return True

    def run(self):
        print("SysAI shell. Ask a question, or type /help.")
        while True:
            try:
                self.announce()
            except (RequestError, OSError, ValueError):
                print("sysaid is not reachable. Check: systemctl status sysai")
            try:
                if not self.handle(input(PROMPT)):
                    return
            except KeyboardInterrupt:
                print()
            except EOFError:
                print()
                return


def remember():
    """Keep line editing history in a private file. Optional on every system."""
    try:
        import readline
    except ImportError:
        return
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    path = Path(base) / "sysai/aish_history"
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.touch(mode=0o600)
        readline.read_history_file(path)
    except OSError:
        return
    readline.set_history_length(HISTORY)
    import atexit

    def save():
        try:
            readline.write_history_file(path)
        except OSError:
            pass

    atexit.register(save)


def main(argv=None):
    p = argparse.ArgumentParser(prog="aish", description=__doc__)
    p.add_argument("--socket", default=SOCKET)
    p.add_argument("question", nargs="*", help="Ask once and leave")
    args = p.parse_args(argv)
    shell = Shell(args.socket)
    if args.question:
        shell.handle(" ".join(args.question))
        return 0
    if sys.stdin.isatty():
        remember()
    shell.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
