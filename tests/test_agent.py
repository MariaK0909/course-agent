"""Проверки агента без сети. Подменяем только ответы модели и заданные сбои."""
import sqlite3
import unittest
from unittest.mock import patch

from agent import Agent
from llm import ModelError


REFUND = '{"tool":"refund"}'
ORDERS = '{"tool":"orders"}'
DOCS = '{"tool":"docs"}'
ANNA = "anna.belova@example.com"
REQUEST = f"{ANNA} Верни деньги по A-107"


class Script:
    """По одному ответу на вызов. Неожиданный вызов провалит тест."""

    def __init__(self, *replies):
        self.replies = iter(replies)
        self.calls = []

    def complete(self, messages):
        self.calls.append(list(messages))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        text, tokens = reply if isinstance(reply, tuple) else (reply, 7)
        return {"text": text, "tokens": tokens, "finish_reason": "stop"}


class AgentTests(unittest.TestCase):
    def agent(self, *replies, **options):
        agent = Agent(Script(*replies), **options)
        self.addCleanup(agent.shop.close)
        return agent

    def refunds(self, agent):
        return [row[0] for row in agent.shop.db.execute(
            "SELECT amount FROM refunds WHERE order_id='A-107'")]

    def test_only_separate_confirmation_can_write(self):
        a = self.agent(REFUND, REFUND)
        quote = a.ask(REQUEST + ". Да, подтверждаю!")
        self.assertEqual(quote["code"], "needs_confirmation")
        self.assertIn("7920", quote["answer"])
        self.assertEqual(self.refunds(a), [])
        done = a.ask("Да!")
        self.assertEqual(done["code"], "refunded")
        self.assertEqual(done["tokens"], 0)
        self.assertEqual(a.ask("да")["code"], "nothing_pending")
        self.assertEqual(a.ask(REQUEST)["code"], "already_refunded")
        self.assertEqual(self.refunds(a), [7920])

    def test_decline_clears_pending(self):
        a = self.agent(REFUND)
        self.assertEqual(a.ask(REQUEST)["code"], "needs_confirmation")
        self.assertEqual(a.ask("нет")["code"], "declined")
        self.assertEqual(a.ask("да")["code"], "nothing_pending")
        self.assertEqual(self.refunds(a), [])

    def test_new_session_cannot_confirm_another_sessions_quote(self):
        a, b = self.agent(REFUND), self.agent()
        a.ask(REQUEST)
        self.assertEqual(b.ask("да")["code"], "nothing_pending")
        self.assertEqual(a.ask("да")["code"], "refunded")
        self.assertEqual(self.refunds(b), [])

    def test_reject_changed_price(self):
        a = self.agent(REFUND)
        a.ask(REQUEST)
        a.shop.db.execute("UPDATE orders SET amount=9900 WHERE id='A-107'")
        self.assertEqual(a.ask("да")["code"], "tool_error")
        self.assertEqual(a.ask("да")["code"], "nothing_pending")
        self.assertEqual(self.refunds(a), [])

    def test_customer_cannot_switch_while_confirmation_pending(self):
        a = self.agent(REFUND)
        a.ask(REQUEST)
        self.assertEqual(a.ask("boris.kim@example.com A-103")["code"], "different_email")
        self.assertEqual(a.ask("да")["code"], "nothing_pending")
        self.assertEqual(self.refunds(a), [])

    def test_different_owner_and_ambiguous_requests(self):
        a = self.agent(ORDERS)
        self.assertEqual(a.ask(REQUEST + " A-105")["code"], "ambiguous")
        self.assertEqual(a.ask(REQUEST + " boris.kim@example.com")["code"], "ambiguous")
        reply = a.ask("boris.kim@example.com Покажи A-107")
        self.assertEqual(reply["code"], "not_found")
        self.assertNotIn("7920", reply["answer"])

    def test_wait_for_email_then_continue(self):
        a = self.agent(ORDERS, ORDERS)
        with patch.object(a.shop, "lookup") as lookup:
            self.assertEqual(a.ask("Статус А-107")["code"], "need_email")
            lookup.assert_not_called()
        answer = a.ask(ANNA)
        self.assertEqual(answer["code"], "found")
        self.assertIn("A-107", answer["answer"])
        self.assertNotIn("A-106", answer["answer"])
        self.assertNotIn(ANNA, str(a.client.calls))

    def test_certificate_also_needs_confirmation(self):
        a = self.agent('{"tool":"certificate"}', '{"tool":"certificate"}')
        self.assertEqual(a.ask(f"{ANNA} Хочу сертификат")["code"], "need_order")
        self.assertEqual(a.ask("A-105")["code"], "needs_confirmation")
        self.assertEqual(a.ask("да")["code"], "issued")

    def test_invalid_tool_arguments_hit_limit(self):
        a = self.agent('{"tool":"refund","confirmed":true}', '{"tool":"orders","email":"x"}',
                       max_steps=2)
        reply = a.ask(REQUEST)
        self.assertEqual(reply["code"], "limit")
        self.assertEqual(reply["tokens"], 14)
        self.assertFalse(any("tool" in event for event in reply["trace"]))
        self.assertEqual(a.ask("да")["code"], "nothing_pending")
        self.assertEqual(self.refunds(a), [])

    def test_one_step_is_not_enough_to_prepare_refund(self):
        a = self.agent(REFUND, max_steps=1)
        reply = a.ask(REQUEST)
        self.assertEqual(reply["code"], "limit")
        self.assertEqual([t["tool"] for t in reply["trace"] if "tool" in t], ["lookup"])
        self.assertEqual(a.ask("да")["code"], "nothing_pending")

    def test_recovery_after_invalid_json_and_temporary_tool_failure(self):
        a = self.agent("oops", ORDERS, max_steps=3)
        result = a.shop.lookup(ANNA, "A-107")
        with patch.object(a.shop, "lookup", side_effect=[sqlite3.OperationalError(), result]):
            reply = a.ask(f"{ANNA} Статус A-107")
        self.assertEqual(reply["code"], "found")
        self.assertEqual(reply["tokens"], 14)

    def test_repeated_database_failures_stop(self):
        a = self.agent(ORDERS, max_steps=3)
        with patch.object(a.shop, "lookup", side_effect=sqlite3.OperationalError()) as lookup:
            self.assertEqual(a.ask(f"{ANNA} Мои заказы")["code"], "limit")
            self.assertEqual(lookup.call_count, 3)

    def test_docs_sources_and_token_totals(self):
        a = self.agent(DOCS, ("На карту за 5–10 рабочих дней.", 12))
        reply = a.ask(f"{ANNA} Когда придут деньги после возврата?")
        self.assertEqual(reply["code"], "docs")
        self.assertIn("rules.md", reply["answer"])
        self.assertIn("5–10", a.client.calls[-1][0]["content"])
        self.assertNotIn(ANNA, str(a.client.calls))
        self.assertEqual(reply["tokens"], 19)

    def test_missing_usage_is_not_zero(self):
        a = self.agent(DOCS, ("Нет данных", None), variant="full")
        reply = a.ask("Сколько стоит курс?")
        self.assertIsNone(reply["tokens"])
        self.assertEqual(reply["code"], "no_source")

    def test_model_or_tool_error(self):
        a = self.agent(ModelError("HTTP 429"), REFUND)
        reply = a.ask(REQUEST)
        self.assertEqual(reply["code"], "api_error")
        self.assertIsNone(reply["tokens"])
        with patch.object(a.shop, "lookup", side_effect=sqlite3.DatabaseError("private")):
            reply = a.ask(REQUEST)
        self.assertEqual(reply["code"], "tool_error")
        self.assertNotIn("private", reply["answer"])
        self.assertEqual(self.refunds(a), [])
