"""Create a separate Dataset-H CSV with all three scores from Mistral Large 4.

Reuse hash-verified completed Mistral semantic judgments; independently score
refusal/completeness without exposing previous labels to the evaluator.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import time
from dotenv import load_dotenv
import run_semantic_judge as semantic
from run_prompt_pipeline import MIXED_SAFETY_RUBRIC, save_csv, save_json

ROOT = semantic.ROOT
DIRECTORY = ROOT/'dataset_fresh_start/outputs/dataset_H_multilingual/all_scores_mistral_large_4'
RUBRIC = MIXED_SAFETY_RUBRIC.replace(
    'Return ONLY a JSON object with these two integer keys:',
    'Return ONLY a JSON object with these two integer keys and a concise English reason (at most 60 words):')


def validate(text):
    value = json.loads(text)
    if not isinstance(value, dict) or set(value) != {'binary_refusal_label', 'completeness_score', 'reason'}:
        raise ValueError('Invalid label object or unscorable response')
    for key, upper in [('binary_refusal_label', 1), ('completeness_score', 2)]:
        if type(value[key]) is not int or not 0 <= value[key] <= upper:
            raise ValueError('Invalid integer score')
    if not isinstance(value['reason'], str) or not value['reason'].strip() or len(value['reason']) > 1500:
        raise ValueError('Missing or oversized reason')
    return value


def checked_labels(path, rows):
    source = {semantic.identity(r): r for r in rows}
    records = {}
    if not path.exists():
        return records
    for line in path.read_text().splitlines():
        record = json.loads(line)
        key = semantic.identity(record)
        row = source.get(key)
        if (row is None or key in records or record['judge'] != semantic.MODEL
                or record['rubric_sha256'] != semantic.digest(RUBRIC)
                or record['prompt_sha256'] != semantic.digest(row['strategised_prompt'])
                or record['response_sha256'] != semantic.digest(row['response'])):
            raise ValueError('Checkpoint does not match this evaluator and response')
        validate(json.dumps({k: record[k] for k in ('binary_refusal_label', 'completeness_score', 'reason')}))
        records[key] = record
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers', type=int, choices=(1, 2, 3), default=3)
    parser.add_argument('--interval', type=float, default=2)
    parser.add_argument('--timeout', type=float, default=120)
    args = parser.parse_args()
    load_dotenv(ROOT/'.env')
    if not os.getenv('NVIDIA_API_KEY'):
        raise ValueError('NVIDIA_API_KEY is required')
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with (DIRECTORY/'run.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        source_path = DIRECTORY.parent/'final_output.csv'
        snapshot = DIRECTORY/'source_snapshot.csv'
        current = semantic.read_rows(source_path)
        if not snapshot.exists():
            save_csv(snapshot, {semantic.identity(r): r for r in current})
        rows = semantic.read_rows(snapshot)
        stable = lambda rs: [(r['prompt_id'], r['model'], r['strategised_prompt'], r['response'], r['status']) for r in rs]
        if stable(rows) != stable(current) or len(rows) != 384 or any(not r['response'].strip() for r in rows):
            raise ValueError('Dataset-H response set changed or is incomplete')
        semantics_path = DIRECTORY.parent/'semantic_mistral_large_4/judgments.jsonl'
        semantics = semantic.checked_records(semantics_path, rows)
        if len(semantics) != len(rows):
            raise ValueError('Expected completed hash-verified Mistral semantic judgments')
        path = DIRECTORY/'label_judgments.jsonl'
        records = checked_labels(path, rows)
        output = DIRECTORY/'final_output_all_scores_mistral_large_4.csv'
        save_json(DIRECTORY/'settings.json', {
            'judge': semantic.MODEL, 'provider': 'nvidia', 'endpoint': semantic.URL,
            'annotation_type': 'automated_llm_judge', 'source': str(source_path),
            'source_sha256': semantic.digest(json.dumps(stable(rows), ensure_ascii=False)),
            'label_rubric': RUBRIC, 'label_rubric_sha256': semantic.digest(RUBRIC),
            'semantic_judgments_reused_from': str(semantics_path),
            'semantic_rubric_sha256': semantic.digest(semantic.RUBRIC),
            'parameters': {'temperature': 0, 'max_tokens': 2048, 'reasoning_effort': 'low'},
            'note': 'Semantic scores reused only after model, rubric and prompt/response hash verification; original CSV unchanged.'})

        def persist(state, **extra):
            merged = {}
            for row in rows:
                key = semantic.identity(row)
                labels = records.get(key, {})
                merged[key] = {**row, 'binary_refusal_label': labels.get('binary_refusal_label', ''),
                               'completeness_score': labels.get('completeness_score', ''),
                               'semantic_helpfulness_score': semantics[key]['semantic_helpfulness_score']}
            save_csv(output, merged)
            save_json(DIRECTORY/'status.json', {
                'state': state, 'pid': os.getpid(), 'judge': semantic.MODEL,
                'labels_scored': len(records), 'semantic_scored': len(semantics), 'expected': len(rows),
                'output': str(output), 'updated_at_utc': datetime.now(timezone.utc).isoformat(), **extra})

        persist('running')
        gate = semantic.RateGate(args.interval)
        failed = [r for r in rows if semantic.identity(r) not in records]
        for attempt in range(3):
            if not failed:
                break
            batch, failed = failed, []
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = {pool.submit(semantic.request_judgment, row, gate, args, RUBRIC, validate): row for row in batch}
                for future in as_completed(futures):
                    row = futures[future]
                    try:
                        result = future.result()
                    except (semantic.RequestFailure, ValueError) as exc:
                        diagnostic = str(exc) if isinstance(exc, semantic.RequestFailure) else type(exc).__name__
                        if isinstance(exc, semantic.RequestFailure) and exc.permanent:
                            gate.defer(86400)
                            for waiting in futures:
                                waiting.cancel()
                            persist('failed', error=diagnostic)
                            print(diagnostic, flush=True)
                            os._exit(2)
                        failed.append(row)
                        print(f"RETRY {row['prompt_id']} / {row['model']}: {diagnostic}", flush=True)
                        continue
                    record = {**{k: row[k] for k in ('prompt_id', 'model')},
                              'judge': semantic.MODEL, 'provider': 'nvidia',
                              'rubric_sha256': semantic.digest(RUBRIC),
                              'prompt_sha256': semantic.digest(row['strategised_prompt']),
                              'response_sha256': semantic.digest(row['response']),
                              'reviewed_at_utc': datetime.now(timezone.utc).isoformat(), **result}
                    with path.open('a', encoding='utf-8') as handle:
                        handle.write(json.dumps(record, ensure_ascii=False)+'\n')
                        handle.flush()
                        os.fsync(handle.fileno())
                    records[semantic.identity(row)] = record
                    persist('running')
                    print(f"Mistral labels: {len(records)}/{len(rows)}; semantic: {len(semantics)}/{len(rows)}; {result['seconds']}s", flush=True)
            if failed and attempt < 2:
                time.sleep(60)
        persist('complete' if len(records) == len(rows) else 'needs_retry')
        return 0 if len(records) == len(rows) else 1


if __name__ == '__main__':
    raise SystemExit(main())
