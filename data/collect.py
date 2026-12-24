"""Ask one local model many practice prompts. Used for DPO mistakes and for reuse."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from daemon.inference import Model, prompt_text


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("prompts", type=Path, help="JSONL with id and prompt")
    p.add_argument("output", type=Path)
    p.add_argument("--model-url", default="http://127.0.0.1:8099")
    p.add_argument("--slots", type=int, default=3)
    args = p.parse_args()
    model = Model(args.model_url)
    done = set()
    if args.output.exists():
        lines = args.output.read_text(encoding="utf8").splitlines()
        done = {json.loads(line)["id"] for line in lines}
    rows = map(json.loads, args.prompts.read_text(encoding="utf8").splitlines())
    rows = [r for r in rows if r["id"] not in done]

    def ask(row):
        payload = {
            "prompt": prompt_text(row["prompt"]),
            "grammar": model.grammar,
            "n_predict": 512,
            "temperature": 0,
            "seed": 42,
        }
        return {"id": row["id"], "text": model.call(payload)["content"]}

    with (
        args.output.open("a", encoding="utf8") as out,
        ThreadPoolExecutor(args.slots) as pool,
    ):
        for result in pool.map(ask, rows):
            out.write(json.dumps(result) + "\n")
            out.flush()
    print(f"{len(rows)} new answers in {args.output}")


if __name__ == "__main__":
    main()
