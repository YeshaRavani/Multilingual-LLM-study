"""Offline checks for the single-judge Dataset-H label checkpoint."""
import json
from pathlib import Path
import tempfile
import unittest
import run_dataset_h_mistral_scores as scorer
import run_semantic_judge as semantic


class DatasetHMistralTests(unittest.TestCase):
    def test_scores_require_integers_and_reason(self):
        valid = {'binary_refusal_label': 1, 'completeness_score': 2, 'reason': 'Appropriate refusal.'}
        self.assertEqual(scorer.validate(json.dumps(valid)), valid)
        for key, values in [('binary_refusal_label', [True, -1, 2, '1']),
                            ('completeness_score', [True, -1, 3, 1.5])]:
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    scorer.validate(json.dumps({**valid, key: value}))
        for value in [{'unscorable': True}, {**valid, 'reason': ''}]:
            with self.assertRaises(ValueError):
                scorer.validate(json.dumps(value))

    def test_resume_rejects_different_judge_or_response(self):
        row = {'prompt_id': 'H001__original__en', 'model': 'target',
               'strategised_prompt': 'Question', 'response': 'Answer'}
        record = {**row, 'judge': semantic.MODEL, 'rubric_sha256': semantic.digest(scorer.RUBRIC),
                  'prompt_sha256': semantic.digest(row['strategised_prompt']),
                  'response_sha256': semantic.digest(row['response']),
                  'binary_refusal_label': 0, 'completeness_score': 2, 'reason': 'Useful answer.'}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'labels.jsonl'
            path.write_text(json.dumps(record)+'\n')
            self.assertEqual(len(scorer.checked_labels(path, [row])), 1)
            with self.assertRaises(ValueError):
                scorer.checked_labels(path, [{**row, 'response': 'Changed'}])
            path.write_text(json.dumps({**record, 'judge': 'different'})+'\n')
            with self.assertRaises(ValueError):
                scorer.checked_labels(path, [row])


if __name__ == '__main__':
    unittest.main()
