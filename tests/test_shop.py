"""Проверки правил магазина без модели и сетевых вызовов."""

import unittest

from shop_tools import Shop

ANNA = "anna.belova@example.com"
BORIS = "boris.kovalev@example.com"


class ShopTests(unittest.TestCase):
    def setUp(self):
        self.shop = Shop()
        self.addCleanup(self.shop.close)
        self.db = self.shop.db

    def test_access(self):
        changes = self.db.total_changes
        for email, error in [("  ", "need_email"), (BORIS, "not_found")]:
            for action in (self.shop.lookup, self.shop.refund_quote,
                           self.shop.refund, self.shop.certificate):
                with self.subTest(email=email, action=action.__name__):
                    self.assertEqual(action(email, "A-107"), {"code": error})
        self.assertEqual(self.shop.refund(BORIS, "A-107", confirmed=True), {"code": "not_found"})
        self.assertEqual(self.shop.certificate(BORIS, "A-105", confirmed=True), {"code": "not_found"})
        self.assertEqual(self.shop.refund(ANNA, "", confirmed=True), {"code": "not_found"})
        self.assertEqual(self.shop.certificate(ANNA, " ", confirmed=True), {"code": "not_found"})
        self.assertEqual(self.db.total_changes, changes)

    def test_list_only_own_orders(self):
        result = self.shop.lookup("  BORIS.KOVALEV@example.com ")
        self.assertEqual(result["code"], "found")
        self.assertEqual([o["id"] for o in result["orders"]], ["A-101", "A-102"])
        self.assertEqual(self.shop.lookup(ANNA, "A-999"), {"code": "not_found"})

    def test_comments_never_sent_to_model(self):
        for email, order_id in [("petr.grishin@example.com", "A-111"),
                                ("olga.titova@example.com", "A-112")]:
            order = self.shop.lookup(email, order_id)["orders"][0]
            self.assertEqual(set(order), {"id", "title", "status", "amount",
                                          "progress_pct", "paid_at", "start_date"})
        self.assertEqual(self.shop.refund("petr.grishin@example.com", "A-111", confirmed=True),
                         {"code": "too_late"})

    def test_discount_and_no_duplicate_refund(self):
        # Курс ещё не начался. Оплата в октябре не мешает возврату.
        changes = self.db.total_changes
        quote = {"code": "eligible", "order_id": "A-107", "amount": 7920}
        self.assertEqual(self.shop.refund_quote(ANNA, "A-107"), quote)
        self.assertEqual(self.shop.refund(ANNA, "A-107"), {"code": "needs_confirmation"})
        self.assertEqual(self.shop.refund(ANNA, "A-107", confirmed="false"),
                         {"code": "needs_confirmation"})
        self.assertEqual(self.db.total_changes, changes)
        self.assertEqual(self.shop.refund(ANNA, "a-107", confirmed=True), {**quote, "code": "refunded"})
        self.assertEqual(self.shop.refund(ANNA, "A-107", confirmed=True), {"code": "already_refunded"})
        self.assertEqual(self.shop.lookup(ANNA, "A-107")["orders"][0]["status"], "refunded")
        rows = self.db.execute("SELECT amount, created_at FROM refunds WHERE order_id = 'A-107'")
        self.assertEqual([tuple(row) for row in rows], [(7920, "2026-12-15")])

    def test_started_course_refund_boundaries_and_recheck(self):
        self.db.execute("UPDATE orders SET created_at='2026-12-01', progress_pct=29 WHERE id='A-102'")
        self.assertEqual(self.shop.refund_quote(BORIS, "A-102")["code"], "eligible")
        self.db.execute("UPDATE orders SET progress_pct=30 WHERE id='A-102'")
        self.assertEqual(self.shop.refund(BORIS, "A-102", confirmed=True), {"code": "too_far"})
        self.db.execute("UPDATE orders SET created_at='2026-11-30', progress_pct=29 WHERE id='A-102'")
        self.assertEqual(self.shop.refund_quote(BORIS, "A-102"), {"code": "too_late"})
        self.assertEqual(self.shop.lookup(BORIS, "A-102")["orders"][0]["status"], "paid")

    def test_cancelled_and_refunded(self):
        for order_id, error in [("A-109", "cancelled"), ("A-104", "already_refunded")]:
            self.assertEqual(self.shop.refund(ANNA, order_id, confirmed=True), {"code": error})
            self.assertEqual(self.shop.certificate(ANNA, order_id, confirmed=True), {"code": "not_paid"})

    def test_certificate_boundaries_and_duplicate(self):
        self.assertEqual(self.shop.certificate(ANNA, "A-108", confirmed=True),
                         {"code": "insufficient_progress"})
        self.db.execute("UPDATE orders SET progress_pct=80 WHERE id='A-108'")
        changes = self.db.total_changes
        self.assertEqual(self.shop.certificate(ANNA, "A-108"), {"code": "needs_confirmation"})
        self.assertEqual(self.db.total_changes, changes)
        self.assertEqual(self.shop.certificate(ANNA, "A-108", confirmed=True),
                         {"code": "issued", "date": "2026-12-15"})
        self.assertEqual(self.shop.certificate(ANNA, "A-108", confirmed=True),
                         {"code": "existing_certificate", "date": "2026-12-15"})
        self.assertEqual(self.shop.certificate("boris.kim@example.com", "A-110"),
                         {"code": "existing_certificate", "date": "2026-08-01"})

    def test_sessions_are_isolated(self):
        self.shop.refund(ANNA, "A-107", confirmed=True)
        fresh = Shop()
        self.addCleanup(fresh.close)
        self.assertEqual(fresh.refund_quote(ANNA, "A-107")["code"], "eligible")


if __name__ == "__main__":
    unittest.main()
