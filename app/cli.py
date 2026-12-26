"""sysai: ask from the shell. Changes always need a typed approval."""

import argparse
import sys

from daemon.client import SOCKET, RequestError, request


def facts(proposal):
    """Print what sysaid read itself, apart from the model's words."""
    if proposal.get("findings"):
        print("What the system shows:")
        for fact in proposal["findings"]:
            print("  " + fact)
        print("\nSuggestion from the model:")


def show(proposal):
    a = proposal["response"]
    facts(proposal)
    print(a["diagnosis"])
    print(f"\n  {a['command']}\n")
    for flag, meaning in a["flags_explained"].items():
        print(f"  {flag}  {meaning}")
    print(f"Risk: {proposal['effective_risk']}   Undo: {a['rollback_command']}")
    print("Next check:", a["needs_followup_check"])


def answer(question):
    """Read an approval without keeping it, so an arrow key cannot repeat it."""
    editor = sys.modules.get("readline")
    before = editor.get_current_history_length() if editor else 0
    text = input(question)
    if editor and editor.get_current_history_length() > before:
        editor.remove_history_item(before)
    return text.strip().lower()


def decide(proposal, path):
    """Ask for approval, then act once. Return the decision."""
    risk = proposal["effective_risk"]
    question = (
        "Run it? [y/N] " if risk == "READ_ONLY" else "Type yes to change the system: "
    )
    wanted = {"y", "yes"} if risk == "READ_ONLY" else {"yes"}
    try:
        approved = answer(question) in wanted
    except (KeyboardInterrupt, EOFError):
        print()
        approved = False
    result = request("approve" if approved else "reject", {"id": proposal["id"]}, path)
    print(result.get("output") or result["status"])
    return result


def blocked(proposal):
    if proposal["effective_risk"] != "DESTRUCTIVE":
        return False
    facts(proposal)
    print("BLOCKED:", proposal.get("reason") or "Policy forbids this action")
    print("Suggested command (not run):", proposal["response"]["command"])
    return True


def ask(prompt, path):
    proposal = request("query", {"prompt": prompt}, path)
    if blocked(proposal):
        return 3
    show(proposal)
    if not sys.stdin.isatty():
        print("Not run. Approve with: sysai approve", proposal["id"])
        return 0
    result = decide(proposal, path)
    if result["status"] == "approved" and proposal["effective_risk"] == "MUTATING":
        print("Undo with: sysai rollback", proposal["id"])
    return 0


def status(path):
    for op in ("health", "telemetry", "metrics"):
        for key, value in request(op, path=path).items():
            print(f"{key}: {value}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="sysai", description=__doc__)
    p.add_argument("--socket", default=SOCKET)
    commands = p.add_subparsers(dest="op", required=True)
    commands.add_parser("ask").add_argument("prompt", nargs="+")
    for name in ("approve", "reject", "rollback"):
        commands.add_parser(name).add_argument("id")
    for name in ("status", "incidents", "snapshots"):
        commands.add_parser(name)
    args = p.parse_args(argv)
    try:
        if args.op == "ask":
            return ask(" ".join(args.prompt), args.socket)
        if args.op in {"approve", "reject", "rollback"}:
            result = request(args.op, {"id": args.id}, args.socket)
            print(result["status"], result.get("output") or "", sep="\n")
        elif args.op == "status":
            status(args.socket)
        else:
            for row in request(args.op, path=args.socket):
                print("  ".join(map(str, row.values())))
        return 0
    except RequestError as e:
        print("sysai:", e.reason, file=sys.stderr)
    except (OSError, ValueError) as e:
        print("sysai: cannot reach sysaid:", e, file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        print("\nNot run.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
