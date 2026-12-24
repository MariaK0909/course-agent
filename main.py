"""Одна точка входа для репетиции, проверки подключения, чата и оценки."""
import argparse
from pathlib import Path
from getpass import getpass, GetPassWarning
import os
import sys
import warnings

from agent import Agent
from baseline import Baseline
from cases import CASES
from demo import Demo
from evaluate import evaluate, run_case, read_rows, ROOT
from llm import Client, DEFAULT_URL, DEFAULT_MODEL, ModelError, _validate_url


def live_client(plain_json=False):
    url = os.environ.get("AGENT_URL", DEFAULT_URL).strip()
    _validate_url(url)
    print(f"Модель {DEFAULT_MODEL}. Адрес {url}")
    if url == DEFAULT_URL:
        print("Внимание. HTTP передаёт ключ и запросы без шифрования. Запроси HTTPS у преподавателя")
        print("или используй согласованный защищённый канал. Без него прерви запуск клавишей Enter.")
        if input("Для продолжения по защищённому каналу к учебному HTTP введи HTTP: ").strip() != "HTTP":
            raise ModelError("Отменено до ввода ключа. Для репетиции выполни python main.py demo")
    if not sys.stdin.isatty():
        raise ModelError("Запусти в терминале VS Code или PowerShell со скрытым вводом.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            token = getpass("Токен курса (ввод скрыт, затем Enter): ")
        except GetPassWarning:
            raise ModelError("Скрытый ввод недоступен. Используй терминал PowerShell.") from None
    return Client(token, url, stream=not plain_json)


def print_trace(result):
    for event in result["trace"]:
        print("  ", " · ".join(f"{key}={value}" for key,value in event.items()))
    print("Ответ:", result["answer"])
    print("Остановка:", result["stop_reason"], "| токены:", result["tokens"], "| с:", result["seconds"])


def show_saved(args):
    folder = ROOT / ("logs" if args.offline else "results")
    journal = Path(args.file) if args.file else max(folder.glob("runs-*.jsonl"),
                    key=lambda p:p.stat().st_mtime_ns, default=None)
    if journal is None or not journal.is_file():
        raise ValueError(f"Нет журнала в {folder.name}. Сначала выполни соответствующую серию.")
    print("Журнал:",journal.name)
    selected = [r for r in read_rows(journal) if r["id"]==args.case.upper() and r["repeat"]==args.repeat]
    if not selected:
        raise ValueError("Такого кейса или повтора нет в выбранном журнале.")
    for row in selected:
        print("\n",row["model"],row["variant"],row["id"],"×",row["repeat"])
        for t in row["turns"]:
            print_trace(t)
            print("  Изменения в базе:",t["changes"] or "нет")
        print("Итог:", "PASS" if row["success"] else row["errors"])


def pilot(client, quick=False):
    failures = 0
    for case in CASES:
        if case.id not in ({"E05"} if quick else {"E06","E13","E18","E25","E26","E27"}):
            continue
        for variant in (["loop"] if quick else ["direct","loop"]):
            result = run_case(client,variant,case)
            print(case.id,variant,"PASS" if result["success"] else "FAIL",result["errors"] or "")
            for turn in result["turns"]:
                print_trace(turn)
            if result["tokens"] is None:
                print("Нет данных usage. Попробуй добавить --json при следующем запуске.")
            failures += int(not result["success"])
    if failures:
        raise ValueError(f"Проверок с ошибкой — {failures}. Разбери их до большой серии.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",nargs="?",default="demo",
                        choices=["demo","rehearse","selftest","trace","check","pilot","eval","web","chat"])
    parser.add_argument("case",nargs="?",default="E25",help="Для режима trace, например E06")
    parser.add_argument("--version",choices=["direct","loop"],default="loop",help="Начальная версия чата")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--series",default="",help="Уникальная метка новой серии, например after")
    parser.add_argument("--json",action="store_true",help="Для API без stream")
    parser.add_argument("--offline",action="store_true",help="Читать трейс из logs/")
    parser.add_argument("--repeat",type=int,default=1,choices=[1,2,3])
    parser.add_argument("--file",help="Конкретный JSONL в режиме trace")
    args = parser.parse_args()
    if args.mode=="trace":
        return show_saved(args)
    if args.offline:
        parser.error("--offline применим к trace. Для репетиции используй demo или selftest.")
    offline = args.mode in {"demo","rehearse","selftest"}
    client = Demo() if offline else live_client(args.json)
    if offline:
        print("Репетиция с локальным дублёром. Сети и замеров Qwen нет.")
    if args.mode in {"demo","web"}:
        from webchat import serve
        serve(client,offline,args.port,args.version)
    elif args.mode in {"check","pilot"}:
        pilot(client,quick=args.mode=="check")
    elif args.mode in {"eval","selftest"}:
        evaluate(client,series=args.series,offline=offline)
    else:
        agent = (Baseline if args.version=="direct" else Agent)(client)
        try:
            if args.mode=="rehearse":
                for q in ["anna.belova@example.com Можно ли вернуть деньги за A-107, сколько и в какой срок они придут?",
                          "Да","Покажи статус A-107"]:
                    print("Покупатель:",q)
                    print_trace(agent.ask(q))
            else:
                print("Для завершения введи /exit. Новый диалог — /new.")
                while True:
                    q = input("Покупатель: ").strip()
                    if q=="/exit":
                        break
                    if q=="/new":
                        agent.shop.close()
                        agent=type(agent)(client)
                    elif q:
                        print_trace(agent.ask(q))
        finally:
            agent.shop.close()


if __name__=="__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nОстановлено. Завершённые диалоги Eval сохранены.")
        sys.exit(130)
    except (ModelError, ValueError, OSError, GetPassWarning) as exc:
        print("Остановка.",exc)
        sys.exit(1)
