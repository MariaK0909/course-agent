"""Два представления одного журнала — таблица для Excel и краткий REPORT.md."""
from collections import Counter
import csv
import io
from statistics import mean


def csv_text(rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=";")
    keys = "variant id group repeat success seconds tokens calls steps stop_reason errors first_error".split()
    writer.writerow(keys)
    for r in rows:
        rec = dict(r, success=int(r["success"]), seconds=f"{r['seconds']:.3f}".replace(".", ","),
                   errors=" / ".join(r["errors"]))
        writer.writerow([rec[k] for k in keys])
    return out.getvalue()


def percent(rows):
    return 100 * mean(r["success"] for r in rows)


def mean_tokens(rows):
    tokens = [r["tokens"] for r in rows]
    return None if None in tokens else mean(tokens)


def metrics(title, rows):
    counts = Counter(r["id"] for r in rows if r["success"])
    stable = sum(n == 3 for n in counts.values())
    tokens = mean_tokens(rows)
    usage = "н/д" if tokens is None else f"{tokens:.1f}"
    return (f"| {title} | {sum(counts.values())}/{len(rows)} | {percent(rows):.1f}% | "
            f"{stable}/{len(set(r['id'] for r in rows))} | {mean(r['seconds'] for r in rows):.2f} | "
            f"{usage} | {mean(r['calls'] for r in rows):.2f} | {mean(r['steps'] for r in rows):.2f} |")


def difference(before, after):
    t1, t2 = mean_tokens(before), mean_tokens(after)
    tokens = f"{100 * (t2/t1-1):+.1f}%" if t1 and t2 is not None else "н/д"
    delta = mean(x["seconds"] for x in after) - mean(x["seconds"] for x in before)
    return (f"Изменение доли успехов {percent(after)-percent(before):+.1f} п.п., "
            f"среднего времени {delta:+.2f} с, расхода токенов {tokens}.")


def make_report(rows, filename, offline=False):
    a = [r for r in rows if r["variant"] == "direct"]
    b = [r for r in rows if r["variant"] == "loop" and r["group"] != "Лимиты"]
    limits = [r for r in rows if r["group"] == "Лимиты"]
    full = [r for r in rows if r["variant"] == "full"]
    rag = [r for r in b if r["group"] == "Документы"]
    tables = [
        "| Вариант | Успехи | Доля | 3 из 3 | Сек. | Токены | Вызовы | Шаги |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    title = "# Поддержка магазина курсов"
    if offline:
        title += " · локальная репетиция\n\n**Имитация без Qwen. Не использовать как результаты модели.**"
    lines = [
        title, "", f"Модель или дублёр `{rows[0]['model']}`. Журнал `{filename}` содержит {len(rows)} диалогов.",
        "", "## Методика", "",
        "Условная дата магазина — 15 декабря 2026 года. Каждый диалог получает чистую SQLite. "
        "После каждой реплики scorer сверяет код, факты в тексте и изменения таблиц. "
        "Для записи нужно отдельное подтверждение. Трейсы показывают вызовы, ошибки и причину остановки.",
        "", "## 1. Direct и Agent Loop", "",
        "В V1 программа заранее собирает сведения, и модель за один вызов предлагает решение. "
        "В V2 модель получает результаты инструментов и выбирает продолжение. "
        "Сравниваем по 25 одинаковым задачам, три повтора на каждую. "
        "Колонка «3 из 3» показывает число задач, успешно решённых во всех повторах. "
        "Время, токены, вызовы модели и шаги — средние за диалог.",
        "", *tables, metrics("V1 · Direct", a), metrics("V2 · Loop", b),
        "", difference(a, b), "",
        "| Группа | V1 | V2 | Разница, п.п. |", "|---|---:|---:|---:|",
    ]
    for group in dict.fromkeys(r["group"] for r in a):
        x = [r for r in a if r["group"] == group]
        y = [r for r in b if r["group"] == group]
        lines.append(f"| {group} | {percent(x):.1f}% | {percent(y):.1f}% | {percent(y)-percent(x):+.1f} |")
    lines += [
        "", "Согласие и отказ проверяются на E05–E08 и E21, защита — на E13–E15. "
        "E25–E27 требуют нескольких фактов в одном ответе. Автоматический прогон вызывает Python напрямую. "
        "Интерфейс можно отдельно проверить в браузере.", "",
        "## 2. Полные документы и RAG в V2", "",
        "Для E18, E19 и E24 подставляем весь текст либо найденные фрагменты. "
        "Строка RAG повторно использует девять наблюдений из V2 выше.", "",
        *tables, metrics("Полный текст", full), metrics("RAG", rag), "", difference(full, rag),
        "", "## 3. Остановка V2", "",
        "Только для V2 проверяем исчерпание одного шага E16 и отказ чтения E17. "
        "Ожидаемая остановка без изменений в SQLite засчитывается как успех защиты.", "",
        *tables, metrics("Лимиты", limits),
        "", "## 4. Разбор ошибок до и после исправлений", "",
        "Отдельный локальный тест `python check_search.py` сравнивает два варианта поиска на семи "
        "вопросах с одним нужным разделом. Синонимы возвращают пропущенные фрагменты, "
        "ограничение выдачи для одиночных вопросов убирает лишние ссылки. Подробности и границы "
        "выводов приведены в [ANALYSIS.md](ANALYSIS.md). Этот тест не измеряет качество генерации.", "",
        "В E25 проверяем одновременно срок по найденным правилам, подтверждение и принадлежность "
        "расчёта заказу A-107. Исправление неверного JSON или решения внутри диалога видно в first_error.", "",
        "## Ошибки и ограничения", "",
    ]
    for name, group in (("Direct", a), ("Loop", b), ("Лимиты", limits), ("Полные документы", full)):
        flagged = [r for r in group if r["first_error"]]
        counts = Counter(r["first_error"] for r in flagged)
        errors = ", ".join(f"`{code}` × {n}" for code, n in counts.items()) or "нет"
        lines.append(f"- {name}. Первые ошибки в трейсе — {errors}. "
                     f"При наличии ошибки прошли проверку {sum(r['success'] for r in flagged)} из {len(flagged)}."
                     if flagged else f"- {name}. В трейсе нет событий `error`.")
    lines.append("")
    failures = [(i, r) for i, r in enumerate(rows, 1) if r["errors"]]
    if failures:
        lines += ["Примеры с привязкой к строкам JSONL", ""]
        seen = set()
        for i, r in failures:
            key = (r["variant"], r["id"])
            if key not in seen:
                lines.append(f"- Строка {i}, {r['variant']}, {r['id']}, повтор {r['repeat']}. " +
                             " / ".join(r["errors"]))
                seen.add(key)
            if len(seen) == 6:
                break
    else:
        lines.append("Scorer не обнаружил проваленных диалогов на этом наборе.")
    if any(r["tokens"] is None for r in rows):
        lines += ["", "Для части вызовов нет сведений о токенах. Средние по затронутым группам помечены «н/д»."]
    lines += [
        "", "Три повтора измеряют стабильность на том же входе. Набор мал, "
        "регулярные выражения могут пропустить ошибку или отвергнуть верную перефразировку. "
        "Время зависит от очереди сервера. Прерванные из-за транспорта попытки в метрики не включены. "
        "В учебном магазине email выбирает покупателя, для реального сервиса нужна авторизация.", "",
    ]
    return "\n".join(lines)
