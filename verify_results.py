"""Проверка записанных строк и отчёта. Повторных запросов к модели нет."""
import argparse
from pathlib import Path
import sys

from evaluate import check_rows, read_rows
from reporting import csv_text, make_report

ROOT = Path(__file__).resolve().parent


def verify(path=None, offline=False, root=ROOT):
    if path is None:
        folder = root / ("logs" if offline else "results")
        path = max(folder.glob("runs-*.jsonl"), key=lambda p: p.stat().st_mtime_ns, default=None)
        if path is None:
            raise ValueError(f"В {folder.name} нет журнала. Сначала заверши серию.")
    path = Path(path)
    offline = offline or path.resolve().parent.name == "logs"
    rows = read_rows(path)
    check_rows(rows)
    with path.with_suffix(".csv").open("r", encoding="utf-8-sig", newline="") as src:
        if src.read().replace("\r\n", "\n") != csv_text(rows).replace("\r\n", "\n"):
            raise ValueError("CSV расходится с журналом")
    expected = make_report(rows, path.name, offline)
    if path.with_suffix(".md").read_text(encoding="utf-8") != expected:
        raise ValueError("Сводка серии расходится с журналом")
    if not offline:
        report = (root / "REPORT.md").read_text(encoding="utf-8")
        if expected not in report:
            raise ValueError(f"REPORT.md должен содержать сводку этой серии {path.name}")
    print(f"OK · {len(rows)} строк · {'репетиция' if offline else 'эксперимент'} · "
          f"{sum(not r['success'] for r in rows)} неуспешных диалогов. Журнал, CSV и сводка согласованы.")
    return rows


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("journal", nargs="?", type=Path)
    arg.add_argument("--offline", action="store_true", help="Последняя репетиция из logs/")
    args = arg.parse_args()
    try:
        verify(args.journal, args.offline)
    except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
        print("Ошибка проверки.", exc)
        sys.exit(1)
