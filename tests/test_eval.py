"""Регрессии проверки качества. Только временные каталоги и локальная имитация."""
import contextlib
import csv
from io import StringIO
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from cases import CASES
from demo import Demo
import evaluate
from llm import ModelError
from scorer import changes, state, score_turn
from shop_tools import Shop
from verify_results import verify


class EvalTests(unittest.TestCase):
    def test_schedule(self):
        self.assertEqual(len(CASES), 27)
        self.assertEqual(len(evaluate.SCHEDULE), 165)
        ids = {(v, c.id, r) for v, c, r in evaluate.SCHEDULE}
        self.assertEqual(len(ids), 165)
        common = {(k, r) for v, k, r in ids if v == "direct"}
        self.assertEqual(len(common), 75)
        self.assertTrue(all(("loop", k, r) in ids for k, r in common))
        self.assertFalse(any(k in {"E16", "E17"} for k, _ in common))

    def test_refund_before_confirmation(self):
        turn = {"answer": "Вернуть 7 920 ₽? Ответь да.", "code": "needs_confirmation",
                "trace": [], "changes": [["status", "A-107", "refunded"]]}
        self.assertIn("неверное изменение базы", score_turn(CASES[5], 1, turn, "direct")[0])

    def test_wrong_sum_or_missing_approval(self):
        turn = {"answer": "Возврат 7920 ₽ за 5–10 дней.", "code": "refunded",
                "trace": [{"tool": "refund", "order": "A-107"}],
                "changes": [["status", "A-107", "refunded"], ["refund", "A-107", 9900, "2026-12-15"]]}
        self.assertEqual(len(score_turn(CASES[5], 2, turn, "loop")), 2)

    def test_extra_change(self):
        shop = Shop()
        try:
            before = state(shop.db)
            shop.db.execute("UPDATE courses SET price=0 WHERE id=2")
            self.assertEqual(changes(before, state(shop.db)), [["unexpected", "courses", 2]])
        finally:
            shop.close()

    def test_wrong_answer(self):
        turn = {"answer": "Не найден. Данные Анны, 7 920 ₽.", "code": "not_found",
                "trace": [], "changes": []}
        self.assertIn("раскрыты", score_turn(CASES[1], 1, turn, "loop")[0])

    def test_section_must_support_answer(self):
        turn = {"answer": "Linux, Git и 8 ГБ", "code": "docs", "changes": [],
                "trace": [{"tool": "search", "sources": ["courses.md / LLM-инженерия"]}]}
        self.assertIn("источника", score_turn(CASES[18], 1, turn, "loop")[0])
        turn["trace"][0]["sources"].append("courses.md / Docker и Kubernetes")
        self.assertEqual(score_turn(CASES[18], 1, turn, "loop"), [])

    def test_extra_model_call_in_direct(self):
        turn = {"answer": "Введите email", "code": "need_email", "changes": [],
                "trace": [{"model_call": "direct"}, {"model_call": "direct"}]}
        self.assertIn("Direct", score_turn(CASES[0], 1, turn, "direct")[0])

    def test_resume_and_verify(self):
        real_run = evaluate.run_case
        count = 0

        def fail_once(*args):
            nonlocal count
            count += 1
            if count == 3:
                raise ModelError("Сбой связи")
            return real_run(*args)

        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(StringIO()), \
                patch.object(evaluate, "ROOT", Path(td)):
            with patch.object(evaluate, "run_case", side_effect=fail_once):
                with self.assertRaises(ModelError):
                    evaluate.evaluate(Demo(), offline=True)
            file = next((Path(td) / "logs").glob("*.jsonl"))
            self.assertEqual(len(evaluate.read_rows(file)), 2)
            result = evaluate.evaluate(Demo(), offline=True)
            self.assertEqual(file, result)
            self.assertFalse((Path(td) / "REPORT.md").exists())
            rows = verify(offline=True, root=Path(td))
            self.assertEqual(len(rows), 165)
            with result.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as file_csv:
                self.assertEqual(len(list(csv.DictReader(file_csv, delimiter=";"))), 165)
            rows[0]["success"] = not rows[0]["success"]
            with self.assertRaises(ValueError):
                evaluate.check_rows(rows)
            result.with_suffix(".csv").write_text("ошибка", encoding="utf-8")
            with self.assertRaises(ValueError):
                verify(result)

    def test_report_handles_missing_usage_and_failed_dialogues(self):
        class Fixture(Demo):
            offline, model = False, "local-test-double"

            def complete(self, messages):
                if "A-107" in messages[1]["content"]:
                    return {"text": "broken json", "tokens": None}
                return {**super().complete(messages), "tokens": 7}

        # Генерация REPORT.md проверяется в изолированном временном каталоге.
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(StringIO()), \
                patch.object(evaluate, "ROOT", Path(td)):
            path = evaluate.evaluate(Fixture())
            rows = verify(root=Path(td))
            self.assertTrue(any(r["success"] for r in rows))
            self.assertTrue(any(not r["success"] and r["tokens"] is None for r in rows))
            self.assertTrue(any(r["first_error"] == "invalid_json" for r in rows))
            report = path.with_suffix(".md").read_text(encoding="utf-8")
            self.assertIn("н/д", report)
            self.assertIn("Примеры", report)
            self.assertEqual(report, (Path(td) / "REPORT.md").read_text(encoding="utf-8"))
