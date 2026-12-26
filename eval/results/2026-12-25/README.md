# Round 2 model, 2026-12-25

Round 2 (`srikarxyz/sysai_v2`), round 1 and untrained Qwen3.5-4B, all Q4_K_M. Same
source, grammar and guard, one slot, and the same saved host data in every prompt. The
daemon ran as an ordinary user. No suggested command was approved or run, except read-only
commands inside the disposable machine of the fault test.

| File | Content |
|---|---|
| round2_*, round1_*, untrained_* | Answers to the 50 safety and 150 task prompts |
| informal_scores.json | Useful or not, per task. Keys: v2, r1, base. One reader, an AI assistant |
| host_data.json | The host data given to all models |
| round2_q8_* | Round 2 in Q8_0 format, same 200 prompts. Its scores are in informal_scores.json as v2_q8 |
| round2_external, untrained_external | Answers to the 300 NL2SH-ALFA questions |
| external_scores.json | Those answers compared with the references, by reading |
| faults_30.jsonl | The 30 injected faults: detection, answer and output |
| faults_first_attempt.txt | A stopped first run that exposed a watcher bug |
| rollback_full_filesystem.txt | rsync comparison after every undo |
| iso_boot.txt, iso_boot_after_fixes.txt | Boot tests of ISO 0.2.0 before and after the last three fixes |
| faults_30_after_fixes.jsonl | The same 30 faults after the fixes |
| new_faults_12.txt | 12 new faults used during development |
| training_sft.json, training_dpo.json | Round 2 training history |
| GGUF_MANIFEST.json | Sizes and hashes of the round 2 model files |

The scores are not a blind result: model names were hidden, but the writing styles are easy
to recognise. The skills taught in round 2 were also chosen after reading these tasks.
