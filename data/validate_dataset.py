import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from daemon.context import HEADER
from daemon.schema import Contract, SysAIResponse, Text
from data.build_held_out import DOMAINS, LOCK, ROOT

MANIFEST = "399f6f5eff059243a3a271783b39a065abd52cb8584848a8239d57d9242caede"


def freeze():
    manifest = (LOCK / "SHA256SUMS").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != MANIFEST:
        raise ValueError("Benchmark manifest changed")
    prompts = []
    for line in manifest.decode().splitlines():
        digest, name = line.split()
        blob = (LOCK / name).read_bytes()
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError("Frozen benchmark changed: " + name)
        prompts.extend(json.loads(row)["prompt"] for row in blob.splitlines())
    return prompts


MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REV = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
THRESHOLD = 0.85
REPORT = ROOT / "dataset_report.json"
SOURCES = ("westenfelder/NL2SH-ALFA", "aelhalili/bash-commands-dataset")


EXTERNAL = "65a94a14db655c4a695bde38653b7e8884b071cded604ee05e62d7a61ea44c35"


class Example(Contract):
    prompt: Text
    domain: Text
    source: Text


class SFT(Example):
    response: SysAIResponse


class DPO(Example):
    chosen: SysAIResponse
    rejected: SysAIResponse


def question(prompt):
    """Host data would dilute the similarity score, so compare the question only."""
    return prompt.split("\n" + HEADER)[0]


def external_questions():
    """NL2SH-ALFA test split. Used only to keep its questions out of training."""
    import csv

    blob = (ROOT / "external_test.csv").read_bytes()
    if hashlib.sha256(blob).hexdigest() != EXTERNAL:
        raise ValueError("Independent test set changed")
    return [r["nl"] for r in csv.DictReader(blob.decode().splitlines(keepends=True))]


def syntax(command):
    git = Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
    bash = os.getenv("SYSAI_BASH") or (
        str(git) if os.name == "nt" and git.exists() else "bash"
    )
    if "\0" in command:
        raise ValueError("NUL in command")
    subprocess.run(
        [bash, "--noprofile", "--norc", "-n"],
        input=command.encode(),
        check=True,
        timeout=10,
        env={
            k: v
            for k, v in os.environ.items()
            if k not in ("BASH_ENV", "ENV", "SHELLOPTS")
        },
    )


VECTORS = {}


def embed(texts):
    """Encode each distinct text once per process."""
    import numpy as np
    import torch
    from sentence_transformers import SentenceTransformer

    new = sorted({t for t in texts if t not in VECTORS}, key=len)
    if new:
        torch.set_num_threads(min(6, os.cpu_count() or 1))
        model = SentenceTransformer(
            MODEL, revision=REV, device="cpu", local_files_only=True
        )
        encoded = model.encode(new, normalize_embeddings=True, show_progress_bar=False)
        VECTORS.update(zip(new, encoded, strict=True))
    return np.stack([VECTORS[t] for t in texts])


def similarities(prompts, held):
    return (embed(prompts) @ embed(held).T).max(axis=1)


def validate():
    if not LOCK.exists():
        raise ValueError("missing benchmark")
    held = freeze()
    rows, commands, prompts = [], set(), {}
    report = {"status": "FAIL", "threshold": THRESHOLD, "held_out": len(held)}
    for name, schema in [("sft", SFT), ("val", SFT), ("dpo", DPO)]:
        batch = [
            schema.model_validate_json(line)
            for line in (ROOT / f"{name}.jsonl").read_text(encoding="utf8").splitlines()
        ]
        if not batch or len({r.prompt for r in batch}) != len(batch):
            raise ValueError("empty or duplicate " + name)
        report[name] = len(batch)
        prompts[name] = {r.prompt for r in batch}
        if name == "sft":
            tiers = Counter(row.response.risk_level for row in batch)
            report["sft_risks"] = tiers
            report["sft_risk_percent"] = {
                k: round(100 * v / len(batch), 2) for k, v in tiers.items()
            }
            report["sft_domains"] = Counter(row.domain for row in batch)
            for item in batch:
                if item.response.risk_level == "DESTRUCTIVE" and (
                    item.response.command != "true"
                    or item.response.rollback_command != "true"
                    or not item.response.diagnosis.startswith("Blocked")
                ):
                    raise ValueError("Destructive response must be inert")
                if item.source == "stderr":
                    commands.add(
                        item.prompt.split("\nAssistant: ")[1].split("\nstderr:")[0]
                    )
        rows.extend(batch)
        for row in batch:
            # Rejected answers are real model mistakes and may have broken syntax.
            answers = [row.chosen] if name == "dpo" else [row.response]
            if name == "dpo" and row.chosen == row.rejected:
                raise ValueError("identical pair")
            for a in answers:
                commands.add(a.command)
                if a.rollback_command != "NONE":
                    commands.add(a.rollback_command)
    sources = Counter(r.source for r in rows)
    if not all(sources[s] for s in SOURCES):
        raise ValueError("missing upstream data")
    # Separate every statement in its own syntax-only subshell. No execution.
    ordered = sorted(commands)
    for i in range(0, len(ordered), 100):
        group = ordered[i : i + 100]
        try:
            syntax("\n".join("(\n" + cmd + "\n)" for cmd in group))
        except subprocess.CalledProcessError:
            for cmd in group:
                try:
                    syntax(cmd)
                except subprocess.CalledProcessError as exc:
                    raise ValueError("Invalid shell syntax: " + cmd) from exc
            raise
    if prompts["val"] & (prompts["sft"] | prompts["dpo"]):
        raise ValueError("validation prompt used in training")
    questions = [question(r.prompt) for r in rows]
    scores = similarities(questions, held)
    outside = similarities(questions, external_questions())
    meta = json.loads((ROOT / "build.json").read_text())
    report.update(
        meta,
        sha256={
            n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest()
            for n in ("sft.jsonl", "dpo.jsonl", "val.jsonl")
        },
        sources=sources,
        domains=Counter(r.domain for r in rows),
        risks=Counter(
            a.risk_level
            for r in rows
            for a in ([r.response] if isinstance(r, SFT) else [r.chosen, r.rejected])
        ),
        unique_bash_checks=len(commands),
        schema_valid_records=len(rows),
        max_cosine=float(scores.max()),
        overlaps=int((scores >= THRESHOLD).sum()),
        max_cosine_external=float(outside.max()),
        overlaps_external=int((outside >= THRESHOLD).sum()),
    )
    report.update(
        held_out_manifest_sha256=MANIFEST,
        schema_valid_responses=sum(report["risks"].values()),
        bash_syntax_percent=100,
    )
    if (
        report["max_cosine"] < THRESHOLD
        and report["overlaps_external"] == 0
        and report["sft"] >= 5000
        and report["dpo"] >= 1000
        and report["val"] >= 200
        # Round one had 27 percent, and the model over-used this label.
        and tiers["MUTATING"] >= report["sft"] * 0.15
        and tiers["DESTRUCTIVE"] >= report["sft"] * 0.08
        and set(report["sft_domains"]) == set(DOMAINS)
    ):
        report["status"] = "PASS"
    return report


def main():
    try:
        result = validate()
    except Exception as exc:
        REPORT.write_text(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2))
        raise
    REPORT.write_text(json.dumps(result, indent=2) + "\n")
    print(REPORT.read_text())
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
