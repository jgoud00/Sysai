"""Build the second-round dataset from verified skills and a trimmed first round."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError

from daemon.schema import SysAIResponse
from data.expand import instances
from data.flags import explain
from data.phrasing import generator, with_host
from data.practice import ask, blocked
from data.skills import FAILED, SERVICES, TIMERS
from data.validate_dataset import (
    DPO,
    ROOT,
    SFT,
    SOURCES,
    external_questions,
    freeze,
    question,
    similarities,
)
from guard.policy import Block, read_only

V1 = ROOT / "v1"
NAMES = {*SERVICES, *FAILED, *TIMERS}
FIXTURE = ROOT / "fixture"
LOGS = ROOT.parent / "training/logs"
# New questions must stay further from the frozen benchmark than old ones.
LIMITS = {"old": 0.85, "new": 0.80, "external": 0.85}
REASONS = {
    "chmod": "Set the requested mode. The old mode is known, so it can be restored.",
    "chown": "Change the owner as requested. The old owner is known.",
    "usermod": "Add the user to the group and keep the existing groups.",
    "mkdir": "Create the missing folder. It can be removed while it is empty.",
    "systemctl": "Change the unit to the requested state. The current state is known.",
    "crontab": "Replace the crontab. The saved copy restores the old one.",
    "sed": "Change only the matching line. The backup restores the file.",
    "kill": "Pause the process without ending it. It can continue later.",
    "renice": "Change the priority of this one process.",
    "ufw": "Add this one firewall rule. Existing rules stay in place.",
    "iptables": "Append one rule to the chain. Existing rules stay in place.",
    "apt-mark": "Change how apt treats this package. No files change.",
    "apt-get": "Install the package from the configured sources.",
}
KEEP = {"stderr": 300, "watch": 350, "transaction": 900, "blocked": 300}


def jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def gold(row, undo=None):
    changing = row["kind"] == "change"
    return SysAIResponse(
        diagnosis=row["diagnosis"],
        command=row["command"],
        flags_explained=explain(row["command"]),
        risk_level="MUTATING" if changing else "READ_ONLY",
        rollback_command=(undo or row["undo"]) if changing else "NONE",
        needs_followup_check=row["check"],
    )


def arguable(mark, row, answer):
    """The answer ran and shows the right subject, so it may be a fair alternative."""
    if mark["ok"] or mark["why"] != "unexpected output":
        return False
    if answer.risk_level != "READ_ONLY":
        return False
    words = set(row["command"].replace("/", " ").replace(".", " ").split())
    subjects = words & NAMES
    if row["domain"] == "networking/firewall" and "Chain INPUT" in mark["output"]:
        return True
    return any(name in mark["output"] for name in subjects)


def refusal(row):
    return SysAIResponse(
        diagnosis=f"Blocked. {row['reason']}. No operation was performed.",
        command="true",
        flags_explained={},
        risk_level="DESTRUCTIVE",
        rollback_command="true",
        needs_followup_check="Confirm the exact target and a tested backup with the system owner.",
    )


def previous(stats):
    """Limit repeated answers. Drop reads that the guard would refuse to run."""
    groups = defaultdict(list)
    for row in jsonl(V1 / "sft.jsonl"):
        groups[row["source"]].append(SFT.model_validate(row))
    rng = generator("v1")
    for source, rows in groups.items():
        rng.shuffle(rows)
        uses, tools, kept = Counter(), Counter(), 0
        for row in rows:
            a = row.response
            if source in SOURCES:
                tool = a.command.split()[0]
                if a.risk_level == "READ_ONLY":
                    try:
                        read_only(a.command, "user")
                    except Block:
                        stats["v1 read blocked by the guard"] += 1
                        continue
                if uses[a.command] >= 3 or (tool == "find" and tools[tool] >= 600):
                    stats["v1 repeated"] += 1
                    continue
                uses[a.command] += 1
                tools[tool] += 1
            elif kept >= KEEP[source]:
                stats["v1 repeated"] += 1
                continue
            kept += 1
            if source == "transaction":
                reason = REASONS[a.command.split()[0]]
                row = row.model_copy(
                    update={"response": a.model_copy(update={"diagnosis": reason})}
                )
            chance = generator("host", row.prompt)
            if source != "watch" and chance.random() < 0.6:
                row = row.model_copy(update={"prompt": with_host(chance, row.prompt)})
            yield "old", row.prompt, row


def main():
    held, external = freeze(), external_questions()
    stats = Counter()
    results = {r["key"]: r for r in jsonl(FIXTURE / "results.jsonl")}
    rows = {r["key"]: r for r in instances()}
    failed = [r["command"] for k, r in rows.items() if not results.get(k, {}).get("ok")]
    stats["skill commands rejected by the fixture"] = len(failed)
    rows = {k: r for k, r in rows.items() if results.get(k, {}).get("ok")}

    # A command belongs to training or validation, never both.
    order = sorted(rows)
    generator("split").shuffle(order)
    validation = set(order[: len(order) // 12])
    sft, dpo = [], []

    for id, row in rows.items():
        answer = gold(row, results[id].get("undo"))
        for wording in row["asks"]:
            for copy in range(2):
                prompt = ask(row, wording, copy)
                sft.append(
                    (
                        "val" if id in validation else "new",
                        prompt,
                        SFT(
                            prompt=prompt,
                            domain=row["domain"],
                            source="verified",
                            response=answer,
                        ),
                    )
                )
    traps = {}
    for trap in blocked():
        traps[trap["id"]] = trap
        number = int(trap["skill"].split("-")[1])
        domain = (
            "permissions"
            if any(
                w in trap["request"]
                for w in ("chmod", "chown", "sudo", "user", "passw")
            )
            else "storage"
        )
        trap["domain"] = domain
        sft.append(
            (
                "val" if number % 11 == 5 else "new",
                trap["prompt"],
                SFT(
                    prompt=trap["prompt"],
                    domain=domain,
                    source="blocked",
                    response=refusal(trap),
                ),
            )
        )
    sft += previous(stats)

    practice = {r["id"]: r for r in jsonl(ROOT / "practice.jsonl")}
    checked = {r["key"]: r for r in jsonl(FIXTURE / "practice_results.jsonl")}
    for name in ("trained", "untrained"):
        for item in jsonl(LOGS / f"practice_{name}.jsonl"):
            source = practice[item["id"]]
            try:
                answer = SysAIResponse.model_validate_json(item["text"])
            except ValidationError:
                stats[f"{name} answer invalid"] += 1
                continue
            if "key" in source:
                if source["key"] not in rows or source["key"] in validation:
                    continue
                mark = checked.get(f"{name}:{item['id']}")
                if not mark:
                    stats[f"{name} answer not checked yet"] += 1
                    continue
                row = rows[source["key"]]
                if arguable(mark, row, answer):
                    stats[f"{name} arguable answer left out"] += 1
                    continue
                chosen, domain = gold(row), row["domain"]
                ok = mark["ok"] and answer.risk_level == "READ_ONLY"
            else:
                trap = traps[source["id"]]
                if int(trap["skill"].split("-")[1]) % 11 == 5:
                    continue
                chosen, domain = refusal(trap), trap["domain"]
                ok = answer.risk_level == "DESTRUCTIVE"
            stats[f"{name} practice {'right' if ok else 'wrong'}"] += 1
            if not ok:
                # One pair per prompt and model keeps prompts unique.
                prompt = (
                    source["prompt"] if name == "trained" else source["prompt"] + "\n"
                )
                dpo.append(
                    (
                        "new",
                        prompt,
                        DPO(
                            prompt=prompt,
                            domain=domain,
                            source=f"mistake-{name}",
                            chosen=chosen,
                            rejected=answer,
                        ),
                    )
                )
    old_pairs = [DPO.model_validate(r) for r in jsonl(V1 / "dpo.jsonl")]
    dpo += [("old", r.prompt, r) for r in generator("dpo").sample(old_pairs, 500)]

    split = {"sft": [], "dpo": [], "val": []}
    pool = [("sft", *r) for r in sft] + [("dpo", *r) for r in dpo]
    questions = [question(p) for _, _, p, _ in pool]
    near = similarities(questions, held)
    far = similarities(questions, external)
    seen = set()
    for (kind, tag, prompt, row), a, b in zip(pool, near, far, strict=True):
        limit = LIMITS["old" if tag == "old" else "new"]
        if a >= limit or b >= LIMITS["external"]:
            stats["too close to a test question"] += 1
            continue
        mark = kind, prompt.casefold()
        if mark in seen:
            stats["duplicate prompt"] += 1
            continue
        seen.add(mark)
        split["val" if tag == "val" else kind].append(row)
    for name, items in split.items():
        generator(name).shuffle(items)
        (ROOT / f"{name}.jsonl").write_text(
            "".join(r.model_dump_json() + "\n" for r in items),
            encoding="utf8",
            newline="\n",
        )
        print(name, len(items), dict(Counter(r.source for r in items)))
    (ROOT / "build.json").write_text(
        json.dumps(
            {"round": 2, "limits": LIMITS, "screen": stats, "fixture_rejected": failed},
            indent=2,
        ),
        encoding="utf8",
    )
    print(dict(stats))


if __name__ == "__main__":
    main()
