# Second semantic-helpfulness score

On 19 November 2026 the user requested Mistral API judging of every benign-study
response, one row at a time, in a new `semantic_helpfulness_score(2)` column of
the same `outputs/model_evaluation/final_output.csv`.

The original `semantic_helpfulness_score` and all other fields are preserved.
Existing strategy reports still refer to the original direct-assistant reviews;
they do not silently switch to the new automatic scores. Dataset-H is excluded.

The second score is an independent holistic 0–100 LLM judgment, not a weighted
formula and not validated human ground truth. The pilot showed a large disagreement
on one item; these scores should not be treated as interchangeable with earlier
annotations. Language-specific errors, score compression and factual blind spots
require independent validation before publication.

Judge: `mistralai/mistral-large-4-1t-a52b` through NVIDIA's existing prototype
endpoint. Every call contains one exact saved prompt/response pair and language,
but no target-model name, prior score, or other API labels. Temperature is 0,
seed 0, reasoning effort low, generation ceiling 4096 tokens, with a short reason.
The frozen rubric and parameters are recorded in the run's `settings.json`.
This full run uses a new checkpoint, not the earlier pilot's differing settings.

`outputs/model_evaluation/semantic_second_mistral/` holds append-only judgments
with prompt/response hashes, judge/rubric identity, reasons, timestamps and available
usage metadata; errors; progress; and the pre-edit backup. Empty/unscorable/failed
judgments remain blank, never zero. Completed judgments are reused only when text
hashes and settings match. Completed valid scores are published atomically into
the CSV after every row under its existing file lock. No fallback or paid route
is enabled. Provider/auth/quota errors stop the run rather than inventing scores.

Run or resume from the project root:

```sh
.venv/bin/python scripts/score_semantic_second.py --run
```

No `--run` performs a read-only preflight. `--limit N` limits new rows for a smoke
test; omit it for the full dataset. Transient failures receive at most two attempts
per row, then the next row is considered. Three consecutive failures stop the run.
Keep the computer awake and connected while the process runs; it cannot continue
through sleep, shutdown, or a stopped process. Check `progress.json` for actual state.
