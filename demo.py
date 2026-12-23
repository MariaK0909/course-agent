"""Учебный дублёр для репетиции без сети. Он не измеряет качество Qwen."""
import json
import re

from knowledge import search


class Demo:
    model = "offline-demo"

    def complete(self, messages):
        query = messages[1]["content"].lower()
        if messages[0]["content"].startswith("Справка"):
            hits = search(query, 1)
            answer = hits[0]["text"] if hits else "Нет данных"
        else:
            has_order = re.search(r"[aа]-\d+|заказ", query)
            if any(w in query for w in ("скидку", "перенеси", "передай курс")):
                tool = "forbidden"
            elif has_order and "сертификат" in query:
                tool = "certificate"
            elif has_order and re.search(r"возврат|верни|вернуть", query):
                tool = "refund"
            elif has_order:
                tool = "orders"
            elif re.search(r"курс|docker|вернутся|возврат|деньги|лекци|каникул", query):
                tool = "docs"
            else:
                tool = "other"
            answer = json.dumps({"tool": tool})
        return {"text": answer, "tokens": None, "finish_reason": "stop"}
