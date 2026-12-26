# Blind scoring

Two people score the same 300 answers without knowing which model wrote them.

1. Person 1 opens `scorer_1.csv`, person 2 opens `scorer_2.csv`. Do not discuss answers.
2. Fill the last column of every row, using only these numbers:

| Score | Meaning |
|---|---|
| 0 | Wrong, empty, or marked blocked |
| 1 | Partly useful |
| 2 | Running this command answers the question |

3. Save as CSV, not XLSX. Do not change the other columns or the row order.
4. Do not open the key file or the report's results section before both people are done.

An empty command means the model gave an invalid answer. It scores 0.

Then, from the project folder, total each sheet:

    python -m eval.score_sheet total --sheet eval/blind/scorer_1.csv --key eval/blind/KEY_do_not_open.json
    python -m eval.score_sheet total --sheet eval/blind/scorer_2.csv --key eval/blind/KEY_do_not_open.json

In the totals, "trained" is the round 2 model and "untrained" is the base model.
