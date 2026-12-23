import unittest

from knowledge import SHOP, search


class KnowledgeTest(unittest.TestCase):
    def test_first_hit_is_a_verbatim_section(self):
        examples = [
            ("Когда придут деньги на карту?", "rules.md", "Возврат", "5–10 рабочих дней"),
            ("Как получить сертификат?", "rules.md", "Сертификат", "80%"),
            ("Что нужно для курса Docker?", "courses.md", "Docker и Kubernetes", "8 ГБ"),
            ("Какой курс начнётся в феврале?", "courses.md", "LLM-инженерия", "1 февраля 2027"),
            ("Когда каникулы у ИИ-агентов?", "courses.md", "Разработка ИИ-агентов", "28 декабря"),
            ("Как долго доступны записи лекций?", "courses.md", "Как устроены курсы", "3 месяца"),
        ]
        for query, source, heading, expected in examples:
            with self.subTest(query=query):
                doc, = search(query, limit=1)
                self.assertEqual((doc["source"], doc["title"]), (source, heading))
                self.assertIn(expected, doc["text"])
                self.assertIn(doc["text"], (SHOP / source).read_text(encoding="utf-8"))

    def test_comparison(self):
        query = "Сравни цены SQL с нуля и Python для анализа данных"
        sql, python = search(query)
        self.assertIn("3900", sql["text"])
        self.assertIn("4900", python["text"])
        self.assertIn("6900", search("Продвинутый Python")[0]["text"])

    def test_missing_query_and_limit(self):
        self.assertEqual(search(""), [])
        self.assertEqual(search("Погода в Москве"), [])
        self.assertEqual(search("возврат", 0), [])
        self.assertEqual(search("возврат", -1), [])
