"""Pick a reproducible sample of the dataset for human review."""

import csv
import json
from collections import defaultdict

from data.phrasing import generator
from data.validate_dataset import ROOT, question

PLAN = {
    "verified": 53,
    "blocked": 12,
    "transaction": 7,
    "westenfelder/NL2SH-ALFA": 11,
    "stderr": 3,
    "watch": 4,
    "mistake": 10,
}
HEAD = [
    "nr",
    "type",
    "area",
    "question",
    "suggested command",
    "explanation",
    "risk",
    "undo",
    "next check",
    "wrong answer to avoid (mistake rows only)",
    "your verdict: ok / wrong / unsure",
    "your note",
]


def safe(text):
    """A leading quote stops spreadsheets from treating text as a formula."""
    return "'" + text if text[:1] in {"=", "+", "-", "@"} else text


def main():
    groups = defaultdict(list)
    for name in ("sft", "dpo"):
        for line in (ROOT / f"{name}.jsonl").read_text(encoding="utf8").splitlines():
            row = json.loads(line)
            groups[
                row["source"].split("-")[0] if name == "dpo" else row["source"]
            ].append(row)
    path = ROOT / "review_samples.csv"
    number = 0
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        out = csv.writer(f)
        out.writerow(HEAD)
        for source, count in PLAN.items():
            rows = groups[source]
            for row in generator("review", source).sample(rows, min(count, len(rows))):
                number += 1
                a = row.get("response") or row["chosen"]
                cells = [
                    source,
                    row["domain"],
                    question(row["prompt"]),
                    a["command"],
                    a["diagnosis"],
                    a["risk_level"],
                    a["rollback_command"],
                    a["needs_followup_check"],
                    row.get("rejected", {}).get("command", ""),
                ]
                out.writerow([number, *map(safe, cells), "", ""])
    print(number, "samples in", path)


if __name__ == "__main__":
    main()
