from __future__ import annotations

import unittest
from pathlib import Path

from bot_pto.service import PtoService
from bot_pto.telegram_bot import PtoBot, TelegramClient
from tests.helpers import cleanup, demo_file_bytes, temp_config

CHAT = 555001


class FakeClient:
    def __init__(self):
        self.files: dict[str, bytes] = {}

    def download_file(self, file_id: str) -> bytes:
        if file_id not in self.files:
            raise RuntimeError("файл не найден в фейковом клиенте")
        return self.files[file_id]


def msg(text=None, document=None, chat_id=CHAT):
    payload = {"chat": {"id": chat_id}}
    if text is not None:
        payload["text"] = text
    if document is not None:
        payload["document"] = document
    return {"update_id": 1, "message": payload}


def callback(data, chat_id=CHAT):
    return {"update_id": 2, "callback_query": {"id": "cb1", "message": {"chat": {"id": chat_id}}, "data": data}}


def texts(actions):
    return [a["text"] for a in actions if a.get("type") == "message"]


def docs(actions):
    return [a for a in actions if a.get("type") == "document"]


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.config, self.tmp = temp_config()
        self.service = PtoService(self.config)
        self.client = FakeClient()
        self.bot = PtoBot(self.config, self.service, client=self.client, previews=False)

    def tearDown(self):
        cleanup(self.tmp)

    def test_start_help_whoami(self):
        actions, cb = self.bot.handle_update(msg("/start"))
        self.assertIsNone(cb)
        self.assertIn("ПТО-Агент", texts(actions)[0])
        self.assertIn("reply_markup", actions[0])
        actions, _ = self.bot.handle_update(msg("/help"))
        self.assertIn("Как работать", texts(actions)[0])
        actions, _ = self.bot.handle_update(msg("/whoami"))
        self.assertIn(str(CHAT), texts(actions)[0])

    def test_access_control(self):
        self.config.allowed_chat_ids = {CHAT}
        actions, _ = self.bot.handle_update(msg("/start", chat_id=999))
        self.assertIn("ограничен", texts(actions)[0])
        self.assertIn("999", texts(actions)[0])
        actions, _ = self.bot.handle_update(msg("/start", chat_id=CHAT))
        self.assertIn("ПТО-Агент", texts(actions)[0])

    def test_new_project_dialog(self):
        actions, _ = self.bot.handle_update(msg("/new"))
        self.assertIn("Как назовём объект", texts(actions)[0])
        answers = [
            "Капитальный ремонт школы",
            "/skip",
            "ООО Заказчик, ИНН 7700000009",
            "/skip",
            "15/26 от 01.02.2026",
            "без НДС",
        ]
        last = None
        for a in answers:
            last, _ = self.bot.handle_update(msg(a))
        self.assertIn("Проект создан", texts(last)[0])
        session = self.service.storage.get_session(CHAT)
        pid = session["active_project_id"]
        project = self.service.storage.get_project(pid)
        self.assertEqual(project["name"], "Капитальный ремонт школы")
        manual = project["meta"]
        self.assertEqual(manual["name"], "Капитальный ремонт школы")
        self.assertEqual(manual["customer"], "ООО Заказчик, ИНН 7700000009")
        self.assertEqual(manual["contract_number"], "15/26")
        self.assertEqual(manual["contract_date"], "01.02.2026")
        self.assertEqual(manual["vat_rate"], 0.0)
        self.assertFalse(manual["vat_included"])
        self.assertFalse(session.get("dialog"))

    def test_dialog_name_required_and_cancel(self):
        self.bot.handle_update(msg("/new"))
        actions, _ = self.bot.handle_update(msg("/skip"))
        self.assertIn("Название объекта обязательно", texts(actions)[0])
        actions, _ = self.bot.handle_update(msg("/cancel"))
        self.assertIn("отменён", texts(actions)[0])
        self.assertFalse(self.service.storage.get_session(CHAT).get("dialog"))

    def test_upload_and_generate(self):
        # создаём проект
        self.bot.handle_update(msg("/new"))
        for a in ["Объект для теста", "/skip", "/skip", "/skip", "/skip", "/skip"]:
            self.bot.handle_update(msg(a))
        pid = self.service.storage.get_session(CHAT)["active_project_id"]
        # загружаем смету и ВОР
        est_name, est = demo_file_bytes("Смета")
        vor_name, vor = demo_file_bytes("Ведомость_объемов_работ")
        self.client.files["f-est"] = est
        self.client.files["f-vor"] = vor
        actions, _ = self.bot.handle_update(msg(document={"file_id": "f-est", "file_name": est_name, "file_size": len(est)}))
        self.assertIn("Принял", texts(actions)[0])
        self.assertIn("Смета", texts(actions)[0])
        self.assertIn("26", texts(actions)[0])
        actions, _ = self.bot.handle_update(msg(document={"file_id": "f-vor", "file_name": vor_name, "file_size": len(vor)}))
        self.assertIn("Принял", texts(actions)[0])
        state = self.service.get_state(pid)
        self.assertEqual(len(state["files"]), 2)
        self.assertEqual(state["analysis"]["important_issues"], 1)
        # генерируем кнопкой
        actions, cb = self.bot.handle_update(callback(f"generate:{pid}"))
        self.assertEqual(cb, "cb1")
        all_text = "\n".join(texts(actions))
        self.assertIn("Собираю комплект", all_text)
        self.assertIn("Комплект готов", all_text)
        self.assertIn("3 340 347,80", all_text)
        self.assertIn("Проверка: ", all_text)
        self.assertIn("важных: 1", all_text)
        sent_docs = docs(actions)
        self.assertEqual(len(sent_docs), 2)
        self.assertTrue(Path(sent_docs[0]["path"]).exists())
        self.assertTrue(sent_docs[0]["path"].endswith("00_Сводка_и_проверка.xlsx"))
        self.assertTrue(Path(sent_docs[1]["path"]).exists())
        self.assertTrue(sent_docs[1]["path"].endswith("Комплект_ПТО.zip"))
        # состояние сессии: проект активен, комплект сохранён
        self.assertTrue(self.service.get_state(pid)["result"])

    def test_document_without_project_creates_draft(self):
        name, data = demo_file_bytes("Смета")
        self.client.files["f1"] = data
        actions, _ = self.bot.handle_update(msg(document={"file_id": "f1", "file_name": name, "file_size": len(data)}))
        text = texts(actions)[0]
        self.assertIn("Создал черновик проекта", text)
        self.assertIn("Принял", text)
        pid = self.service.storage.get_session(CHAT)["active_project_id"]
        project = self.service.storage.get_project(pid)
        self.assertEqual(project["meta"], {})  # ручные реквизиты не заданы — всё из документов
        self.assertEqual(self.service.get_state(pid)["meta"]["name"], "Капитальный ремонт учебного корпуса")

    def test_generate_without_data(self):
        self.bot.handle_update(msg("/new"))
        for a in ["Пустой объект", "/skip", "/skip", "/skip", "/skip", "/skip"]:
            self.bot.handle_update(msg(a))
        actions, _ = self.bot.handle_update(msg("/generate"))
        self.assertIn("нет файлов", texts(actions)[0].lower())
        # загрузим только проект — позиций нет
        name, data = demo_file_bytes("Проектная")
        self.client.files["fp"] = data
        self.bot.handle_update(msg(document={"file_id": "fp", "file_name": name, "file_size": len(data)}))
        actions, _ = self.bot.handle_update(msg("/generate"))
        joined = "\n".join(texts(actions))
        self.assertIn("Не удалось собрать комплект", joined)
        self.assertIn("Не найдено ни одной позиции", joined)

    def test_demo_callback(self):
        actions, cb = self.bot.handle_update(callback("demo"))
        self.assertEqual(cb, "cb1")
        joined = "\n".join(texts(actions))
        self.assertIn("Загружаю учебный демо-проект", joined)
        self.assertIn("Комплект готов", joined)
        self.assertIn("учебный демо-проект", joined)
        self.assertEqual(len(docs(actions)), 2)
        self.assertEqual(self.service.storage.get_session(CHAT)["active_project_id"], "demo")

    def test_projects_and_open_callbacks(self):
        p = self.service.create_project("Проект А")
        session = {"active_project_id": None}
        self.service.storage.set_session(CHAT, session)
        actions, _ = self.bot.handle_update(msg("/projects"))
        self.assertIn("Проект А", texts(actions)[0])
        keyboard = actions[0]["reply_markup"]["inline_keyboard"]
        datas = [btn["callback_data"] for row in keyboard for btn in row]
        self.assertIn(f"open:{p['id']}", datas)
        actions, _ = self.bot.handle_update(callback(f"open:{p['id']}"))
        self.assertIn("Проект А", texts(actions)[0])
        self.assertEqual(self.service.storage.get_session(CHAT)["active_project_id"], p["id"])
        actions, _ = self.bot.handle_update(msg("/files"))
        self.assertIn("Проект А", texts(actions)[0])

    def test_unknown_command(self):
        actions, _ = self.bot.handle_update(msg("/unknown"))
        self.assertIn("Не понял команду", texts(actions)[0])

    def test_failed_download_message(self):
        actions, _ = self.bot.handle_update(msg(document={"file_id": "missing", "file_name": "x.xlsx", "file_size": 10}))
        self.assertIn("Не удалось скачать файл", texts(actions)[0])

    def test_telegram_client_masks_token(self):
        client = TelegramClient("123456:SUPERSECRET")
        self.assertNotIn("SUPERSECRET", client._mask("error with 123456:SUPERSECRET inside"))
        self.assertIn("***", client._mask("error with 123456:SUPERSECRET inside"))

    def test_runner_splits_long_text(self):
        from bot_pto.telegram_bot import TelegramRunner

        runner = TelegramRunner(TelegramClient("1:x"), self.bot)
        chunks = runner._split("a" * 100 + "\n" + "b" * 50, limit=80)
        self.assertTrue(all(len(c) <= 80 for c in chunks))
        self.assertEqual("".join(chunks).replace("\n", ""), "a" * 100 + "b" * 50)


if __name__ == "__main__":
    unittest.main()
