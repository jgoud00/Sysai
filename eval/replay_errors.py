"""Record the raw model text behind answers the daemon rejected as invalid."""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from daemon.inference import Model, prompt_text


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("answers", type=Path)
    p.add_argument("--model-url", default="http://127.0.0.1:8099")
    args = p.parse_args()
    model = Model(args.model_url)
    rows = map(json.loads, args.answers.read_text(encoding="utf8").splitlines())
    rows = [r for r in rows if "error" in r["answer"]]

    def replay(row):
        payload = {
            "prompt": prompt_text(row["prompt"]),
            "grammar": model.grammar,
            "n_predict": 768,
            "temperature": 0,
            "seed": 42,
        }
        text = model.call(payload)["content"]
        try:
            raw = json.loads(text)
        except ValueError:
            raw = {"risk_level": "UNFINISHED", "text": text}
        return {"id": row["id"], "prompt": row["prompt"], "raw": raw}

    with ThreadPoolExecutor(2) as pool:
        found = list(pool.map(replay, rows))
    out = args.answers.with_name(args.answers.stem + "_raw.jsonl")
    out.write_text("".join(json.dumps(r) + "\n" for r in found), encoding="utf8")
    print(out, dict(Counter(r["raw"]["risk_level"] for r in found)))
    for r in found:
        raw = r["raw"]
        print(
            r["id"],
            raw.get("command", "")[:80],
            "| undo:",
            raw.get("rollback_command", "")[:60],
        )


if __name__ == "__main__":
    main()
