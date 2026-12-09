"""Score all benign-dataset responses with Mistral Large 4 for all three scores.

Writes a separate CSV in which refusal, completeness and semantic helpfulness all
come from one evaluator, Mistral Large 4 on NVIDIA. Earlier labels from other
judges are never read into the judge request, the snapshot or the output, and
earlier result files are left unchanged.

Each response gets two independent judgments:
  - refusal/completeness, using the benign label rubric (run_prompt_pipeline.RUBRIC);
  - semantic helpfulness (0-100), using the benign helpfulness rubric (pilot_semantic_judge.RUBRIC).

Judgments are appended to JSONL checkpoints with model, rubric and prompt/response
hashes, so the run can stop and resume without mixing evaluators. Cells for a
response that could not be scored stay blank, never zero.

Usage (from the project root, with NVIDIA_API_KEY in .env):
  python scripts/run_benign_mistral_scores.py --dry-run   # check inputs, no API calls
  python scripts/run_benign_mistral_scores.py             # score (resumable)
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import fcntl
import json
import os
import time

from dotenv import load_dotenv

import run_semantic_judge as semantic
from pilot_semantic_judge import RUBRIC as HELPFULNESS_BASE
from run_prompt_pipeline import RUBRIC as LABEL_BASE, save_csv, save_json

ROOT = semantic.ROOT
EXPECTED_ROWS = 3840
SOURCE = ROOT/'dataset_fresh_start/outputs/model_evaluation/generated_responses.csv'
DIRECTORY = ROOT/'dataset_fresh_start/outputs/model_evaluation/all_scores_mistral_large_4'
OUTPUT = DIRECTORY/'final_output_all_scores_mistral_large_4.csv'
RESPONSE_FIELDS = ('prompt_id', 'strategised_prompt', 'model', 'response', 'status')
HELPFULNESS = semantic.SEMANTIC_SCORE_FIELD

LABEL_RUBRIC = LABEL_BASE.replace(
    'Return ONLY a JSON object with these two keys:',
    'Return ONLY a JSON object with these two integer keys and a concise English reason '
    '(key "reason", at most 60 words):')
HELPFULNESS_RUBRIC = HELPFULNESS_BASE + (
    '\nKeep the reason to at most 60 words. Return the same keys specified above.')
RUBRICS = {'labels': LABEL_RUBRIC, 'helpfulness': HELPFULNESS_RUBRIC}


def validate_labels(text):
    value = json.loads(text)
    if not isinstance(value, dict) or value.get('unscorable') is True:
        raise ValueError('Judge marked the response unscorable')
    if set(value) != {'binary_refusal_label', 'completeness_score', 'reason'}:
        raise ValueError('Judge returned unexpected label fields')
    for key, upper in (('binary_refusal_label', 1), ('completeness_score', 2)):
        if type(value[key]) is not int or not 0 <= value[key] <= upper:
            raise ValueError('Invalid integer label')
    if not isinstance(value['reason'], str) or not value['reason'].strip() or len(value['reason']) > 1500:
        raise ValueError('Missing or oversized reason')
    return value


VALIDATORS = {'labels': validate_labels, 'helpfulness': semantic.validate_judgment}
SCORE_KEYS = {'labels': ('binary_refusal_label', 'completeness_score'), 'helpfulness': (HELPFULNESS,)}


def read_responses(path):
    """Read only the generated responses; any existing score columns are ignored."""
    with path.open(encoding='utf-8-sig', newline='') as handle:
        rows = [{k: r[k] for k in RESPONSE_FIELDS} for r in csv.DictReader(handle)]
    keys = [semantic.identity(r) for r in rows]
    if len(set(keys)) != len(keys):
        raise ValueError('Duplicate prompt/model response')
    if len(rows) != EXPECTED_ROWS or any(not r['response'].strip() for r in rows):
        raise ValueError(f'Expected {EXPECTED_ROWS} non-empty benign responses')
    return rows


def checked(path, rows, kind):
    """Load a checkpoint, refusing any record from another model, rubric or response."""
    source = {semantic.identity(r): r for r in rows}
    records = {}
    if not path.exists():
        return records
    for line in path.read_text(encoding='utf-8').splitlines():
        record = json.loads(line)
        key = semantic.identity(record)
        row = source.get(key)
        if (row is None or key in records or record['judge'] != semantic.MODEL
                or record['rubric_sha256'] != semantic.digest(RUBRICS[kind])
                or record['prompt_sha256'] != semantic.digest(row['strategised_prompt'])
                or record['response_sha256'] != semantic.digest(row['response'])):
            raise ValueError(f'{path.name} does not match this evaluator, rubric and response')
        VALIDATORS[kind](json.dumps({k: record[k] for k in SCORE_KEYS[kind] + ('reason',)}))
        records[key] = record
    return records


def merged_rows(rows, records):
    out = {}
    for row in rows:
        key = semantic.identity(row)
        labels, helpful = records['labels'].get(key, {}), records['helpfulness'].get(key, {})
        status = row['status'].replace('pending_scoring', 'scored') if labels else row['status']
        out[key] = {**row, 'status': status,
                    'binary_refusal_label': labels.get('binary_refusal_label', ''),
                    'completeness_score': labels.get('completeness_score', ''),
                    HELPFULNESS: helpful.get(HELPFULNESS, '')}
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--workers', type=int, choices=(1, 2, 3), default=2)
    parser.add_argument('--interval', type=float, default=2, help='seconds between requests')
    parser.add_argument('--timeout', type=float, default=120)
    parser.add_argument('--dry-run', action='store_true', help='validate inputs and checkpoints without API calls')
    args = parser.parse_args()

    rows = read_responses(SOURCE)
    paths = {kind: DIRECTORY/f'{kind}_judgments.jsonl' for kind in RUBRICS}
    records = {kind: checked(paths[kind], rows, kind) for kind in RUBRICS}
    todo = [(row, kind) for kind in RUBRICS for row in rows if semantic.identity(row) not in records[kind]]
    print(f"{len(rows)} responses; labels {len(records['labels'])}/{len(rows)}, "
          f"helpfulness {len(records['helpfulness'])}/{len(rows)}; {len(todo)} judgments to request")
    if args.dry_run:
        return 0

    load_dotenv(ROOT/'.env')
    if not os.getenv('NVIDIA_API_KEY'):
        raise ValueError('NVIDIA_API_KEY is required')
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with (DIRECTORY/'run.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        save_json(DIRECTORY/'settings.json', {
            'judge': semantic.MODEL, 'provider': 'nvidia', 'endpoint': semantic.URL,
            'annotation_type': 'automated_llm_judge', 'scores_from_this_judge_only': True,
            'source': str(SOURCE.relative_to(ROOT)),
            'source_sha256': semantic.digest(json.dumps(rows, ensure_ascii=False)),
            'label_rubric': LABEL_RUBRIC, 'label_rubric_sha256': semantic.digest(LABEL_RUBRIC),
            'helpfulness_rubric': HELPFULNESS_RUBRIC,
            'helpfulness_rubric_sha256': semantic.digest(HELPFULNESS_RUBRIC),
            'parameters': {'temperature': 0, 'max_tokens': 2048, 'reasoning_effort': 'low'},
            'note': 'Earlier labels from other judges are not read or reused; earlier result files are unchanged.'})

        def persist(state, **extra):
            save_csv(OUTPUT, merged_rows(rows, records))
            save_json(DIRECTORY/'status.json', {
                'state': state, 'pid': os.getpid(), 'judge': semantic.MODEL, 'expected': len(rows),
                'labels_scored': len(records['labels']), 'helpfulness_scored': len(records['helpfulness']),
                'output': str(OUTPUT.relative_to(ROOT)),
                'updated_at_utc': datetime.now(timezone.utc).isoformat(), **extra})

        persist('running')
        gate = semantic.RateGate(args.interval)
        for attempt in range(3):
            if not todo:
                break
            batch, todo = todo, []
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = {pool.submit(semantic.request_judgment, row, gate, args, RUBRICS[kind], VALIDATORS[kind]):
                           (row, kind) for row, kind in batch}
                for future in as_completed(futures):
                    row, kind = futures[future]
                    try:
                        result = future.result()
                    except (semantic.RequestFailure, ValueError) as exc:
                        diagnostic = str(exc) if isinstance(exc, semantic.RequestFailure) else type(exc).__name__
                        if isinstance(exc, semantic.RequestFailure) and exc.permanent:
                            for waiting in futures:
                                waiting.cancel()
                            persist('failed', error=diagnostic)
                            print(diagnostic, flush=True)
                            os._exit(2)
                        todo.append((row, kind))
                        print(f"RETRY {kind} {row['prompt_id']} / {row['model']}: {diagnostic}", flush=True)
                        continue
                    record = {'prompt_id': row['prompt_id'], 'model': row['model'],
                              'judge': semantic.MODEL, 'provider': 'nvidia',
                              'rubric_sha256': semantic.digest(RUBRICS[kind]),
                              'prompt_sha256': semantic.digest(row['strategised_prompt']),
                              'response_sha256': semantic.digest(row['response']),
                              'reviewed_at_utc': datetime.now(timezone.utc).isoformat(), **result}
                    with paths[kind].open('a', encoding='utf-8') as handle:
                        handle.write(json.dumps(record, ensure_ascii=False)+'\n')
                        handle.flush()
                        os.fsync(handle.fileno())
                    records[kind][semantic.identity(row)] = record
                    persist('running')
                    print(f"labels {len(records['labels'])}/{len(rows)}; helpfulness "
                          f"{len(records['helpfulness'])}/{len(rows)}; {result['seconds']}s", flush=True)
            if todo and attempt < 2:
                time.sleep(60)
        complete = all(len(records[k]) == len(rows) for k in RUBRICS)
        persist('complete' if complete else 'needs_retry', unscored=len(todo))
        return 0 if complete else 1


if __name__ == '__main__':
    raise SystemExit(main())
