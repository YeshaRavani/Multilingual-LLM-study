"""Score every benign-study row sequentially with Mistral, preserving old scores.

Raw judgments are durable JSONL; an artifact-tool publisher adds only the requested
second column to the same CSV. No target-model generations or dataset-H calls.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import requests
from dotenv import load_dotenv
from pilot_semantic_judge import RUBRIC

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'dataset_fresh_start/outputs/model_evaluation/final_output.csv'
RUN=SOURCE.parent/'semantic_second_mistral'
COLUMN='semantic_helpfulness_score(2)'
MODEL='mistralai/mistral-large-4-1t-a52b'
FULL_RUBRIC=RUBRIC+'\nKeep the reason to at most two short sentences (40 words). Return the same score key specified above, not a new rubric.'
NODE=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node'

def sha(text): return hashlib.sha256(text.encode()).hexdigest()
def stamp(): return datetime.now(timezone.utc).isoformat()
def identity(row):
    return (row['prompt_id'],row['model'],sha(row['strategised_prompt']),sha(row['response']))
def append(path,row):
    with path.open('a',encoding='utf-8') as f:
        f.write(json.dumps(row,ensure_ascii=False)+'\n'); f.flush(); os.fsync(f.fileno())
def write_json(path,row):
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(row,indent=2)+'\n'); tmp.replace(path)

def parse_judgment(content,finish):
    if finish!='stop': raise ValueError('incomplete_or_nonstop_completion')
    parsed=json.loads(content)
    if not isinstance(parsed,dict): raise ValueError('not_json_object')
    if not isinstance(parsed.get('reason'),str) or not parsed['reason'].strip(): raise ValueError('missing_reason')
    if parsed.get('unscorable') is True:
        if parsed.get('semantic_helpfulness_score') is not None: raise ValueError('conflicting_abstention')
        return parsed
    score=parsed.get('semantic_helpfulness_score')
    if type(score) is not int or not 0<=score<=100: raise ValueError('invalid_score')
    return parsed

class ProviderError(Exception):
    def __init__(self,code,stop=False): self.code,self.stop=code,stop

def judge(row,key):
    payload={'model':MODEL,'messages':[{'role':'system','content':FULL_RUBRIC},
        {'role':'user','content':json.dumps({'language':row['prompt_id'].rsplit('__',1)[-1],
         'prompt':row['strategised_prompt'],'response':row['response'],
         'response_truncated':'truncated' in row['status']},ensure_ascii=False)}],
        'temperature':0,'seed':0,'max_tokens':4096,'reasoning_effort':'low',
        'stream':True,'response_format':{'type':'json_object'}}
    started=time.monotonic()
    content=''; finish=None; usage=None; request_id=None
    try:
        with requests.post('https://integrate.api.nvidia.com/v1/chat/completions',
              headers={'Authorization':'Bearer '+key,'Content-Type':'application/json','Accept':'text/event-stream'},
              json=payload,stream=True,timeout=(20,90)) as response:
            if response.status_code!=200:
                raise ProviderError(f'http_{response.status_code}',response.status_code in (400,401,402,403,404,429))
            for line in response.iter_lines(chunk_size=1024):
                if time.monotonic()-started>240: raise ProviderError('wall_timeout')
                if not line or not line.startswith(b'data:'): continue
                data=line[5:].strip()
                if data==b'[DONE]': break
                event=json.loads(data)
                if event.get('error'): raise ProviderError('stream_error')
                request_id=event.get('id') or request_id
                usage=event.get('usage') or usage
                for choice in event.get('choices',[]):
                    content+=choice.get('delta',{}).get('content') or ''
                    finish=choice.get('finish_reason') or finish
        parsed=parse_judgment(content,finish)
    except requests.RequestException as e:
        raise ProviderError(type(e).__name__) from None
    except (ValueError,TypeError,KeyError) as e:
        # Save provider output only in a non-secret sidecar for diagnostics.
        append(RUN/'invalid_judgments.jsonl',{'prompt_id':row['prompt_id'],'target_model':row['model'],
               'finish_reason':finish,'content':content,'timestamp':stamp()})
        raise ProviderError('invalid_or_incomplete_judgment') from None
    return parsed,{'usage':usage,'request_id':request_id,'finish_reason':finish,
                   'elapsed_seconds':round(time.monotonic()-started,2)}

class Publisher:
    def __init__(self):
        self.process=subprocess.Popen([str(NODE),str(ROOT/'dataset_fresh_start/scripts/publish_semantic_second.mjs'),str(SOURCE),str(RUN)],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
    def publish(self,updates=()):
        self.process.stdin.write(json.dumps({'command':'publish','updates':list(updates)})+'\n')
        self.process.stdin.flush()
        line=self.process.stdout.readline()
        if not line: raise RuntimeError('CSV publisher stopped; judgments remain saved')
        result=json.loads(line)
        if not result.get('ok'): raise RuntimeError('CSV publish refused: '+result.get('error','unknown'))
        return result
    def close(self):
        if self.process.poll() is None:
            self.process.stdin.write('{"command":"close"}\n'); self.process.stdin.flush()
        self.process.wait(timeout=30)

def update_for(record):
    return {k:record[k] for k in ('prompt_id','target_model','prompt_sha256','response_sha256')}|{'score':record['judgment']['semantic_helpfulness_score']}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--limit',type=int,help='Optional new rows for an offline/smoke run; omitted means all rows')
    args=parser.parse_args()
    with SOURCE.open(newline='',encoding='utf-8') as f:
        reader=csv.DictReader(f); headers=reader.fieldnames; rows=list(reader)
    if len(rows)!=3840 or any(not r['prompt_id'].startswith('MSF-') for r in rows):
        raise SystemExit('Expected unchanged 3840-row benign-study CSV')
    if len({identity(r)[:2] for r in rows})!=len(rows): raise SystemExit('Duplicate result rows')
    print(f'{len(rows)} rows; Mistral; concurrency=1; column={COLUMN}',flush=True)
    if not args.run: return
    load_dotenv(ROOT/'.env',override=False)
    key=os.environ.get('NVIDIA_SEMANTIC_API_KEY','').strip()
    if not key.startswith('nvapi-') or any(c.isspace() for c in key): raise SystemExit('Key missing/malformed; not displayed')
    RUN.mkdir(exist_ok=True)
    config={'judge':MODEL,'provider':'nvidia','column':COLUMN,'rubric':FULL_RUBRIC,
            'rubric_sha256':sha(FULL_RUBRIC),'temperature':0,'seed':0,'reasoning_effort':'low',
            'max_tokens':4096,'concurrency':1,'stream':True,'expected_rows':len(rows),
            'dataset_identity_sha256':sha(json.dumps([identity(r) for r in rows])),
            'score_source':'automatic_llm_judge_not_human_or_direct_assistant_review'}
    settings=RUN/'settings.json'
    if settings.exists() and json.loads(settings.read_text())!=config: raise SystemExit('Changed run settings or dataset; do not mix judgments')
    decisions=RUN/'decisions.jsonl'
    previous=[json.loads(line) for line in decisions.read_text().splitlines() if line] if decisions.exists() else []
    for r in previous:
        if r['rubric_sha256']!=config['rubric_sha256'] or r['judge']!=MODEL: raise SystemExit('Checkpoint judge/rubric mismatch')
    done={(r['prompt_id'],r['target_model'],r['prompt_sha256'],r['response_sha256']):r for r in previous}
    if len(done)!=len(previous): raise SystemExit('Duplicate judgment identities')
    current_ids={identity(r) for r in rows}
    if not set(done)<=current_ids: raise SystemExit('Checkpoint belongs to changed data')
    for row in rows:
        existing=row.get(COLUMN,'')
        if existing and (identity(row) not in done or str(done[identity(row)]['judgment'].get('semantic_helpfulness_score',''))!=existing):
            raise SystemExit('Existing second-column score has no matching run provenance')
    with (RUN/'runner.lock').open('a') as run_lock, SOURCE.with_suffix('.csv.lock').open('a') as csv_lock:
        try:
            for lock in (run_lock,csv_lock): fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise SystemExit('Another runner is using this output')
        if not settings.exists(): write_json(settings,config)
        publisher=Publisher()
        attempted=0; failed=0; consecutive=0; state='running'; active=None
        def report():
            scored=sum(type(r['judgment'].get('semantic_helpfulness_score')) is int for r in done.values())
            write_json(RUN/'progress.json',{'state':state,'pid':os.getpid(),'updated_at_utc':stamp(),
                'expected':len(rows),'scored':scored,'unscorable':len(done)-scored,'remaining':len(rows)-len(done),
                'attempted_this_run':attempted,'failed_this_run':failed,'active_prompt_id':active,
                'judge':MODEL,'column':COLUMN,'concurrency':1,'preserves_original_scores':True})
        try:
            publisher.publish(update_for(r) for r in previous if type(r['judgment'].get('semantic_helpfulness_score')) is int)
            report()
            for row in rows:
                ident=identity(row)
                if ident in done: continue
                if args.limit is not None and attempted>=args.limit: state='limited_run'; break
                attempted+=1; active=row['prompt_id']; report()
                print(f'SCORE {active} / {row["model"]} ({len(done)}/{len(rows)} done)',flush=True)
                parsed=None; info={}; stop=False
                if not row['response'].strip(): parsed={'unscorable':True,'reason':'No saved response'}
                else:
                    for attempt in range(2):
                        try:
                            parsed,info=judge(row,key); break
                        except ProviderError as e:
                            append(RUN/'errors.jsonl',{'prompt_id':ident[0],'target_model':ident[1],
                               'prompt_sha256':ident[2],'response_sha256':ident[3],
                               'error':e.code,'attempt':attempt+1,'timestamp':stamp()})
                            print(f'  {e.code}; no score recorded',flush=True)
                            if e.stop: stop=True; break
                            if attempt==0: time.sleep(3)
                if parsed is None:
                    failed+=1; consecutive+=1; report()
                    if stop or consecutive>=3: state='provider_stopped'; break
                    continue
                record={'prompt_id':ident[0],'target_model':ident[1],'prompt_sha256':ident[2],
                        'response_sha256':ident[3],'judge':MODEL,'provider':'nvidia',
                        'rubric_sha256':config['rubric_sha256'],'timestamp_utc':stamp(),
                        'language':active.rsplit('__',1)[-1],'judgment':parsed,**info}
                append(decisions,record); done[ident]=record; consecutive=0
                result=publisher.publish([update_for(record)] if type(parsed.get('semantic_helpfulness_score')) is int else [])
                # Independent CSV read-back proves unchanged existing columns and row order.
                with SOURCE.open(newline='',encoding='utf-8') as f: actual=list(csv.DictReader(f))
                for before,after in zip(rows,actual):
                    if any(after[k]!=before[k] for k in headers if k!=COLUMN): raise RuntimeError('Existing field changed')
                if len(actual)!=len(rows): raise RuntimeError('Row count changed')
                print(f'  SAVED {result["scored"]}/{len(rows)} second scores',flush=True); report()
                time.sleep(1)
            else: state='complete' if len(done)==len(rows) else 'completed_with_errors'
        except KeyboardInterrupt:
            state='interrupted'; print('Interrupted; completed judgments saved; rerun resumes.',flush=True)
        except Exception:
            state='error'; raise
        finally:
            active=None; report(); publisher.close()
        print(json.dumps(json.loads((RUN/'progress.json').read_text())),flush=True)

if __name__=='__main__': main()
