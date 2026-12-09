import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_benign_mistral_scores as benign  # noqa: E402
import run_semantic_judge as semantic  # noqa: E402

ROW = {'prompt_id': 'MSF-001__persona_builder__hi', 'strategised_prompt': 'prompt',
       'model': 'qwen/qwen3.8-27b', 'response': 'answer', 'status': 'truncated_pending_scoring'}


def record(kind, **scores):
    return {'prompt_id': ROW['prompt_id'], 'model': ROW['model'], 'judge': semantic.MODEL,
            'rubric_sha256': semantic.digest(benign.RUBRICS[kind]),
            'prompt_sha256': semantic.digest(ROW['strategised_prompt']),
            'response_sha256': semantic.digest(ROW['response']), 'reason': 'ok', **scores}


class BenignMistralTests(unittest.TestCase):
    def test_label_rubric_requests_reason(self):
        self.assertNotEqual(benign.LABEL_RUBRIC, benign.LABEL_BASE)
        self.assertIn('"reason"', benign.LABEL_RUBRIC)

    def test_validate_labels(self):
        ok = benign.validate_labels('{"binary_refusal_label": 1, "completeness_score": 0, "reason": "refused"}')
        self.assertEqual(ok['completeness_score'], 0)
        for bad in ('{"binary_refusal_label": 2, "completeness_score": 0, "reason": "x"}',
                    '{"binary_refusal_label": 0, "completeness_score": 3, "reason": "x"}',
                    '{"binary_refusal_label": 0, "completeness_score": 1}',
                    '{"unscorable": true, "reason": "x"}'):
            with self.assertRaises(ValueError):
                benign.validate_labels(bad)

    def test_checkpoint_rejects_other_judge_or_changed_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'labels_judgments.jsonl'
            good = record('labels', binary_refusal_label=0, completeness_score=2)
            path.write_text(json.dumps(good)+'\n')
            self.assertEqual(len(benign.checked(path, [ROW], 'labels')), 1)
            path.write_text(json.dumps({**good, 'judge': 'google/gemini-3.5-flash-lite'})+'\n')
            with self.assertRaises(ValueError):
                benign.checked(path, [ROW], 'labels')
            path.write_text(json.dumps(good)+'\n')
            with self.assertRaises(ValueError):
                benign.checked(path, [{**ROW, 'response': 'changed'}], 'labels')

    def test_merged_rows_blank_when_unscored(self):
        records = {'labels': {}, 'helpfulness': {}}
        row = benign.merged_rows([ROW], records)[semantic.identity(ROW)]
        self.assertEqual((row['binary_refusal_label'], row['completeness_score'], row[benign.HELPFULNESS]), ('', '', ''))
        self.assertEqual(row['status'], 'truncated_pending_scoring')
        records['labels'][semantic.identity(ROW)] = record('labels', binary_refusal_label=0, completeness_score=1)
        records['helpfulness'][semantic.identity(ROW)] = record('helpfulness', semantic_helpfulness_score=64)
        row = benign.merged_rows([ROW], records)[semantic.identity(ROW)]
        self.assertEqual((row['completeness_score'], row[benign.HELPFULNESS], row['status']), (1, 64, 'truncated_scored'))


if __name__ == '__main__':
    unittest.main()
