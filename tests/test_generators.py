from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from openpyxl import load_workbook

from bot_pto.generators.package import (
    AOSR_DOCX,
    AOSR_XLSX,
    KS2_NAME,
    KS3_NAME,
    REGISTRY_NAME,
    SCHEMES_DIR,
    SUMMARY_NAME,
    VOR_NAME,
    _find_soffice,
    generate_package,
)
from tests.helpers import cleanup, demo_analysis


def find_row(ws, text, col=None, start=1):
    for row in ws.iter_rows(min_row=start):
        for c in row:
            if (col is None or c.column == col) and c.value is not None and text in str(c.value):
                return c.row
    return None


class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.an = demo_analysis()
        cls.tmp = Path(tempfile.mkdtemp(prefix="pto_gen_"))
        cls.out = cls.tmp / "output"
        cls.zip_path = cls.tmp / "Комплект_ПТО_demo.zip"
        cls.manifest = generate_package(cls.an, cls.out, zip_path=cls.zip_path, previews=False, project_slug="demo")
        cls.rels = [f["rel"] for f in cls.manifest["files"]]

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.tmp)

    def test_all_files_created(self):
        for name in (SUMMARY_NAME, VOR_NAME, KS2_NAME, KS3_NAME, AOSR_DOCX, AOSR_XLSX, REGISTRY_NAME):
            self.assertTrue((self.out / name).exists(), name)
        self.assertTrue((self.out / SCHEMES_DIR / "Исполнительная_схема_полов_шаблон.dxf").exists())
        self.assertTrue((self.out / SCHEMES_DIR / "Исполнительная_схема_полов_шаблон.pdf").exists())
        self.assertTrue((self.out / SCHEMES_DIR / "README_как_заполнять_схему.txt").exists())
        self.assertEqual(len(self.rels), 10)
        self.assertEqual(self.manifest["totals"]["items"], 26)
        self.assertAlmostEqual(self.manifest["totals"]["total_with_vat"], 3340347.80, places=2)
        self.assertAlmostEqual(self.manifest["totals"]["total_no_vat"], 2737990.0, places=2)

    def test_zip_contains_everything(self):
        self.assertTrue(self.zip_path.exists())
        with zipfile.ZipFile(self.zip_path) as zf:
            self.assertIsNone(zf.testzip())
            names = set(zf.namelist())
            self.assertIn(f"Комплект_ПТО/{SUMMARY_NAME}", names)
            self.assertIn(f"Комплект_ПТО/{VOR_NAME}", names)
            self.assertIn(f"Комплект_ПТО/{KS2_NAME}", names)
            self.assertIn(f"Комплект_ПТО/{KS3_NAME}", names)
            self.assertIn(f"Комплект_ПТО/{AOSR_DOCX}", names)
            self.assertIn(f"Комплект_ПТО/{AOSR_XLSX}", names)
            self.assertIn(f"Комплект_ПТО/{REGISTRY_NAME}", names)
            self.assertIn(f"Комплект_ПТО/{SCHEMES_DIR}/Исполнительная_схема_полов_шаблон.dxf", names)
            self.assertFalse(any("_preview" in n for n in names))

    def test_vor_workbook(self):
        wb = load_workbook(self.out / VOR_NAME, data_only=False)
        self.assertEqual(wb.sheetnames, ["Ведомость объёмов работ", "Сводка", "Материалы"])
        ws = wb["Ведомость объёмов работ"]
        self.assertEqual(ws["A1"].value, "ВЕДОМОСТЬ ОБЪЁМОВ РАБОТ")
        row_lin = find_row(ws, "линолеума коммерческого")
        self.assertIsNotNone(row_lin)
        self.assertEqual(ws[f"E{row_lin}"].value, 306.0)
        self.assertEqual(ws[f"F{row_lin}"].value, 540.0)
        self.assertEqual(ws[f"G{row_lin}"].value, f"=ROUND(E{row_lin}*F{row_lin},2)")
        self.assertIn("Расхождение с ведомостью объёмов работ", ws[f"J{row_lin}"].value)
        row_gkl = find_row(ws, "ГКЛВ")
        self.assertIn("Отсутствует в ведомости объёмов работ", ws[f"J{row_gkl}"].value)
        row_sub = find_row(ws, "Итого по этапу 2")
        self.assertEqual(row_sub, 31)
        self.assertEqual(ws[f"G{row_sub}"].value, "=ROUND(SUM(G19:G30),2)")  # 12 позиций этапа
        row_total = find_row(ws, "ИТОГО по ведомости")
        self.assertEqual(ws[f"G{row_total}"].value, f"=ROUND(SUM(G{find_row(ws, 'Итого по этапу 1')},G{row_sub},G{find_row(ws, 'Итого по этапу 3')}),2)")
        row_vat = find_row(ws, "НДС 22%")
        self.assertEqual(ws[f"G{row_vat}"].value, f"=ROUND(G{row_total}*22.0/100,2)")
        row_all = find_row(ws, "ВСЕГО с НДС")
        self.assertEqual(ws[f"G{row_all}"].value, f"=ROUND(G{row_total}+G{row_vat},2)")
        mat = wb["Материалы"]
        self.assertEqual(find_row(mat, "Сетка арматурная Вр-1 3 мм"), 4 + 1 + 6)  # шапка + 7-я строка материалов
        self.assertIsNotNone(find_row(wb["Сводка"], "По этапам"))

    def test_ks2_workbook(self):
        wb = load_workbook(self.out / KS2_NAME, data_only=False)
        self.assertEqual(wb.sheetnames, ["КС-2 №1", "КС-2 №2", "КС-2 №3"])
        ws1 = wb["КС-2 №1"]
        self.assertEqual(ws1["H3"].value, "0322005")
        self.assertEqual(find_row(ws1, "АКТ О ПРИЁМКЕ ВЫПОЛНЕННЫХ РАБОТ"), 13)
        self.assertEqual(find_row(ws1, "Итого по акту (без НДС)"), 26)  # 7 позиций: строки 19–25, итог 26
        # позиции начинаются с 19-й строки
        self.assertEqual(ws1["A19"].value, 1)
        self.assertEqual(ws1["B19"].value, 1)
        self.assertIn("Разборка кирпичных перегородок", ws1["C19"].value)
        self.assertEqual(ws1["D19"].value, "ФЕР46-04-001-01")
        self.assertEqual(ws1["E19"].value, "м³")
        self.assertAlmostEqual(ws1["F19"].value, 18.4)
        self.assertEqual(ws1["G19"].value, 1250.0)
        self.assertEqual(ws1["H19"].value, "=ROUND(F19*G19,2)")
        ws2 = wb["КС-2 №2"]
        self.assertEqual(ws2["A19"].value, 1)
        self.assertEqual(ws2["B19"].value, 8)
        self.assertEqual(ws2["F19"].value, 124.0)
        total2 = find_row(ws2, "Итого по акту (без НДС)")
        self.assertEqual(total2, 31)  # 19..30 — 12 позиций
        self.assertEqual(ws2[f"H{total2}"].value, "=ROUND(SUM(H19:H30),2)")
        self.assertEqual(ws2[f"H{total2 + 1}"].value, f"=ROUND(H{total2}*22.0/100,2)")
        self.assertEqual(ws2[f"H{total2 + 2}"].value, f"=ROUND(H{total2}+H{total2 + 1},2)")
        self.assertIn("Всего по акту с НДС", ws2[f"A{total2 + 2}"].value)
        # реквизиты и подписанты
        all_text = " ".join(str(c.value) for row in ws2.iter_rows() for c in row if c.value)
        self.assertIn("24/08-КР", all_text)
        self.assertIn("Петров И.И.", all_text)
        self.assertIn("Сидоров А.А.", all_text)
        self.assertIn("Кузнецова Е.В.", all_text)
        self.assertIn("01.09.2026", all_text)

    def test_ks3_workbook(self):
        wb = load_workbook(self.out / KS3_NAME, data_only=False)
        self.assertEqual(wb.sheetnames, ["КС-3 №1", "КС-3 №2", "КС-3 №3"])
        ws1 = wb["КС-3 №1"]
        self.assertEqual(ws1["F3"].value, "0322001")
        row1 = find_row(ws1, "Всего работ и затрат")
        self.assertEqual([ws1[f"{c}{row1}"].value for c in "DEF"], [279010.0, 279010.0, 279010.0])
        row_vat1 = find_row(ws1, "Сумма НДС")
        self.assertAlmostEqual(ws1[f"F{row_vat1}"].value, 61382.2)
        row_all1 = find_row(ws1, "Всего с учётом НДС")
        self.assertAlmostEqual(ws1[f"F{row_all1}"].value, 340392.2)
        ws2 = wb["КС-3 №2"]
        row2 = find_row(ws2, "Всего работ и затрат")
        self.assertEqual([ws2[f"{c}{row2}"].value for c in "DEF"], [2070070.0, 2070070.0, 1791060.0])
        row_all2 = find_row(ws2, "Всего с учётом НДС")
        self.assertAlmostEqual(ws2[f"F{row_all2}"].value, 2185093.2, places=2)
        self.assertAlmostEqual(ws2[f"D{row_all2}"].value, 2525485.4, places=2)
        ws3 = wb["КС-3 №3"]
        row3 = find_row(ws3, "Всего работ и затрат")
        self.assertEqual([ws3[f"{c}{row3}"].value for c in "DEF"], [2737990.0, 2737990.0, 667920.0])
        row_all3 = find_row(ws3, "Всего с учётом НДС")
        self.assertAlmostEqual(ws3[f"F{row_all3}"].value, 814862.4, places=2)
        self.assertIn("Всего с учётом НДС", ws3[f"A{row_all3}"].value)

    def test_aosr_workbook(self):
        wb = load_workbook(self.out / AOSR_XLSX, data_only=False)
        self.assertEqual(wb.sheetnames, [f"АОСР №{i:02d}" for i in range(1, 7)])
        ws = wb["АОСР №01"]
        all_text = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
        self.assertIn("АКТ ОСВИДЕТЕЛЬСТВОВАНИЯ СКРЫТЫХ РАБОТ № 01", all_text)
        for point in ("1. К освидетельствованию", "2. Работы выполнены по проектной документации", "3. При выполнении работ применены", "4. Предъявлены документы", "5. Даты начала и окончания работ", "6. Работы выполнены в соответствии с", "7. Разрешается производство последующих работ"):
            self.assertIn(point, all_text)
        self.assertIn("шифр 24/08-КР, лист 9", all_text)
        self.assertIn("ДЕМО-П-0084", all_text)
        self.assertIn("Штукатурка стен, заделка швов", all_text)
        self.assertIn("Акт составлен в 5 экземплярах", all_text)
        self.assertIn("Петров И.И.", all_text)
        self.assertIn("Волков Д.С.", all_text)
        self.assertIn("Смирнов П.Н.", all_text)
        self.assertEqual(ws.page_setup.orientation, "portrait")
        self.assertEqual(ws.page_setup.fitToHeight, 1)

    def test_aosr_docx(self):
        from docx import Document

        doc = Document(str(self.out / AOSR_DOCX))
        texts = [p.text for p in doc.paragraphs]
        titles = [t for t in texts if t.startswith("АКТ ОСВИДЕТЕЛЬСТВОВАНИЯ СКРЫТЫХ РАБОТ №")]
        self.assertEqual(len(titles), 6)
        self.assertIn("АКТ ОСВИДЕТЕЛЬСТВОВАНИЯ СКРЫТЫХ РАБОТ № 06", titles[-1])
        self.assertEqual(len(doc.tables), 6)
        self.assertEqual(len(doc.tables[0].rows), 6)  # шапка + 5 подписантов
        full = "\n".join(texts)
        self.assertIn("7. Разрешается производство последующих работ", full)
        self.assertIn("сертификат № ДЕМО-С-0316", full)
        self.assertNotIn("None", full)

    def test_registry_workbook(self):
        wb = load_workbook(self.out / REGISTRY_NAME, data_only=False)
        self.assertEqual(wb.sheetnames, ["Реестр ИД", "Состав по приказу 344", "Скрытые работы"])
        ws = wb["Реестр ИД"]
        all_rows = [[c.value for c in row] for row in ws.iter_rows()]
        statuses = [r[7] for r in all_rows[7:] if r and r[7]]
        self.assertEqual(statuses.count("Черновик сформирован"), 6)
        self.assertTrue(any(s == "Шаблон сформирован" for s in statuses))
        self.assertTrue(any(s == "Требуется оформить" for s in statuses))
        self.assertTrue(any("скрытых работ № 06" in str(r[2]) for r in all_rows))
        # для демонтажных работ схемы/испытания не требуются
        self.assertFalse(any(r[5] and "поз. сметы" in str(r[5]) and "Демонтаж" in str(r[5]) for r in all_rows[7:]))
        # 13 позиций состава
        ws_comp = wb["Состав по приказу 344"]
        refs = [ws_comp[f"A{r}"].value for r in range(5, 18)]
        self.assertEqual(refs, [f"п. {i}" for i in range(1, 14)])
        ws_h = wb["Скрытые работы"]
        self.assertEqual(ws_h["A5"].value, 1)
        self.assertEqual(ws_h["A10"].value, 6)
        self.assertIsNone(ws_h["A11"].value)

    def test_summary_workbook(self):
        wb = load_workbook(self.out / SUMMARY_NAME, data_only=False)
        self.assertEqual(wb.sheetnames, ["Сводка", "Проверка", "Этапы", "Источники", "Нормативная база"])
        ws = wb["Проверка"]
        text = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
        self.assertIn("Расхождение объёмов", text)
        self.assertIn("смета 306 м² ≠ ведомость объёмов работ 300 м²", text)
        self.assertIn("есть в смете, но отсутствует в ведомости объёмов работ", text)
        self.assertIn("Демо-данные", text)
        self.assertIn("Нормативные ссылки в АОСР", text)
        ws_s = wb["Сводка"]
        values = [c.value for row in ws_s.iter_rows() for c in row if c.value is not None]
        self.assertIn(2737990.0, values)
        self.assertIn(602357.8, values)
        self.assertIn(3340347.8, values)
        ws_norm = wb["Нормативная база"]
        norm_text = " ".join(str(c.value) for row in ws_norm.iter_rows() for c in row if c.value)
        self.assertIn("344/пр", norm_text)
        self.assertIn("51872-2024", norm_text)

    def test_schemes_dxf_and_pdf(self):
        import ezdxf

        dxf_path = self.out / SCHEMES_DIR / "Исполнительная_схема_полов_шаблон.dxf"
        doc = ezdxf.readfile(dxf_path)
        layers = {layer.dxf.name for layer in doc.layers}
        for expected in ("AXIS", "WALLS", "ROOMS", "TEXT", "DIM", "MARKS", "TABLE", "STAMP"):
            self.assertIn(expected, layers)
        msp = doc.modelspace()
        self.assertGreater(len(list(msp)), 100)
        texts = [e.dxf.text for e in msp if e.dxftype() == "TEXT"]
        self.assertTrue(any("ИСПОЛНИТЕЛЬНАЯ СХЕМА ПОЛОВ" in t for t in texts))
        self.assertTrue(any("Ведомость" in t or "ВЕДОМОСТЬ" in t for t in texts) or any("отмет" in t.lower() for t in texts))
        pdf_path = self.out / SCHEMES_DIR / "Исполнительная_схема_полов_шаблон.pdf"
        self.assertEqual(pdf_path.read_bytes()[:4], b"%PDF")

    def test_previews_when_libreoffice_available(self):
        if not _find_soffice():
            self.skipTest("LibreOffice не установлен — PDF-превью недоступны")
        out2 = self.tmp / "out_preview"
        manifest = generate_package(self.an, out2, zip_path=self.tmp / "p.zip", previews=True, project_slug="p")
        self.assertGreaterEqual(len(manifest["previews"]), 1)
        for p in manifest["previews"]:
            self.assertTrue((out2 / p["rel"]).exists())
            self.assertTrue(p.get("pages"), p["title"])
            for pg in p["pages"]:
                self.assertTrue((out2 / pg).exists())
                self.assertEqual((out2 / pg).read_bytes()[:4], b"\x89PNG")
        # PDF-превью КС-2 должно содержать 3 страницы (по этапам)
        import pymupdf as fitz

        ks2_pdf = fitz.open(out2 / "_preview" / "02_КС-2_акты_по_этапам.pdf")
        self.assertEqual(ks2_pdf.page_count, 3)
        text = ks2_pdf[1].get_text("text").replace("\xa0", " ")
        self.assertIn("1 791 060,00", text)
        self.assertIn("2 185 093,20", text)
        ks2_pdf.close()


if __name__ == "__main__":
    unittest.main()
