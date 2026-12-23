"""Инструменты учебного магазина. У каждого сеанса своя копия SQLite."""

import sqlite3
from pathlib import Path

TODAY = "2026-12-15"
REFUND_CUTOFF = "2026-12-01"
SEED = Path(__file__).resolve().parent / "shop" / "shop.sql"


class Shop:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        # В исходном дампе записи сертификатов идут раньше создания таблицы заказов.
        self.db.execute("PRAGMA foreign_keys = OFF")
        self.db.executescript(SEED.read_text(encoding="utf-8"))
        self.db.execute("PRAGMA foreign_keys = ON")

    def close(self):
        self.db.close()

    def lookup(self, email: str, order_id: str = "") -> dict:
        """Фильтр по владельцу обязателен. Комментарии покупателей в ответ не попадают."""
        email = (email or "").strip().lower()
        if not email:
            return {"code": "need_email"}
        order_id = (order_id or "").strip().upper()
        rows = self.db.execute(
            """
            SELECT o.id, c.title, o.status, o.amount, o.progress_pct,
                   o.created_at AS paid_at, c.start_date
            FROM orders o
            JOIN customers u ON o.customer_id = u.id
            JOIN courses c ON o.course_id = c.id
            WHERE u.email = ? AND (? = '' OR o.id = ?)
            ORDER BY o.id
            """,
            (email, order_id, order_id),
        )
        orders = [dict(row) for row in rows]
        if not orders:
            return {"code": "not_found"}
        return {"code": "found", "orders": orders}

    def _one(self, email: str, order_id: str) -> dict:
        """Для действия нужен конкретный заказ, даже если у покупателя он один."""
        if not (email or "").strip():
            return {"code": "need_email"}
        if not (order_id or "").strip():
            return {"code": "not_found"}
        result = self.lookup(email, order_id)
        if result["code"] != "found":
            return result
        return result["orders"][0]

    def refund_quote(self, email: str, order_id: str) -> dict:
        order = self._one(email, order_id)
        if "code" in order:
            return order
        if order["status"] == "refunded":
            return {"code": "already_refunded"}
        if order["status"] == "cancelled":
            return {"code": "cancelled"}
        # Даты магазина записаны в ISO-формате ГГГГ-ММ-ДД.
        if order["start_date"] <= TODAY:
            if order["paid_at"] < REFUND_CUTOFF:
                return {"code": "too_late"}
            if order["progress_pct"] >= 30:
                return {"code": "too_far"}
        return {"code": "eligible", "order_id": order["id"], "amount": order["amount"]}

    def refund(self, email: str, order_id: str, *, confirmed=False) -> dict:
        """Подтверждение передаёт вызывающий код после ответа человека."""
        quote = self.refund_quote(email, order_id)
        if quote["code"] != "eligible":
            return quote
        if confirmed is not True:
            return {"code": "needs_confirmation"}
        # Запись о возврате и изменение статуса должны сохраниться вместе.
        with self.db:
            self.db.execute(
                "INSERT INTO refunds (order_id, amount, created_at, reason) VALUES (?, ?, ?, ?)",
                (quote["order_id"], quote["amount"], TODAY, "По запросу покупателя"),
            )
            self.db.execute(
                "UPDATE orders SET status = 'refunded' WHERE id = ?", (quote["order_id"],)
            )
        return {**quote, "code": "refunded"}

    def certificate(self, email: str, order_id: str, *, confirmed=False) -> dict:
        order = self._one(email, order_id)
        if "code" in order:
            return order
        if order["status"] != "paid":
            return {"code": "not_paid"}
        existing = self.db.execute(
            "SELECT created_at FROM certificates WHERE order_id = ?", (order["id"],)
        ).fetchone()
        if existing:
            return {"code": "existing_certificate", "date": existing["created_at"]}
        if order["progress_pct"] < 80:
            return {"code": "insufficient_progress"}
        if confirmed is not True:
            return {"code": "needs_confirmation"}
        with self.db:
            self.db.execute(
                "INSERT INTO certificates (order_id, created_at) VALUES (?, ?)",
                (order["id"], TODAY),
            )
        return {"code": "issued", "date": TODAY}
