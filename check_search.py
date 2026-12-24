"""Два изменения поиска. Сравнение на фиксированной выборке без вызовов Qwen."""
from cases import CASES
from knowledge import search, retrieve

REFUND = "rules.md / Возврат"
RECORDS = "courses.md / Как устроены курсы"
DOCKER = "courses.md / Docker и Kubernetes"
EXPECTED = {"E18":REFUND,"E19":DOCKER,"E24":RECORDS}
QUERIES = [(case.id,case.turns[0][0],EXPECTED[case.id]) for case in CASES if case.id in EXPECTED]
QUERIES += [
    ("P1","Сколько ждать зачисления средств обратно?", REFUND),
    ("P2","Смогу ли я пересмотреть уроки, когда учёба закончится?", RECORDS),
    ("P3","В какой срок банк зачислит средства обратно?", REFUND),
    ("P4","Хочу пересмотреть видео по завершении обучения. Долго ли можно?", RECORDS),
]


def measure(fn):
    hits, extra = 0, 0
    for name,q,expected in QUERIES:
        sources = [d["source"] + " / " + d["title"] for d in fn(q)]
        print(name, "PASS" if expected in sources else "FAIL", sources)
        hits += int(expected in sources)
        extra += sum(r!=expected for r in sources)
    return hits,extra


if __name__=="__main__":
    print("Только локальный поиск. По одному эталону на вопрос. Генерация не оценивается.")
    for label, fn in [("До",search),("После",retrieve)]:
        print(label)
        found,extra=measure(fn)
        print(f"Попадания {found}/{len(QUERIES)}, дополнительных ссылок {extra}.")
