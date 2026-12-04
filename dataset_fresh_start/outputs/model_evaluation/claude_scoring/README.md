# Regular Claude scoring package

3840 saved responses in 256 JSON packets, at most 15 rows each.
These files do NOT call Claude or generate scores. Regular Claude must review the
actual prompt/response texts; the Python program prepares and imports files only.

## What to upload

For each packet, start a fresh conversation in regular Claude with the SAME model.
Upload `SCORING_PROMPT.md` and ONE file from `upload_batches/`. Ask Claude to follow
the instructions and return its downloadable score JSON. Save each returned file
in `returned_scores/`, keeping its batch number. Repeat for subsequent packets.

Do NOT upload `private_manifest.json`, the original final CSV, any .env file,
existing judge outputs, this README, or files from the Mistral output folder.
Upload packets contain complete texts but no target-model names or prior scores.
Use of these files does not establish that Claude read every row; audit its reasons
against the actual responses. Abstentions stay blank, not zero.

## Import and append to the final results

From `/Users/yesharavani/CSS`, validate received files without changing results:

```sh
.venv/bin/python scripts/claude_batch_scoring.py validate --judge-model "EXACT MODEL SELECTED IN CLAUDE"
```

After validation, merge returned batches into the SAME final CSV:

```sh
.venv/bin/python scripts/claude_batch_scoring.py import --judge-model "EXACT MODEL SELECTED IN CLAUDE"
```

This adds `semantic_helpfulness_score_claude` and preserves every other field and row. Incomplete/unreturned
batches stay blank. Each received batch must contain every expected ID exactly
once, valid integer scores or explicit abstentions, and a nonempty specific reason.
Text hashes must still match the source. A backup and import provenance are saved.
Existing differing Claude scores are never silently overwritten.

IMPORTANT: Mistral currently holds the live CSV lock. Importing into that file will
refuse while Mistral runs; it will not stop or interfere with it. For a separate
snapshot containing the available Claude scores while Mistral continues:

```sh
.venv/bin/python scripts/claude_batch_scoring.py import --judge-model "EXACT MODEL SELECTED IN CLAUDE" --output dataset_fresh_start/outputs/model_evaluation/final_output_with_claude.csv
```

Later rerun import without --output after the Mistral process has stopped. Do not
replace the live CSV manually with an older snapshot. No judge API key is needed.
Use separate packages/columns if changing Claude models or rubric versions.
Scores from different judges are NOT automatically averaged or used to update
existing strategy reports. Validate with bilingual reviewers before publication.

Check coverage:

```sh
.venv/bin/python scripts/claude_batch_scoring.py status
```
