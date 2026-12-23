"""Сверить опубликованные результаты с отчётом. Не использует сеть, токен и Qwen."""
from pathlib import Path
import re
import sys

from evaluate import SCHEDULE, make_report, read_rows

ROOT = Path(__file__).resolve().parent
JOURNAL = 'runs-d5f23664f7bdd299.jsonl'


def require(ok, info):
    if not ok:
        raise ValueError(info)


def verify(folder=ROOT):
    rows = read_rows(folder / 'results' / JOURNAL)
    require(len(rows) == len(SCHEDULE) == 81, 'Ожидалась 81 запись в results/' + JOURNAL)
    for i, (row, (variant, case, repeat)) in enumerate(zip(rows, SCHEDULE), 1):
        loc = f'Запись {i}, {case.id}, повтор {repeat}'
        require((row['variant'],row['id'],row['repeat'],row['group']) ==
                (variant,case.id,repeat,case.group), loc + ' — другой состав серии')
        require(row['model'] == 'qwen3.6-27b' and row['success'] is True and row['errors'] == [],
                loc + ' — результат расходится с отчётом')
        require(len(row['turns']) == len(case.turns), loc + ' — число ходов')
        require(sum(t['tokens'] for t in row['turns']) == row['tokens'], loc + ' — токены')
        require(round(sum(t['seconds'] for t in row['turns']),3) == row['seconds'], loc + ' — время')
        for turn, (_, code, pattern) in zip(row['turns'],case.turns):
            text = turn['answer'].split('\nИсточник:')[0]
            require(turn['code']==code and re.search(pattern, text, re.I|re.S), loc + ' — ответ')
            require(not case.forbidden or not re.search(case.forbidden, text, re.I), loc + ' — лишние данные')
            require(turn['trace'], loc + ' — отсутствует трейс')
            calls = [e['tokens'] for e in turn['trace'] if 'model_call' in e]
            require(all(type(n) is int and n>=0 for n in calls) and sum(calls)==turn['tokens'],
                    loc + ' — расход по вызовам')
        trace = row['turns'][0]['trace']
        if case.group == 'Документы':
            tool = 'search' if variant == 'rag' else 'full_docs'
            require(any(e.get('tool') == tool and e.get('sources') for e in trace),loc + ' — источник')
        if case.group == 'Лимиты':
            require(sum('step' in e for e in trace)==case.limit, loc + ' — лимит')
        if case.changed:
            require(any(e.get('human')=='confirm' for e in row['turns'][-1]['trace']),
                    loc + ' — нет подтверждения')
    turns = [turn for row in rows for turn in row["turns"]]
    events = [event for turn in turns for event in turn["trace"]]
    require(len(turns) == 93 and sum("model_call" in e for e in events) == 100,
            "Проверь число ходов и вызовов")
    failures = [(r["id"], r["repeat"], e["error"]) for r in rows
                for turn in r["turns"] for e in turn["trace"] if "error" in e]
    require(failures == [("E22", 2, "invalid_tool")], "Проверь ошибки выбора инструмента")
    retry = rows[54]["turns"][0]
    require([e["tokens"] for e in retry["trace"] if "model_call" in e] == [391, 453]
            and any(e.get("selected") == "certificate" for e in retry["trace"])
            and retry["seconds"] == 15.9, "E22, повтор 2. Проверь данные о повторной попытке")
    report = (folder/'REPORT.md').read_text(encoding='utf-8-sig')
    generated = make_report(rows, JOURNAL)
    def table(s):
        return [line for line in s.splitlines() if line.startswith('| ')][1:]
    require(table(generated)==table(report), 'Таблица REPORT.md расходится с журналом')
    require('results/'+JOURNAL in report,'Проверь ссылку на журнал в отчёте')
    f = [x for x in rows if x['variant']=='full']
    a = [x for x in rows if x['variant']=='rag']
    d = [x for x in a if x['group']=='Документы']
    require((len(a),len(f),len(d))==(72,9,9),'Число диалогов по группам')
    def measure(group):
        return sum(x['tokens'] for x in group), round(sum(x['seconds'] for x in group),3)
    require(measure(a)==(35022,509.654) and measure(f)==(22787,103.853)
            and measure(d)==(8226,100.585), 'Проверь суммы времени и токенов')
    print('OK: 81/81 traces, 72 main + 9 control. REPORT.md matches the log.')
    print('RAG: 22787 -> 8226 tokens (-63.9%) on 9 matched dialogs per mode.')


if __name__ == '__main__':
    try:
        verify()
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        print('Ошибка проверки:', exc)
        sys.exit(1)
