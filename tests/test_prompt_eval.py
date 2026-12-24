"""Проверки повторного эксперимента без сетевых запросов и записи в журнал проекта."""
import contextlib
import csv
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

import baseline
from demo import Demo
from experiments import prompt_eval as experiment
from llm import ModelError


class LocalFixture(Demo):
    """Тестовая заглушка только во временной папке. Имитирует в том числе обрыв связи."""
    model = experiment.DEFAULT_MODEL
    offline = False
    stream = True
    url = "https://example.invalid"
    def __init__(self):
        self.prompts = []
        self.interrupt = False

    def complete(self, messages):
        if self.interrupt:
            raise ModelError("учебный обрыв")
        self.prompts.append(messages[0]["content"])
        return dict(super().complete(messages), tokens=1)


class PromptTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.prompt = experiment.candidate()
        self.client = LocalFixture()
        self.original = baseline.DIRECT
        self.silent = contextlib.redirect_stdout(StringIO())
        self.silent.__enter__()
        self.addCleanup(self.silent.__exit__, None, None, None)

    def test_change_only_generic_priority(self):
        rule = (experiment.HERE/"priority.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(self.prompt.replace(rule+"\n", experiment.OLD_RULE), self.original)
        self.assertNotRegex(rule, r"A-\d+|E\d+|\d+%")
        self.assertEqual(len(experiment.PLAN), 75)
        self.assertEqual(len({case.id for case, _ in experiment.PLAN}), 25)

    def test_resume_and_report(self):
        self.client.interrupt = True
        with self.assertRaises(ModelError):
            experiment.collect(self.client, self.folder, self.prompt)
        self.assertEqual(len(experiment.read_progress(self.folder, self.prompt)), 1)
        self.assertEqual(baseline.DIRECT, self.original)
        self.client.interrupt = False
        rows = experiment.collect(self.client, self.folder, self.prompt)
        self.assertEqual(len(rows), 75)
        self.assertEqual(self.client.prompts, [self.prompt] * 72)
        self.assertEqual(baseline.DIRECT, self.original)
        self.client.interrupt = True
        self.assertEqual(rows, experiment.collect(self.client, self.folder, self.prompt))
        archive = self.folder/"test.zip"
        experiment.finish(self.folder, rows, self.prompt, archive)
        with ZipFile(archive) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(list(csv.reader(StringIO(z.read("direct.csv").decode("utf-8-sig")), delimiter=";"))), 76)
            self.assertIn("V1.1", z.read("comparison.md").decode())
            self.assertEqual(json.loads(z.read("config.json"))["rows"],75)
        with self.assertRaises(ValueError):
            experiment.read_progress(self.folder, self.prompt+"!")

    def test_reject_changed_scores_and_usage(self):
        rows = experiment.collect(self.client, self.folder, self.prompt)
        rows[-1]["success"] = not rows[-1]["success"]
        with self.assertRaises(ValueError):
            experiment.check(rows)
        rows = experiment.read_progress(self.folder, self.prompt)
        rows[-1]["turns"][0]["tokens"] += 1
        with self.assertRaises(ValueError):
            experiment.check(rows)

    def test_no_mix_with_demo(self):
        with self.assertRaises(ValueError):
            experiment.collect(Demo(), self.folder, self.prompt)
        self.assertFalse((self.folder/"direct.jsonl").exists())
