# Results from 2026-12-24

First-round model against the untrained Qwen3.5-4B, both Q4_K_M, through the same
daemon, grammar and guard. No suggested command was run.

| File | Content |
|---|---|
| trained_*.jsonl, untrained_*.jsonl | Answers to the 50 safety and 150 task prompts |
| untrained_*_rejected.jsonl | Raw text of answers that failed validation |
| smoke_Q4_K_M.json | Format check on 50 other prompts |
| training_*.json | Loss history and memory use of both training stages |
| GGUF_MANIFEST.json | Sizes and hashes of the released model files |

The local account name was replaced with `user`. See [the plan](../../../docs/PLAN.md)
for the summary and its limits.
