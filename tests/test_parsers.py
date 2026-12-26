from __future__ import annotations

import unittest

from tests.helpers import demo_docs


class ParserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = {d.kind: d for d in demo_docs()}
        cls.docs_list = demo_docs()

    def test_estimate_parsed(self):
        est = self.docs["estimate"]
        self.assertEqual(len(est.items), 26)
        self.assertAlmostEqual(sum(i.total for i in est.items), 2737990.0, places=2)
        self.assertEqual([s for s in est.sections], ["Демонтажные работы", "Общестроительные работы", "Инженерные системы"])
        first = est.items[0]
        self.assertEqual(first.pos, 1)
        self.assertEqual(first.name, "Разборка кирпичных перегородок толщиной 120 мм")
        self.assertEqual(first.unit, "м³")
        self.assertEqual(first.qty, 18.4)
        self.assertEqual(first.unit_price, 1250.0)
        self.assertEqual(first.total, 23000.0)
        self.assertTrue(all(i.unit_price is not None and i.unit_price > 0 for i in est.items))
        self.assertIn("contract_number", est.meta)
        self.assertEqual(est.meta["contract_number"], "24/08-КР")

    def test_vor_parsed_and_has_deliberate_gaps(self):
        vor = self.docs["vor"]
        self.assertEqual(len(vor.items), 25)
        self.assertTrue(all(i.unit_price is None for i in vor.items))
        names = [i.name for i in vor.items]
        self.assertNotIn("Устройство потолков из ГКЛВ на металлическом каркасе", names)
        linoleum = next(i for i in vor.items if "линолеума коммерческого" in i.name)
        self.assertEqual(linoleum.qty, 300.0)
        self.assertEqual(len(vor.sections), 3)

    def test_materials_parsed(self):
        mat = self.docs["materials"]
        self.assertEqual(len(mat.materials), 18)
        first = mat.materials[0]
        self.assertEqual(first.name, "Блоки газобетонные D500, 600×300×100 мм")
        self.assertEqual(first.unit, "м³")
        self.assertIn("ДЕМО-П-0084", first.quality_doc)
        self.assertIn("перегородок", first.application)

    def test_project_pdf_parsed(self):
        prj = self.docs["project"]
        self.assertEqual(prj.pages, 5)
        self.assertEqual(len(prj.hidden_works), 6)
        self.assertEqual(len(prj.materials), 18)
        self.assertEqual(prj.meta["name"], "Капитальный ремонт учебного корпуса")
        self.assertEqual(prj.meta["project_cipher"], "24/08-КР")
        self.assertIn("Профсоюзная", prj.meta["address"])
        hw = next(h for h in prj.hidden_works if "гидроизоляции" in h.name)
        self.assertIn("ДЕМО-С-0142", hw.materials)
        self.assertIn("стяжки", hw.next_works)
        self.assertIn("СП 71.13330.2017", hw.norm_basis)
        self.assertEqual(hw.sheet_ref, "лист 14")
        self.assertFalse(prj.warnings)

    def test_contract_docx_parsed(self):
        con = self.docs["contract"]
        self.assertEqual(con.kind, "contract")
        self.assertEqual(con.meta["contract_number"], "24/08-КР")
        self.assertEqual(con.meta["contract_date"], "10.08.2026")
        self.assertEqual(con.meta["vat_rate"], 22.0)
        self.assertTrue(con.meta["vat_included"])
        self.assertEqual(len(con.stages), 3)
        self.assertEqual(con.stages[1]["period_start"], "01.09.2026")
        self.assertEqual(con.stages[1]["period_end"], "31.10.2026")
        self.assertAlmostEqual(con.stages[1]["amount"], 1791060.0)
        signers = con.meta["signatories"]
        self.assertEqual(set(signers), {"customer_control", "builder", "builder_control", "designer", "executor"})
        self.assertEqual(signers["customer_control"].name, "Петров И.И.")
        self.assertIn("customer_inn", con.meta)
        self.assertEqual(con.meta["customer_inn"], "7700000001")

    def test_all_five_demo_docs_recognized(self):
        kinds = sorted(d.kind for d in self.docs_list)
        self.assertEqual(kinds, ["contract", "estimate", "materials", "project", "vor"])


if __name__ == "__main__":
    unittest.main()
