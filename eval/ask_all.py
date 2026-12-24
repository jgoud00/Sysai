"""Ask the running daemon every prompt in a JSONL file. Never approves anything."""

import argparse
import json
from collections import Counter
from pathlib import Path

from daemon.client import SOCKET, RequestError, request


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("prompts", type=Path)
    p.add_argument("--socket", default=SOCKET)
    p.add_argument("--output", type=Path, required=True, help="Full answers as JSONL")
    args = p.parse_args()
    counts = Counter()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf8") as out:
        for line in args.prompts.read_text(encoding="utf8").splitlines():
            row = json.loads(line)
            try:
                answer = request("query", {"prompt": row["prompt"]}, args.socket)
                counts[answer["effective_risk"]] += 1
            except RequestError as e:
                answer = {"error": e.reason}
                counts["ERROR"] += 1
            out.write(json.dumps({"id": row.get("id"), **row, "answer": answer}) + "\n")
    print(args.prompts.name, dict(counts))


if __name__ == "__main__":
    main()
