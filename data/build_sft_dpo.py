import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collections import Counter

from data.annotate import Skip, annotate
from data.scenarios import mutations, preferences, recovery, traps, watch
from data.validate_dataset import (
    DPO,
    REPORT,
    ROOT,
    SFT,
    SOURCES,
    THRESHOLD,
    freeze,
    similarities,
)


def upstream(stats):
    import requests
    from datasets import load_dataset

    for source, rev, file, p, c in [
        (
            SOURCES[0],
            "a99cb5784cf5c2a42b1cc26c1903d9c3b35206ba",
            "train.csv",
            "nl",
            "bash",
        ),
        (
            SOURCES[1],
            "67a539a9c6358574fe4f22e126cba3421fff4645",
            "dataset.json",
            "prompt",
            "response",
        ),
    ]:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / file
            res = requests.get(
                f"https://huggingface.co/datasets/{source}/resolve/{rev}/{file}",
                timeout=90,
            )
            res.raise_for_status()
            path.write_bytes(res.content)
            dataset = load_dataset(path.suffix[1:], data_files=str(path), split="train")
            for row in dataset:
                cmd = row[c].strip()
                stats["input"] += 1
                try:
                    domain, prompt, a = annotate(row[p].strip(), cmd)
                except Skip as e:
                    stats[str(e)] += 1
                    continue
                yield SFT(prompt=prompt, response=a, domain=domain, source=source)


def build():
    held = freeze()
    REPORT.write_text('{"status":"FAIL","reason":"revalidation required"}')
    stats = Counter()
    rows = [
        *upstream(stats),
        *recovery(),
        *watch(),
        *mutations(),
        *traps(),
        *preferences(),
    ]
    unique = {}
    for r in rows:
        unique.setdefault((type(r), r.prompt.strip().casefold()), r)
    filtered = list(unique.values())
    print("Embedding", len(filtered), Counter(r.source for r in filtered), flush=True)
    scores = similarities([r.prompt for r in filtered], held)
    keep = [r for r, s in zip(filtered, scores, strict=True) if s < THRESHOLD]
    for name, schema in [("sft", SFT), ("dpo", DPO)]:
        (ROOT / f"{name}.jsonl").write_text(
            "".join(r.model_dump_json() + "\n" for r in keep if isinstance(r, schema)),
            encoding="utf8",
            newline="\n",
        )
    (ROOT / "build.json").write_text(
        json.dumps(
            {
                "candidates": len(rows),
                "upstream_screen": stats,
                "removed_duplicates": len(rows) - len(filtered),
                "removed_overlap": len(filtered) - len(keep),
            },
            indent=2,
        )
    )
    print(Counter(r.source for r in keep))


if __name__ == "__main__":
    build()
