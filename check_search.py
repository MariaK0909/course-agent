"""Проверить список источников и две перефразировки без запросов к модели."""
from pathlib import Path

from cases import CASES
from evaluate import read_rows
from knowledge import search

LOG = Path(__file__).resolve().parent / "results" / "runs-d5f23664f7bdd299.jsonl"
TARGETS = {
    "E18": "rules.md / Возврат",
    "E19": "courses.md / Docker и Kubernetes",
    "E24": "courses.md / Как устроены курсы",
}
EXTRA = [
    ("Сколько ждать зачисления средств обратно?", TARGETS["E18"]),
    ("Смогу ли я пересмотреть уроки, когда учёба закончится?", TARGETS["E24"]),
]


def expand(text):
    """Исследовательский вариант, не меняет основного агента."""
    words = text.lower()
    if "зачислен" in words and "обратно" in words:
        text += " возврат на карту"
    if "пересмотр" in words and "урок" in words:
        text += " записи лекций"
    return text


def refs(query, limit=2):
    return [doc["source"] + " / " + doc["title"] for doc in search(query, limit)]


def main():
    questions = {c.id: c.turns[0][0] for c in CASES if c.id in TARGETS}
    rows = [r for r in read_rows(LOG) if r["id"] in TARGETS and r["variant"] == "rag"]
    if sorted((r["id"], r["repeat"]) for r in rows) != [
            (key, i) for key in sorted(TARGETS) for i in (1, 2, 3)]:
        raise ValueError("Нужны три повтора E18, E19 и E24 из исходного журнала.")
    first = extra = 0
    for row in rows:
        key = row["id"]
        sources = next(e["sources"] for e in row["turns"][0]["trace"] if e.get("tool") == "search")
        if sources != refs(questions[key]):
            raise ValueError(f"{key}. Источники расходятся с журналом.")
        first += sources[:1] == [TARGETS[key]]
        extra += any(s != TARGETS[key] for s in sources)
    print(f"Нужный раздел первый в {first}/9 ответах. Лишние ссылки есть в {extra}/9.")
    base = [(text, TARGETS[key]) for key, text in questions.items()]
    one = sum(refs(text, 1) == [target] for text, target in base)
    print(f"С одним разделом нужный источник сохранился для {one}/3 разных вопросов.")
    before = after = 0
    for text, target in base + EXTRA:
        old = target in refs(text)
        new = target in refs(expand(text))
        before += old
        after += new
        print(f"{int(old)} -> {int(new)}  {text}")
    print(f"Нужный раздел в первых двух. До расширения {before}/5, после {after}/5.")
    if (first, extra, one, before, after) != (9, 6, 3, 3, 5):
        raise ValueError("Результат отличается от приведённого в ANALYSIS.md.")


if __name__ == "__main__":
    main()
