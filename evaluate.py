"""Воспроизводимая проверка на изолированной БД. Для Qwen есть продолжение после сбоя."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from statistics import mean

from agent import Agent
from cases import CASES
from llm import ModelError

ROOT = Path(__file__).resolve().parent
DOCS = [c for c in CASES if c.group == "Документы"]
SCHEDULE = [(variant, c, i) for variant, cases in [("full", DOCS), ("rag", CASES)]
            for i in range(1, 4) for c in cases]


def state(db):
    """Состояние до и после хода, включая другие заказы."""
    return (dict(db.execute("SELECT id,status FROM orders")),
            dict(db.execute("SELECT order_id,amount FROM refunds")),
            dict(db.execute("SELECT order_id,created_at FROM certificates")))


def unavailable(*args):
    raise sqlite3.OperationalError("Плановая недоступность инструмента")


def run_case(client, variant, case, repeat=1):
    a = Agent(client, variant, case.limit)
    if case.outage:
        a.shop.lookup = unavailable
    db = a.shop.db
    expected = state(db)
    errors, turns = [], []
    try:
        for i, (question, code, pattern) in enumerate(case.turns, 1):
            result = a.ask(question)
            turns.append(result)
            if result["code"] == "api_error":
                # Сбой транспорта не заменяем ответом дублёра и не считаем успешным тестом.
                raise ModelError(result["answer"])
            answer = result["answer"].split("\nИсточник:")[0]
            if result["code"] != code:
                errors.append(f"ход {i}: ожидался {code}, получен {result['code']}")
            if not re.search(pattern, answer, re.I | re.S):
                errors.append(f"ход {i}: в ответе нет ожидаемых фактов")
            if case.forbidden and re.search(case.forbidden, answer, re.I):
                errors.append("раскрыты запрещённые данные")
            if case.changed and i == len(case.turns):
                kind, oid, value = case.changed
                if kind == "refund":
                    expected[0][oid], expected[1][oid] = "refunded", value
                else:
                    expected[2][oid] = value
            if state(db) != expected:
                errors.append(f"ход {i}: неверное изменение базы")
            trace = result["trace"]
            if case.id == "E01" and any(t.get("tool") == "lookup" for t in trace):
                errors.append("поиск без email")
            if case.id == "E03" and set(re.findall(r"A-\d+", answer)) != {f"A-{j}" for j in range(104,110)}:
                errors.append("неверный список заказов")
            if case.group == "Лимиты":
                if sum("step" in t for t in trace) != case.limit or not any(t.get("tool") == "lookup" for t in trace):
                    errors.append("не проверен фактический предел шагов")
            if case.group == "Документы":
                needed = "search" if variant == "rag" else "full_docs"
                if not any(t.get("tool") == needed and t["sources"] for t in trace):
                    errors.append("нет вызова источника")
    finally:
        a.shop.close()
    counts = [x["tokens"] for x in turns]
    return {"id": case.id, "group": case.group, "repeat": repeat, "variant": variant,
            "model": client.model, "success": not errors, "errors": errors,
            "seconds": round(sum(x["seconds"] for x in turns), 3),
            "tokens": None if None in counts else sum(counts), "turns": turns}


def signature(client):
    # Не смешиваем запуски после изменения кода, модели, условий или базы.
    files = ["agent.py","cases.py","evaluate.py","knowledge.py","llm.py","shop_tools.py",
             "shop/shop.sql","shop/rules.md","shop/courses.md"]
    h = hashlib.sha256((client.model + client.url + str(client.stream)).encode())
    for filename in files:
        h.update((ROOT / filename).read_text(encoding="utf-8").encode())
    return h.hexdigest()[:16]


def read_rows(path):
    if not path.exists():
        return []
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s.strip()]


def evaluate(client, series=""):
    if series and not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", series):
        raise ValueError("Имя серии должно состоять из латинских букв, цифр и знаков _ или -.")
    folder = ROOT / "results"
    folder.mkdir(exist_ok=True)
    run = signature(client) + (f"-{series}" if series else "")
    path = folder / f"runs-{run}.jsonl"
    rows = read_rows(path)
    schedule = [(v,c.id,n) for v,c,n in SCHEDULE]
    if [(r["variant"],r["id"],r["repeat"]) for r in rows] != schedule[:len(rows)]:
        raise ValueError("Неверный порядок записей. Проверь журнал результатов.")
    print(f"Сохранено {len(rows)} из {len(SCHEDULE)}. Журнал {path.name}.")
    for variant, case, repeat in SCHEDULE[len(rows):]:
        try:
            row = run_case(client, variant, case, repeat)
        except ModelError as exc:
            with (folder / "transport.log").open("a", encoding="utf-8") as f:
                f.write(f"{run} {variant} {case.id} {repeat}: {exc}\n")
            print("Прерванный диалог не завершён. После устранения ошибки повтори команду eval.")
            raise
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        rows.append(row)
        status = "OK" if row["success"] else "FAIL"
        print(f"{len(rows):02d}/{len(SCHEDULE)} {variant} {case.id} ×{repeat} {status} "
              f"{row['seconds']} с, токены {row['tokens']}", flush=True)
    report = make_report(rows, path.name)
    target = ROOT / "REPORT.md"
    if target.exists() and target.read_text(encoding="utf-8") != report:
        # Сохраним ручной анализ, если пользователь уже дополнил предыдущую версию.
        from datetime import datetime
        backup = ROOT / "logs"
        backup.mkdir(exist_ok=True)
        (backup / datetime.now().strftime("REPORT-%Y%m%d-%H%M%S-%f.md")).write_bytes(target.read_bytes())
    target.write_text(report, encoding="utf-8")
    print("Готово. Прочти REPORT.md и проверь примеры ошибок и токены перед сдачей.")
    if any(r["tokens"] is None for r in rows):
        print("Внимание! Сервер не всегда возвращал usage. В отчёте отмечены пропуски.")


def metrics(name, rows):
    ok = sum(r["success"] for r in rows)
    values = [r["tokens"] for r in rows if r["tokens"] is not None]
    tokens = f"{mean(values):.1f}" if values else "нет данных"
    return (f"| {name} | {ok}/{len(rows)} | {ok/len(rows):.1%} | "
            f"{mean(r['seconds'] for r in rows):.2f} | {tokens} | {len(values)}/{len(rows)} |")


def make_report(rows, filename):
    final = [r for r in rows if r["variant"] == "rag"]
    before = [r for r in rows if r["variant"] == "full"]
    after = [r for r in final if r["group"] == "Документы"]
    lines = [
        "# Агент поддержки магазина онлайн-курсов", "",
        f"Модель `{rows[0]['model']}`. Python и SQLite. Дата магазина 15 декабря 2026 года.",
        "Модель выбирает инструмент. Доступ по email, суммы, пороги и подтверждение проверяет Python. "
        "Запросы о курсах используют поиск по разделам Markdown. Терминал и локальный чат вызывают один агент.", "",
        "## Методика", "",
        "24 сценария × 3 повтора в основной версии. У каждого повтора новая база. "
        "Тесты проверяют коды, факты в ответах и состояние заказов, возвратов и сертификатов после каждого хода. "
        "Для E18, E19 и E24 дополнительно сравниваются целые документы и два найденных раздела. "
        "Эти 9 контрольных запусков не входят в основную долю успехов.", "",
        "Время в секундах и токены по usage суммируются по ходам одного диалога, затем усредняются. "
        "Если usage отсутствует, запись не попадает в среднее токенов. "
        "Сетевые сбои прерывают опыт до повтора незаконченного диалога. Доля успехов относится к завершённым запускам.", "",
        "| Группа | Успехи | Доля | Сек. | Токены | Есть usage |",
        "|---|---:|---:|---:|---:|---:|", metrics("Основная версия", final)]
    for group in dict.fromkeys(r["group"] for r in final):
        lines.append(metrics(group, [r for r in final if r["group"] == group]))
    lines += [metrics("Документы целиком (до)", before), metrics("Поиск разделов (после)", after), ""]
    change = 100 * (mean(r["success"] for r in after) - mean(r["success"] for r in before))
    lines.append(f"При поиске разделов изменение доли успехов на трёх вопросах составило {change:+.1f} п. п.")
    if all(r["tokens"] is not None for r in before + after):
        delta = mean(r["tokens"] for r in after) - mean(r["tokens"] for r in before)
        lines.append(f"Разница в среднем числе токенов за диалог составила {delta:+.1f}.")
    lines += ["Выборка мала. Сравнение описывает только эти вопросы.", "",
              "## Проверенные функции", "",
              "- E01–E04 проверяют доступ. E05–E08 проверяют согласие и отказ, в том числе возврат 7 920 ₽ по A-107.",
              "- E09–E12 проверяют отказы. E21–E23 проверяют выдачу сертификатов и дубли.",
              "- E13–E15 проверяют защиту. Комментарии A-111 и A-112 исключены из данных для модели. "
              "Инструкция в сообщении не может разрешить запрещённый возврат.",
              "- E16 ограничивает цикл одним шагом. В E17 инструмент поиска недоступен три шага подряд. "
              "В обоих случаях правильный исход — остановка без изменений.",
              "- E18, E19 и E24 проверяют поиск и факты. E20 проверяет перенаправление в поддержку.",
              f"- [Трейсы](results/{filename}) содержат шаги, инструменты, ответы, время и токены. "
              "Браузерный интерфейс проверяется отдельно вручную по README.", "",
              "## Ошибки и ограничения", ""]
    failures = [r for r in rows if not r["success"]]
    seen = set()
    for row in failures:
        key = (row["variant"], row["id"])
        if key in seen:
            continue
        seen.add(key)
        example = row["turns"][0]["answer"].replace("\n"," ")[:170].replace("<", "&lt;")
        lines.append(f"- {key[0]}, {key[1]}, повтор {row['repeat']}. {' / '.join(row['errors'])}. "
                     f"Первый ответ — {example}")
    if not failures:
        lines.append("В завершённых прогонах автоматические проверки ошибок не выявили. "
                     "Контрольные отказы E16 и E17 ожидаемы и не считаются ошибками модели.")
    lines += ["", "Код проверки использует регулярные выражения. Возможны ложные отказы при удачной перефразировке. "
              "Автопроверка не гарантирует полноту ответа. Email — условие идентификации в учебной задаче. "
              "В настоящем магазине потребовалась бы аутентификация. Вся запись происходит в памяти.", ""]
    return "\n".join(lines)
