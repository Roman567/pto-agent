from __future__ import annotations

import unittest
from pathlib import Path

from bot_pto.analyzer import AnalysisError
from bot_pto.service import PtoService, safe_filename
from tests.helpers import cleanup, demo_file_bytes, temp_config


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.config, self.tmp = temp_config()
        self.service = PtoService(self.config)

    def tearDown(self):
        cleanup(self.tmp)

    def test_demo_cycle(self):
        state = self.service.ensure_demo_project(generate=False, previews=False)
        self.assertEqual(state["id"], "demo")
        self.assertTrue(state["is_demo"])
        self.assertEqual(len(state["files"]), 5)
        self.assertEqual(state["analysis"]["items_count"], 26)
        self.assertAlmostEqual(state["analysis"]["total_with_vat"], 3340347.80, places=2)
        self.assertIsNone(state["result"])
        manifest = self.service.generate("demo", previews=False)
        self.assertTrue(Path(manifest["zip_path"]).exists())
        self.assertEqual(len(manifest["files"]), 10)
        state = self.service.get_state("demo")
        self.assertIsNotNone(state["result"])
        self.assertEqual(state["result"]["zip_path"], manifest["zip_path"])
        self.assertTrue(any(p["id"] == "demo" for p in self.service.list_projects()))
        # повторный ensure не пересоздаёт проект
        again = self.service.ensure_demo_project(generate=False, previews=False)
        self.assertIsNotNone(again["result"])

    def test_update_meta_reanalyzes_and_clears_result(self):
        self.service.ensure_demo_project(generate=False, previews=False)
        self.service.generate("demo", previews=False)
        state = self.service.update_meta("demo", {"name": "Новое имя объекта", "vat_rate": 20, "contract_number": "NEW-1"})
        self.assertEqual(state["meta"]["name"], "Новое имя объекта")
        self.assertEqual(state["meta"]["vat_rate"], 20.0)
        self.assertEqual(state["meta"]["contract_number"], "NEW-1")
        self.assertAlmostEqual(state["analysis"]["total_with_vat"], round(2737990 * 1.2, 2), places=2)
        self.assertIsNone(state["result"])
        self.assertEqual(state["name"], "Новое имя объекта")

    def test_create_project_upload_delete(self):
        project = self.service.create_project("Мой объект", meta={"name": "Мой объект", "customer": "ООО Заказчик"})
        pid = project["id"]
        name_est, est = demo_file_bytes("Смета")
        info = self.service.ingest_file(pid, name_est, est)
        self.assertEqual(info["kind"], "estimate")
        state = self.service.get_state(pid)
        self.assertEqual(len(state["files"]), 1)
        self.assertEqual(state["analysis"]["items_count"], 26)
        self.assertEqual(state["meta"]["customer"], "ООО Заказчик")  # ручной реквизит сохраняется
        self.assertEqual(state["meta"]["name"], "Мой объект")  # ручное имя имеет приоритет над документом
        name_vor, vor = demo_file_bytes("Ведомость_объемов_работ")
        self.service.ingest_file(pid, name_vor, vor)
        state = self.service.get_state(pid)
        self.assertEqual(state["analysis"]["important_issues"], 1)
        manifest = self.service.generate(pid, previews=False)
        self.assertTrue(Path(manifest["zip_path"]).exists())
        # удаление файла сбрасывает результат и пересчитывает анализ
        file_id = state["files"][0]["id"]
        state = self.service.delete_file(pid, file_id)
        self.assertIsNone(state["result"])
        self.assertEqual(len(state["files"]), 1)
        self.service.delete_file(pid, state["files"][0]["id"])
        final = self.service.get_state(pid)
        self.assertIsNone(final["analysis"])

    def test_generate_without_files_raises(self):
        project = self.service.create_project("Пустой")
        with self.assertRaises(AnalysisError):
            self.service.generate(project["id"], previews=False)

    def test_upload_wrong_document_then_generate_raises(self):
        project = self.service.create_project("Только проект")
        name_pdf, pdf = demo_file_bytes("Проектная")
        self.service.ingest_file(project["id"], name_pdf, pdf)
        state = self.service.get_state(project["id"])
        self.assertIsNone(state["analysis"])
        with self.assertRaises(AnalysisError):
            self.service.generate(project["id"], previews=False)

    def test_safe_filename(self):
        self.assertEqual(safe_filename("../../etc/passwd"), "passwd")
        self.assertNotIn("/", safe_filename("../Смета №1?.xlsx"))
        self.assertTrue(safe_filename("Смета (итог).xlsx").endswith(".xlsx"))
        self.assertEqual(safe_filename(""), "file")

    def test_unknown_project(self):
        with self.assertRaises(KeyError):
            self.service.get_state("nope")

    def test_upload_too_large_rejected(self):
        project = self.service.create_project("Большой")
        with self.assertRaises(ValueError):
            self.service.ingest_file(project["id"], "huge.xlsx", b"0" * (41 * 1024 * 1024))


if __name__ == "__main__":
    unittest.main()
