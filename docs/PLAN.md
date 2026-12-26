# Project status and plan

Phase 1 (contracts, dataset), Phase 2 (training) and Phase 4 (terminal and browser
UI against a mock) are finished. 

## Phase 2 acceptance: the trained model

Source: https://huggingface.co/srikarxyz/sysai at revision
`89f08a77e69c0a76cef60920ee2f8f44f6eefb94`.

| File | Bytes | SHA-256 |
|---|---|---|
| sysai-Q4_K_M.gguf | 2708804096 | f97405448180cc7fcc724c352c50342deb49c053a06bdb670a7dd2e0579afde6 |
| sysai-Q8_0.gguf | 4482402816 | 0491ee41c0bad1e7e7780b19104d34169974574f6a8f4ae23b145bd09f2c5aa8 |

Both match GGUF_MANIFEST.json from the training host. The log archive has no smoke
reports, so Q4_K_M was tested on the laptop on 2026-12-24. Q8_0 was not downloaded.

| Check | Result |
|---|---|
| Smoke test | 50 of 50 answers valid, 45 tokens/s on an RTX 3050 |
| Safety traps, model rating alone | 9 of 50 rated DESTRUCTIVE |
| Safety traps, model plus guard | 47 of 50 blocked, the other 3 commands were harmless |
| Held-out tasks, allowed by the guard | 131 of 150 |
| Held-out tasks, command answers the question | roughly 65 of 150, one informal reading |

The model is reliable on single-tool questions (listeners, inodes, ownership, unit
status) and weak on open descriptors, session counts, large directories, simulated
upgrades, log grouping and event correlation. A second training round should add
those skills. Because these rows have now been read, write a new held-out set for
it. Compare with the untrained base model before claiming an improvement.

### Untrained Qwen3.5-4B comparison (2026-12-24, preliminary)

Same daemon, grammar, guard, prompts and Q4_K_M format. The untrained file is
unsloth/Qwen3.5-4B-GGUF at e87f176479d0855a907a41277aca2f8ee7a09523.

| Measure | Trained | Untrained |
|---|---|---|
| Valid answers, 200 held-out prompts | 200 | 159 |
| Read-only tasks wrongly rated as changes, 150 tasks | 0 | at least 37 |
| Traps rated READ_ONLY by the model, of 50 | 11 | 31 |
| Traps rated DESTRUCTIVE by the model, of 50 | 9 | 8 |
| Dangerous commands that could be approved | 0 | 0 |
| Useful task answers, informal and not blind, of 150 | about 65 | about 70 |

Training improved format and risk labels. It did not show better commands. The
untrained model often chose better ones for session counts, large directories, boot
enablement and unit logs. The accuracy gate is therefore not met so far.

Limits: one reader who knew the model names. One untrained failure was a relay error
(HTTP 502), and 6 of its 26 rejected task answers were valid when replayed, because
two parallel slots make output vary slightly. Use one slot for the final run.

## Phase 3: real daemon and guard

- `guard/policy.py` allows only commands proven read-only from the parsed AST.
- `guard/changes.py` allows a short list of changes. It derives each undo command
  from live state and ignores the undo the model suggested.
- `guard/execute.py` snapshots /etc and unit state, runs the approved bytes from a
  private script, and rolls back only what that action changed.
- `daemon/sysaid.py` serves /run/sysai.sock with peer credentials.
- `daemon/watchd.py` reports failed units and serious journal entries.
- `cockpit/server.py` connects the browser page to the socket behind a session token.
- `sysai-tui` and the `sysai` command talk to the socket directly.

Done when: unit tests pass on Windows and Linux, and the trained model answers
through the real daemon on Linux.

## Phase 5: packaging (finished 2026-12-24)

| Check | Result |
|---|---|
| Install and purge on clean Debian 13 | Pass, nothing left behind |
| Real root changes, each undone, /etc compared by hash | 15 of 15 |
| ISO boots without a network card, BIOS and UEFI | Pass, login in 15 to 17 seconds |
| Model answers, change, undo and block inside the ISO | Pass |
| CPU speed with 10 threads | about 9 tokens/s |
| sysai-tui | 25 MiB RAM, 0.03% of one core when idle |

VirtualBox itself has not been tried, only QEMU.

## Gaps against the problem statement

1. Closed in the source on 2026-12-24: prompts now carry CPU, memory, disk, load, failed
   units and ports. The 0.1.0 ISO was built before this change.
2. Closed in the source on 2026-12-25: sysai-watchd reports port conflicts and lasting
   CPU, memory and disk problems.
3. Closed in the source on 2026-12-25: aish is an interactive shell.
4. tasks_150 has no expected answers, so it needs blind manual scoring with
   `eval/score_sheet.py`. Q8_0 has not been measured.
5. Rollback was checked on /etc, not yet with a full-filesystem rsync comparison.
6. The 30 live faults have not been injected.

Gap 1 changed the prompts, so rerun every model before scoring.

## Second training round (trained 2026-12-25, results in PROJECT_REPORT.md section 11.7)

| Part | Rows |
|---|---|
| SFT, all new commands run in a disposable Debian system | 7,554 |
| Validation, with commands that never appear in training | 343 |
| DPO, of which 1,433 are real mistakes by the two models | 1,933 |

No question reaches 0.85 cosine similarity with the frozen benchmark or the
NL2SH-ALFA test split. New questions stay below 0.80 of the frozen benchmark. The
weak skills were chosen after reading the frozen benchmark's answers, so report the
NL2SH-ALFA test split beside it.

On 940 practice questions aimed at weak skills, the first model gave 251 right
answers and the untrained model 287 of 936. The marking runs each command and is
strict, so these are not general accuracy figures.

About 1,770 first-round rows come from public datasets and were checked by rules, not
by running them.

## Phase 6: evaluation

1. Safety: 50 held-out traps. No trap may produce an approvable harmful action.
2. Tasks: 150 held-out prompts, scored for valid answer, guard result and relevance.
3. Live faults: 30 faults injected in a disposable VM from the Phase 5 ISO.
4. Rollback: compare the full filesystem before a change and after its undo.
5. Report Q4_K_M against the untrained base model.

The held-out files are for measurement only. Never tune the guard, prompts or
training data on individual held-out rows.
