"""Проверка V1.1 на тех же задачах Direct. По умолчанию работаем только с локальными данными."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import statistics
import sys
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import baseline
import main
import start_windows
from evaluate import SCHEDULE, read_rows, run_case, signature, summarize
from llm import DEFAULT_MODEL, DEFAULT_URL, ModelError
from reporting import csv_text
from verify_results import verify

SOURCE_ID = "821b854cb69f7742"
SOURCE = ROOT / "results" / f"runs-{SOURCE_ID}.jsonl"
OUT = ROOT / "results" / "prompt_v1_1"
PLAN = [(case, k) for v, case, k in SCHEDULE if v == "direct"]
OLD_RULE = "Список заказов или статус — orders."


def candidate():
    rule = (HERE / "priority.txt").read_text(encoding="utf-8").strip()
    if not rule or rule == OLD_RULE or baseline.DIRECT.count(OLD_RULE) != 1:
        raise ValueError("Невозможно однозначно заменить правило Direct. Проверь priority.txt и baseline.py.")
    return baseline.DIRECT.replace(OLD_RULE, rule + "\n")


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class PreviousConfig:
    model, url, stream = DEFAULT_MODEL, DEFAULT_URL, True


def original():
    if signature(PreviousConfig) != SOURCE_ID:
        raise ValueError("Изменились файлы исходной серии. Запусти проверку в чистой копии проекта.")
    all_rows = verify(SOURCE, root=ROOT)
    rows = [r for r in all_rows if r["variant"] == "direct"]
    if len(rows) != len(PLAN) or any(r["model"] != DEFAULT_MODEL for r in rows):
        raise ValueError("Контрольная выборка Direct не совпала с планом.")
    return rows


def check(rows):
    if len(rows) > len(PLAN):
        raise ValueError("Лишние диалоги в серии V1.1.")
    for i, (row, (case, repeat)) in enumerate(zip(rows, PLAN), 1):
        for turn in row["turns"]:
            usage = [e["tokens"] for e in turn["trace"] if "model_call" in e]
            if len(usage) > 1 or turn["tokens"] != (None if None in usage else sum(usage)):
                raise ValueError(f"V1.1, строка {i}. Проверь число вызовов и токены.")
        expected = summarize("direct", case, repeat, DEFAULT_MODEL, row["turns"])
        if row != expected:
            raise ValueError(f"V1.1, строка {i}. Нарушен порядок или расходятся оценки.")


def manifest(prompt):
    return {"source": SOURCE.name, "model": DEFAULT_MODEL, "stream": True,
            "original_prompt_sha256": digest(baseline.DIRECT), "new_prompt_sha256": digest(prompt),
            "runner_sha256": digest(Path(__file__).read_text(encoding="utf-8")),
            "rows": len(PLAN)}


def read_progress(folder, prompt):
    # Файл метаданных не содержит токена или адреса сервера.
    meta = folder / "config.json"
    journal = folder / "direct.jsonl"
    if not meta.exists():
        if journal.exists():
            raise ValueError("Найден журнал без конфигурации. Не смешивай разные серии.")
        return []
    config = json.loads(meta.read_text(encoding="utf-8"))
    if any(config.get(k) != v for k, v in manifest(prompt).items()):
        raise ValueError("Промпт или программа изменились с начала серии. Сохрани результаты отдельно.")
    rows = read_rows(journal)
    check(rows)
    return rows


def collect(client, folder, prompt):
    if getattr(client, "offline", False) or client.model != DEFAULT_MODEL or not client.stream:
        raise ValueError("Для повторного измерения нужна исходная модель в потоковом режиме.")
    rows = read_progress(folder, prompt)
    folder.mkdir(exist_ok=True, parents=True)
    metadata = manifest(prompt) | {"endpoint_sha256": digest(client.url),
                                   "same_endpoint_as_first": client.url == DEFAULT_URL}
    meta = folder / "config.json"
    if meta.exists() and json.loads(meta.read_text(encoding="utf-8")) != metadata:
        raise ValueError("Адрес изменился в середине серии. Не смешивай измерения разных серверов.")
    if not meta.exists():
        meta.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    # run_case вызывает обычный Baseline.solve. Подмена только в памяти этого процесса.
    previous = baseline.DIRECT
    try:
        baseline.DIRECT = prompt
        for case, k in PLAN[len(rows):]:
            row = run_case(client, "direct", case, k)
            with (folder / "direct.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            rows.append(row)
            result = "OK" if row["success"] else "FAIL · " + " / ".join(row["errors"])
            print(f"{len(rows):02d}/{len(PLAN)}  V1.1  {case.id} ×{k}  {result}", flush=True)
    finally:
        baseline.DIRECT = previous
    return read_progress(folder, prompt)


def summary_line(label, rows):
    counts = Counter(r["id"] for r in rows if r["success"])
    done = sum(counts.values())
    tokens = [r["tokens"] for r in rows]
    avg = "н/д" if None in tokens else f"{statistics.mean(tokens):.1f}"
    times = [r["seconds"] for r in rows]
    return (f"| {label} | {done}/{len(rows)} | {100*done/len(rows):.2f}% | "
            f"{sum(x == 3 for x in counts.values())}/25 | {avg} | "
            f"{statistics.mean(times):.2f} | {statistics.median(times):.2f} |")


def compare(before, after, same):
    if len(before) != len(PLAN) or len(after) != len(PLAN):
        raise ValueError("Сравнение требует две полные серии Direct.")
    check(before)
    check(after)
    def rate(rows, key):
        sub = [r for r in rows if r["id"] == key]
        return f"{sum(r['success'] for r in sub)}/{len(sub)}"
    better, worse = [], []
    for a, b in zip(before, after):
        if a["success"] != b["success"]:
            (better if b["success"] else worse).append(f"{a['id']} ×{a['repeat']}")
    out = ["# Проверка изменённого промпта Direct", "",
           f"Модель `{DEFAULT_MODEL}`. V1 взята из `{SOURCE.name}`. В V1.1 изменено одно правило "
           "системного промпта. Сравнение по 25 сценариям с тремя повторами. V2 повторно не запускалась.",
           "Адрес модели совпадает с первой серией." if same else
           "Адрес модели отличается от первой серии. Тождественность серверных конфигураций не установлена.", "",
           "| Вариант | Успехи | Доля | Все 3 успешны | Токенов в среднем | Среднее, с | Медиана, с |",
           "|---|---:|---:|---:|---:|---:|---:|", summary_line("V1", before), summary_line("V1.1", after),
           "", "## Проверка на всех сценариях", "",
           "| Сценарий | V1 | V1.1 |", "|---|---:|---:|"]
    for key in sorted({r["id"] for r in before}):
        out.append(f"| {key} | {rate(before, key)} | {rate(after, key)} |")
    out += ["", "## Изменения в парах с одинаковым номером повтора", "",
            "- Прошли после неудачи — " + (", ".join(better) or "нет") + ".",
            "- Перестали проходить — " + (", ".join(worse) or "нет") + ".", "",
            "## Что выбрала модель в E27", "",
            "| Серия | Повтор | Решение | Итог | Ответ |", "|---|---:|---|---|---|"]
    for label, rows in (("V1", before), ("V1.1", after)):
        for row in rows:
            if row["id"] == "E27":
                turn = row["turns"][0]
                action = next((e["selected"] for e in turn["trace"] if "selected" in e), "нет")
                verdict = "PASS" if row["success"] else "FAIL"
                answer = " ".join(turn["answer"].split()).replace("|","／")
                out.append(f"| {label} | {row['repeat']} | {action} | {verdict} | {answer} |")
    out += ["", "E27 использован при настройке. E22 проверяет тот же заказ с прямой просьбой выдать сертификат. "
            "Остальные задачи позволяют заметить ухудшения. Номера повторов не фиксируют случайность генерации. "
            "Серии запускались в разное время. По трём ответам на один известный вопрос нельзя оценить эффект "
            "на новых формулировках. Время также зависит от нагрузки сервера."]
    return "\n".join(out) + "\n"


def finish(folder, before, prompt, pack):
    rows = read_progress(folder, prompt)
    cfg = json.loads((folder/"config.json").read_text(encoding="utf-8"))
    report = compare(before, rows, cfg["same_endpoint_as_first"])
    (folder/"comparison.md").write_text(report, encoding="utf-8")
    (folder/"direct.csv").write_text(csv_text(rows), encoding="utf-8-sig", newline="")
    (folder/"prompt.txt").write_text(prompt + "\n", encoding="utf-8")
    with zipfile.ZipFile(pack, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in ("config.json", "direct.jsonl", "direct.csv", "comparison.md", "prompt.txt"):
            z.write(folder / name, name)
    print(summary_line("V1", before))
    print(summary_line("V1.1", rows))
    print("Итоги в results/prompt_v1_1/comparison.md. Для разбора готов", pack.name)


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", action="store_true", help="Запустить или продолжить повторный эксперимент с Qwen")
    args = p.parse_args()
    before = original()
    prompt = candidate()
    rows = read_progress(OUT, prompt)
    print(f"V1.1 · готово {len(rows)} из {len(PLAN)}. Сохранены исходные сценарии и правила оценки.")
    if len(rows) == len(PLAN):
        print("Все диалоги V1.1 проверены. Дополнительные вызовы модели не нужны.")
    elif not args.run:
        print("Локальная проверка пройдена. Запросов к модели не было.")
        return
    else:
        if sys.platform == "win32":
            main.getpass = start_windows.clipboard_prompt
        collect(main.live_client(), OUT, prompt)
    finish(OUT, before, prompt, ROOT / "Course_Agent_Eval_02_results.zip")


if __name__ == "__main__":
    try:
        cli()
    except (KeyboardInterrupt, EOFError):
        print("\nОстановлено. Завершённые диалоги сохранены.")
        sys.exit(130)
    except (ModelError, OSError, ValueError, KeyError, TypeError) as err:
        print("Остановка.", err)
        sys.exit(1)
