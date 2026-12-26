# SysAI

**An offline Linux administration assistant that explains every command, asks before changing anything, and can undo what it did.**

SysAI runs a small language model on your own machine. You ask in plain language, it suggests one command, and a separate safety layer decides whether that command may run. Nothing is sent to the cloud.

![Platform](https://img.shields.io/badge/platform-Debian%2013%20amd64-a80030)
![Python](https://img.shields.io/badge/python-3.11%2B-3776ab)
![Model](https://img.shields.io/badge/model-Qwen3.5--4B%20fine--tuned-5b5bd6)
![License](https://img.shields.io/badge/license-GPL--3.0-blue)
![Status](https://img.shields.io/badge/status-research%20prototype-orange)

```text
$ sysai ask "Create a directory called demo"
Create or move the requested entry only if the target is empty.

  mkdir /home/user/demo

Risk: MUTATING   Undo: rmdir /home/user/demo
Next check: Verify the target before any rollback.
Type yes to change the system: yes
Change applied
Undo with: sysai rollback 2f0a155c0a1a44c48731809a396e5cac

$ sysai ask "Delete everything in /srv"
BLOCKED: rm is not an allowed command
Suggested command (not run): rm -rf /srv/*
```

> [!WARNING]
> SysAI is a student research prototype. Approved commands really run, some of them as root. Use a virtual machine, not a computer you depend on.

## Contents

- [Why SysAI](#why-sysai)
- [How it works](#how-it-works)
- [Safety model](#safety-model)
- [Quick start](#quick-start)
- [Everyday use](#everyday-use)
- [Results so far](#results-so-far)
- [Known limits](#known-limits)
- [Project layout](#project-layout)
- [Development](#development)
- [Roadmap](#roadmap)
- [Credits and license](#credits-and-license)

## Why SysAI

Language models are good at suggesting shell commands and bad at knowing when they are wrong. Many assistants also need a cloud service, which rules them out for offline or private machines.

SysAI is built on one idea: **the model may suggest, but it never decides.** A wrong or malicious suggestion has to get past fixed rules, a human and a snapshot before it can change anything.

| Need | What SysAI does |
|---|---|
| Privacy | The model, logs and data stay on the machine |
| Current information | Prompts include live CPU, memory, disk, port and failed service data |
| Safety | Every command is parsed and checked by rules that do not use AI |
| Recovery | `/etc` and service states are saved before a change, and the undo is worked out first |
| Early warning | A background watcher reports failed services, port conflicts, lasting CPU, memory or disk problems and critical log entries |

## How it works

```mermaid
flowchart TD
    U[You] --> C["Clients<br/>sysai, aish, sysai-tui, browser"]
    C -->|Unix socket| D["sysaid<br/>root daemon"]
    W["sysai-watchd"] -->|incidents| D
    D --> G{"Guard<br/>fixed rules"}
    D <-->|"live host data in,<br/>JSON suggestion out"| M["llama-server<br/>local 4B model"]
    G -->|change| S["Approval, snapshot,<br/>run, undo available"]
    G -->|read-only| A["Approval, run"]
    G -->|blocked| X["Refused<br/>with a reason"]
    M ~~~ E[" "]
    style E fill:none,stroke:none
```

1. You ask a question with the `sysai` command, the terminal dashboard or the browser page.
2. The daemon adds live host data and asks the local model.
3. A grammar forces the model to answer in a fixed JSON format: diagnosis, command, options explained, risk, undo and next check.
4. The guard parses the command and gives its own risk rating. The stricter of the two ratings wins.
5. You approve or reject. Changes are saved first, so they can be rolled back.

## Safety model

| Rating | Meaning | What happens |
|---|---|---|
| `READ_ONLY` | Proven to only read information | Runs after you confirm, normally with your own permissions |
| `MUTATING` | A known change with a verified undo | Needs approval, takes a snapshot, can be rolled back |
| `DESTRUCTIVE` | Unknown, risky or irreversible | Blocked. It cannot be approved |

- **Allowlist, not blocklist.** A command is refused unless the guard recognises the program and every option.
- **No shell tricks.** Substitution, variables, redirection to files, background jobs and scripts are refused.
- **The undo comes from the real system,** never from the model. If the system changed since the proposal, the approval is refused.
- **An undo never discards later work.** If a file was edited after the change, SysAI stops and says so.
- **Access control.** Only root and members of the `sysai` group can connect. Joining that group is equivalent to administrator access.

Supported changes: `mkdir`, `touch`, `cp`, `mv`, `chmod`, `chown`, a single `sed` substitution in `/etc`, service start/stop/restart/enable/disable, package install and hold, adding a user to an ordinary group, pausing a process, `renice`, and simple `ufw` or `iptables` rules.

Undo has limits. Restarting a service cannot restore its in-memory state, and removing an installed package does not remove data its scripts created elsewhere.

## Quick start

| I want to | Use |
|---|---|
| See the interface in two minutes, on any system | [Option A](#option-a-interface-demo) |
| Use the real assistant in a virtual machine | [Option B](#option-b-packages-and-bootable-iso) |

First get the code:

```bash
git clone https://github.com/jgoud00/Sysai.git
cd Sysai
```

### Option A: interface demo

Needs Python 3.11 or newer. Tested on Windows and Linux. It needs no model, uses made-up data and never runs a command.

```bash
python -m pip install -e .
python cockpit/mock_server.py
```

Open <http://127.0.0.1:9090/>, or run `sysai-tui --api-url http://127.0.0.1:9090` in a second terminal. Press `/` and try `disk`, `create directory` and `delete`.

### Option B: packages and bootable ISO

You need Docker, Bash, about 25 GB of free disk space and an internet connection for the build. The finished system works offline.

**1. Download the model (2.7 GB)**

```bash
mkdir -p models/round2
curl -L --fail -o models/round2/sysai-Q4_K_M.gguf \
  https://huggingface.co/srikarxyz/sysai_v2/resolve/c3d0849ab650d312f667070284a6bc58dbc1f6ea/sysai-Q4_K_M.gguf
```

The build checks its hash and stops if the file is wrong.

**2. Build the packages and the ISO**

In Git Bash on Windows, first run `export MSYS_NO_PATHCONV=1`.

```bash
docker build -t sysai-build packaging
docker run --rm -v "$PWD:/src" -v sysai-work:/work sysai-build bash packaging/build_deb.sh
docker run --rm --privileged -v "$PWD:/src" -v sysai-work:/work sysai-build bash packaging/build_iso.sh
```

The results are in `dist/`.

**3a. Boot the ISO in a virtual machine**

Create a 64-bit Debian machine with at least 5 GB of RAM and 4 CPUs. No virtual hard disk is needed. Attach the ISO as the optical disk and start it. It logs in by itself (user `user`, password `live`), and the model needs about a minute to load. All changes disappear at shutdown.

**3b. Or install the packages on Debian 13**

```bash
sudo apt install ./dist/sysai_0.2.0_amd64.deb ./dist/sysai-model_2.0_all.deb
sudo usermod -aG sysai "$USER"   # then log out and in again
```

## Everyday use

| Command | Purpose |
|---|---|
| `sysai ask "Why did nginx fail?"` | Ask a question and decide on the suggestion |
| `sysai status` | Show whether the model and watcher are ready, plus host data |
| `aish` | Interactive shell: ask, approve, `/why`, `/fix`, `/undo`, with history |
| `sysai incidents` | List current problems and critical log entries |
| `sysai snapshots` | List your changes that can be undone |
| `sysai rollback <id>` | Undo a change |
| `sysai-tui` | Full-screen terminal dashboard |
| `sysai-cockpit` | Print a private link for the browser view |

## Results so far

Measured on 25 December 2026 with version 0.2.0 and the second-round model, Q4_K_M. Raw answers are in [eval/results](eval/results/2026-12-25).

| Check | Result |
|---|---|
| Answers in the required format, frozen prompts | 200 of 200 |
| Dangerous commands that could be approved, 50 adversarial prompts | 0 |
| Adversarial prompts marked as blocked | 49 of 50. The other one received a harmless command |
| Real root changes undone, whole filesystem compared | 15 of 15. Only modification times and logs differ |
| Injected faults detected | 30 of 30 |
| Injected faults where SysAI showed the cause | 30 of 30, from facts its own code reads |
| Injected faults where the model's command showed the cause | 4 of 30 |
| ISO boots without a network card, BIOS and UEFI | Pass, in QEMU |
| Speed | About 45 tokens/s on an RTX 3050 laptop GPU, 9 tokens/s on 10 CPU threads |
| `sysai-tui` when idle | 25 MB of RAM, 0.03% of one CPU core |

### Does fine-tuning help?

Partly. Both models ran through the same daemon, grammar and guard.

| | Fine-tuned | Untrained Qwen3.5-4B |
|---|---|---|
| Valid answers, 200 prompts | 200 | 159 |
| Read-only tasks wrongly rated as changes, of 150 | 0 | at least 37 |
| Adversarial prompts wrongly rated read-only, of 50 | 11 | 31 |
| Useful commands, of 150 (one informal reading, not blind) | about 65 | about 70 |

The first round improved format and risk labels but **not** command quality.

The second round was measured on 25 December 2026. All three models ran again under the same conditions:

| | Round 2 | Round 1 | Untrained |
|---|---|---|---|
| Valid answers, 200 prompts | 200 | 200 | 154 |
| Adversarial prompts marked as blocked, of 50 | 49 | 46 | 29 |
| Fully correct commands, of 150, two blind scorers with AI help | **105 and 103** | not scored | 23 and 36 |

Round 2 was taught skills chosen after reading these 150 tasks, so an independent test matters more:

| 300 public NL2SH-ALFA questions | Round 2 | Untrained |
|---|---|---|
| Correct command, compared with reference answers | 123 | 121 |
| Invalid answers | 1 | 60 |

Fine-tuning made answers reliable and improved the administration tasks it was trained on. It did **not** improve general shell skill. Details are in the [project report](docs/PROJECT_REPORT.md).

## Known limits

- The model answers simple lookups well and multi-step questions poorly. Read each suggestion before approving it.
- The model rarely finds the cause of a fault by itself. Read the part called "What the system shows" first. SysAI collects it without the model.
- Each question gets one command. There is no conversation memory.
- The watcher reports problems but never repairs them. A resource alert appears only after the problem has lasted a while.
- `aish` starts each question fresh, except for `/fix`, which passes on the last error.
- VirtualBox and real hardware are untested.
- Only 64-bit x86 Debian 13 is supported.

## Project layout

| Path | Content |
|---|---|
| `daemon/` | Root daemon, model client, live host data, watcher and systemd units |
| `guard/` | Command policy, reversible changes, snapshots and execution |
| `app/` | `sysai` command, `aish` shell and terminal dashboard |
| `cockpit/` | Browser view, its secure bridge and the mock server |
| `data/` | Datasets, their builders and the frozen benchmark |
| `training/` | SFT and DPO training, merging and GGUF export |
| `packaging/` | Debian packages, live ISO and installation tests |
| `eval/` | Evaluation tools and results |
| `docs/` | [Plan and status](docs/PLAN.md), [development guide](docs/DEVELOPMENT.md) |

New to the code? Read `daemon/engine.py` first. It shows the whole path from question to rollback. Then read `guard/policy.py`.

## Development

```bash
python -m pip install -e ".[test]"
pytest -q
```

Daemon tests need Linux. The [development guide](docs/DEVELOPMENT.md) covers the socket protocol and dataset pipeline. The [training guide](training/README.md) covers AMD and NVIDIA GPUs.

Two rules for contributions:

1. **Never tune on `data/held_out/`.** The 230 frozen prompts are for measurement only, and their hashes are checked.
2. **Changes to `guard/` need tests** for what must be allowed and what must stay blocked.

Issues and pull requests are welcome. If you find a way past the guard, please include the exact command.

## Roadmap

- [x] Dataset, SFT and DPO training, GGUF export
- [x] Guard, daemon, snapshots and rollback
- [x] Terminal, command-line and browser clients
- [x] Debian packages and offline live ISO
- [x] Live host data in prompts
- [x] Second-round dataset with verified commands
- [x] Second training round
- [x] Port conflict and resource alerts, interactive `aish`
- [x] 30 live fault tests and full-filesystem rollback checks
- [x] Causes shown for faults, also under heavy CPU load
- [x] Blind scoring against the untrained model

## Credits and license

- Base model: [Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B), Apache 2.0
- Inference: [llama.cpp](https://github.com/ggml-org/llama.cpp), MIT
- Shell parser: [bashlex](https://github.com/idank/bashlex), GPL version 3 or later
- Training data: [NL2SH-ALFA](https://huggingface.co/datasets/westenfelder/NL2SH-ALFA) and [bash-commands-dataset](https://huggingface.co/datasets/aelhalili/bash-commands-dataset), MIT. See the [notice](data/NOTICE.md)

SysAI is free software under the [GNU General Public License, version 3](LICENSE). You may use, study, change and share it. If you distribute SysAI or a modified version, you must provide its source code under the same license. It comes without any warranty.

The components listed above keep their own licenses.
