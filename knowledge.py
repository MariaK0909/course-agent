"""Лексический поиск по разделам двух документов магазина."""

import re
from collections import Counter
from functools import cache
from pathlib import Path


SHOP = Path(__file__).resolve().parent / "shop"
STOP = set((
    "что как когда так это еще при для кто какой какая какие сколько куда можно нужно "
    "курс курсы курса курсе курсу курсов после мне мой меня если или уже есть"
).split())
ALIASES = {
    "верну": "возвр", "деньг": "возвр", "денег": "возвр",
    "стоит": "цена", "цены": "цена", "стоим": "цена",
    "начин": "старт", "начал": "старт",
    "питон": "python", "пайто": "python", "докер": "docker",
    "почта": "email", "почту": "email", "почты": "email",
}


def _terms(text):
    # Для «каникулы» и «каникулах» хватит общей части слова. Латиницу не режем.
    result = set()
    for word in re.findall(r"[а-яa-z0-9]+", text.lower().replace("ё", "е")):
        if word in STOP or (len(word) < 3 and word not in {"ии", "гб", "ml"}):
            continue
        key = word[:5] if "а" <= word[0] <= "я" else word
        result.add(ALIASES.get(key, key))
    return result


@cache
def _index():
    sections, counts = [], Counter()
    for source in ("rules.md", "courses.md"):
        doc = (SHOP / source).read_text(encoding="utf-8")
        for chunk in re.split(r"(?m)(?=^## )", doc)[1:]:
            title = chunk.splitlines()[0][3:].strip()
            terms = _terms(chunk)
            sections.append((source, title, chunk.strip(), _terms(title), terms))
            counts.update(terms)
    return sections, counts


def search(query: str, limit: int = 2) -> list[dict]:
    """Возвращает исходные разделы с заголовками, без генерации и пересказа."""
    words = _terms(query)
    sections, counts = _index()
    hits = []
    for source, title, text, heading, terms in sections:
        # Редкое слово весит больше. Заголовок важнее упоминания в тексте.
        score = sum((4 if word in heading else 1) / counts[word]
                    for word in sorted(words & terms))
        if score:
            hits.append((score, {"source": source, "title": title, "text": text}))
    hits.sort(key=lambda pair: pair[0], reverse=True)
    return [doc for _, doc in hits[:max(0, limit)]]


def expand(query):
    """Сопоставляем бытовые формулировки с терминами документов."""
    text = query.casefold()
    if "обратно" in text and any(k in text for k in ("средств","зачисл","платеж","сумм")):
        query += " возврат на карту"
    if any(k in text for k in ("пересмотр","посмотреть снова","ещё раз посмотреть")) and any(
            k in text for k in ("урок","видео","заняти")):
        query += " записи лекций"
    return query


def retrieve(query):
    """Для сравнения двух программ курса оставляем два источника, для одного вопроса один."""
    query = EMAIL_TAG.sub(" ",query)
    n = 2 if re.search(r"сравн|отлич|разниц|между|цены|оба курса",query,re.I) else 1
    return search(expand(query),n)


EMAIL_TAG = re.compile(r"<email>|(?<!\w)[aа]-\d+\b",re.I)
