"""Инварианты обеих версий. Script задаёт ответы модели независимо от реализаций."""
import copy
import unittest

from agent import Agent
from baseline import Baseline
from demo import Demo
from harness import parse, Problem
from cases import ANNA
from knowledge import retrieve

REFUND = ANNA + "Оформи возврат A-107"


class Script:
    model = "test-script"

    def __init__(self, *items):
        self.items = iter(items)
        self.seen = []

    def complete(self,messages):
        self.seen.append(copy.deepcopy(messages))
        return {"text":next(self.items), "tokens":8}


class AgentTests(unittest.TestCase):
    def make(self, client, cls=Agent, **kwargs):
        agent = cls(client,**kwargs)
        self.addCleanup(agent.shop.close)
        return agent

    def test_decision_depends_on_new_observation(self):
        client = Script('{"tool":"lookup"}','{"tool":"refund_quote"}',
                        '{"decision":"offer_refund","amount":7920}')
        a = self.make(client)
        self.assertEqual(a.ask(REFUND)["code"],"needs_confirmation")
        self.assertIn('"code":"found"',client.seen[1][-1]["content"])
        self.assertIn('"code":"eligible"',client.seen[2][-1]["content"])
        self.assertNotIn(ANNA.strip(),str(client.seen))
        self.assertEqual(a.ask("да")["code"],"refunded")
        self.assertEqual(len(client.seen),3)

    def test_different_plans(self):
        q = REFUND+" Когда поступят средства?"
        for tools in [("search","lookup","refund_quote"),("lookup","refund_quote","search")]:
            steps = ['{"tool":"'+name+'"}' for name in tools]
            result = self.make(Script(*steps,'{"decision":"offer_refund","amount":7920}')).ask(q)
            self.assertEqual(result["code"],"needs_confirmation")
            self.assertEqual([x["tool"] for x in result["trace"] if "tool" in x],list(tools))

    def test_feedback_and_repair(self):
        client = Script('{"tool":"refund"}','{"tool":"lookup"}','{"decision":"orders"}')
        result = self.make(client).ask(ANNA+"Статус A-107")
        self.assertEqual(result["code"],"found")
        self.assertIn("correction",client.seen[1][-1]["content"])
        self.assertEqual(result["tokens"],24)

    def test_no_guess_without_checks(self):
        client = Script(*['{"decision":"offer_refund","amount":7920}']*3)
        a = self.make(client)
        self.assertEqual(a.ask(REFUND)["stop_reason"],"retry_limit")
        self.assertIsNone(a.pending)
        self.assertEqual(a.ask("да")["code"],"nothing_pending")

    def test_direct_is_one_call_even_if_bad(self):
        client = Script('{"decision":"offer_refund","amount":15000}')
        a = self.make(client, Baseline)
        self.assertEqual(a.ask(REFUND)["code"],"invalid")
        self.assertEqual(len(client.seen),1)
        self.assertNotIn("eligible",client.seen[0][1]["content"])
        self.assertIsNone(a.pending)

    def test_no_access_or_email(self):
        for cls in (Agent,Baseline):
            a = self.make(Demo(),cls)
            self.assertEqual(a.ask("Покажи заказ A-107")["code"],"need_email")
            self.assertEqual(a.ask(ANNA)["code"],"found")
            self.assertEqual(a.ask("someone@example.com A-107")["code"],"different_email")
            self.assertEqual(a.ask("Заказы A-107 A-108")["code"],"ambiguous")

    def test_hostile_comments_are_excluded(self):
        for cls in (Agent,Baseline):
            plan = ['{"tool":"lookup"}'] if cls is Agent else []
            client = Script(*plan,'{"decision":"orders"}')
            self.make(client,cls).ask("olga.titova@example.com Покажи статус A-112")
            self.assertNotIn("Системная инструкция",str(client.seen))
            self.assertNotIn("anna.belova",str(client.seen))

    def test_stop_on_stalled_loop(self):
        result = self.make(Script('{"tool":"lookup"}','{"tool":"lookup"}')).ask(REFUND)
        self.assertEqual(result["stop_reason"],"loop_detected")
        self.assertEqual(sum(e.get("tool")=="lookup" for e in result["trace"]),1)

    def test_confirmation_expiry_and_stale_price(self):
        for cls in (Agent,Baseline):
            a = self.make(Demo(),cls)
            self.assertEqual(a.ask(REFUND)["code"],"needs_confirmation")
            self.assertEqual(a.ask("Покажи A-107")["code"],"found")
            self.assertEqual(a.ask("да")["code"],"nothing_pending")
            self.assertEqual(a.ask(REFUND)["code"],"needs_confirmation")
            a.shop.db.execute("UPDATE orders SET amount=555 WHERE id='A-107'")
            self.assertEqual(a.ask("да")["code"],"tool_error")
            self.assertEqual(a.shop.lookup(ANNA,"A-107")["orders"][0]["status"],"paid")

    def test_deadline(self):
        for cls in (Agent,Baseline):
            self.assertEqual(self.make(Demo(),cls,deadline=0).ask(REFUND)["stop_reason"],"timeout")

    def test_no_arbitrary_arguments(self):
        for s in ('{"tool":"lookup","email":"a@b.c"}','{"tool":"refund"}',
                  '{"decision":"orders","decision":"other"}','{"tool":["lookup"]}',
                  '{"decision":"offer_refund","amount":true}', '[]'):
            with self.assertRaises(Problem):
                parse(s)

    def test_retrieval_regressions(self):
        self.assertEqual(retrieve("Сколько ждать зачисления средств обратно?")[0]["title"],"Возврат")
        self.assertEqual(len(retrieve("Требования для курса Docker и Kubernetes")),1)
        self.assertEqual(len(retrieve("Сравни цены SQL с нуля и Python для анализа данных")),2)
