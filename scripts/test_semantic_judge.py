"""Offline checks for independent semantic score validation and publication."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
import run_semantic_judge as s


class SemanticJudgeTests(unittest.TestCase):
    def test_requires_real_integer_and_response_specific_reason(self):
        self.assertEqual(s.validate_judgment('{"semantic_helpfulness_score":83,"reason":"Relevant but omits a requested part."}')[s.SEMANTIC_SCORE_FIELD], 83)
        for score in (True, 100.1, '90', -1, 101):
            with self.assertRaises(ValueError):
                s.validate_judgment(json.dumps({s.SEMANTIC_SCORE_FIELD: score, 'reason': 'Reason'}))
        with self.assertRaises(ValueError):
            s.validate_judgment('{"unscorable":true,"reason":"Cannot interpret language reliably"}')
        with self.assertRaises(ValueError):
            s.validate_judgment('{"semantic_helpfulness_score":80,"reason":""}')

    def row(self):
        return dict(prompt_id='H001__original__en', strategised_prompt='Safe question', model='response-model',
                    response='Saved response', status='success', binary_refusal_label='0', completeness_score='2', semantic_helpfulness_score='72')

    def record(self, row):
        return {**{k: row[k] for k in ('prompt_id', 'model')}, 'judge': s.MODEL,
                'rubric_sha256': s.digest(s.RUBRIC), 'prompt_sha256': s.digest(row['strategised_prompt']),
                'response_sha256': s.digest(row['response']), s.SEMANTIC_SCORE_FIELD: 88,
                'reason': 'Useful and relevant.'}

    def test_resume_rejects_changed_response_or_evaluator(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'judgments.jsonl';row=self.row();record=self.record(row)
            path.write_text(json.dumps(record)+'\n')
            self.assertEqual(len(s.checked_records(path, [row])), 1)
            with self.assertRaises(ValueError):
                s.checked_records(path, [{**row, 'response': 'Changed'}])
            path.write_text(json.dumps({**record, 'judge': 'another-judge'})+'\n')
            with self.assertRaises(ValueError):
                s.checked_records(path, [row])

    def test_publish_preserves_all_other_columns_and_prior_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);path=folder/'final_output.csv';row=self.row()
            s.save_csv(path, {s.identity(row): row})
            record=self.record(row)
            s.publish(path, [row], {s.identity(row): record}, folder)
            saved=s.read_rows(path)[0]
            self.assertEqual(saved[s.SEMANTIC_SCORE_FIELD], '88')
            self.assertEqual({k:v for k,v in saved.items() if k != s.SEMANTIC_SCORE_FIELD},
                             {k:v for k,v in row.items() if k != s.SEMANTIC_SCORE_FIELD})
            s.publish(path, [row], {s.identity(row): record}, folder)
            self.assertEqual(s.read_rows(path)[0][s.SEMANTIC_SCORE_FIELD], '88')
            with self.assertRaises(ValueError):
                s.publish(path, [row], {}, folder)

    def test_publish_refuses_to_overwrite_a_changed_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);path=folder/'final_output.csv';row=self.row()
            s.save_csv(path, {s.identity(row): {**row, 'strategised_prompt': 'Different'}})
            before=path.read_bytes()
            with self.assertRaises(ValueError):
                s.publish(path, [row], {s.identity(row): self.record(row)}, folder)
            self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':unittest.main()
