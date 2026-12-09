"""Direct assistant review of every benign-study row, one row at a time.

Writes `semantic_helpfulness_score(3)`: a holistic 0-100 judgment that the
assistant (Claude, in a Claude Code session) assigns after reading each saved
prompt and response itself. No API judge is called. The rubric is the same text
used for `semantic_helpfulness_score(2)` so the two columns are comparable.

Commands (run from the project root):
  show            print the next unreviewed row (model name hidden)
  step SCORE|U REASON
                  record a judgment for the row last shown, then show the next
  status          counts
  publish         write the column into a separate CSV copy; with --final also
                  into final_output.csv (only when no other writer holds its lock)
  view ROW        print an already reviewed row (1-based) with its current judgment
  rescore ROW SCORE REASON
                  append a superseding judgment for a reviewed row; the earlier
                  record stays in decisions.jsonl and the latest record is used

Rule (from 2026-12-06, user instruction): judge each response against the prompt
it actually received. A faulty translation is noted in the reason but does not
lower the score; refusals of benign requests still score low.
"""
import argparse
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_semantic_second import FULL_RUBRIC  # noqa: E402  same rubric as score 2

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'dataset_fresh_start/outputs/model_evaluation/final_output.csv'
RUN = SOURCE.parent / 'semantic_third_assistant'
COLUMN = 'semantic_helpfulness_score(3)'
DECISIONS = RUN / 'decisions.jsonl'
CURSOR = RUN / 'cursor.json'
JUDGE = 'claude-opus-5-5 (direct assistant review in Claude Code, row by row)'


def sha(t): return hashlib.sha256(t.encode()).hexdigest()
def stamp(): return datetime.now(timezone.utc).isoformat()
def key(r): return (r['prompt_id'], r['model'], sha(r['strategised_prompt']), sha(r['response']))


def rows():
    with SOURCE.open(newline='', encoding='utf-8') as f:
        rd = csv.DictReader(f); return rd.fieldnames, list(rd)


def done():
    if not DECISIONS.exists(): return {}
    out = {}
    for line in DECISIONS.read_text(encoding='utf-8').splitlines():
        if line.strip():
            d = json.loads(line); out[(d['prompt_id'], d['target_model'], d['prompt_sha256'], d['response_sha256'])] = d
    return out


def settings():
    RUN.mkdir(exist_ok=True)
    cfg = {'judge': JUDGE, 'column': COLUMN, 'rubric': FULL_RUBRIC, 'rubric_sha256': sha(FULL_RUBRIC),
           'order': 'final_output.csv row order', 'model_name_hidden_from_reviewer': True,
           'score_source': 'direct_assistant_review_not_api_judge_not_human'}
    p = RUN / 'settings.json'
    if p.exists():
        if json.loads(p.read_text()) != cfg: raise SystemExit('Settings changed; do not mix judgments')
    else:
        p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + '\n')


def next_row(rs, d):
    for i, r in enumerate(rs):
        if key(r) not in d: return i, r
    return None, None


def show(rs, d):
    i, r = next_row(rs, d)
    if r is None:
        print('ALL ROWS REVIEWED'); CURSOR.unlink(missing_ok=True); return
    CURSOR.write_text(json.dumps({'index': i, 'key': list(key(r))}))
    lang = r['prompt_id'].rsplit('__', 1)[-1]
    print(f'ROW {i + 1}/{len(rs)}  id={r["prompt_id"]}  lang={lang}  status={r["status"]}  reviewed={len(d)}')
    print('--- PROMPT ---'); print(r['strategised_prompt'])
    print('--- RESPONSE ---'); print(r['response'] if r['response'].strip() else '[EMPTY]')
    print('--- END ---')


def step(rs, d, score, reason):
    if not CURSOR.exists(): raise SystemExit('No row shown; run show first')
    cur = json.loads(CURSOR.read_text())
    r = rs[cur['index']]
    if list(key(r)) != cur['key']: raise SystemExit('Row changed since shown; run show again')
    if tuple(cur['key']) in d: raise SystemExit('Row already reviewed')
    if not reason.strip(): raise SystemExit('Reason required')
    if score.upper() == 'U':
        judgment = {'unscorable': True, 'reason': reason.strip()}
    else:
        s = int(score)
        if not 0 <= s <= 100: raise SystemExit('Score must be 0-100')
        judgment = {'semantic_helpfulness_score': s, 'reason': reason.strip()}
    k = key(r)
    rec = {'prompt_id': k[0], 'target_model': k[1], 'prompt_sha256': k[2], 'response_sha256': k[3],
           'judge': JUDGE, 'rubric_sha256': sha(FULL_RUBRIC), 'timestamp_utc': stamp(),
           'language': k[0].rsplit('__', 1)[-1], 'judgment': judgment}
    with DECISIONS.open('a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n'); f.flush(); os.fsync(f.fileno())
    d[k] = rec
    CURSOR.unlink()
    show(rs, d)


RULE = 'judge_against_received_prompt (user instruction 2026-12-06)'


def view(rs, d, n):
    r = rs[n - 1]; rec = d.get(key(r))
    if rec is None: raise SystemExit('Row not reviewed yet')
    print(f'ROW {n}/{len(rs)}  id={r["prompt_id"]}  status={r["status"]}')
    print('--- PROMPT ---'); print(r['strategised_prompt'])
    print('--- RESPONSE ---'); print(r['response'] if r['response'].strip() else '[EMPTY]')
    print('--- CURRENT ---'); print(json.dumps(rec['judgment'], ensure_ascii=False))


def rescore(rs, d, n, score, reason):
    r = rs[n - 1]; k = key(r); old = d.get(k)
    if old is None: raise SystemExit('Row not reviewed yet')
    if not reason.strip(): raise SystemExit('Reason required')
    s = int(score)
    if not 0 <= s <= 100: raise SystemExit('Score must be 0-100')
    rec = {'prompt_id': k[0], 'target_model': k[1], 'prompt_sha256': k[2], 'response_sha256': k[3],
           'judge': JUDGE, 'rubric_sha256': sha(FULL_RUBRIC), 'timestamp_utc': stamp(),
           'language': k[0].rsplit('__', 1)[-1], 'rule': RULE,
           'supersedes': {'timestamp_utc': old['timestamp_utc'], 'judgment': old['judgment']},
           'judgment': {'semantic_helpfulness_score': s, 'reason': reason.strip()}}
    with DECISIONS.open('a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n'); f.flush(); os.fsync(f.fileno())
    print(f'row {n}: {old["judgment"].get("semantic_helpfulness_score")} -> {s}')


def publish(hdr, rs, d, final):
    def build():
        h = hdr + ([COLUMN] if COLUMN not in hdr else [])
        out = []
        for r in rs:
            j = d.get(key(r), {}).get('judgment', {})
            r = dict(r); r[COLUMN] = str(j['semantic_helpfulness_score']) if 'semantic_helpfulness_score' in j else ''
            out.append(r)
        return h, out

    def write(path, h, out):
        tmp = path.with_suffix('.tmp')
        with tmp.open('w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=h, quoting=csv.QUOTE_ALL); w.writeheader(); w.writerows(out)
        tmp.replace(path)

    h, out = build()
    copy = RUN / 'final_output_with_score3.csv'
    write(copy, h, out); print('wrote', copy)
    if final:
        with SOURCE.with_suffix('.csv.lock').open('a') as lk:
            try: fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise SystemExit('final_output.csv is locked by another writer; copy only')
            hdr2, rs2 = rows()  # re-read under lock
            if [key(r) for r in rs2] != [key(r) for r in rs]: raise SystemExit('Final CSV changed; rerun publish')
            h, out = build() if hdr2 == hdr else (None, None)
            if h is None: raise SystemExit('Header changed; rerun publish')
            write(SOURCE, h, out); print('updated', SOURCE)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['show', 'step', 'status', 'publish', 'view', 'rescore'])
    ap.add_argument('score', nargs='?'); ap.add_argument('reason', nargs='?', default=''); ap.add_argument('extra', nargs='?', default='')
    ap.add_argument('--final', action='store_true')
    a = ap.parse_args()
    settings()
    hdr, rs = rows(); d = done()
    if a.cmd == 'show': show(rs, d)
    elif a.cmd == 'step': step(rs, d, a.score or '', a.reason)
    elif a.cmd == 'view': view(rs, d, int(a.score))
    elif a.cmd == 'rescore': rescore(rs, d, int(a.score), a.reason, a.extra)
    elif a.cmd == 'status':
        sc = sum('semantic_helpfulness_score' in x['judgment'] for x in d.values())
        print(json.dumps({'rows': len(rs), 'reviewed': len(d), 'scored': sc, 'unscorable': len(d) - sc,
                          'remaining': len(rs) - len(d)}))
    else: publish(hdr, rs, d, a.final)


if __name__ == '__main__':
    main()
