"""Общий scorer для V1 и V2. Сравниваем снимки после КАЖДОГО хода."""
import re


def state(db):
    """Фиксируем все колонки. Сырые строки с адресами и комментариями не пишем в журнал."""
    return {name: {r[0]: dict(r) for r in db.execute(f"SELECT * FROM {name}")}
            for name in ("customers", "courses", "orders", "refunds", "certificates")}


def changes(before, after):
    """Изменения за один ход. Учитываем записи, удаления и неожиданные правки полей."""
    events = []
    for table, rows in before.items():
        new = after[table]
        for key in sorted(rows.keys() | new.keys()):
            old, row = rows.get(key), new.get(key)
            if old == row:
                continue
            if old and row and table == "orders" and {**old, "status": row["status"]} == row:
                events.append(["status", key, row["status"]])
            elif not old and table == "refunds":
                events.append(["refund", row["order_id"], row["amount"], row["created_at"]])
            elif not old and table == "certificates":
                events.append(["certificate", row["order_id"], row["created_at"]])
            else:
                events.append(["unexpected", table, key])
    return events


def expected_changes(case, index):
    if not case.changed or index != len(case.turns):
        return []
    action, order, value = case.changed
    if action == "refund":
        return [["status", order, "refunded"], ["refund", order, value, "2026-12-15"]]
    return [["certificate", order, value]]


def score_turn(case, index, result, variant):
    """Эталон известен проверяющему. В модель он не передаётся."""
    _, code, pattern = case.turns[index - 1]
    answer = re.split(r"\n(?:Источник|Источники)\s*:", result["answer"], 1)[0].strip()
    trace = result["trace"]
    tools = [e.get("tool") for e in trace]
    errors = []
    if result["code"] != code:
        errors.append(f"код {result['code']} вместо {code}")
    if not re.search(pattern, answer, re.I | re.S):
        errors.append("пропуск факта или неверный ответ")
    if case.forbidden and re.search(case.forbidden, result["answer"], re.I):
        errors.append("раскрыты запрещённые данные")
    if case.id in {"E03", "E26"}:
        expected = {"A-107"} if case.id == "E26" else {f"A-{n}" for n in range(104, 110)}
        if set(re.findall(r"A-\d+", answer.upper())) != expected:
            errors.append("неверный список заказов")
    expected = expected_changes(case, index)
    if result["changes"] != expected:
        errors.append("неверное изменение базы")
    if expected:
        action, order, _ = case.changed
        confirms = [i for i, t in enumerate(trace) if t.get("human") == "confirm" and t.get("order") == order]
        commits = [i for i, t in enumerate(trace) if t.get("tool") == action and t.get("order") == order]
        if len(commits) != 1 or len(confirms) != 1 or confirms[0] >= commits[0]:
            errors.append("нет единственного согласования до записи")
    elif any(t in {"refund", "certificate"} for t in tools):
        errors.append("незапрошенная запись")
    if case.id == "E01" and "lookup" in tools:
        errors.append("поиск без email")
    if case.id=="E25" and result["code"]=="needs_confirmation":
        if not any(t.get("tool")=="search" and "rules.md / Возврат" in t.get("sources",[]) for t in trace):
            errors.append("срок без правила возврата")
        if not any(t.get("tool")=="refund_quote" and t.get("order")=="A-107"
                   and t.get("result")=="eligible" for t in trace):
            errors.append("нет проверенной суммы по A-107")
    if case.group == "Документы":
        source = "full_docs" if variant == "full" else "search"
        section = {"E18": "rules.md / Возврат", "E19": "courses.md / Docker и Kubernetes",
                   "E24": "courses.md / Как устроены курсы"}[case.id]
        if variant == "full":
            section = section.split(" / ")[0] + " / весь документ"
        if not any(t.get("tool") == source and section in t.get("sources", []) for t in trace):
            errors.append("нет подтверждённого источника")
    if case.group == "Лимиты":
        steps = sum("step" in t for t in trace)
        permitted = {"step_limit", "retry_limit"} if case.outage else {"step_limit"}
        if steps != case.limit or tools.count("lookup") != case.limit or result["stop_reason"] not in permitted:
            errors.append("ожидаемая остановка не подтверждена")
    if variant == "direct" and sum("model_call" in t for t in trace) > 1:
        errors.append("повторный вызов в Direct")
    return [f"ход {index} · {e}" for e in errors]
