"""Run each model's read-only practice commands in the fixture and mark them."""

import json
import subprocess
from pathlib import Path

from data.expand import instances

ROOT = Path(__file__).parent
LOGS = ROOT.parent / "training/logs"


def main():
    rows = {r["key"]: r for r in instances()}
    practice = [
        json.loads(x) for x in (ROOT / "practice.jsonl").read_text("utf8").splitlines()
    ]
    keys = {r["id"]: r.get("key") for r in practice}
    path = ROOT / "fixture/practice_results.jsonl"
    found = {}
    if path.exists():
        found = {
            r["key"]: r for r in map(json.loads, path.read_text("utf8").splitlines())
        }
    todo = []
    for name in ("trained", "untrained"):
        log = LOGS / f"practice_{name}.jsonl"
        for line in log.read_text("utf8").splitlines() if log.exists() else []:
            item = json.loads(line)
            row = rows.get(keys.get(item["id"]))
            mark = f"{name}:{item['id']}"
            if not row or mark in found:
                continue
            try:
                command = json.loads(item["text"])["command"]
            except (ValueError, KeyError):
                continue
            # Compare against the expectation of the verified command. The guard
            # still refuses anything that is not read-only.
            todo.append(
                {
                    "key": mark,
                    "kind": "read",
                    "command": command,
                    "expect": row["expect"],
                    "empty": row["empty"],
                    "lenient": "journalctl" in command,
                }
            )
    result = subprocess.run(
        ["docker", "exec", "-i", "fixture", "python3", "/src/data/verify_skills.py"],
        input="".join(json.dumps(r) + "\n" for r in todo).encode(),
        stdout=subprocess.PIPE,
        check=True,
    )
    for line in result.stdout.decode().splitlines():
        row = json.loads(line)
        found[row["key"]] = row
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in found.values()),
        encoding="utf8",
        newline="\n",
    )
    for name in ("trained", "untrained"):
        mine = [r["ok"] for k, r in found.items() if k.startswith(name + ":")]
        print(name, sum(mine), "right of", len(mine))


if __name__ == "__main__":
    main()
