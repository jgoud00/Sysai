# Development guide

Detailed notes for contributors. Start with the [README](../README.md).

## Interface demo without Linux

Install once with `python -m pip install -e .`. From this directory run
`python cockpit/mock_server.py` and in a second terminal run
`sysai-tui --api-url http://127.0.0.1:9090`. The URL is the default.
On Linux the standalone client also runs with `python3 app/sysai_tui.py`
using only the standard library with curses. Windows uses windows-curses.
The optional offline browser view is at http://127.0.0.1:9090/.

Press **/** to type and **Enter** to submit. Try **disk** then **Enter** for
sample output, **create directory** then **A** to approve or **R** to reject,
and **delete** to see a block. **U** undoes the latest unrestored change.
Use **Tab** to focus a panel, arrows to scroll, **r** to refresh outside the
dialog and **q** to quit. Automatic refresh runs every five seconds.
Only mock state changes. No commands run or real snapshots are taken.

## Round-one dataset (kept in data/v1)

From this directory with Python 3.11+ and Bash (Git Bash on Windows):

    python -m pip install -e ".[data,test]"
    python -c "from data.validate_dataset import freeze; print(len(freeze()))"
    python -c "from data.validate_dataset import MODEL, REV; from sentence_transformers import SentenceTransformer; SentenceTransformer(MODEL, revision=REV, device='cpu')"
    python data/build_sft_dpo.py
    python data/validate_dataset.py
    pytest -q
    bash training/export_bundle.sh

Set SYSAI_BASH to a Bash executable if automatic discovery fails. On Windows run
the export from Git Bash. Only setup and the training-data download need network
access. The factory fetches pinned source files into temporary storage and loads
them with Hugging Face datasets. It reads both full training splits and excludes upstream test data.
The shlex annotator handles known tools, options, pipelines and reversible operations.
Unverified effects and ambiguous shell fragments are filtered and counted in data/build.json. See [attribution](../data/NOTICE.md).

Keep data/held_out permanently frozen. Never regenerate it. The builder and validator only read the benchmark. They verify a pinned manifest digest and each file hash. Trap prompts and fault specs are inert.
Exact case-folded training prompts are deduplicated. CPU MiniLM runs locally only
for leakage screening. Every training prompt is compared against every benchmark
prompt using normalized cosine, dropping matches >= 0.85. This measures prompt
similarity and cannot rule out all semantic paraphrases. No embeddings are stored.
The gate checks first attempts in stderr trajectories, both DPO alternatives and undo syntax.
For speed, bash -n parses batches of isolated subshells without running any command. Bash -n cannot
prove safe behavior or exact reversibility. Report domains count examples, risk
tiers count assistant responses. The Phase 1.5 gate requires all nine SFT domains, at least 5,000 SFT records,
1,500 DPO pairs, 25% SFT mutations and 8% SFT blocked examples.
Use sft_risks for those thresholds. Generated scenarios are parameterized and
need semantic review before training. Raw source text is untrusted. Never execute dataset examples.

## Socket interface

/run/sysai.sock takes one UTF-8 JSON object per line, 64 KiB maximum. The kernel
reports who is calling, and only root and group `sysai` are accepted.
`{"op":"query","body":{"prompt":"Check capacity"}}` returns `{"ok":true,"body":...}`
with a Proposal. Other operations are health, telemetry, metrics, incidents and
snapshots (empty body), and approve, reject and rollback (body with id). Errors are
`{"ok":false,"error":"reason","code":409}`, with HTTP-style codes. Users see and
decide only their own actions. Root sees all.

## Round-two dataset

| Step | Command |
|---|---|
| Build the disposable Debian fixture | `docker build -t sysai-fixture -f data/fixture/Dockerfile .` |
| Verify every skill command in it | `data/verify_skills.py`, run inside the fixture |
| Collect model answers to practice questions | `python -m data.collect data/practice.jsonl OUTPUT` |
| Mark those answers by running them | `python -m data.check_practice` |
| Build and validate | `python -m data.build_v2`, then `python data/validate_dataset.py` |

The fixture image is based on `sysai-test`, built from `packaging/Dockerfile.test`.
Skills live in `data/skills.py`. A command enters the dataset only if the guard allows
it, it runs without errors and its real output matches the expected pattern. Questions
too similar to the frozen benchmark or the NL2SH-ALFA test split are removed.

## Tests

    python -m pip install -e ".[test]"
    pytest -q

The guard, interface and training tests run anywhere. `tests/test_daemon.py` uses real
processes and sockets, so it runs on Linux only. Dataset tests are skipped until
`data/dataset_report.json` says PASS.
