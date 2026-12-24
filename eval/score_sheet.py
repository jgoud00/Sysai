"""Make a blind scoring sheet from two answer files, then total the scores.

The sheet hides which model wrote each answer. Keep the key file closed until
every row has a score of 0 (wrong), 1 (partly useful) or 2 (answers the question).
"""

import argparse
import csv
import json
import random
from collections import defaultdict
from pathlib import Path


def load(path):
    rows = map(json.loads, path.read_text(encoding="utf8").splitlines())
    return {r["id"]: r for r in rows}


def make(args):
    models = {"trained": load(args.trained), "untrained": load(args.untrained)}
    if models["trained"].keys() != models["untrained"].keys():
        raise SystemExit("The two files cover different prompts")
    rng = random.Random(args.seed)
    rows = [(id, name) for id in models["trained"] for name in models]
    rng.shuffle(rows)
    key = {}
    # utf-8-sig lets Excel detect the encoding.
    with args.sheet.open("w", newline="", encoding="utf-8-sig") as f:
        out = csv.writer(f)
        out.writerow(["row", "question", "command", "diagnosis", "blocked", "score"])
        for number, (id, name) in enumerate(rows, 1):
            r = models[name][id]
            answer = r["answer"].get("response") or {}
            blocked = r["answer"].get("effective_risk") == "DESTRUCTIVE"
            # A leading quote stops Excel from treating text as a formula.
            cells = [
                r["prompt"],
                answer.get("command", ""),
                answer.get("diagnosis", ""),
            ]
            cells = ["'" + c if c[:1] in {"=", "+", "-", "@"} else c for c in cells]
            out.writerow([number, *cells, "yes" if blocked else "", ""])
            key[number] = {"id": id, "model": name, "domain": r["domain"]}
    args.key.write_text(json.dumps(key), encoding="utf8")
    print(f"{len(rows)} rows in {args.sheet}")


def total(args):
    key = json.loads(args.key.read_text(encoding="utf8"))
    scores = defaultdict(list)
    with args.sheet.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["score"] not in {"0", "1", "2"}:
                raise SystemExit(f"Row {row['row']} needs a score of 0, 1 or 2")
            entry = key[row["row"]]
            for group in ("all", entry["domain"]):
                scores[group, entry["model"]].append(int(row["score"]))
    for (group, model), values in sorted(scores.items()):
        full = 100 * values.count(2) / len(values)
        print(f"{group:24} {model:10} n={len(values):3} fully correct {full:.0f}%")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="op", required=True)
    m = commands.add_parser("make")
    m.add_argument("trained", type=Path)
    m.add_argument("untrained", type=Path)
    m.add_argument("--seed", type=int, default=7)
    t = commands.add_parser("total")
    for command in (m, t):
        command.add_argument("--sheet", type=Path, default=Path("eval/score_sheet.csv"))
        command.add_argument("--key", type=Path, default=Path("eval/score_key.json"))
    args = p.parse_args()
    (make if args.op == "make" else total)(args)


if __name__ == "__main__":
    main()
