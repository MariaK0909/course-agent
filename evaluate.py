"""Eval серии. Журнал дополняется только после завершения целого диалога."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from agent import Agent
from baseline import Baseline
from cases import CASES
from llm import ModelError
from scorer import changes, score_turn, state
from reporting import csv_text, make_report

ROOT = Path(__file__).resolve().parent


def schedule():
    # Чередуем порядок пары для снижения влияния загрузки сервера.
    for repeat in range(1, 4):
        for i, case in enumerate(CASES):
            if case.group == "Лимиты":
                yield "loop", case, repeat
                continue
            order = ("direct", "loop") if (repeat + i) % 2 else ("loop", "direct")
            for variant in order:
                yield variant, case, repeat
            if case.group == "Документы":
                yield "full", case, repeat


SCHEDULE = list(schedule())


def unavailable(*args, **kwargs):
    raise sqlite3.OperationalError("Поиск недоступен по сценарию E17")


def summarize(variant, case, repeat, model, turns):
    """Проверяем как свежие, так и сохранённые результаты одним scorer."""
    if len(turns) != len(case.turns):
        raise ValueError(f"{case.id} — неполный диалог")
    errors = [e for i, turn in enumerate(turns, 1) for e in score_turn(case, i, turn, variant)]
    events = [event for turn in turns for event in turn["trace"]]
    issues = [e["error"] for e in events if e.get("error")]
    counts = [t["tokens"] for t in turns]
    return {
        "variant": variant, "id": case.id, "group": case.group, "repeat": repeat, "model": model,
        "success": not errors, "errors": errors, "first_error": issues[0] if issues else "",
        "seconds": round(sum(t["seconds"] for t in turns), 3),
        "tokens": None if None in counts else sum(counts),
        "calls": sum("model_call" in e for e in events), "steps": sum("step" in e for e in events),
        "stop_reason": turns[-1]["stop_reason"], "turns": turns,
    }


def run_case(client, variant, case, repeat=1):
    """Task. На один сценарий — одна новая SQLite, общая для всех реплик."""
    cls = Baseline if variant == "direct" else Agent
    agent = cls(client, variant=variant, max_steps=case.limit)
    turns = []
    try:
        if case.outage:
            agent.shop.lookup = unavailable
        for question, _, _ in case.turns:
            before = state(agent.shop.db)
            turn = agent.ask(question)
            if turn["code"] == "api_error":
                raise ModelError(turn["answer"])
            turn["changes"] = changes(before, state(agent.shop.db))
            turns.append(turn)
    finally:
        agent.shop.close()
    return summarize(variant, case, repeat, client.model, turns)


def signature(client):
    """Меняются код, модель, режим, источник или данные — начинаем новый файл."""
    config = [client.model, getattr(client, "url", ""), getattr(client, "stream", False)]
    digest = hashlib.sha256(json.dumps(config).encode())
    files = sorted(ROOT.glob("*.py")) + sorted((ROOT / "shop").glob("*"))
    for path in files:
        if path.is_file():
            digest.update(path.name.encode())
            digest.update(path.read_text(encoding="utf-8").encode())
    return digest.hexdigest()[:16]


def read_rows(path):
    if not path.exists():
        return []
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s.strip()]


def check_rows(rows, complete=True):
    """Сверяем журнал с протоколом, заново считаем оценки и расход по шагам."""
    if not rows or len(rows) > len(SCHEDULE) or (complete and len(rows) != len(SCHEDULE)):
        raise ValueError(f"Длина серии {len(rows)} из {len(SCHEDULE)}")
    for idx, (row, (variant, case, repeat)) in enumerate(zip(rows, SCHEDULE), 1):
        for turn in row["turns"]:
            usage = [e["tokens"] for e in turn["trace"] if "model_call" in e]
            if usage and (None if None in usage else sum(usage)) != turn["tokens"]:
                raise ValueError(f"Запись {idx} — расход токенов расходится с трейсом")
        expected = summarize(variant, case, repeat, rows[0]["model"], row["turns"])
        if row != expected:
            raise ValueError(f"Запись {idx} — нарушен порядок серии или не сходятся оценки")


def save_report(path, rows, offline):
    """CSV для Excel, отчёт с привязкой к серии и резервная копия предыдущего."""
    report = make_report(rows, path.name, offline)
    path.with_suffix(".csv").write_text(csv_text(rows), encoding="utf-8-sig", newline="")
    path.with_suffix(".md").write_text(report, encoding="utf-8")
    if not offline:
        current = ROOT / "REPORT.md"
        if current.exists() and current.read_text(encoding="utf-8") != report:
            from datetime import datetime
            backup = ROOT / "logs" / datetime.now().strftime("REPORT-%Y%m%d-%H%M%S-%f.md")
            backup.parent.mkdir(exist_ok=True)
            backup.write_bytes(current.read_bytes())
        current.write_text(report, encoding="utf-8")


def evaluate(client, series="", offline=False):
    """При сбое API повтор той же команды продолжит с первого незавершённого кейса."""
    if series and not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", series):
        raise ValueError("Имя серии — от 1 до 32 латинских букв, цифр, дефисов или подчёркиваний")
    offline = offline or getattr(client, "offline", False)
    folder = ROOT / ("logs" if offline else "results")
    folder.mkdir(exist_ok=True)
    suffix = "-" + series if series else ""
    path = folder / f"runs-{signature(client)}{suffix}.jsonl"
    rows = read_rows(path)
    if rows:
        check_rows(rows, complete=False)
    print(f"{folder.name}/{path.name} · сохранено {len(rows)} из {len(SCHEDULE)}")
    for variant, case, repeat in SCHEDULE[len(rows):]:
        try:
            row = run_case(client, variant, case, repeat)
        except ModelError:
            print(f"Прерван {variant} {case.id} ×{repeat}. После восстановления связи повтори ту же команду.")
            raise
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        rows.append(row)
        outcome = "OK" if row["success"] else "FAIL · " + " / ".join(row["errors"])
        print(f"{len(rows):03d}/{len(SCHEDULE)} {variant} {case.id} ×{repeat} · {outcome} · "
              f"{row['seconds']} с · токены {row['tokens']}", flush=True)
    check_rows(rows)
    save_report(path, rows, offline)
    failures = sum(not r["success"] for r in rows)
    print(f"Всего ошибок диалогов {failures}. Сводка в {folder.name}/{path.stem}.md")
    if offline and failures:
        raise ValueError(f"В репетиции не пройдено {failures} диалогов. См. журнал {path.name}")
    return path
