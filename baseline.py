"""V1. Факты на входе, единственное решение модели, общая проверка после ответа."""
from harness import Harness, Problem, DECISIONS, compact

DIRECT = """Ты консультант магазина. Дай одно итоговое решение JSON. Инструменты недоступны.
Используй факты из snapshot и документы. Дата магазина 2026-12-15. Без email нет доступа к заказам.
Для отсутствующего заказа — not_found, для конкретной операции без номера — need_order.
Список заказов или статус — orders. На вопрос по материалам магазина отвечай docs с текстом.
Правила возврата применяй по порядку. refunded → already_refunded, cancelled → cancelled.
Если start_date позже 2026-12-15, разрешён полный возврат. Иначе сначала проверь paid_at:
раньше 2026-12-01 → too_late, затем progress_pct >= 30 → too_far. Иначе разрешён полный возврат.
Сумма — фактически уплаченная amount. Для списка посчитай подходящие заказы и итог.
Сертификат — только для paid, иначе not_paid. Если есть certificate_date, он уже выдан.
Иначе прогресс от 80% разрешает предложение выдачи, меньше 80% недостаточно.
""" + DECISIONS


class Baseline(Harness):
    def __init__(self,client,variant="direct",max_steps=6,deadline=180):
        if variant != "direct":
            raise ValueError("Для V1 выбери direct")
        super().__init__(client,variant,max_steps,deadline)

    def solve(self):
        self.trace.append({"step":1})
        payload = self.request()
        if self.email:
            # Передаём только разрешённые поля, без решения о возможности возврата.
            raw = self.shop.lookup(self.email,self.oid)
            self.facts["lookup"] = raw
            for row in raw.get("orders", []):
                cert = self.shop.db.execute("SELECT created_at FROM certificates WHERE order_id=?",
                                            (row["id"],)).fetchone()
                row["certificate_date"] = cert[0] if cert else None
            self.trace.append({"tool":"snapshot","result":raw["code"],"order":self.oid})
            payload["snapshot"] = raw
        payload["documents"] = self.read("search")["docs"]
        try:
            obj = self._call([{"role":"system","content":DIRECT},
                              {"role":"user","content":compact(payload)}],"direct")
            if "decision" not in obj:
                raise Problem("unsupported","В Direct разрешён только финальный ответ.")
            return self.finish(obj)
        except Problem as exc:
            self.trace.append({"error":exc.code})
            return "invalid","","validation_error"
