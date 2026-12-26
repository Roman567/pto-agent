from __future__ import annotations

import unittest

from bot_pto.ai import AIClient, _parse_json_loose, items_from_ai
from bot_pto.analyzer import analyze_documents
from bot_pto.models import ParsedDoc
from tests.helpers import temp_config


class FakeAI:
    def __init__(self):
        self.available = True
        self.used = False
        self.notes = []
        self.extract_calls = 0

    def extract_items_from_text(self, text, filename):
        self.extract_calls += 1
        return {
            "kind": "estimate",
            "title": "Смета из PDF",
            "items": [
                {"section": "Полы", "code": "ФЕР11", "name": "Устройство стяжки полов", "unit": "м2", "qty": 100, "unit_price": 600},
                {"section": "Полы", "code": None, "name": "Устройство покрытий из линолеума", "unit": "м2", "qty": "50,5", "unit_price": "540,50"},
                {"section": "Стены", "code": None, "name": "Окраска стен", "unit": "м2", "qty": 200, "unit_price": None},
            ],
        }

    def suggest_hidden_works(self, work_names, project_text):
        return [
            {"work": "Устройство стяжки полов", "materials": "Смесь М150 — паспорт № 1", "next_works": "Устройство покрытия", "norm_basis": "СП 29.13330.2011", "sheet_ref": "лист 5"}
        ]


class AITests(unittest.TestCase):
    def test_parse_json_loose(self):
        self.assertEqual(_parse_json_loose('{"a": 1}'), {"a": 1})
        self.assertEqual(_parse_json_loose('```json\n{"a": 2}\n```'), {"a": 2})
        self.assertEqual(_parse_json_loose('Вот результат: {"hidden": []} — готово'), {"hidden": []})
        self.assertEqual(_parse_json_loose("[1,2]"), [1, 2])
        self.assertIsNone(_parse_json_loose("not json"))
        self.assertIsNone(_parse_json_loose(""))

    def test_items_from_ai_validates(self):
        data = {
            "kind": "vor",
            "items": [
                {"section": "Полы", "name": "Стяжка", "unit": "м2", "qty": "10,5", "unit_price": None},
                {"section": "Полы", "name": "Плитка", "unit": "кв.м", "qty": 20, "unit_price": 1000},
                {"section": "Полы", "name": "Без объёма", "unit": "м2", "qty": None, "unit_price": 5},
                {"section": "Полы", "name": "", "unit": "м2", "qty": 1, "unit_price": 5},
            ],
        }
        items, warnings = items_from_ai(data, "x.pdf")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].unit, "м²")
        self.assertEqual(items[0].qty, 10.5)
        self.assertIsNone(items[0].unit_price)
        self.assertEqual(items[1].unit_price, 1000.0)
        self.assertEqual(items[1].total, 20000.0)
        self.assertTrue(warnings)

    def test_ai_disabled_by_default(self):
        config, tmp = temp_config()
        from tests.helpers import cleanup

        try:
            client = AIClient(config)
            self.assertFalse(client.available)
            self.assertIsNone(client.extract_items_from_text("text", "x.pdf"))
            self.assertIsNone(client.suggest_hidden_works(["Стяжка"], "text"))
        finally:
            cleanup(tmp)

    def test_analyst_uses_ai_when_tables_not_found(self):
        fake = FakeAI()
        doc = ParsedDoc(
            filename="Смета_скан.pdf",
            kind="project",
            raw_text="Смета на ремонт. Полы: стяжка 100 м2, линолеум 50,5 м2, окраска стен 200 м2. Проект: скрытые работы — стяжка.",
            pages=2,
        )
        an = analyze_documents([doc], ai=fake)
        self.assertEqual(fake.extract_calls, 1)
        self.assertTrue(an.ai_used)
        self.assertEqual(len(an.items), 3)
        self.assertEqual(len(an.hidden_works), 1)
        self.assertTrue(an.hidden_works[0].matched)
        self.assertIn("СП 29.13330.2011", an.hidden_works[0].norm_basis)
        self.assertIn("Смесь М150", " ".join(an.hidden_works[0].materials))
        self.assertEqual(an.hidden_works[0].design_doc, "Рабочая документация, шифр проект, лист 5")
        self.assertEqual(an.items[0].unit, "м²")
        self.assertAlmostEqual(an.total_no_vat, 100 * 600 + 50.5 * 540.50 + 0, places=2)
        self.assertEqual(len(an.ai_notes), 2)
        self.assertIn("извлёк позиции", an.ai_notes[0])
        self.assertIn("определил скрытые работы", an.ai_notes[1])


if __name__ == "__main__":
    unittest.main()
