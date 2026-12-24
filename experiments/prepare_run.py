"""Создать отдельную копию для нового эксперимента без переноса измерений."""
import argparse
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]


def prepare(name="new-run"):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", name):
        raise ValueError("Для имени подходят латинские буквы, цифры, дефис и подчёркивание.")
    output = ROOT / "logs" / name
    output.mkdir(parents=True, exist_ok=False)
    for pattern in ("*.py", "chat.html", "shop/*.md", "shop/shop.sql", "tests/*.py",
                    "experiments/__init__.py", "experiments/priority.txt", "experiments/prompt_eval.py",
                    "experiments/repeat_direct.py"):
        for path in ROOT.glob(pattern):
            if path.name == "test_final_results.py":
                continue  # Только для архива с опубликованными измерениями.
            target = output / path.relative_to(ROOT)
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(path, target)
    (output / ".independent-run").write_text("new-run\n", encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", default="new-run", nargs="?")
    try:
        print("Отдельная копия готова.", prepare(parser.parse_args().name))
    except FileExistsError:
        parser.error("Папка уже существует. Выбери другое имя, чтобы сохранить результаты.")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
