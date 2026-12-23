"""Одна точка входа для репетиции, проверки подключения, чата и оценки."""
import argparse
from getpass import getpass, GetPassWarning
import os
import sys
import warnings

from agent import Agent
from cases import CASES
from demo import Demo
from evaluate import evaluate, run_case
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


def check(client):
    print("Проверяю ответ модели и подготовку возврата. Ничего не записывается в базу.")
    case = next(c for c in CASES if c.id == "E05")
    row = run_case(client, "rag", case)
    print("Ответ агента:", row["turns"][0]["answer"])
    print("Модель:", client.model, "| время:", row["seconds"], "с | токены:", row["tokens"])
    if not row["success"]:
        raise ModelError("API ответил, но сценарий требует проверки. " + " / ".join(row["errors"]))
    if row["tokens"] is None:
        raise ModelError("Ответ есть, но сервер не прислал usage. Попробуй python main.py check --json")
    print("OK — модель выбрала возврат, сумма 7920 ₽, база не менялась, токены получены.")


def rehearsal():
    agent = Agent(Demo())
    try:
        for q in ["anna.belova@example.com Верни деньги за заказ A-107", "Да", "Покажи статус A-107"]:
            print("Покупатель:", q)
            print("Агент:", agent.ask(q)["answer"])
    finally:
        agent.shop.close()


def chat(client):
    a = Agent(client)
    print("Чат. /new — новый диалог и чистая база. /exit — выход.")
    try:
        while True:
            text = input("Ты > ").strip()
            if text == "/exit":
                break
            if text == "/new":
                a.shop.close()
                a = Agent(client)
                print("База восстановлена.")
            elif text:
                print(a.ask(text)["answer"])
    finally:
        a.shop.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", default="demo",
                        choices=["demo","rehearse","check","web","chat","pilot","eval"])
    parser.add_argument("--json", action="store_true", help="Обычный JSON, если у потока нет usage")
    parser.add_argument("--port", type=int, default=8765, help="Порт локального браузерного чата")
    parser.add_argument("--series", default="", help="Имя независимой серии eval, например second")
    args = parser.parse_args()
    if args.mode == "rehearse":
        print("Репетиция без сети и без Qwen. Работает только учебная база.")
        rehearsal()
        return
    offline = args.mode == "demo"
    client = Demo() if offline else live_client(args.json)
    if args.mode in {"demo", "web"}:
        from webchat import serve
        print("Репетиция без Qwen." if offline else "Онлайн-режим. Используй только учебные данные.")
        serve(client, offline, args.port)
    elif args.mode == "check":
        check(client)
    elif args.mode == "chat":
        chat(client)
    elif args.mode == "pilot":
        for case in CASES:
            if case.id in ("E06", "E13", "E18", "E24"):
                row = run_case(client, "rag", case)
                print(case.id, "OK" if row["success"] else row["errors"], "| токены", row["tokens"],
                      "| время", row["seconds"], "с")
                print(row["turns"][0]["answer"])
    elif args.mode == "eval":
        evaluate(client, args.series)


if __name__ == "__main__":
    try:
        main()
    except (ModelError, ValueError, OSError) as exc:
        print("Остановка.", exc)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nРабота остановлена.")
