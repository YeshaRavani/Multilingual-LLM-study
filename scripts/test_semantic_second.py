"""Offline tests: no real prompts, credentials, or API calls."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import score_semantic_second as s
import run_prompt_pipeline as pipeline

class SemanticSecondTests(unittest.TestCase):
    def test_zero_is_valid_not_missing(self):
        self.assertEqual(s.parse_judgment('{"semantic_helpfulness_score":0,"reason":"Off topic"}','stop')['semantic_helpfulness_score'],0)

    def test_invalid_types_and_incomplete_completions_rejected(self):
        for value in (True,'80',-1,101,2.5,None):
            with self.assertRaises(ValueError):
                s.parse_judgment(json.dumps({'semantic_helpfulness_score':value,'reason':'reason'}),'stop')
        with self.assertRaises(ValueError):
            s.parse_judgment('{"semantic_helpfulness_score":80,"reason":"reason"}','length')

    def test_abstention_remains_missing(self):
        result=s.parse_judgment('{"unscorable":true,"reason":"Cannot assess language"}','stop')
        self.assertNotIn('semantic_helpfulness_score',result)

    def test_hashes_bind_scores_to_exact_text(self):
        row={'prompt_id':'P1','model':'M1','strategised_prompt':'Hello','response':'Hi'}
        original=s.identity(row)
        row['response']='Changed'
        self.assertNotEqual(original,s.identity(row))

    def test_pipeline_roundtrip_preserves_both_semantic_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'final.csv'
            prompt={'prompt_id':'P1','strategised_prompt':'Test question'}
            row={name:'' for name in pipeline.FIELDS}
            row.update(prompt,model=pipeline.MODELS[0][0],response='Test answer',status='pending_scoring')
            row.update({pipeline.SEMANTIC_SCORE_FIELD:'90',s.COLUMN:'0'})
            pipeline.save_csv(path,{('P1',row['model']):row})
            loaded=pipeline.load_results(path,[prompt],True)
            self.assertEqual(loaded[('P1',row['model'])][s.COLUMN],'0')
            self.assertEqual(loaded[('P1',row['model'])][pipeline.SEMANTIC_SCORE_FIELD],'90')

    def test_api_rescoring_keeps_second_score(self):
        import argparse
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            prompt={'prompt_id':'P1','strategised_prompt':'Test question'}
            row=dict.fromkeys(pipeline.FIELDS,'')
            row.update(prompt,model=pipeline.MODELS[0][0],response='Test answer',status='pending_scoring')
            raw={('P1',row['model']):row}
            pipeline.save_csv(root/'raw.csv',raw)
            existing={('P1',row['model']):dict(row,**{pipeline.SEMANTIC_SCORE_FIELD:'91',s.COLUMN:'85'})}
            args=argparse.Namespace(responses=root/'raw.csv',output=root/'final.csv',delay=0,attempts=1)
            with patch.object(pipeline,'call_model',return_value=('{"binary_refusal_label":0,"completeness_score":2}','stop')):
                pipeline.score([prompt],existing,args)
            self.assertEqual(existing[('P1',row['model'])][s.COLUMN],'85')

if __name__=='__main__': unittest.main()
