"""Локальная сверка двух сохранённых экспериментов, без модели и без записи файлов."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cases import CASES
from evaluate import read_rows
from experiments import prompt_eval as exp
from main import print_trace
from reporting import csv_text


def require(condition, hint):
    if not condition:
        raise ValueError(hint)


def check_snapshots(directory):
    """Переносы строк нормализуются при чтении, в том числе после checkout в Windows."""
    manifest = json.loads((directory / 'sources.json').read_text(encoding='utf-8'))
    names = {exp.SOURCE.with_suffix(ext).name for ext in ('.md', '.jsonl', '.csv')}
    names.update('prompt_v1_1/' + name for name in
                 ('config.json', 'prompt.txt', 'direct.csv', 'direct.jsonl', 'comparison.md'))
    require(set(manifest) == names, 'Проверь список исходных файлов в results/sources.json.')
    for name in sorted(names):
        data = (directory / name).read_text(encoding='utf-8')
        require(hashlib.sha256(data.encode('utf-8')).hexdigest() == manifest[name],
                f'Изменился исходный файл {name}. Сверь копию с сохранённой серией.')


def check_second(before, folder):
    prompt = exp.candidate()
    revised = exp.read_progress(folder, prompt)
    require(len(revised) == len(exp.PLAN), 'Вторая серия не завершена.')
    metadata = json.loads((folder / 'config.json').read_text(encoding='utf-8'))
    expected = exp.manifest(prompt) | {
        'endpoint_sha256': exp.digest(exp.DEFAULT_URL), 'same_endpoint_as_first': True}
    require(metadata == expected, 'Проверь настройки второй серии.')
    require((folder/'prompt.txt').read_text(encoding='utf-8') == prompt + '\n',
            'Текст промпта отличается от использованного в V1.1.')
    actual_csv = (folder/'direct.csv').read_text(encoding='utf-8-sig')
    require(actual_csv == csv_text(revised).replace('\r\n', '\n'), 'CSV второй серии расходится с журналом.')
    require((folder/'comparison.md').read_text(encoding='utf-8') == exp.compare(before, revised, True),
            'Сводка V1.1 расходится с результатами повторной оценки.')
    return revised


def shared_keys(rows):
    keys = [(r['id'], r['repeat']) for r in rows]
    require(len(set(keys)) == len(keys), 'Повторяющийся номер сценария и повтора внутри версии.')
    return set(keys)


def load_verified():
    check_snapshots(ROOT / 'results')
    before = exp.original()   # проверяет исходный код, оценки, JSONL, CSV, MD и приложение REPORT
    first = read_rows(exp.SOURCE)
    second = check_second(before, exp.OUT)
    agent = [r for r in first if r['variant'] == 'loop' and r['group'] != 'Лимиты']
    limits = [r for r in first if r['group'] == 'Лимиты']
    full = [r for r in first if r['variant'] == 'full']
    rag = [r for r in agent if r['group'] == 'Документы']
    require(shared_keys(before) == shared_keys(second) == shared_keys(agent), 'Разные выборки для сравнения.')
    require(shared_keys(full) == shared_keys(rag), 'Разные вопросы в сравнении поиска.')
    require(len(limits) == 6 and len(full) == 9, 'Неверное количество специальных проверок.')
    return {'V1': before, 'V1.1': second, 'V2': agent, 'Лимиты V2': limits, 'Полный текст V2': full}


def describe(groups):
    print('Проверены изменённый промпт, журнал V1.1, CSV и сравнение до и после.')
    for label, rows in groups.items():
        score = sum(r['success'] for r in rows)
        seconds = statistics.mean(r['seconds'] for r in rows)
        usage = statistics.mean(r['tokens'] for r in rows)
        print(f'{label:16} {score}/{len(rows)}   в среднем {usage:.1f} токена, {seconds:.2f} с')
    all_rows = [r for group in groups.values() for r in group]
    print(f"OK · {len(all_rows)} диалогов · {sum(r['calls'] for r in all_rows)} вызовов модели "
          f"· {sum(r['tokens'] for r in all_rows)} токенов в двух сохранённых сериях.")
    print('Проверка завершена без запросов к модели.')


def show(groups, case_id, repeat):
    scenario = next(c for c in CASES if c.id == case_id)
    print(f'\n{case_id}, повтор {repeat}. {scenario.turns[0][0]}')
    for label, group in groups.items():
        for row in group:
            if row['id'] == case_id and row['repeat'] == repeat:
                print('\n', label, 'PASS' if row['success'] else 'FAIL', ' / '.join(row['errors']))
                for n, turn in enumerate(row['turns']):
                    if n:
                        print('Пользователь:', scenario.turns[n][0])
                    print_trace(turn)
                    print('Изменения в базе:', turn['changes'] or 'нет')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', type=str.upper, choices=[c.id for c in CASES], help='Например E27')
    parser.add_argument('--repeat', type=int, choices=(1, 2, 3), default=2)
    args = parser.parse_args()
    groups = load_verified()
    describe(groups)
    if args.case:
        show(groups, args.case, args.repeat)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as err:
        print('Сверка прервана.', err)
        sys.exit(1)
