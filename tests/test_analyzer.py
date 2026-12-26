from __future__ import annotations

import unittest

from bot_pto.analyzer import AnalysisError, analyze_documents
from bot_pto.models import ProjectMeta
from tests.helpers import demo_analysis, demo_docs


class AnalyzerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.an = demo_analysis()

    def test_totals_and_stages(self):
        an = self.an
        self.assertEqual(len(an.items), 26)
        self.assertAlmostEqual(an.total_no_vat, 2737990.0, places=2)
        self.assertAlmostEqual(an.vat_amount, 602357.80, places=2)
        self.assertAlmostEqual(an.total_with_vat, 3340347.80, places=2)
        self.assertEqual([s.index for s in an.stages], [1, 2, 3])
        self.assertEqual([s.total for s in an.stages], [279010.0, 1791060.0, 667920.0])
        self.assertEqual(an.stages[0].period_start, "11.08.2026")
        self.assertEqual(an.stages[0].period_end, "31.08.2026")
        self.assertEqual(an.stages[1].name, "Этап 2. Общестроительные работы")
        self.assertEqual(an.stages[2].act_date, "20.12.2026")
        self.assertEqual([len(s.items) for s in an.stages], [7, 12, 7])

    def test_meta_and_signers_from_docs(self):
        meta = self.an.meta
        self.assertEqual(meta.name, "Капитальный ремонт учебного корпуса")
        self.assertIn("Профсоюзная", meta.object_address)
        self.assertEqual(meta.contract_number, "24/08-КР")
        self.assertEqual(meta.contract_date, "10.08.2026")
        self.assertEqual(meta.vat_rate, 22.0)
        self.assertEqual(meta.project_cipher, "24/08-КР")
        self.assertEqual(len(meta.signatories), 5)
        self.assertEqual(meta.signer("builder").name, "Сидоров А.А.")

    def test_reconciliation_flags(self):
        an = self.an
        linoleum = next(i for i in an.items if "линолеума коммерческого" in i.name)
        self.assertEqual(linoleum.qty, 306.0)
        self.assertEqual(linoleum.qty_vor, 300.0)
        self.assertTrue(any("Расхождение с ведомостью объёмов работ" in f for f in linoleum.flags))
        gkl = next(i for i in an.items if "ГКЛВ" in i.name)
        self.assertIsNone(gkl.qty_vor)
        self.assertTrue(any("Отсутствует в ведомости объёмов работ" in f for f in gkl.flags))
        titles = [i.title for i in an.issues]
        self.assertTrue(any("линолеума" in t and "306" in t and "300" in t for t in titles))
        self.assertTrue(any("ГКЛВ" in t and "отсутствует в ведомости объёмов работ" in t for t in titles))
        important = [i for i in an.issues if i.severity == "important"]
        self.assertEqual(len(important), 1)
        self.assertEqual(an.issues[0].category, "Демо-данные")

    def test_hidden_works_matched_from_project(self):
        an = self.an
        self.assertEqual(len(an.hidden_works), 6)
        self.assertTrue(all(h.matched for h in an.hidden_works))
        self.assertEqual([h.act_number for h in an.hidden_works], ["01", "02", "03", "04", "05", "06"])
        self.assertEqual(sorted(h.stage for h in an.hidden_works), [2, 2, 2, 3, 3, 3])
        demo_item = next(i for i in an.items if "Демонтаж трубопроводов отопления" in i.name)
        self.assertFalse(demo_item.is_hidden)
        pipe = next(i for i in an.items if "Монтаж трубопроводов отопления" in i.name)
        self.assertTrue(pipe.is_hidden)
        hw = next(h for h in an.hidden_works if h.item_uid == pipe.uid)
        self.assertIn("шифр 24/08-КР", hw.design_doc)
        self.assertIn("лист 7", hw.design_doc)
        self.assertIn("ДЕМО-С-0402", " ".join(hw.materials))
        self.assertIn("зашивка коробов", hw.next_works)
        self.assertIn("СП 60.13330.2020", hw.norm_basis)
        self.assertEqual(hw.act_date, "20.12.2026")

    def test_materials_deduplicated(self):
        self.assertEqual(len(self.an.materials), 18)
        names = [m.name for m in self.an.materials]
        self.assertEqual(len(names), len(set(names)))

    def test_manual_overrides(self):
        override = ProjectMeta(name="Мой объект", vat_rate=20.0, vat_included=True, contract_number="X-1", contract_date="01.02.2026")
        an = analyze_documents(list(demo_docs()), meta_override=override)
        self.assertEqual(an.meta.name, "Мой объект")
        self.assertEqual(an.meta.contract_number, "X-1")
        self.assertEqual(an.meta.vat_rate, 20.0)
        self.assertAlmostEqual(an.vat_amount, round(2737990.0 * 0.20, 2), places=2)
        self.assertEqual(an.meta.contractor, self.an.meta.contractor)  # незаполненные поля остаются из документов

    def test_vor_only_without_estimate(self):
        docs = [d for d in demo_docs() if d.kind in ("vor", "project")]
        an = analyze_documents(docs)
        self.assertEqual(len(an.items), 25)
        self.assertAlmostEqual(an.total_no_vat, 0.0, places=2)
        self.assertTrue(any("Смета не найдена" in i.title for i in an.issues))
        self.assertTrue(all(i.unit_price == 0 for i in an.items))
        self.assertEqual(len(an.hidden_works), 6)

    def test_estimate_only_without_vor_flags_missing_vor(self):
        docs = [d for d in demo_docs() if d.kind == "estimate"]
        an = analyze_documents(docs)
        self.assertEqual(len(an.items), 26)
        self.assertTrue(any("ведомость объёмов работ" in i.title.lower() and "не загружена" in i.title for i in an.issues))
        # без проекта скрытые работы определяются эвристикой и помечаются
        self.assertEqual(len(an.hidden_works), 6)
        self.assertTrue(all(not h.matched for h in an.hidden_works))
        self.assertTrue(any("АОСР по эвристике" in i.title for i in an.issues))
        self.assertTrue(all("Рабочая документация, шифр" in h.design_doc for h in an.hidden_works))

    def test_empty_docs_raise(self):
        with self.assertRaises(AnalysisError):
            analyze_documents([])

    def test_demo_note_issue_present(self):
        an = analyze_documents(list(demo_docs()), is_demo=True)
        self.assertEqual(an.issues[0].category, "Демо-данные")
        an2 = analyze_documents(list(demo_docs()), is_demo=False)
        self.assertFalse(any(i.category == "Демо-данные" for i in an2.issues))


if __name__ == "__main__":
    unittest.main()
