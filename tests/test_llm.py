"""Тесты клиента на локальных последовательностях байт, без сети и ключа."""

import io
import json
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

from llm import Client, DEFAULT_MODEL, DEFAULT_URL, ModelError, _NoRedirect


def event(data):
    return b"data: " + json.dumps(data, ensure_ascii=False).encode() + b"\n\n"


def answer():
    return io.BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.client = Client("dummy-token")
        self.client._opener = Mock()
        self.send = self.client._opener.open
        self.messages = [{"role": "user", "content": "Привет"}]

    def test_stream_content_and_usage(self):
        self.send.return_value = io.BytesIO(
            b": heartbeat\n"
            + event({"choices": [{"delta": {"reasoning": "hidden"}}]})
            + event({"choices": [{"delta": {"reasoning_content": "hidden", "content": "При"}}]})
            + event({"choices": [{"delta": {"content": "вет"}, "finish_reason": "stop"}]})
            + event({"choices": [], "usage": {"total_tokens": 22}})
            + b"data: [DONE]\n")
        self.assertEqual(self.client.complete(self.messages),
                         {"text": "Привет", "tokens": 22, "finish_reason": "stop"})
        req = self.send.call_args.args[0]
        self.assertEqual(req.full_url, DEFAULT_URL)
        self.assertEqual(req.get_header("Authorization"), "Bearer dummy-token")
        self.assertEqual(json.loads(req.data), {
            "messages": self.messages, "model": DEFAULT_MODEL,
            "stream": True, "stream_options": {"include_usage": True}})

    def test_json(self):
        payload = {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 2, "completion_tokens": 1}}
        self.send.return_value = io.BytesIO(json.dumps(payload, indent=2).encode())
        self.assertEqual(self.client.complete(self.messages)["tokens"], 3)

    def test_fallback_without_usage(self):
        self.send.side_effect = [
            HTTPError(DEFAULT_URL, 422, "Unsupported option", {}, io.BytesIO()),
            answer(), answer()]
        self.assertEqual(self.client.complete(self.messages),
                         {"text": "OK", "tokens": None, "finish_reason": None})
        self.client.complete(self.messages)
        self.assertEqual(self.send.call_count, 3)
        for call in self.send.call_args_list[1:]:
            self.assertNotIn("stream_options", json.loads(call.args[0].data))

    def test_transport_errors_hide_secrets(self):
        for exc in [HTTPError(DEFAULT_URL, 401, "dummy-token", {}, io.BytesIO(b"dummy-token")),
                    TimeoutError("dummy-token"), OSError("dummy-token")]:
            self.send.side_effect = exc
            with self.assertRaises(ModelError) as ctx:
                self.client.complete(self.messages)
            self.assertNotIn("dummy-token", str(ctx.exception))
        self.assertEqual(self.send.call_count, 3)

    def test_reject_invalid_and_incomplete_replies(self):
        for body in (b"data: [DONE]\n", b"data: {oops}",
                     event({"choices": [{"delta": {"content": "partial"}}]}),
                     event({"error": {"message": "dummy-token"}})):
            self.send.return_value = io.BytesIO(body)
            with self.assertRaises(ModelError) as ctx:
                self.client.complete(self.messages)
            self.assertNotIn("dummy-token", str(ctx.exception))

    def test_url_and_token(self):
        for url in ("https://example.org/v1", "http://127.0.0.1:11434", "http://[::1]:9000"):
            Client("dummy-token", url)
        for url in ("http://example.org", "ftp://localhost", DEFAULT_URL + "/other",
                    "https://name:secret@example.org", "https://", "http://127.0.0.1.example.org"):
            with self.assertRaises(ModelError):
                Client("dummy-token", url)
        for token in ("", "  ", "foo\nother-header"):
            with self.assertRaises(ModelError):
                Client(token)
        self.assertIsNone(_NoRedirect().redirect_request(None, None, 307, "", {}, DEFAULT_URL))


if __name__ == "__main__":
    unittest.main()
