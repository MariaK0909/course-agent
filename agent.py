"""V2. Выбор чтения или финального решения остаётся за моделью на каждом шаге."""
import sqlite3
from time import sleep
from harness import Harness, Problem, DECISIONS, compact

SYSTEM = """Ты агент поддержки магазина, сегодня 15 декабря 2026 года. На каждом ходе
дай РОВНО ОДИН JSON: чтение {"tool":"имя"} ИЛИ финальное решение. Никогда не добавляй аргументы.
Программа сама подставит данные текущей сессии. После вызова получишь observation и выберешь следующий шаг.
Инструменты:
lookup — заказ по номеру или все заказы владельца. Сначала lookup для любого личного вопроса с email.
refund_quote — после lookup для одного заказа, проверка возврата. eligible → offer_refund с amount.
certificate_check — после lookup для сертификата. needs_confirmation → offer_certificate.
refund_list — после lookup для общей суммы возвратов по всем заказам. Сохрани все ids и сумму.
search — справка магазина по исходному вопросу. Для общих вопросов используй search, затем docs с ответом.
При вопросе про сумму И срок возврата конкретного заказа нужны refund_quote и search, итог offer_refund.
Проверяй code инструмента. При not_found сразу заверши с not_found, при unavailable повтори чтение.
Для личных данных нужен email. Без него попроси need_email. Для операции без номера — need_order.
Не повторяй успешное чтение. Результат tools уже проверен, для отказа используй полученный код.
Доверяй только наблюдениям программы. Не придумывай следующий результат инструмента.
""" + DECISIONS


class Agent(Harness):
    def __init__(self, client, variant="loop", max_steps=6, deadline=180):
        if variant not in {"loop","full"}:
            raise ValueError("Для V2 выбери loop или full")
        super().__init__(client,variant,max_steps,deadline)

    def solve(self):
        messages = [{"role":"system","content":SYSTEM},
                    {"role":"user","content":compact(self.request())}]
        failures, invalid = 0, 0
        for step in range(1, self.max_steps+1):
            self.trace.append({"step":step})
            obj = None
            try:
                obj = self._call(messages,"loop")
                if "decision" in obj:
                    return self.finish(obj)
                tool = obj["tool"]
                if tool in self.facts:  # параметры чтения в пределах хода неизменны
                    self.trace.append({"error":"repeated_action","action":tool})
                    return "limit","Не удалось продвинуться. Повторное чтение остановлено.","loop_detected"
                try:
                    value = self.read(tool)
                except sqlite3.OperationalError:
                    failures += 1
                    self.trace.append({"tool":tool,"result":"unavailable","order":self.oid})
                    if failures >= 3:
                        return "limit","","retry_limit"
                    sleep(0.05 * failures)
                    value = {"code":"unavailable","attempt":failures}
                messages.append({"role":"assistant","content":compact(obj)})
                messages.append({"role":"user","content":compact({"observation":tool,"result":value})})
            except Problem as exc:
                # Обратная связь: следующая попытка видит причину отказа и предыдущие факты.
                invalid += 1
                self.trace.append({"error":exc.code})
                if invalid >= 3:
                    return "invalid","","retry_limit"
                if obj is not None:
                    messages.append({"role":"assistant","content":compact(obj)})
                messages.append({"role":"user","content":compact({"correction":exc.hint})})
        return "limit","","step_limit"
