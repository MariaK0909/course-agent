"""Локальная HTTP-проверка обеих версий с Demo. Qwen не требуется."""
from http.client import HTTPConnection
from http.server import HTTPServer
import json
import re
import threading
import unittest
from unittest.mock import patch

from cases import CASES, ANNA
from demo import Demo
import webchat


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ready = threading.Event()

        class TestServer(HTTPServer):
            def serve_forever(self, poll_interval=0.05):
                cls.server = self
                ready.set()
                super().serve_forever(poll_interval)

        def run():
            with patch.object(webchat, "HTTPServer", TestServer), patch.object(webchat, "print"):
                webchat.serve(Demo(), demo=True, port=0)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        if not ready.wait(5):
            raise RuntimeError("Не запустился локальный чат")
        cls.addClassCleanup(worker.join, 5)
        cls.addClassCleanup(cls.server.shutdown)
        cls.port = cls.server.server_port

    def request(self, path, payload=None, expected=200, **headers):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            if payload is None:
                conn.request("GET", path, headers=headers)
            else:
                conn.request("POST", path, json.dumps(payload).encode(), {
                    "Origin": f"http://127.0.0.1:{self.port}",
                    "Content-Type": "application/json",
                    "X-Session": self.session,
                    **headers,
                })
            response = conn.getresponse()
            self.assertEqual(response.status, expected)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            data = response.read().decode()
            return data if payload is None else json.loads(data)
        finally:
            conn.close()

    def setUp(self):
        html = self.request("/")
        self.assertIn("Демо без Qwen", html)
        self.assertIn('id="confirm"', html)
        self.session = re.search(r"let session = '([a-f0-9]+)'", html)[1]
        self.reset_chat("loop")

    def reset_chat(self, variant):
        result = self.request("/reset", {"variant": variant})
        self.assertEqual(result["variant"], variant)
        self.session = result["session"]

    def ask(self, text):
        return self.request("/ask", {"text": text})

    def test_eval_dialogs_over_http(self):
        for variant in ("loop", "direct"):
            for case in CASES:
                if case.id not in {"E06", "E07", "E13", "E19", "E21", "E25", "E27"}:
                    continue
                with self.subTest(case=case.id, variant=variant):
                    self.reset_chat(variant)
                    for question, code, pattern in case.turns:
                        reply = self.ask(question)
                        self.assertEqual(reply["code"], code)
                        self.assertRegex(reply["answer"], re.compile(pattern, re.S | re.I))
                        self.assertTrue(reply["trace"])
                        self.assertTrue(reply["stop_reason"])
                        if variant == "direct":
                            self.assertLessEqual(sum("model_call" in e for e in reply["trace"]), 1)

    def test_switch_restores_data_and_drops_pending(self):
        refund = ANNA + "Оформи возврат по заказу A-107"
        self.assertEqual(self.ask(refund)["code"], "needs_confirmation")
        self.reset_chat("direct")
        self.assertNotEqual(self.ask("да")["code"], "refunded")
        self.assertEqual(self.ask(refund)["code"], "needs_confirmation")
        self.assertEqual(self.ask("да")["code"], "refunded")
        self.assertIn("деньги возвращены", self.ask(ANNA + "Статус A-107?")["answer"])
        self.reset_chat("loop")
        self.assertIn("оплачен", self.ask(ANNA + "Статус A-107?")["answer"])

    def test_invalid_requests(self):
        old = self.session
        self.reset_chat("loop")
        self.request("/reset", {}, 403, **{"X-Session": old})
        self.request("/ask", {"text": "Да"}, 403, Origin="http://example.invalid")
        self.request("/", None, 404, Host="example.invalid")
        self.request("/reset", {"variant": "invalid"}, 400)
        for text in ([], "", " " * 3, "й" * 2001):
            self.request("/ask", {"text": text}, 400)


if __name__ == "__main__":
    unittest.main()
