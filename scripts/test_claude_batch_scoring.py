"""Offline file-workflow checks; no LLM requests or real scores."""
import csv
import fcntl
import json
from pathlib import Path
import tempfile
import unittest

import claude_batch_scoring as b

class ClaudeBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.source=self.root/'source.csv'; self.package=self.root/'package'
        self.rows=[{'prompt_id':f'MSF-{i:03d}__persona_builder__en','model':'target-model-private',
                    'strategised_prompt':'Explain a benign topic.','response':f'Response {i}.',
                    'status':'success','semantic_helpfulness_score':'88','semantic_helpfulness_score(2)':'90'} for i in range(1,21)]
        with self.source.open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(self.rows[0])); writer.writeheader(); writer.writerows(self.rows)
        b.prepare(self.source,self.package,10)
        self.manifest=json.loads((self.package/'private_manifest.json').read_text())

    def returned(self,abstain=False):
        batch=self.manifest['batches'][0]
        value={'batch_id':batch['batch_id'],'results':[{'row_id':rid,'semantic_helpfulness_score':None if abstain else 0,
                 'unscorable':abstain,'reason':'Synthetic offline fixture.'} for rid in batch['row_ids']]}
        file=self.package/'returned_scores'/'first.json'; file.write_text(json.dumps(value)); return file,value

    def test_coverage_and_blinding(self):
        files=list((self.package/'upload_batches').glob('*.json'))
        self.assertEqual(len(files),2)
        ids=[]
        for file in files:
            packet=json.loads(file.read_text()); self.assertEqual(packet['expected_rows'],10)
            self.assertNotIn('target-model-private',file.read_text()); self.assertNotIn('semantic_helpfulness_score',file.read_text())
            ids.extend(item['row_id'] for item in packet['items'])
        self.assertEqual(len(set(ids)),20)

    def test_zero_scores_and_abstentions(self):
        self.returned(); _,decisions,_=b.validate_returns(self.package,'Claude exact test model')
        self.assertTrue(all(d['score']==0 for d in decisions))
        self.returned(True); _,decisions,_=b.validate_returns(self.package,'Claude exact test model')
        self.assertTrue(all(d['score'] is None for d in decisions))

    def test_missing_duplicate_or_unknown_ids_rejected(self):
        file,value=self.returned(); value['results'].pop(); file.write_text(json.dumps(value))
        with self.assertRaises(ValueError): b.validate_returns(self.package,'Claude exact test model')
        file,value=self.returned(); value['results'][0]['row_id']=value['results'][1]['row_id']; file.write_text(json.dumps(value))
        with self.assertRaises(ValueError): b.validate_returns(self.package,'Claude exact test model')

    def test_invalid_score_type_rejected(self):
        for bad in (True,'90',101,-1,85.5):
            file,value=self.returned(); value['results'][0]['semantic_helpfulness_score']=bad; file.write_text(json.dumps(value))
            with self.assertRaises(ValueError): b.validate_returns(self.package,'Claude exact test model')

    def test_changed_source_rejected(self):
        self.returned(); self.source.write_text(self.source.read_text().replace('Response 1.','Different answer.'))
        with self.assertRaises(ValueError): b.import_scores(self.source,self.source,self.package,'Claude exact test model')

    def test_prepare_idempotent_without_overwriting(self):
        before=(self.package/'upload_batches/batch_0001.json').read_bytes()
        b.prepare(self.source,self.package,10)
        self.assertEqual(before,(self.package/'upload_batches/batch_0001.json').read_bytes())

    def test_active_csv_lock_blocks_in_place_import(self):
        self.returned(); before=self.source.read_bytes()
        with self.source.with_suffix('.csv.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError,'in use'):
                b.import_scores(self.source,self.source,self.package,'Claude exact test model',True)
        self.assertEqual(self.source.read_bytes(),before)

    def test_artifact_import_preserves_all_existing_columns(self):
        self.returned(); before=self.source.read_bytes()
        output=self.root/'scored.csv'
        b.import_scores(self.source,output,self.package,'Claude exact test model',True)
        self.assertEqual(self.source.read_bytes(),before)
        with output.open(newline='') as f: rows=list(csv.DictReader(f))
        for old,new in zip(self.rows,rows):
            self.assertEqual({k:new[k] for k in old},old)
        self.assertEqual(sum(r[b.COLUMN]=='0' for r in rows),10)
        b.import_scores(self.source,output,self.package,'Claude exact test model',True)

if __name__=='__main__': unittest.main()
