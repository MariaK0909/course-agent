"""Запуск course-agent на Windows с однократным чтением токена по Enter.

python start_windows.py local      # проверка ввода без сети
python start_windows.py check      # проверка через API
python start_windows.py web --port 8766
python start_windows.py pilot
python start_windows.py eval
"""
import getpass
import os
from pathlib import Path
import subprocess
import sys
import warnings

import main
from llm import ModelError


def clipboard_prompt(_prompt=""):
    if sys.platform != "win32" or not sys.stdin.isatty():
        raise ModelError("Открой этот файл через Python в терминале Windows.")
    print("Скопируй только токен курса. Вернись в терминал, ничего не вставляй.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        # Здесь нужен только Enter. Случайная вставка не отображается.
        typed = getpass.getpass("Прочитать токен из буфера один раз — нажми Enter. Отмена — Ctrl+C: ")
    if typed:
        raise ModelError("В поле ничего вводить не нужно. Повтори запуск и нажми только Enter.")
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    # Строка запуска неизменна. Сам ключ не попадает в аргументы команды.
    command = (
        "$ErrorActionPreference='Stop'; "
        "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
        "[Console]::Write([string](Get-Clipboard -Raw))"
    )
    try:
        raw = subprocess.run(
            [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-STA", "-Command", command],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=10, check=True,
        ).stdout.decode("utf-8-sig")
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ModelError("Не удалось прочитать текст через PowerShell. Скопируй ключ ещё раз.") from None
    token = raw.strip()
    if not token:
        raise ModelError("Буфер пуст. Сначала скопируй токен.")
    if (not token.isascii() or not token.isprintable() or " " in token
            or token.startswith(("'", '"', "`", "TOKEN=", "http://", "https://"))):
        raise ModelError("Скопируй только ключ без кавычек, слова Bearer и других символов.")
    return token


def run():
    if sys.argv[1:] == ["local"]:
        clipboard_prompt()
        print("LOCAL OK — формат принят. Сетевых запросов не было.")
        return
    # Подменяем только способ ввода внутри текущего процесса.
    # Выбор адреса, предупреждение об HTTP и клиент остаются в main.py.
    main.getpass = clipboard_prompt
    main.main()


if __name__ == "__main__":
    try:
        run()
    except (KeyboardInterrupt, EOFError):
        print("\nОстановлено.")
    except (ModelError, ValueError, OSError, getpass.GetPassWarning) as exc:
        print("Остановка.", exc)
        sys.exit(1)
