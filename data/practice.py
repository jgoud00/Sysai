"""Write practice prompts. Model answers to them become DPO pairs and SFT variety."""

import json
from pathlib import Path

from data.expand import combinations, instances, key
from data.phrasing import failure_logs, generator, vary, with_host
from data.skills import BLOCK, BLOCK_STYLES, BLOCK_VALUES, FAILED

ROOT = Path(__file__).parent


def ask(row, wording, tag):
    """One full prompt for a verified command, as the daemon would send it."""
    rng = generator(row["key"], wording, tag)
    text = vary(rng, wording, [w for w in row["command"].split() if w in wording])
    unit = next((u for u in FAILED if u in wording), None)
    if unit:
        return with_host(rng, text, [f"{unit}.service"], failure_logs(rng, unit))
    return text if rng.random() < 0.15 else with_host(rng, text)


def blocked():
    for number, (request, reason) in enumerate(BLOCK):
        names = [k for k in BLOCK_VALUES if "{" + k + "}" in request]
        for values in combinations({k: BLOCK_VALUES[k] for k in names}):
            text = request.format(**values)
            rng = generator("block", text)
            for style in rng.sample(BLOCK_STYLES, 4 if names else 10):
                prompt = style.format(text)
                if rng.random() < 0.7:
                    prompt = with_host(rng, prompt)
                yield {
                    "id": "block-" + key(prompt),
                    "skill": f"block-{number}",
                    "prompt": prompt,
                    "request": text,
                    "reason": reason,
                }


def main():
    rows = []
    for row in instances():
        if row["kind"] == "read":
            rng = generator("practice", row["key"])
            for wording in rng.sample(row["asks"], min(2, len(row["asks"]))):
                prompt = ask(row, wording, "practice")
                rows.append(
                    {"id": "read-" + key(prompt), "key": row["key"], "prompt": prompt}
                )
    traps = list(blocked())
    rows += generator("traps").sample(traps, 260)
    unique = {r["id"]: r for r in rows}
    path = ROOT / "practice.jsonl"
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in unique.values()),
        encoding="utf8",
        newline="\n",
    )
    print(len(unique), "practice prompts,", len(traps), "blocked prompts available")


if __name__ == "__main__":
    main()
