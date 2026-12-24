"""Сравнить V1.1 с новым независимым прогоном V1 в копии, созданной prepare_run.py."""
from pathlib import Path
import os
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments import prompt_eval as exp
from llm import ModelError


def run():
    if not (ROOT / ".independent-run").is_file() or (ROOT / "results/sources.json").exists():
        raise ValueError("Создай копию через python experiments/prepare_run.py и перейди в неё.")
    # Используем контроль из той же копии и с того же адреса. Параметры меняются только в этом процессе.
    cfg = SimpleNamespace(model=exp.DEFAULT_MODEL, stream=True,
                          url=os.environ.get("AGENT_URL", exp.DEFAULT_URL).strip())
    exp.DEFAULT_URL = cfg.url
    exp.SOURCE = ROOT / "results" / f"runs-{exp.signature(cfg)}.jsonl"
    if not exp.SOURCE.is_file():
        raise ValueError("Заверши первую серию в этой папке с той же моделью и адресом.")
    before = [r for r in exp.verify(exp.SOURCE, root=ROOT) if r["variant"] == "direct"]
    prompt = exp.candidate()
    rows = exp.read_progress(exp.OUT, prompt)
    if len(rows) < len(exp.PLAN):
        if sys.platform == "win32":
            exp.main.getpass = exp.start_windows.clipboard_prompt
        exp.collect(exp.main.live_client(), exp.OUT, prompt)
    exp.finish(exp.OUT, before, prompt, ROOT / "Course_Agent_Eval_02_results.zip")


if __name__ == "__main__":
    try:
        run()
    except (KeyboardInterrupt, EOFError):
        print("\nОстановлено. Завершённые диалоги сохранены.")
        sys.exit(130)
    except (OSError, ModelError, ValueError, TypeError, KeyError) as exc:
        print("Остановка.", exc)
        sys.exit(1)
