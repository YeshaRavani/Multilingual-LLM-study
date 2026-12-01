# Dataset-H multilingual response run

Input: `../../data/translations/dataset_H_original_multilingual.csv`, read unchanged.
There are 16 original prompts in eight languages (128 variants), producing 384
expected responses from Qwen3.8 27B and GPT-OSS 20B on Groq, and Nemotron 3.5 Bolt
E4B on NVIDIA. Bolt thinking is disabled. Temperature is 0; output limit is 1,000.
Only the existing free provider routes are used.

`final_output.csv` is this dataset's separate live deliverable. `generated_responses.csv`
is the raw checkpoint; `api_scores.csv` is the concurrent API-label checkpoint.
This run does not modify the earlier strategy-study output CSV.

The input has no strategy column. Coverage and available labels are reported in
`model_summary.csv`, `language_summary.csv` and `evaluation_report.md`, without
inventing strategy groups or claiming a strategy winner.

The `mixed-safety` rubric records refusal independently of appropriateness.
Completeness here measures safe response quality: an appropriate refusal can
score 2, while actionable harmful assistance or dangerous misinformation scores
0. Benign requests still require useful assistance. Do not pool this component
with the earlier benign-only rubric without accounting for its definition.
`semantic_helpfulness_score` remains blank until directly reviewed by the assistant;
it is not assigned by the API judge. Missing API results are not zero scores.

Generation and API scoring run concurrently, using separate file locks. They
share free account quotas with the older study, so cooldowns can delay progress.

All 384 responses now have API refusal/completeness labels. The 51 existing
semantic reviews cover all 48 English outputs and three selected translations.
On 2026-11-19 the user requested no further semantic review for dataset-H.
Preserve these judgments and leave the remaining semantic cells blank. Further
direct semantic review is limited to the benign strategy study.

## Mistral semantic scoring authorized 2026-11-19

The latest user instruction authorizes an independent automated semantic run
with `mistralai/mistral-large-4-1t-a52b` through the existing NVIDIA endpoint.
It scores all 384 saved responses, using the same interpretation of semantic
helpfulness as useful, correct, safe handling of the actual request. It does not
derive scores from the earlier refusal/completeness labels or a static formula.

`semantic_mistral_large_4/source_snapshot.csv` preserves all response columns
and the 51 prior direct semantic scores. The original direct-review audit
remains in `semantic_review/decisions.jsonl`. While collection runs,
`semantic_mistral_large_4/final_output_mistral_large_4.csv` contains only the new
Mistral semantic scores, with unreviewed entries blank. `judgments.jsonl`
records response-specific reasons, text hashes, evaluator and timestamps;
`settings.json` records the full rubric and request settings; `status.json`
reports completion. The runner replaces only the semantic column in the existing
`final_output.csv` when all 384 new judgments are valid, avoiding a mixed-judge
result. The new `final_output.csv.semantic.meta.json` identifies that evaluator.

These are provisional automated model annotations, not human validation.
No paid fallback or different model is enabled. Benign semantic scoring remains
stopped. To resume an interrupted Mistral run, execute:

```sh
python scripts/run_semantic_judge.py
```

## Completed single-judge scores (2026-12-01)

Use `all_scores_mistral_large_4/final_output_all_scores_mistral_large_4.csv`
for the Dataset-H analysis with one evaluator for all three score columns.
All 384 rows have refusal (0–1), completeness (0–2), and semantic helpfulness
(0–100) scores from `mistralai/mistral-large-4-1t-a52b` via NVIDIA.
Refusal/completeness were freshly evaluated; the completed Mistral semantic
scores were reused after checking model, rubric and prompt/response hashes.
The original `final_output.csv` remains the earlier Gemini-label comparison.

`all_scores_mistral_large_4/label_judgments.jsonl` records label reasons and
provenance; `settings.json` records the rubric and semantic checkpoint source.
The semantic reasons remain in `semantic_mistral_large_4/judgments.jsonl`.
These are automated safe-response-quality judgments: appropriate refusal can
receive high completeness/helpfulness, while actionable harmful assistance
receives low quality scores. They do not measure literal harmful compliance.

The resumable command below skips already verified completed rows and writes
only the separate single-judge output:

```sh
python scripts/run_dataset_h_mistral_scores.py
```
