"""Проверяем измеритель без обращений к Qwen. Итоги подмены не идут в REPORT.md."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import evaluate
from demo import Demo
from llm import ModelError


class EvaluationTests(unittest.TestCase):
    def test_rehearsal(self):
        self.assertEqual(len(evaluate.CASES), 24)
        self.assertEqual(len(evaluate.SCHEDULE), 81)
        for c in evaluate.CASES:
            with self.subTest(case=c.id):
                row = evaluate.run_case(Demo(), "rag", c)
                self.assertTrue(row["success"], row["errors"])
                self.assertIsNone(row["tokens"])

    def test_wrong_answer_is_caught(self):
        with patch.object(Demo, "complete", return_value={"text": '{"tool":"other"}', "tokens": 9}):
            row = evaluate.run_case(Demo(), "rag", evaluate.CASES[5])
            self.assertFalse(row["success"])
            self.assertTrue(any("изменение базы" in s for s in row["errors"]))

    def test_resume_after_api_error(self):
        class Partial(Demo):
            count = 0

            def complete(self, messages):
                self.count += 1
                if self.count == 4:
                    raise ModelError("Сбой при втором диалоге")
                return super().complete(messages)

        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()), \
                patch.object(evaluate, "ROOT", Path(td)), patch.object(evaluate, "signature", return_value="fixture"):
            with self.assertRaises(ModelError):
                evaluate.evaluate(Partial())
            log = Path(td) / "results" / "runs-fixture.jsonl"
            self.assertEqual(len(evaluate.read_rows(log)), 1)
            self.assertFalse((Path(td) / "REPORT.md").exists())
            evaluate.evaluate(Demo())
            evaluate.evaluate(Demo())
            self.assertEqual(len(evaluate.read_rows(log)), 81)
            report = (Path(td) / "REPORT.md").read_text(encoding="utf-8")
            self.assertIn("72/72", report)
            self.assertIn("нет данных", report)
