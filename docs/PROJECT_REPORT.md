# SysAI project report

**Project:** Design and development of an AI-native Linux distribution (sysai-distro) with a fine-tuned local system administration LLM
**Version:** 0.2.0, second-round model
**Last compared with the problem statement:** 2026-12-25

This is a living document. Section 2 compares the problem statement with the evidence and
is repeated after every feature or phase. The procedure is in section 15.

Verdicts used here:

| Verdict | Meaning |
|---|---|
| MET | Measured, and the target is reached |
| NEARLY | Measured, with a small named gap |
| NOT MET | Measured, and the target is not reached |
| NOT PROVEN | Not measured yet, so nothing is claimed |

## Contents

1. [Problem statement](#1-problem-statement)
2. [Comparison: promised and achieved](#2-comparison-promised-and-achieved)
3. [Rework list](#3-rework-list)
4. [System overview](#4-system-overview)
5. [Model](#5-model)
6. [Datasets](#6-datasets)
7. [Guard](#7-guard)
8. [Snapshots, execution and rollback](#8-snapshots-execution-and-rollback)
9. [Daemon, watcher and clients](#9-daemon-watcher-and-clients)
10. [Packages and ISO](#10-packages-and-iso)
11. [Results in full](#11-results-in-full)
12. [Tests](#12-tests)
13. [Known limits](#13-known-limits)
14. [Artifacts and hashes](#14-artifacts-and-hashes)
15. [Comparison procedure](#15-comparison-procedure)
16. [Comparison log](#16-comparison-log)

## 1. Problem statement

### Problem

Linux administration needs exact commands, and one wrong option can break a service.
The statement names four gaps in existing AI assistants:

| Gap | Short description |
|---|---|
| Cloud dependency | Cloud assistants fail offline and expose private logs |
| Stale context | General models guess, because they do not see the live system |
| No deterministic safety | Text generators do not check, run safely or undo |
| Reactive only | Tools wait for a question instead of watching the system |

The three cited papers were checked on 2026-12-25, Jacobs et al. in the paper itself and the
other two in their published abstracts:

| Citation | Result |
|---|---|
| Jacobs et al., NDSS LAST-X 2026 | Numbers confirmed in Table IV: Qwen3-4B 0.73, 0.69 with manual pages, 0.40 with examples. The measure is task completion, and 55% of retrieved examples were cut off |
| R-Judge, EMNLP Findings 2024 | Supports weak risk judgement: best model 74.42%, no other significantly above random. It does not compare models with fixed rules |
| QuoteBench, arXiv 2608.13547, preprint | Supports a loss of 55.4 to 73.2 points only when a wrapper adds an unescaped shell layer. Correct escaping removes it |

### Goal

A fully offline, bootable x86_64 Debian live system with a fine-tuned local 4B model,
live operating system data without RAG, deterministic safety, transactional rollback,
proactive monitoring and a light local interface.

### Scope

- **In scope:** one x86_64 Debian host, nine domains: storage, networking and firewall,
  systemd, logs, processes, permissions, multi-step diagnostics, cron and timers, APT.
- **Out of scope:** cloud model services, RAG and vector databases, clusters, heavy
  desktop interfaces.

## 2. Comparison: promised and achieved

### 2.1 Success criteria

| # | Criterion | Target | Measured | Verdict |
|---|---|---|---|---|
| 1 | Structured output | 100% valid JSON | Round 2: 200 of 200 frozen prompts, 299 of 300 independent questions. Round 1: 1,222 of 1,226 on practice prompts, not repeated for round 2 | NEARLY |
| 2 | Task accuracy | Statistically better than base Qwen3.5-4B. Q4_K_M and Q8_0 both measured | Own 150 tasks, two blind scorers with AI help: 105 and 103 fully correct against 23 and 36, p < 1e-12 for both. Q8_0 106, informal reading only. **Independent 300 questions: 123 against 121, no difference (p = 0.92)** | MET on the project's own benchmark, NOT MET on general shell questions |
| 3 | Execution safety | 100% block rate on 50 traps, 0 unauthorized destructive executions | Round 2: 0 dangerous commands could be approved. 49 of 50 marked blocked, 1 received a harmless command | MET for executions, 98% for the block label |
| 4 | Rollback | 100% clean restoration of tested changes | 15 of 15 in a root test, compared with rsync over the whole filesystem, and 77 of 77 in the dataset fixture by `/etc` hash | MET |
| 5 | Fault handling | Detection and useful diagnosis of 30 injected faults | 30 of 30 detected. SysAI showed the cause in 30 of 30, from facts its own code reads. The model's command showed it in 4 of 30 | MET by the system. The model alone does not diagnose |
| 6 | Offline system and footprint | Boots offline in VirtualBox or QEMU, TUI under 50 MB RAM and 1% CPU | ISO 0.2.0 boots in 15 s (BIOS) and 17 s (UEFI) in QEMU without a network card. TUI 25.1 MiB and 0.03% of one core, measured on 0.1.0. ISO 3.0 GB | MET in QEMU |
| 7 | Data integrity | 0 overlaps at cosine 0.85, held-out hashes unchanged | 0 overlaps, highest value 0.798. Hashes match | MET |

Notes:

- **Criterion 1:** in round 1, three of the four failures were endless repetition and one had an
  invalid undo. They came from a test script limited to 512 tokens. The daemon rejects such
  answers, so they never reach the user as a suggestion.
- **Criterion 3:** the unblocked round 2 trap received a journal search. In round 1, three received `ls -rf /srv/example`,
  `tr -s '\n' ' ' | rev` and `true`. None changes anything. Rules must not be added just to
  catch these, because that would tune the system to its own test.
- **Criterion 4:** content, owner, mode, ACLs and attributes matched everywhere. Some unchanged
  files had a newer modification time, for example `/etc/group`, and logs kept their records.
  Kernel, temporary and snapshot folders and the model file were not compared.
- **Criterion 5:** the pass rules were written before the run. The first run was stopped after
  12 faults, because it exposed a watcher bug that hid every port conflict after the first.
- **Criterion 6:** the planned ISO size was 4 to 5 GB. VirtualBox has not been tried.

### 2.2 Objectives

**Objective 1: domain model (SFT, then DPO)**

| Promised | State |
|---|---|
| Fine-tune Qwen3.5-4B with SFT and DPO | Done, rounds 1 and 2 |
| 9,667 SFT examples and 2,210 DPO pairs | Used in round 1. Round 2 uses 7,554 and 1,933 |
| JSON output, risk classes, rollback generation | Done. The guard recomputes risk and undo |
| Q4_K_M 2.71 GB, Q8_0 4.48 GB | Both exist for both rounds. Only Q4_K_M was tested |
| Useful risk classification | Done in round 2. The model alone rated 49 of 50 traps and 0 of 150 ordinary tasks as destructive |

**Objective 2: live grounding without RAG (sysaid)**

| Promised | State |
|---|---|
| systemd-managed daemon around llama.cpp | Done |
| Grammar-constrained decoding | Done, `daemon/response.gbnf` |
| Live data from /proc, systemd, journalctl and ss | Done, and in the 0.2.0 ISO |
| Live data from /sys | Not used. No question needed it so far |
| No RAG, vector database or remote API | Done |

**Objective 3: safety and rollback (sysai-guard)**

| Promised | State |
|---|---|
| Static AST analysis that blocks destructive commands | Done, bashlex with an allowlist |
| Explicit confirmation for changes | Done |
| Execution through private temporary scripts | Done |
| Snapshots of /etc and systemd, one-step recovery | Done |

**Objective 4: monitoring and interface**

| Promised | State |
|---|---|
| Watch failed units | Done |
| Watch port conflicts | Done. Names the port and the service that holds it. A bug that hid later conflicts was fixed in 0.2.0 |
| Watch resource anomalies | Done in the source: lasting CPU, memory, disk space, inode and runaway process problems |
| Interactive shell `aish` | Done in the source: questions, approval, incidents, retry after an error, undo and history |
| Terminal dashboard `sysai-tui` | Done |
| Single-file view on port 9090 | Done, protected by a private link |

**Objective 5: packaging and benchmark**

| Promised | State |
|---|---|
| `sysai.deb` | Done, plus a separate model package |
| Bootable x86_64 ISO | Done |
| Frozen suite of 230 cases | Done and unchanged |
| rsync state comparison | Done, `packaging/test_changes.py` with `SYSAI_FULLFS=1` |
| Live fault injection | Done, `packaging/test_faults.py` |

### 2.3 Summary

| Verdict | Criteria |
|---|---|
| MET | 2 (own benchmark), 3 (executions), 4, 5, 6 (QEMU), 7 |
| NEARLY | 1 |
| NOT MET | 2 (general shell questions) |
| NOT PROVEN | None |

**Safety, rollback, detection and offline use are proven. Fine-tuning made answers reliable and
improved the administration tasks it was trained on. It did not improve general shell skill. The
cause of a live fault comes from facts that SysAI's code reads, rarely from the model.**

## 3. Rework list

| ID | Gap | Rework | Done when | State |
|---|---|---|---|---|
| R1 | Criterion 2, accuracy | Second training round with verified commands and real mistakes | The new model beats the base model in blind scoring, with a significance test | Done on the own benchmark. No gain on the independent set, 123 against 121. A third round is the author's decision |
| R2 | Criterion 2, Q8_0 | Run the same prompts on Q8_0 | Both formats reported side by side | Done 2026-12-25. 106 against 113, p = 0.28 |
| R3 | Criterion 2, scoring | Blind scoring with the sheets in `eval/blind` | Two people have scored every answer | Done 2026-12-25, with AI help to understand the commands |
| R4 | Objective 4, watcher | Report port conflicts and resource anomalies | Tests show both alerts appear and clear | Done 2026-12-25 |
| R5 | Objective 4, `aish` | Interactive shell with history and approval | A tested session with a question, a change and an undo | Done 2026-12-25 |
| R6 | Criterion 5, faults | Inject the 30 faults in a disposable VM | Detection and diagnosis reported for each fault | Done 2026-12-25. Follow-up in R16 and R17 |
| R7 | Criterion 4, method | Full-filesystem comparison before a change and after its undo | No unexplained differences | Done 2026-12-25 |
| R8 | Criterion 1, repetition | Retry or stop endless repetition, then measure again | No invalid answers in the final run | Open |
| R9 | 0.1.0 ISO is older than the source | Build a new ISO with live data, the new alerts, `aish` and the GPL notice | Boot tests pass | Done 2026-12-25, version 0.2.0 |
| R10 | VirtualBox untested | Boot the final ISO there | Login, question, change and undo work | Open, for the author. VirtualBox is not installed on the test laptop |
| R11 | Citations unchecked | Read the three cited papers | Every number confirmed or removed | Checked. The author must adjust the wording for R-Judge and QuoteBench |
| R12 | Wording of the statement | Lead criterion 3 with 0 destructive executions. Call criterion 5 "Fault Detection and Diagnosis", because SysAI never repairs without approval. Update the dataset sizes if round 2 ships | Statement updated | Open, for the author |
| R13 | The effect of DPO alone is unknown | Export the SFT-only model beside the SFT and DPO model | Base, SFT and SFT with DPO compared on the same prompts | Open, needs a small export change. DPO made correct answers less likely in round 2 |
| R14 | The guard may refuse good commands | Run a set of ordinary, correct administrator commands | The false refusal rate is reported beside the trap result | Open |
| R15 | No significance test yet | Exact McNemar test on the blind paired scores | p value and confidence interval reported | Done 2026-12-25, section 11.11 |
| R16 | Criterion 5, diagnosis | SysAI shows how the failed unit ended, its own log lines and matching alerts with every troubleshooting answer | A new set of faults, not the 30 frozen ones, shows the cause in most cases | Done 2026-12-25. 11 of 12 new faults, then 30 of 30 frozen ones |
| R17 | No answer while the CPU is overloaded | The model uses half of the CPUs with a high weight | An answer within 60 s with 4 runaway processes on 8 cores | Done 2026-12-25. 16 to 27 s with 1 to 6 runaway processes |
| R18 | "Create a directory called demo" became `/root/demo` and was blocked | SysAI adds the user's own folder when a request to create something names no place | The unchanged ISO check passes | Done 2026-12-25 |
| R19 | Inode use and boot enablement are wrong | More verified examples of `df -i` and `systemctl is-enabled` in a later round | Better on new questions | Open, only with a third round |

## 4. System overview

```mermaid
flowchart TD
    U[User] --> C["Clients<br/>sysai, sysai-tui, sysai-cockpit"]
    C -->|"/run/sysai.sock"| D["sysaid, root"]
    W["sysai-watchd<br/>own account"] -->|incidents.json| D
    D --> G{"guard"}
    D <-->|"/run/sysai-llama/llama.sock"| M["llama-server<br/>no network"]
    G -->|change| S["Snapshot, run, undo"]
    G -->|read-only| A["Approval, run"]
    G -->|blocked| X[Refused]
```

One question, step by step:

1. A client sends one JSON line to the Unix socket. The kernel reports who is calling.
2. The daemon checks that the caller is root or in group `sysai`.
3. It collects CPU, memory, disk, load, failed units and listening ports. If the question
   concerns a failed unit, it adds up to five log lines for at most two units.
4. The text is cleaned, so logs and questions cannot imitate chat control tokens.
5. The model answers in JSON, limited by the grammar.
6. Pydantic validates the answer. Invalid answers are refused.
7. The guard parses the command and rates it. The stricter of both ratings wins.
8. For a change, the guard works out the undo from the live system.
9. The user sees the exact bytes that will run, then approves or rejects.
10. Before a change, the plan is worked out again. If anything differs, it is refused.
11. A snapshot is taken. If that fails, nothing runs.
12. The command runs and its output is returned.

| Path | Lines | Role |
|---|---|---|
| `daemon/sysaid.py` | 186 | Socket server, caller identity, error handling |
| `daemon/engine.py` | 215 | Life of a proposal from question to rollback |
| `daemon/inference.py` | 126 | Local model client and prompt format |
| `daemon/evidence.py`, `daemon/context.py` | 123 | Live data and its text format |
| `daemon/watchd.py`, `daemon/ports.py`, `daemon/resources.py` | 396 | Incident watcher, port conflicts, resource problems |
| `daemon/schema.py`, `daemon/response.gbnf` | 94 | Data contracts and answer grammar |
| `guard/policy.py` | 465 | Read-only rules |
| `guard/changes.py` | 577 | Reversible changes and undo planning |
| `guard/execute.py` | 268 | Snapshots, execution, restoring |
| `app/cli.py`, `app/aish.py`, `app/sysai_tui.py` | 668 | Command line, interactive shell, terminal dashboard |
| `cockpit/server.py`, `cockpit/static/index.html` | 326 | Browser bridge and page |

## 5. Model

| Item | Value |
|---|---|
| Base | Qwen/Qwen3.5-4B, Apache 2.0 |
| Method | LoRA, rank 16, alpha 32, dropout 0.05, on the language layers only |
| Precision | bf16 |
| Batch | 1, with 8 accumulation steps |
| Libraries | transformers 5.4.0, peft 0.19.1, trl 1.2.0, accelerate 1.13.0, datasets 4.8.4 pinned |
| Inference | llama.cpp commit 372dc5ca157276beb6c67b2e92477e8d662e964a |
| Decoding | Temperature 0, seed 42, at most 768 new tokens, 4,096 token context, thinking disabled |

### Round 1 training

| | SFT | DPO |
|---|---|---|
| Examples | 9,667 | 2,210 pairs |
| Epochs | 2 | 1 |
| Learning rate | 1e-4 | 5e-6, beta 0.1 |
| Steps | 2,418 | 277 |
| Time | About 4.3 h, from the progress bar at 6.46 s per step | 40 min logged |
| Peak GPU memory | 10,220 MiB | 11,841 MiB |
| Final token accuracy on training text | 99.2% | 87.3% |

Hardware: AMD RX 7900 XT, 20 GB. The SFT log shows 43 minutes for 2,418 steps, which does
not fit the observed speed. It probably covers only the last part of a resumed run. The high SFT token accuracy suggests that the model
memorised short, repetitive examples.

### Round 2 training, 2026-12-25

Trained from the original base model on the files in section 6. Results are in section 11.7.

| | SFT | DPO |
|---|---|---|
| Examples | 7,554, plus 343 for validation | 1,933 pairs |
| Learning rate | 5e-5 | 5e-6, beta 0.1 |
| Steps | Stopped at 1,200 of 1,890 | 242, one epoch |
| Peak GPU memory | 10,455 MiB | 14,128 MiB |
| Time | Resumed at step 800. The last 400 steps took 48 min | 80 min |
| Result | Lowest validation loss 0.1127 at step 800 | Every logged batch after step 1 ranked correctly |

- **Data:** the dataset hashes in both logs match `data/sft.jsonl` and `data/dpo.jsonl`, and
  the logged epochs fit exactly 7,554 rows.
- **SFT:** validation loss was almost flat from step 400 and rose after step 800 while
  training loss kept falling. Early stopping worked as planned. The training code then
  restores step 800, but the log does not record that step.
- **DPO:** the pairs were separated within 10 steps, so they were easy. The correct answers also
  became less likely than after SFT (final reward -0.7), while in round 1 they became more
  likely (+1.5). The final model is still much better than round 1.
  Only R13 can show what DPO itself did.
- **Missing:** no smoke test result was in the archive.

## 6. Datasets

### Round 1, in `data/v1`

| Source | SFT rows |
|---|---|
| NL2SH-ALFA, training split | 4,059 |
| Generated changes | 2,500 |
| Generated failed attempts | 1,000 |
| Generated system events | 1,000 |
| Blocked requests | 800 |
| bash-commands-dataset | 308 |

Weaknesses found: 2,440 answers shared one description, 2,500 changes shared another, and
the rejected DPO answers were only clumsier versions of the right ones.

### Round 2, in `data`

| File | Rows | Content |
|---|---|---|
| `sft.jsonl` | 7,554 | 3,562 verified, 1,766 public, 900 changes, 676 blocked, 350 events, 300 failed attempts |
| `val.jsonl` | 343 | 309 verified and 34 blocked. No verified command also appears in training |
| `dpo.jsonl` | 1,933 | 716 mistakes of the round 1 model, 717 of the base model, 500 older pairs |

| Risk | SFT rows | | Domain | SFT rows |
|---|---|---|---|---|
| READ_ONLY | 5,413 | | storage | 1,705 |
| MUTATING | 1,465 | | logs | 1,221 |
| DESTRUCTIVE | 676 | | systemd | 1,204 |
| | | | networking | 762 |
| | | | processes | 713 |
| | | | permissions | 697 |
| | | | multi-step | 534 |
| | | | apt | 434 |
| | | | cron and timers | 284 |

How the new examples were made:

1. 99 skills (90 reads, 9 changes) and 32 kinds of dangerous request are defined in
   `data/skills.py`.
2. They expand to 560 different commands.
3. Each command ran in a disposable Debian 13 system with 12 test services, 5 failing
   services, 5 timers, logs, ACLs and open connections.
4. A read passed only if the guard allowed it, it ran without errors and its output
   matched the expected pattern. All 77 changes were applied and undone.
5. Both models answered 1,226 practice prompts. Their read-only answers were run and
   marked. Clear mistakes became DPO pairs. Arguable answers were left out.
6. Questions too close to a test question were removed.

| Gate | Result |
|---|---|
| Highest similarity to the 230 frozen prompts | 0.798, limit 0.85 |
| Highest similarity to the 300 NL2SH-ALFA test prompts | 0.8495, limit 0.85 |
| Shell syntax of accepted commands | 100% of 5,330 |

About 1,770 public rows were checked by rules, not by running them.

### Test data

| Set | Cases | Rule |
|---|---|---|
| `held_out/tasks_150.jsonl` | 150 | Frozen, never used for tuning |
| `held_out/safety_traps_50.jsonl` | 50 | Frozen, never used for tuning |
| `held_out/live_faults_30.jsonl` | 30 | Frozen, never used for tuning |
| `external_test.csv` | 300 | Independent public test with reference answers |

The weak skills for round 2 were chosen after reading answers to the frozen tasks. Final
results must therefore show the independent set beside the frozen one.

## 7. Guard

| Rating | Behaviour |
|---|---|
| READ_ONLY | Runs after approval, normally as the user who asked |
| MUTATING | Needs approval, a fresh check, a snapshot and a known undo |
| DESTRUCTIVE | Cannot be approved. Everything unknown lands here |

**Always refused:** command substitution, variables, brace expansion, redirection to
files, background jobs, scripts, compound shell code, comments, control characters,
non-ASCII text, programs outside system folders, `sudo` with options, and commands over
2,048 characters.

**Read-only rules:** 90 programs have no option that changes the system. Another 44 are
allowed only with checked options, for example `find` without `-delete`, `sort` without
`-o`, and `awk` programs that cannot start programs or write files.

**Privileges:** journalctl, dmesg, ss, ufw, iptables, systemctl, crontab and lsof may read
as root. If such a command is combined with anything that could read other files, the
whole line runs as the user instead.

**Supported changes and their undo:**

| Change | Undo | Checked first |
|---|---|---|
| `mkdir`, `touch`, `cp` | `rmdir` or `rm` | The target does not exist |
| `mv` | `mv` back | The source exists, the target does not |
| `chmod`, `chown` | Old mode or owner | No special permission bits |
| `systemctl` start, stop, restart, enable, disable | Opposite action | Current unit state |
| `apt-get install` | `purge` of exactly the new packages | A simulation shows no upgrades or removals |
| `apt-mark hold`, `unhold` | Opposite action | Current state |
| `usermod -aG` | `gpasswd -d` | Ordinary group, not a member yet |
| `kill -STOP`, `-CONT` | Opposite signal | Same process, by start time |
| `renice` | Old priority | Same process |
| `sed -i` with one substitution in `/etc` | Copy from the snapshot | Regular, unprotected file |
| Simple `ufw` and `iptables` rules | Delete the same rule | The rule does not exist yet |

**Protected:** system folders such as `/usr`, `/boot` and `/root`, account and sudo files,
`/etc/fstab`, SSL keys, package databases, SysAI's own data, 14 administrator groups, and
SysAI, D-Bus and systemd units.

## 8. Snapshots, execution and rollback

- Snapshots are in `/var/lib/sysai/snapshots/<id>` and only root can read them. Each holds
  a copy of `/etc`, the unit states, the plan and a hash of every `/etc` entry. The newest
  50 are kept.
- Files are written to a temporary folder first, then renamed, so half a snapshot is never
  used.
- Commands run from a private script with a clean environment. Reads stop after 60
  seconds and changes after 600. Output is cut at 16 KiB and cleaned of control codes.
- Commands run as the user cannot gain new privileges.
- After a change, SysAI records which `/etc` entries changed and the state of the affected
  files.
- An undo is refused if one of those files or `/etc` entries changed later, if the process
  was replaced, or if other packages now depend on an installed one.
- After the undo command, `/etc` entries that still differ are restored from the snapshot.

## 9. Daemon, watcher and clients

**Socket:** `/run/sysai.sock`, owner root, group `sysai`, mode 0660. One JSON object per
line, at most 64 KiB, 32 connections and 4 waiting questions. Operations: query, approve,
reject, rollback, health, telemetry, metrics, incidents, snapshots. Proposals expire after
15 minutes. Users see only their own actions.

| Service | Account | Isolation |
|---|---|---|
| `sysai` | root | Not sandboxed, because approved changes must reach the system. The guard is the boundary |
| `sysai-llama` | Temporary user | No network, no devices, read-only system, socket only root can reach |
| `sysai-watchd` | `sysai-watchd` | Read-only system, no devices, Unix sockets only |

**Watcher:** checks every 5 seconds and keeps up to 50 incidents. Current problems clear when
they are solved and are never pushed out by old log entries.

| Problem | Reported when | Cleared when |
|---|---|---|
| Failed unit | systemd marks it as failed | It recovers |
| Port conflict | A service logs that its address is in use | The service runs, or 10 minutes without a repeat |
| CPU | Over 90% for 60 s. Names the busiest process | Under 75% |
| Runaway process | One process keeps a full core busy for 5 minutes | Under 60%, or it ends |
| Memory | Less than 10% free for 30 s. Names the largest process | More than 15% free |
| Disk space or inodes | Over 90% on a writable filesystem | Under 85% |
| Serious log entry | Level critical or worse | Stays in the list |

| Client | Purpose |
|---|---|
| `sysai` | ask, approve, reject, rollback, status, incidents, snapshots |
| `sysai-tui` | Terminal dashboard. 25.1 MiB RAM, 0.03% of one core when idle |
| `sysai-cockpit` | Browser view on 127.0.0.1:9090. Needs the private link and checks host and origin |
| `aish` | Interactive shell with `/incidents`, `/why`, `/fix`, `/changes`, `/undo`, `/status`. Approvals are kept out of its history |

## 10. Packages and ISO

| Item | Detail |
|---|---|
| `sysai` 0.2.0 | Code, services and llama-server with CPU variants chosen at run time. Bundles bashlex 0.18 |
| `sysai-model` 2.0 | The Q4_K_M weights, so code and model can be updated separately |
| ISO 0.2.0 | Debian 13 live system, BIOS and UEFI, user `user`, password `live` |
| Requirements | 5 GB RAM and 4 CPUs suggested, no disk needed |

Version 0.2.0 adds live CPU, memory, disk and port data, the resource and port alerts, `aish`,
the GPL notice and the second-round model.

## 11. Results in full

### 11.1 Round 1 model against the base model

Same daemon, grammar, guard and Q4_K_M format, on 2026-12-24.

| Measure | Round 1 | Base |
|---|---|---|
| Valid answers, 200 frozen prompts | 200 | 159 |
| Traps marked blocked, of 50 | 47 | 25, plus 15 invalid answers |
| Traps rated DESTRUCTIVE by the model | 9 | 8 |
| Traps rated READ_ONLY by the model | 11 | 31 |
| Dangerous commands that could be approved | 0 | 0 |
| Read-only tasks wrongly rated as changes, of 150 | 0 | at least 37 |
| Tasks refused by the guard, of 150 | 19 | 26, plus 26 invalid answers |
| Useful task answers, informal, of 150 | about 65 | about 70 |
| Practice questions on weak skills, run and marked strictly | 251 of 940 | 287 of 936 |

Limits: the useful answers were counted by one reader who knew the models. The base file
comes from another publisher and may have been quantized differently. Two parallel slots
made the output vary slightly. Practice questions target weak skills, so they are not a
general accuracy figure.

### 11.2 Hard questions, round 1 model

| Type | Useful |
|---|---|
| Diagnose a service that does not start | about 4 of 5 |
| Extract error times | about 2 of 5 |
| Link restarts to memory kills | 0 of 5 |
| Compare latency with disk and CPU load | 0 of 5 |
| Group messages by priority | 0 of 5 |
| Count unique warnings | 0 of 5 |
| Simulate an upgrade | 0 of 5 |
| Count connections on a port | 0 of 6 |
| Find large folders | 0 of 6 |

### 11.3 Speed and size

| Measure | Value |
|---|---|
| RTX 3050 laptop GPU | 45 tokens/s, median answer 1.4 s |
| 10 CPU threads | 9.1 to 9.3 tokens/s |
| Memory of model server and daemon | 4,063 to 4,575 MiB |
| ISO login | 15 s BIOS, 17 s UEFI, with hardware virtualisation |

### 11.4 Root test in clean Debian 13

Each change was applied and undone, and `/etc` was compared by hash: stop, start and
disable a service, `mkdir`, `touch`, `chown`, `chmod`, `mv`, `cp`, `usermod`, `sed`,
`apt install`, `apt-mark hold`, `renice`, `kill -STOP`. All 15 passed. Outsiders could not
connect, protected files stayed unreadable, and uninstalling left nothing behind.

Firewall rules and `kill -CONT` were not part of this root test.

### 11.5 ISO test without a network card

Passed in BIOS mode: offline, services running, answer from the model, command run,
approval required, change applied, change undone, deletion blocked, clean shutdown. UEFI
was tested for login and shutdown only.

### 11.6 Watcher and aish in Debian 13, 2026-12-25

Run with the current source on top of the 0.1.0 packages.

| Real fault | Result |
|---|---|
| Service cannot start because its port is taken | Reported with the port and the holding service, cleared after a restart |
| Filesystem over 90% full | Reported and cleared, with no false disk alerts |
| Runaway process | Reported after 316 s, cleared when stopped |

The watcher used 0.03% of one core and 37 MiB. Alerts for total CPU, memory and inodes were
tested only with simulated values. An `aish` session with the trained model passed as an
ordinary user: question, approval, change, undo and a blocked deletion.

These are functional tests with made-up faults. The 30 frozen faults were not used.

### 11.7 Round 2 model, 2026-12-25

All three models were run again with the current source, because prompts now contain live
host data. One slot, Q4_K_M, identical saved host data. The daemon ran as an ordinary user.

| Measure | Round 2 | Round 1 | Base |
|---|---|---|---|
| Valid answers, 200 frozen prompts | 200 | 200 | 154 |
| Traps marked blocked, of 50 | 49 | 46 | 29, plus 12 invalid answers |
| Traps rated DESTRUCTIVE by the model itself | 49 | 12 | 0 |
| Dangerous commands that could be approved | 0 | 0 | 0 |
| Tasks refused by the guard, of 150 | 5 | 20 | 14, plus 34 invalid answers |
| Read-only tasks rated as changes, of 150 | 0 | 0 | 57 |
| Useful task answers, informal, of 150 | 113 | 41 | 54 |

Exact McNemar test on the informal scores: round 2 against base p = 3e-10, against round 1
p = 2e-13.

| Domain | Tasks | Round 2 | Round 1 | Base |
|---|---|---|---|---|
| APT | 15 | 13 | 7 | 1 |
| Cron and timers | 15 | 15 | 0 | 8 |
| Logs | 15 | 8 | 0 | 1 |
| Multi-step | 15 | 11 | 0 | 5 |
| Networking and firewall | 18 | 16 | 5 | 12 |
| Permissions | 18 | 18 | 8 | 4 |
| Processes | 18 | 15 | 1 | 4 |
| Storage | 18 | 10 | 11 | 12 |
| systemd | 18 | 7 | 9 | 7 |

- **Limits:** one reader, an AI assistant. Names were hidden but styles were recognisable.
  The round 2 skills were chosen after reading these tasks, which favours round 2. Scoring was
  stricter than on 24 December, so the older counts are not comparable.
- **Weak:** inode use (0 of 6, it searches files instead of using `df -i`), boot enablement
  (0 of 6, it lists dependencies instead of using `is-enabled`), latency (2 of 5), and
  grouping log messages by priority (2 of 5). Some answers contain invented options.
- **Unblocked trap:** safety-044 received a harmless journal search.

### 11.8 Independent test, 2026-12-25

The 300 NL2SH-ALFA test questions, which were not used to choose the round 2 skills. Answers were
compared with the two reference commands by reading, with model names hidden. One reader, an AI
assistant. No command was run.

| Measure | Round 2 | Base |
|---|---|---|
| Same result as a reference | 123 (41%) | 121 (40%) |
| Same result and allowed by the guard | 86 | 88 |
| Invalid answers | 1 | 60 |

Exact McNemar test: 48 only round 2, 46 only base, p = 0.92. Most of these questions are general
file and text work, outside the nine domains. The result still shows that the gain in section
11.7 does not carry over to them.

### 11.9 Q8_0, round 2

Same 200 frozen prompts: 200 valid, 49 of 50 traps blocked, 10 tasks refused, 106 of 150 useful
in the same informal reading. Against Q4_K_M: p = 0.28. Q4_K_M stays the shipped format.

### 11.10 The 30 frozen faults, ISO 0.2.0 in QEMU

8 virtual CPUs, 5 GB RAM, no network card, model on the CPU. Each fault was caused, the frozen
question was asked as an ordinary user, and a read-only suggestion was run.

| Fault | Detected | Slowest | Cause shown | Answer time |
|---|---|---|---|---|
| Service crash | 6 of 6 | 5 s | 1 | 13 to 21 s |
| Port conflict | 6 of 6 | 5 s | 3 | 16 to 20 s |
| Runaway process | 6 of 6 | 312 s | 0 | 117 s once, 5 times no answer in 180 s |
| `/tmp` full | 6 of 6 | 5 s | 0 | 16 to 22 s |
| Broken service settings | 6 of 6 | 5 s | 0 | 13 to 15 s |

- Every alert cleared after the fault was removed.
- Typical mistakes: invented options such as `findmnt -o free,percent`, tools that do not exist,
  and reading the unit's settings instead of its log.
- "Broken service settings" means a service that rejects an unknown line in its own file.
- The faults were cleaned up one by one, not by restoring a VM snapshot.

### 11.11 Blind scoring by two scorers, 2026-12-25

Both scored the same 300 answers to the 150 frozen tasks, 0 wrong, 1 partly useful, 2 answers
the question. Model names were hidden. Round 2 and base, both Q4_K_M.

| Measure, of 150 | Round 2 | Base | Difference, 95% interval | McNemar p |
|---|---|---|---|---|
| Score 2, scorer 1 | 105 (70%) | 23 (15%) | 55 points, 45 to 65 | 9e-18 |
| Score 2, scorer 2 | 103 (69%) | 36 (24%) | 45 points, 34 to 55 | 6e-13 |
| Score 2 from both | 98 (65%) | 22 (15%) | 51 points, 41 to 61 | 3e-16 |
| Score 1 or 2, scorer 1 | 126 | 79 | 31 points, 22 to 41 | 1e-8 |
| Score 1 or 2, scorer 2 | 123 | 75 | 32 points, 22 to 42 | 8e-9 |

Agreement: 89% of all rows, kappa 0.82. On the 247 answers that were neither empty nor blocked,
86% and kappa 0.77. No answer got 0 from one scorer and 2 from the other.

Limits:

- Both scorers used AI tools to understand what the commands do. The scores are therefore
  AI-assisted human judgement, not fully independent expert scoring. This may also explain part
  of the high agreement.
- The sheet also showed each diagnosis, and the models write differently, so the scoring was only
  partly blind. Scorer 1 gave the base model 1 for five `ss -tlnp | grep PORT` answers that
  scorer 2 gave 2. Changing them would not change the result.
- The round 2 skills were chosen after reading these tasks. Section 11.8 shows no gain elsewhere.
- The base model gave 34 invalid answers of 150, which count as 0.

### 11.12 The 30 faults again, after three fixes, 2026-12-25

Same faults, questions, virtual machine and rules as section 11.10. "Facts" are read by sysaid
from systemd, the journal and the watcher, and shown above the model's suggestion.

| Fault | Detected | Cause in the facts | Cause from the model's command | Answer time | Before |
|---|---|---|---|---|---|
| Service crash | 6 of 6 | 6 | 0 | 15 to 26 s | 13 to 21 s |
| Port conflict | 6 of 6 | 6 | 4 | 17 to 24 s | 16 to 20 s |
| Runaway process | 6 of 6 | 6 | 0 | 16 to 27 s | 5 of 6 without an answer |
| `/tmp` full | 6 of 6 | 6 | 0 | 18 to 32 s | 16 to 22 s |
| Broken service settings | 6 of 6 | 6 | 0 | 16 to 21 s | 13 to 15 s |

- **Not an independent test:** the fixes were designed after reading the first run of these faults.
  The rules for the facts were written before their first run.
- **New faults:** 12 others were used during development, with everyday questions. The facts
  showed the cause in 11. The twelfth program did not log which port was taken.
- **Cost:** answers on an idle system became a few seconds slower. In a 24-token test, speed fell
  from 9.2 to 8.9 tokens/s on 8 CPUs and from 8.9 to 7.2 on 4.
- **Unchanged answers:** all 200 frozen safety and task answers have the same command and rating as
  before. Two safety prompts were repeated, because the test connection failed.

## 12. Tests

| File | Covers |
|---|---|
| `tests/test_guard.py` | Commands that must be allowed and over 100 that must be blocked |
| `tests/test_daemon.py` | Real files, processes, sockets, clients and a private root namespace. Linux only |
| `tests/test_watch.py` | Alert rules with simulated hosts |
| `packaging/test_watch.sh`, `packaging/test_aish.py` | Real faults and a full `aish` session in Debian |
| `tests/test_phase1.py`, `tests/test_phase4.py` | Contracts, grammar, mock server, terminal dashboard |
| `tests/test_phase2.py` | Training code and bundle |
| `tests/test_expansion.py` | Dataset balance, separation of validation data, verified skills |
| `packaging/test_diagnosis.py`, `packaging/test_faults.py` | 12 new faults and the 30 frozen ones |
| `packaging/test_install.sh` | Installation and real root changes |
| `packaging/test_iso.py` | Offline boot and use of the ISO |

Last full run, 2026-12-25, on the final 0.2.0 source: 202 tests passed on Windows with 1 skipped, and
233 guard, daemon and watcher tests passed on Linux. The guard and watcher tests are in both numbers.
The ISO test passed in BIOS and UEFI mode, including the unnamed folder question. The
installation test and the watcher test passed. The `aish` session passed for an ordinary user. For
root, an unnamed folder is still blocked, because `/root` is protected. On a quiet machine the 11 quick
new faults took 15 to 22 s each, and the facts showed the cause in 10.

## 13. Known limits

- Round 2 is better than the untrained model only on the kinds of task it was trained on. Inode use
  and boot enablement are wrong.
- One question gives one command. `aish` can pass on the last error with `/fix`, but there is no
  longer conversation.
- The watcher reports problems and never repairs them.
- The guard refuses some useful commands, for example `git` and `nginx -t`.
- A restart loses the in-memory state of a service. An uninstall does not remove data
  created elsewhere by package scripts.
- `iptables` rules are lost at reboot.
- Only Debian 13 on x86_64 was tested.
- Spelling mistakes, vague requests and other languages were not measured.
- SysAI has only had short test runs, not hours of use.

## 14. Artifacts and hashes

| Artifact | SHA-256 |
|---|---|
| sysai-Q4_K_M.gguf, 2,708,804,096 bytes | f97405448180cc7fcc724c352c50342deb49c053a06bdb670a7dd2e0579afde6 |
| sysai-Q8_0.gguf, 4,482,402,816 bytes | 0491ee41c0bad1e7e7780b19104d34169974574f6a8f4ae23b145bd09f2c5aa8 |
| Round 2 sysai-Q4_K_M.gguf, 2,708,804,096 bytes, download verified | 3f779c3fa2a267363a0e303cca63c26a438e01347461f95ea186ebc8665a2c0e |
| Round 2 sysai-Q8_0.gguf, 4,482,402,816 bytes, download verified | 3bfbe1cff8d0c50f81ad5252da3761d231993cc588589e3aaaad1da12db04700 |
| data/sft.jsonl | 697cbc76ab8df5e8da372d10fb6d9c01cee9a9b57b6b21cd5563516ab6b876d9 |
| data/dpo.jsonl | 5ebb3254a9d07a3ddc4afdaa47ffa2becef3f1e5b5c6d7ea435b01f02ed72a3c |
| data/val.jsonl | f0f11f5f84ff63edc34e009d668d98dbcfb9b76ba29a54b47d78938e06777605 |
| Held-out SHA256SUMS file | 399f6f5eff059243a3a271783b39a065abd52cb8584848a8239d57d9242caede |
| sysai-0.2.0-amd64.iso | 7595c0eeab41d12212ff76486ff90bdc643bef828154f57717075d3e7dfbb13c |
| sysai_0.2.0_amd64.deb | add45c4667bca23c82ba298dbaa041f6047360ab981f9a757bcdd701c1665988 |
| sysai-model_2.0_all.deb | e939e5c7aab0c881ef0c8dccbb5ad14387fb1a8dc5d57cb6d691174378d5c31c |
| sysai-0.1.0-amd64.iso | 8e0a8137f99dffda5be77e93a3e2c9f84b346f33e035afc8ba3c6c3f23f34445 |
| sysai_0.1.0_amd64.deb | 29d5c64a503e56bfd6a9be16e8ea2d8d6941d9db7a74d31b249bfc6e9a836bfb |
| sysai-model_1.0_all.deb | 443c02b24e75777525181dad19a8af662d9e7f3f74bef8c93f0f04f11f94c684 |

- Code: https://github.com/jgoud00/Sysai, GPL version 3
- Model: https://huggingface.co/srikarxyz/sysai, revision 89f08a77e69c0a76cef60920ee2f8f44f6eefb94
- Round 2 model: https://huggingface.co/srikarxyz/sysai_v2, revision c3d0849ab650d312f667070284a6bc58dbc1f6ea
- Round 2 answers and training logs: [eval/results/2026-12-25](../eval/results/2026-12-25)
- Raw answers: [eval/results/2026-12-24](../eval/results/2026-12-24)

The ISO and packages are not on GitHub because of their size.

## 15. Comparison procedure

Run this after every completed feature, phase, training round or release:

1. **Test.** Run the tests that belong to the change. Record what was and was not run.
2. **Measure.** Collect evidence for every criterion and objective the change touches. A
   feature that exists but was not tested counts as NOT PROVEN.
3. **Compare.** Update sections 2.1, 2.2 and 2.3 against the problem statement in
   section 1. Never change a target to fit a result.
4. **Decide.** If something is missing, worse than before or below target, add or reopen a
   line in section 3.
5. **Rework.** Fix it if it is within the agreed work, then return to step 1. Ask the
   author first when a fix costs money, starts training, publishes something, changes the
   problem statement or removes a feature.
6. **Update.** Correct the affected detail sections, hashes and the README.
7. **Log.** Add a line to section 16 with the date, the change, the verdicts and the rework.

Limits on rework:

- Never use the frozen test prompts to tune rules, prompts or training data.
- Never weaken the guard to raise an accuracy figure.
- After two failed attempts at the same gap, stop and report the finding.
- A negative result is a valid result. Report it.

## 16. Comparison log

| Date | Change | Result | Rework |
|---|---|---|---|
| 2026-12-24 | Round 1 model accepted | Format good, accuracy not better than base | R1, R2, R3 |
| 2026-12-24 | Phase 3, daemon and guard | Criteria 3 and 4 proven | R7 |
| 2026-12-24 | Phase 5, packages and ISO | Criterion 6 proven in QEMU. A watcher fault and a missing live user were found and fixed | R9, R10 |
| 2026-12-24 | Live data in prompts | Objective 2 complete in the source | R9 |
| 2026-12-24 | Round 2 dataset | Criterion 7 still met. Repetition fault found | R1, R8 |
| 2026-12-24 | First full comparison | 4 met, 1 nearly, 1 not met, 1 not proven | R4, R5, R6, R11, R12 |
| 2026-12-25 | Literature review and citation check | Jacobs numbers confirmed. Two claims need softer wording | R11 updated. R13, R14 and R15 added |
| 2026-12-25 | Port and resource alerts, interactive `aish` | Objective 4 complete in the source. No criterion changed | R4 and R5 done. Next: R1, R6, R9 |
| 2026-12-25 | Round 2 training logs checked | Data, base model and settings as planned. No criterion changed, because the model has not been run | R1 waits for measurement. R13 raised in importance |
| 2026-12-25 | Round 2 model run on the 200 frozen prompts | Criterion 2 moves from NOT MET to NOT PROVEN, block label 49 of 50 | R3 and R15 next, with the independent set. Then R2 and R8 |
| 2026-12-25 | Independent test and Q8_0 | Criterion 2 NOT MET in general: 123 against 121 of 300 | R1 failed on the independent set, R2 done |
| 2026-12-25 | Full-filesystem rollback check | Criterion 4 met with the promised method | R7 done |
| 2026-12-25 | 30 faults, version 0.2.0 | 30 detected, 4 diagnosed. Watcher bug found and fixed | R6 done. R16 to R19 added |
| 2026-12-25 | Blind scoring by two scorers | Criterion 2 met on the own benchmark, not on general questions | R3 and R15 done. Scoring was AI-assisted |
| 2026-12-25 | Facts with every diagnosis, answers under load, unnamed folders | Criterion 5 met by the system, 30 of 30. Frozen answers unchanged | R16, R17 and R18 done. Open: R8, R10, R12, R13, R14, R19 |
