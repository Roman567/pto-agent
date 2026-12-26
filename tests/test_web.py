from __future__ import annotations

import io
import json
import unittest
from pathlib import Path

from bot_pto.service import PtoService
from bot_pto.web_app import create_web_app
from tests.helpers import cleanup, demo_file_bytes, temp_config


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config, cls.tmp = temp_config()
        cls.service = PtoService(cls.config)
        cls.app = create_web_app(cls.config, cls.service)
        cls.app.testing = True
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.tmp)

    def test_health_index_assets(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json(), {"ok": True, "ai": False})
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("ПТО-Агент", html)
        self.assertIn("Собрать демо-комплект", html)
        for asset in ("/assets/styles.css", "/assets/app.js", "/assets/favicon.svg"):
            self.assertEqual(self.client.get(asset).status_code, 200, asset)

    def test_state_loads_demo(self):
        r = self.client.get("/api/state")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertFalse(data["ai"]["enabled"])
        self.assertEqual(data["demo"]["id"], "demo")
        self.assertEqual(len(data["demo"]["files"]), 5)
        self.assertEqual(data["demo"]["analysis"]["items_count"], 26)

    def test_demo_generate_and_download(self):
        r = self.client.post("/api/demo/generate", json={"previews": False})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["result"]["files"]), 10)
        self.assertAlmostEqual(data["result"]["totals"]["total_with_vat"], 3340347.80, places=2)
        # zip
        r = self.client.get("/api/projects/demo/download/zip")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data[:2] == b"PK")
        self.assertIn("attachment", r.headers.get("Content-Disposition", ""))
        r.close()
        # отдельный файл
        rel = "02_КС-2_акты_по_этапам.xlsx"
        r = self.client.get("/api/projects/demo/download", query_string={"rel": rel})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data[:2] == b"PK")
        r.close()
        # защита от выхода за пределы output
        r = self.client.get("/api/projects/demo/download", query_string={"rel": "../../../etc/passwd"})
        self.assertEqual(r.status_code, 404)
        r = self.client.get("/api/projects/demo/preview/../../../etc/passwd")
        self.assertEqual(r.status_code, 404)

    def test_concurrent_state_and_demo_generate_no_race(self):
        """Одновременные /api/state и /api/demo/generate не должны ломать сборку демо."""
        import threading

        results = []
        errors = []

        def call_state():
            try:
                client = self.app.test_client()
                r = client.get("/api/state")
                results.append(("state", r.status_code, (r.get_json() or {}).get("ok")))
            except Exception as exc:  # noqa: BLE001
                errors.append(("state", repr(exc)))

        def call_generate():
            try:
                client = self.app.test_client()
                r = client.post("/api/demo/generate", json={"reset": True, "previews": False})
                payload = r.get_json() or {}
                results.append(("gen", r.status_code, payload.get("ok"), len((payload.get("result") or {}).get("files") or [])))
            except Exception as exc:  # noqa: BLE001
                errors.append(("gen", repr(exc)))

        threads = [threading.Thread(target=call_generate), threading.Thread(target=call_state), threading.Thread(target=call_state)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 3)
        for item in results:
            self.assertEqual(item[1], 200, item)
            self.assertTrue(item[2], item)
        gen = [r for r in results if r[0] == "gen"][0]
        self.assertEqual(gen[3], 10)
        state = self.service.get_state("demo")
        self.assertIsNotNone(state["result"])
        self.assertTrue(Path(state["result"]["zip_path"]).exists())
        # временные папки сборки не остаются в проекте
        project_dir = self.service.project_dir("demo")
        leftovers = [p.name for p in project_dir.iterdir() if p.name.startswith(".output_") or p.name.startswith(".zip_")]
        self.assertEqual(leftovers, [])

    def test_create_upload_update_generate(self):
        r = self.client.post("/api/projects", json={"name": "Тестовый объект", "customer": "ООО Ромашка", "vat_rate": 22})
        self.assertEqual(r.status_code, 200)
        state = r.get_json()["state"]
        pid = state["id"]
        self.assertEqual(state["meta"]["name"], "Тестовый объект")
        self.assertEqual(state["files"], [])
        self.assertIsNone(state["analysis"])
        # загрузка двух файлов
        names = [demo_file_bytes("Смета"), demo_file_bytes("Ведомость_объемов_работ")]
        data = {"files": [(io.BytesIO(content), filename) for filename, content in names]}
        r = self.client.post(f"/api/projects/{pid}/files", data=data, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        payload = r.get_json()
        self.assertEqual(len(payload["accepted"]), 2)
        self.assertEqual(payload["errors"], [])
        state = payload["state"]
        self.assertEqual(len(state["files"]), 2)
        self.assertEqual(state["analysis"]["items_count"], 26)
        self.assertEqual(state["analysis"]["important_issues"], 1)
        # обновление реквизитов: НДС 20, результат должен сброситься
        r = self.client.patch(f"/api/projects/{pid}", json={"vat_rate": 20, "contract_number": "7/26"})
        self.assertEqual(r.status_code, 200)
        state = r.get_json()["state"]
        self.assertEqual(state["meta"]["contract_number"], "7/26")
        self.assertAlmostEqual(state["analysis"]["total_with_vat"], round(2737990 * 1.2, 2), places=2)
        # генерация
        r = self.client.post(f"/api/projects/{pid}/generate", json={"previews": False})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        result = r.get_json()["result"]
        self.assertEqual(len(result["files"]), 10)
        self.assertTrue(result["zip_path"].endswith(".zip"))
        # скачивание
        r = self.client.get(f"/api/projects/{pid}/download/zip")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data[:2], b"PK")
        r.close()
        # удаление файла
        fid = state["files"][0]["id"]
        r = self.client.delete(f"/api/projects/{pid}/files/{fid}")
        self.assertEqual(r.status_code, 200)
        state2 = r.get_json()["state"]
        self.assertEqual(len(state2["files"]), 1)
        self.assertIsNone(state2["result"])
        # проект виден в списке
        r = self.client.get("/api/projects")
        ids = [p["id"] for p in r.get_json()["projects"]]
        self.assertIn(pid, ids)

    def test_upload_without_estimate_generate_returns_400(self):
        r = self.client.post("/api/projects", json={"name": "Без сметы"})
        pid = r.get_json()["state"]["id"]
        name_pdf, pdf = demo_file_bytes("Проектная")
        r = self.client.post(
            f"/api/projects/{pid}/files",
            data={"files": [(io.BytesIO(pdf), name_pdf)]},
            content_type="multipart/form-data",
        )
        self.assertEqual(r.status_code, 200)
        r = self.client.post(f"/api/projects/{pid}/generate", json={"previews": False})
        self.assertEqual(r.status_code, 400)
        data = r.get_json()
        self.assertFalse(data["ok"])
        self.assertIn("Не найдено ни одной позиции", data["error"])

    def test_upload_errors(self):
        r = self.client.post("/api/projects", json={"name": "Ошибки загрузки"})
        pid = r.get_json()["state"]["id"]
        r = self.client.post(f"/api/projects/{pid}/files", data={}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"/api/projects/{pid}/files", data={"files": [(io.BytesIO(b""), "empty.xlsx")]}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        payload = r.get_json()
        self.assertEqual(payload["accepted"], [])
        self.assertTrue(payload["errors"])

    def test_unknown_project_404(self):
        self.assertEqual(self.client.get("/api/projects/nope").status_code, 404)
        self.assertEqual(self.client.post("/api/projects/nope/generate", json={"previews": False}).status_code, 404)
        self.assertEqual(self.client.delete("/api/projects/nope/files/xxx").status_code, 404)
        self.assertEqual(self.client.get("/api/projects/nope/download/zip").status_code, 404)


if __name__ == "__main__":
    unittest.main()
