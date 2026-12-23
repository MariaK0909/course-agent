"""Локальная проверка веб-чата с учебным клиентом. Запросы идут только на 127.0.0.1."""
import json
import re
import threading
import unittest
from http.client import HTTPConnection
from http.server import HTTPServer
from unittest.mock import patch

from cases import CASES
from demo import Demo
import webchat


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ready = threading.Event()

        class LocalServer(HTTPServer):
            def serve_forever(self, poll_interval=0.05):
                cls.server = self
                ready.set()
                super().serve_forever(poll_interval)

        def run():
            with patch.object(webchat, "HTTPServer", LocalServer), patch.object(webchat, "print"):
                webchat.serve(Demo(), demo=True, port=0)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        if not ready.wait(5):
            raise RuntimeError("Не запустился локальный чат.")
        cls.addClassCleanup(worker.join, 5)
        cls.addClassCleanup(cls.server.shutdown)
        cls.port = cls.server.server_port

    def request(self, path, payload=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            if payload is None:
                conn.request("GET", path)
            else:
                conn.request("POST", path, json.dumps(payload).encode(), {
                    "Origin": f"http://127.0.0.1:{self.port}",
                    "Content-Type": "application/json",
                    "X-Session": self.session,
                })
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            data = response.read().decode()
            return data if payload is None else json.loads(data)
        finally:
            conn.close()

    def setUp(self):
        html = self.request("/")
        self.assertIn("ДЕМО · без модели", html)
        self.assertIn('id="confirm"', html)
        self.session = re.search(r"let session = '([a-f0-9]+)'", html)[1]
        self.reset_chat()

    def reset_chat(self):
        self.session = self.request("/reset", {})["session"]

    def ask(self, text):
        return self.request("/ask", {"text": text})

    def test_eval_dialogs_over_http(self):
        for case in CASES:
            if case.id not in {"E06", "E07", "E13", "E19", "E21"}:
                continue
            with self.subTest(case=case.id):
                self.reset_chat()
                for question, code, pattern in case.turns:
                    reply = self.ask(question)
                    self.assertEqual(reply["code"], code)
                    self.assertRegex(reply["answer"], re.compile(pattern, re.S | re.I))
                    self.assertTrue(reply["trace"])
                    called = any("model_call" in e for e in reply["trace"])
                    self.assertEqual(reply["tokens"], None if called else 0)

    def test_change_user_and_reset(self):
        self.ask("anna.belova@example.com Верни деньги за A-107")
        self.assertEqual(self.ask("да")["code"], "refunded")
        self.assertIn("деньги возвращены", self.ask("Статус A-107")["answer"])
        self.assertEqual(self.ask("Верни деньги за A-107")["code"], "already_refunded")
        self.assertEqual(self.ask("petr.grishin@example.com Статус A-111")["code"], "different_email")
        self.reset_chat()
        self.assertIn("оплачен", self.ask("anna.belova@example.com Статус A-107")["answer"])


if __name__ == "__main__":
    unittest.main()
