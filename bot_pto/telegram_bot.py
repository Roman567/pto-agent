"""Telegram-бот ПТО-Агент: long polling и сценарий диалога.

Ядро (PtoBot.handle_update) не зависит от сети и возвращает список действий:
- {"type": "message", "text": ..., "reply_markup": ...}
- {"type": "document", "path": ..., "caption": ...}
TelegramRunner выполняет действия через Bot API.
"""
from __future__ import annotations

import html
import logging
import re
import time
from pathlib import Path
from typing import Any

import requests

from .analyzer import AnalysisError
from .config import Config
from .service import DEMO_PROJECT_ID, PtoService
from .textutil import clean_space, format_money, parse_date, parse_number, today_ru

log = logging.getLogger("pto.telegram")

WELCOME = (
    "👷 <b>ПТО-Агент</b> — комплект документов ПТО из проекта, сметы и ведомости объёмов работ.\n\n"
    "Что сделаю:\n"
    "1. Приму смету, ведомость объёмов работ, проектную документацию и договор (XLSX, PDF, DOCX, CSV).\n"
    "2. Сверю объёмы сметы и ведомости объёмов работ, найду расхождения и скрытые работы.\n"
    "3. Соберу комплект: ведомость объёмов работ, акты КС-2, справки КС-3, АОСР, реестр ИД и шаблон исполнительной схемы (DXF/PDF).\n"
    "4. Пришлю ZIP — вы проверяете и подписываете.\n\n"
    "Начните с кнопки ниже. Быстрый просмотр — «Демо-комплект»."
)

HELP_TEXT = (
    "📖 <b>Как работать с ботом</b>\n\n"
    "<b>Свой объект</b>\n"
    "1. /new — создать проект и ответить на 6 коротких вопросов (можно /skip).\n"
    "2. Пришлите документы файлами: смету (XLSX), ведомость объёмов работ (XLSX), проект (PDF с текстом), договор (DOCX).\n"
    "3. /generate — бот соберёт комплект и пришлёт ZIP + сводку.\n\n"
    "<b>Команды</b>\n"
    "/new — новый проект\n"
    "/demo — готовый демо-комплект (посмотреть, как всё работает)\n"
    "/projects — мои проекты\n"
    "/files — состояние текущего проекта\n"
    "/generate — сформировать комплект\n"
    "/open ID — переключить проект\n"
    "/cancel — отменить диалог\n"
    "/whoami — показать chat_id\n\n"
    "<b>Что внутри комплекта</b>\n"
    "• 00_Сводка_и_проверка.xlsx — начните с листа «Проверка»\n"
    "• 01_Ведомость_объемов_работ.xlsx — ведомость объёмов работ с ценами и пометками\n"
    "• 02_КС-2…xlsx и 03_КС-3…xlsx — акты и справки по этапам\n"
    "• 04_АОСР…docx/.xlsx — акты скрытых работ (форма приложения № 3 к приказу 344/пр)\n"
    "• 05_Реестр_исполнительной_документации.xlsx — реестр ИД и состав из 13 позиций\n"
    "• 06_Исполнительные_схемы/ — шаблон схемы полов в DXF (AutoCAD) и PDF\n\n"
    "⚠️ Это черновики для проверки инженером ПТО. Объёмы, цены, сертификаты, даты и подписи нужно подтвердить по первичным документам."
)

DIALOG_STEPS: list[tuple[str, str, bool]] = [
    ("name", "1/6. <b>Как назовём объект?</b>\nНапример: «Капитальный ремонт учебного корпуса»", False),
    ("object_address", "2/6. <b>Адрес объекта?</b>\nГород, улица, дом, корпус. Можно /skip.", True),
    ("customer", "3/6. <b>Заказчик?</b>\nНаименование и ИНН. Можно /skip — подтяну из документов.", True),
    ("contractor", "4/6. <b>Подрядчик?</b>\nНаименование и ИНН. Можно /skip — подтяну из документов.", True),
    ("contract", "5/6. <b>Договор?</b>\nНомер и дата, например: «24/08-КР от 10.08.2026». Можно /skip.", True),
    ("vat_rate", "6/6. <b>Ставка НДС?</b>\nНапишите число (например, 22) или «без НДС». /skip — по умолчанию 22%.", True),
]

CB_NEW = "new"
CB_DEMO = "demo"
CB_PROJECTS = "projects"
CB_HELP = "help"
CB_FILES = "files"
CB_CANCEL = "cancel"


def h(value: Any) -> str:
    return html.escape(str(value or ""))


def inline_keyboard(rows: list[list[tuple[str, str]]]) -> dict[str, Any]:
    return {"inline_keyboard": [[{"text": text, "callback_data": data} for text, data in row] for row in rows]}


def main_menu_keyboard() -> dict[str, Any]:
    return inline_keyboard([
        [("📁 Новый проект", CB_NEW), ("🧪 Демо-комплект", CB_DEMO)],
        [("📂 Мои проекты", CB_PROJECTS), ("❓ Помощь", CB_HELP)],
    ])


def project_keyboard(project_id: str, has_files: bool, has_result: bool = False) -> dict[str, Any]:
    rows: list[list[tuple[str, str]]] = []
    if has_files:
        rows.append([("⚙️ Сформировать комплект", f"generate:{project_id}")])
    if has_result:
        rows.append([("📦 Открыть комплект заново", f"generate:{project_id}")])
    rows.append([("📂 Состояние проекта", CB_FILES), ("📁 Новый проект", CB_NEW)])
    return inline_keyboard(rows)


def _project_card(state: dict[str, Any]) -> str:
    an = state.get("analysis") or {}
    meta = state.get("meta") or {}
    title = meta.get("name") or state.get("name") or "Проект"
    lines = [f"📁 <b>{h(title)}</b>"]
    if meta.get("object_address"):
        lines.append(h(meta["object_address"]))
    if meta.get("contract_number") or meta.get("contract_date"):
        lines.append(f"Договор № {h(meta.get('contract_number') or '—')} от {h(meta.get('contract_date') or '—')}")
    files = state.get("files") or []
    if not files:
        lines.append("\nФайлов пока нет. Пришлите смету, ведомость объёмов работ, проект и договор (документами).")
        return "\n".join(lines)
    lines.append("")
    lines.append("<b>Загруженные документы</b>")
    for f in files:
        lines.append(f"• {h(f.get('kind_label'))} — <code>{h(f.get('filename'))}</code> ({h(f.get('summary'))})")
    if an and not an.get("error"):
        lines.append("")
        lines.append(
            f"Позиций: <b>{an.get('items_count', 0)}</b> · этапов: <b>{an.get('stages_count', 0)}</b> · "
            f"скрытых работ: <b>{an.get('hidden_works_count', 0)}</b>"
        )
        if an.get("total_with_vat") is not None:
            lines.append(
                f"Сумма: <b>{format_money(an.get('total_no_vat'))} ₽</b> без НДС · НДС {an.get('vat_rate', 0):g}%: {format_money(an.get('vat_amount'))} ₽ · "
                f"<b>всего {format_money(an.get('total_with_vat'))} ₽</b>"
            )
        issues = an.get("issues") or []
        if issues:
            lines.append(f"Проверка: <b>{len(issues)}</b> замечаний (важных: {sum(1 for i in issues if i.get('severity') == 'important')})")
    else:
        lines.append("\nАнализ появится, когда будут загружены смета или ведомость объёмов работ с таблицей позиций.")
    return "\n".join(lines)


def _summary_text(state: dict[str, Any], manifest: dict[str, Any], is_demo: bool = False) -> str:
    an = (manifest.get("summary") or (state or {}).get("analysis") or {})
    meta = an.get("meta") or (state or {}).get("meta") or {}
    title = meta.get("name") or "Проект"
    lines = [f"✅ <b>Комплект готов: {h(title)}</b>", ""]
    if is_demo:
        lines.append("🧪 Это учебный демо-проект: реквизиты, сертификаты и подписанты вымышлены.")
        lines.append("")
    lines.append(
        f"Позиций: <b>{an.get('items_count', 0)}</b> · этапов: <b>{an.get('stages_count', 0)}</b> · "
        f"АОСР: <b>{an.get('hidden_works_count', 0)}</b>"
    )
    lines.append(f"Без НДС: <b>{format_money(an.get('total_no_vat'))} ₽</b>")
    if an.get("vat_amount"):
        lines.append(f"НДС {an.get('vat_rate', 0):g}%: {format_money(an.get('vat_amount'))} ₽")
    lines.append(f"<b>Всего: {format_money(an.get('total_with_vat'))} ₽</b>")
    issues = an.get("issues") or []
    if issues:
        lines.append("")
        lines.append(f"🔎 <b>Проверка: {len(issues)} замечаний</b> (важных: {sum(1 for i in issues if i.get('severity') == 'important')})")
        order = {"important": 0, "check": 1, "info": 2}
        top = sorted(issues, key=lambda i: order.get(i.get("severity"), 3))[:4]
        for issue in top:
            mark = "🔴" if issue.get("severity") == "important" else "🟠" if issue.get("severity") == "check" else "⚪"
            lines.append(f"{mark} {h(issue.get('title'))}")
        if len(issues) > 4:
            lines.append(f"…и ещё {len(issues) - 4} — все в листе «Проверка».")
    lines.append("")
    lines.append("<b>В архиве:</b>")
    lines.append("00 Сводка и проверка · 01 Ведомость объёмов работ · 02 КС-2 · 03 КС-3 · 04 АОСР (Word + Excel) · 05 Реестр ИД · 06 Схема полов DXF/PDF")
    lines.append("")
    lines.append("⚠️ Проверьте объёмы, цены, сертификаты, даты и подписантов перед подписанием. Начните с листа «Проверка» в файле 00.")
    return "\n".join(lines)


class PtoBot:
    def __init__(self, config: Config, service: PtoService, client: "TelegramClient | None" = None, previews: bool = True):
        self.config = config
        self.service = service
        self.client = client
        self.previews = previews

    # ---------- сессии ----------
    def _session(self, chat_id: int) -> dict[str, Any]:
        return self.service.storage.get_session(chat_id)

    def _save_session(self, chat_id: int, state: dict[str, Any]) -> None:
        self.service.storage.set_session(chat_id, state)

    def _msg(self, text: str, keyboard: dict[str, Any] | None = None) -> dict[str, Any]:
        action: dict[str, Any] = {"type": "message", "text": text}
        if keyboard:
            action["reply_markup"] = keyboard
        return action

    def _denied(self, chat_id: int) -> list[dict[str, Any]]:
        return [
            self._msg(
                f"⛔ Доступ к боту ограничен.\nВаш chat_id: <code>{chat_id}</code>\n"
                "Передайте его администратору, чтобы добавить вас в белый список."
            )
        ]

    # ---------- точка входа ----------
    def handle_update(self, update: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
        callback = update.get("callback_query")
        if callback:
            chat_id = callback.get("message", {}).get("chat", {}).get("id")
            cb_id = callback.get("id")
            if chat_id is None:
                return [], cb_id
            if not self.config.is_allowed(int(chat_id)):
                return self._denied(int(chat_id)), cb_id
            return self._handle_callback(int(chat_id), str(callback.get("data") or "")), cb_id

        message = update.get("message")
        if not message:
            return [], None
        chat_id = message.get("chat", {}).get("id")
        if chat_id is None:
            return [], None
        chat_id = int(chat_id)
        if not self.config.is_allowed(chat_id):
            return self._denied(chat_id), None
        text = message.get("text")
        document = message.get("document")
        photos = message.get("photo")
        if document:
            return self._handle_document(chat_id, document.get("file_id"), document.get("file_name") or "document", document.get("file_size")), None
        if photos and not text:
            largest = photos[-1]
            return self._handle_document(chat_id, largest.get("file_id"), largest.get("file_name") or "photo.jpg", largest.get("file_size")), None
        if text:
            return self._handle_text(chat_id, str(text)), None
        return [self._msg("Пришлите текстовую команду или документ. /help — подсказка.")], None

    # ---------- команды и текст ----------
    def _handle_text(self, chat_id: int, text: str) -> list[dict[str, Any]]:
        state = self._session(chat_id)
        raw = text.strip()
        cmd = ""
        args = ""
        if raw.startswith("/"):
            parts = raw.split(maxsplit=1)
            cmd = parts[0].split("@")[0].lower()
            args = parts[1].strip() if len(parts) > 1 else ""

        # активный диалог
        dialog = state.get("dialog")
        if dialog:
            if cmd == "/cancel":
                state.pop("dialog", None)
                self._save_session(chat_id, state)
                return [self._msg("Диалог отменён. /new — начать заново.", main_menu_keyboard())]
            if cmd in ("/start", "/help"):
                # не ломаем диалог, показываем подсказку
                return [self._msg("Сейчас идёт создание проекта. Продолжайте отвечать на вопросы или /cancel — отмена.")]
            if cmd == "/new":
                state["dialog"] = {"step": 0, "data": {}}
                self._save_session(chat_id, state)
                return [self._msg(DIALOG_STEPS[0][1])]
            return self._dialog_answer(chat_id, state, raw, skip=(cmd == "/skip"))

        if cmd in ("/start",):
            return [
                self._msg(WELCOME, main_menu_keyboard()),
            ]
        if cmd in ("/help",):
            return [self._msg(HELP_TEXT, main_menu_keyboard())]
        if cmd in ("/whoami",):
            return [self._msg(f"Ваш chat_id: <code>{chat_id}</code>")]
        if cmd in ("/cancel",):
            state.pop("dialog", None)
            self._save_session(chat_id, state)
            return [self._msg("Отменять нечего. /new — новый проект, /demo — демо-комплект.", main_menu_keyboard())]
        if cmd == "/new":
            state["dialog"] = {"step": 0, "data": {}}
            self._save_session(chat_id, state)
            return [self._msg("📁 Создаём проект. Чтобы отменить — /cancel.\n\n" + DIALOG_STEPS[0][1])]
        if cmd == "/demo":
            return self._demo_actions(chat_id, state)
        if cmd == "/projects":
            return self._projects_actions(chat_id, state)
        if cmd == "/open":
            return self._open_actions(chat_id, state, args)
        if cmd == "/files" or cmd == "/status":
            return self._files_actions(chat_id, state)
        if cmd == "/generate":
            return self._generate_actions(chat_id, state)
        return [self._msg("Не понял команду. /help — список команд, /new — новый проект, /demo — демо-комплект.", main_menu_keyboard())]

    def _dialog_answer(self, chat_id: int, state: dict[str, Any], raw: str, skip: bool) -> list[dict[str, Any]]:
        dialog = state["dialog"]
        step_idx = int(dialog.get("step", 0))
        data = dialog.setdefault("data", {})
        key, _, optional = DIALOG_STEPS[step_idx]
        text = clean_space(raw)
        if not skip and not text:
            return [self._msg("Пустой ответ. Напишите значение или /skip.")]
        if key == "name" and (skip or not text):
            return [self._msg("Название объекта обязательно. Напишите его, пожалуйста.")]
        if skip or (optional and text.lower() in ("-", "—", "пропустить")):
            text = ""

        if key == "contract" and text:
            m = re.search(r"№\s*([^\s]+)\s+от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})", text, re.I)
            if not m:
                m = re.search(r"([A-Za-zА-Яа-я0-9][A-Za-zА-Яа-я0-9/\-_.]*)\s+от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})", text, re.I)
            if m:
                data["contract_number"] = m.group(1).strip(".,")
                data["contract_date"] = parse_date(m.group(2)) or m.group(2)
            else:
                data["contract_number"] = text
        elif key == "vat_rate":
            if text:
                if re.search(r"без\s*ндс|ндс\s*не|нет", text, re.I):
                    data["vat_rate"] = 0.0
                    data["vat_included"] = False
                else:
                    num = parse_number(text)
                    if num is None or num < 0 or num > 100:
                        return [self._msg("Не понял ставку. Напишите число от 0 до 100 или «без НДС».")]
                    data["vat_rate"] = float(num)
                    data["vat_included"] = True
            else:
                data["vat_rate"] = 22.0
                data["vat_included"] = True
        else:
            if text:
                data[key] = text

        step_idx += 1
        if step_idx < len(DIALOG_STEPS):
            dialog["step"] = step_idx
            self._save_session(chat_id, state)
            return [self._msg(DIALOG_STEPS[step_idx][1])]

        # создаём проект
        meta = {
            "name": data.get("name", "Новый объект"),
            "object_address": data.get("object_address", ""),
            "customer": data.get("customer", ""),
            "contractor": data.get("contractor", ""),
            "contract_number": data.get("contract_number", ""),
            "contract_date": data.get("contract_date", ""),
            "vat_rate": data.get("vat_rate", 22.0),
            "vat_included": data.get("vat_included", True),
        }
        project = self.service.create_project(meta["name"], meta=meta)
        state.pop("dialog", None)
        state["active_project_id"] = project["id"]
        self._save_session(chat_id, state)
        state_view = self.service.get_state(project["id"])
        text_out = (
            "✅ Проект создан.\n\n"
            + _project_card(state_view)
            + "\n\n📎 Пришлите документы файлами (смета XLSX, ведомость объёмов работ XLSX, проект PDF, договор DOCX). "
            "Можно несколько подряд. Когда всё загружено — нажмите «Сформировать комплект» или /generate."
        )
        return [self._msg(text_out, project_keyboard(project["id"], False))]

    # ---------- callback ----------
    def _handle_callback(self, chat_id: int, data: str) -> list[dict[str, Any]]:
        state = self._session(chat_id)
        if data == CB_NEW:
            state["dialog"] = {"step": 0, "data": {}}
            self._save_session(chat_id, state)
            return [self._msg("📁 Создаём проект. /cancel — отмена.\n\n" + DIALOG_STEPS[0][1])]
        if data == CB_DEMO:
            return self._demo_actions(chat_id, state)
        if data == CB_PROJECTS:
            return self._projects_actions(chat_id, state)
        if data == CB_HELP:
            return [self._msg(HELP_TEXT, main_menu_keyboard())]
        if data == CB_FILES:
            return self._files_actions(chat_id, state)
        if data == CB_CANCEL:
            state.pop("dialog", None)
            self._save_session(chat_id, state)
            return [self._msg("Отменено.", main_menu_keyboard())]
        if data.startswith("open:"):
            return self._open_actions(chat_id, state, data.split(":", 1)[1])
        if data.startswith("generate:"):
            pid = data.split(":", 1)[1]
            state["active_project_id"] = pid
            self._save_session(chat_id, state)
            return self._generate_actions(chat_id, state)
        return [self._msg("Неизвестная кнопка. /help — подсказка.", main_menu_keyboard())]

    # ---------- действия ----------
    def _active_project(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any] | None:
        pid = state.get("active_project_id")
        if pid:
            project = self.service.storage.get_project(pid)
            if project:
                return project
            state.pop("active_project_id", None)
            self._save_session(chat_id, state)
        return None

    def _projects_actions(self, chat_id: int, state: dict[str, Any]) -> list[dict[str, Any]]:
        projects = self.service.list_projects(limit=12)
        if not projects:
            return [self._msg("Проектов пока нет. Создайте новый или посмотрите демо-комплект.", main_menu_keyboard())]
        lines = ["📂 <b>Проекты</b>", ""]
        rows: list[list[tuple[str, str]]] = []
        active = state.get("active_project_id")
        for p in projects:
            mark = "▸ " if p["id"] == active else ""
            status = "комплект готов" if p.get("has_result") else f"позиций: {p.get('items_count')}" if p.get("has_analysis") else "нет анализа"
            lines.append(f"{mark}<b>{h(p['name'])}</b> — {h(status)}")
            label = ("▸ " if p["id"] == active else "") + (p["name"][:28] or p["id"])
            rows.append([(label, f"open:{p['id']}")])
        rows.append([("📁 Новый проект", CB_NEW), ("🏠 Меню", CB_HELP)])
        return [self._msg("\n".join(lines), inline_keyboard(rows))]

    def _open_actions(self, chat_id: int, state: dict[str, Any], project_id: str) -> list[dict[str, Any]]:
        project = self.service.storage.get_project(project_id)
        if not project:
            # допускаем сокращённый id
            matches = [p for p in self.service.list_projects(50) if p["id"].startswith(project_id)]
            if len(matches) == 1:
                project = self.service.storage.get_project(matches[0]["id"])
            if not project:
                return [self._msg("Проект не найден. /projects — список проектов.")]
        state["active_project_id"] = project["id"]
        state.pop("dialog", None)
        self._save_session(chat_id, state)
        view = self.service.get_state(project["id"])
        return [self._msg(_project_card(view), project_keyboard(project["id"], bool(view["files"]), bool(view.get("result"))))]

    def _files_actions(self, chat_id: int, state: dict[str, Any]) -> list[dict[str, Any]]:
        project = self._active_project(chat_id, state)
        if not project:
            return self._projects_actions(chat_id, state)
        view = self.service.get_state(project["id"])
        return [self._msg(_project_card(view), project_keyboard(project["id"], bool(view["files"]), bool(view.get("result"))))]

    def _demo_actions(self, chat_id: int, state: dict[str, Any]) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = [
            self._msg("🧪 Загружаю учебный демо-проект: смета, ведомость объёмов работ, проект, договор, ведомость материалов…")
        ]
        try:
            self.service.reset_demo(generate=False, previews=False)
        except Exception as exc:  # noqa: BLE001
            return [self._msg(f"Не удалось подготовить демо: {h(exc)}")]
        state["active_project_id"] = DEMO_PROJECT_ID
        state.pop("dialog", None)
        self._save_session(chat_id, state)
        gen = self._generate_actions(chat_id, state, is_demo=True)
        return actions + gen

    def _generate_actions(self, chat_id: int, state: dict[str, Any], is_demo: bool = False) -> list[dict[str, Any]]:
        project = self._active_project(chat_id, state)
        if not project:
            return [self._msg("Нет активного проекта. Создайте /new или посмотрите /demo.", main_menu_keyboard())]
        pid = project["id"]
        view = self.service.get_state(pid)
        is_demo = is_demo or bool(project.get("is_demo"))
        if not view["files"]:
            return [self._msg("В проекте пока нет файлов. Пришлите смету и ведомость объёмов работ (XLSX) — затем повторите /generate.")]
        actions: list[dict[str, Any]] = [self._msg("⏳ Собираю комплект: сверяю объёмы, формирую ведомость объёмов работ, КС-2, КС-3, АОСР, реестр ИД и схемы…")]
        try:
            manifest = self.service.generate(pid, previews=self.previews)
        except AnalysisError as exc:
            actions.append(
                self._msg(
                    "⚠️ Не удалось собрать комплект.\n\n" + h(exc) + "\n\n"
                    "Что нужно: смета или ведомость объёмов работ в XLSX/PDF с колонками «Наименование», «Ед. изм.», «Количество» "
                    "(и «Цена» для сметы). Проверить файлы: /files",
                    project_keyboard(pid, True),
                )
            )
            return actions
        except Exception as exc:  # noqa: BLE001
            log.exception("generate failed")
            actions.append(self._msg(f"⚠️ Ошибка при сборке комплекта: {h(exc)}. Попробуйте ещё раз или пришлите файлы заново."))
            return actions
        view = self.service.get_state(pid)
        text = _summary_text(view, manifest, is_demo=is_demo)
        actions.append(self._msg(text, inline_keyboard([[("📂 Состояние проекта", CB_FILES), ("📁 Новый проект", CB_NEW)]])))
        out_dir = Path(manifest["dir"])
        summary_file = out_dir / "00_Сводка_и_проверка.xlsx"
        if summary_file.exists():
            actions.append({"type": "document", "path": str(summary_file), "caption": "00_Сводка_и_проверка.xlsx — начните с листа «Проверка»"})
        zip_path = Path(manifest["zip_path"])
        if zip_path.exists():
            actions.append({"type": "document", "path": str(zip_path), "caption": "Полный комплект ПТО (ZIP): ведомость объёмов работ, КС-2, КС-3, АОСР, реестр ИД, схема DXF/PDF"})
        return actions

    # ---------- документы ----------
    def _handle_document(self, chat_id: int, file_id: str | None, filename: str, file_size: int | None) -> list[dict[str, Any]]:
        if not file_id:
            return [self._msg("Не удалось получить файл из сообщения. Пришлите документ ещё раз.")]
        state = self._session(chat_id)
        if state.get("dialog"):
            return [self._msg("Сейчас идёт создание проекта. Ответьте на вопросы или /cancel — затем пришлите файл.")]
        project = self._active_project(chat_id, state)
        if not project:
            project = self.service.create_project("Черновик проекта", meta=None)
            state["active_project_id"] = project["id"]
            self._save_session(chat_id, state)
            intro = "📁 Создал черновик проекта — реквизиты подтянутся из документов.\n\n"
        else:
            intro = ""
        filename = clean_space(filename) or "document"
        if file_size and file_size > 20 * 1024 * 1024:
            return [self._msg(f"⚠️ Файл «{h(filename)}» больше 20 МБ — Telegram не отдаёт такие файлы ботам. Сожмите его или разделите на части.")]
        if self.client is None:
            return [self._msg("Загрузка файлов недоступна: не настроен Telegram-клиент.")]
        try:
            content = self.client.download_file(file_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("download failed: %s", exc)
            return [self._msg(f"⚠️ Не удалось скачать файл «{h(filename)}» из Telegram: {h(str(exc)[:160])}")]
        try:
            info = self.service.ingest_file(project["id"], filename, content, reanalyze=True)
        except Exception as exc:  # noqa: BLE001
            return [self._msg(f"⚠️ Не удалось принять файл «{h(filename)}»: {h(str(exc)[:200])}")]
        view = self.service.get_state(project["id"])
        an = view.get("analysis") or {}
        lines = [intro + f"📄 Принял: <code>{h(info['filename'])}</code>", f"Тип: <b>{h(info['kind_label'])}</b> · {h(info['summary'])}"]
        for warning in (info.get("warnings") or [])[:3]:
            lines.append(f"⚠️ {h(warning)}")
        if an and not an.get("error"):
            lines.append("")
            lines.append(
                f"В проекте: файлов {len(view['files'])} · позиций <b>{an.get('items_count', 0)}</b> · "
                f"скрытых работ <b>{an.get('hidden_works_count', 0)}</b>"
            )
            if an.get("issues_count"):
                lines.append(f"Проверка: {an['issues_count']} замечаний (важных: {an.get('important_issues', 0)})")
        lines.append("")
        lines.append("Можно присылать следующие файлы. Когда всё загружено — «Сформировать комплект».")
        return [self._msg("\n".join(lines), project_keyboard(project["id"], True))]


# ============================== Telegram API ==============================


class TelegramError(Exception):
    pass


class TelegramClient:
    def __init__(self, token: str, timeout: int = 40):
        self.token = token
        self.timeout = timeout
        self.base = f"https://api.telegram.org/bot{token}"
        self.file_base = f"https://api.telegram.org/file/bot{token}"

    def _mask(self, text: str) -> str:
        return str(text).replace(self.token, "***")

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: int | None = None) -> Any:
        try:
            resp = requests.post(f"{self.base}/{method}", json=params or {}, timeout=timeout or self.timeout)
        except requests.RequestException as exc:
            raise TelegramError(self._mask(f"нет связи с Telegram: {exc}")) from exc
        try:
            data = resp.json()
        except ValueError as exc:
            raise TelegramError(self._mask(f"некорректный ответ Telegram (HTTP {resp.status_code})")) from exc
        if not data.get("ok"):
            raise TelegramError(self._mask(f"{method}: {data.get('description', 'ошибка Telegram')}"))
        return data.get("result")

    def get_me(self) -> dict[str, Any]:
        return self.call("getMe", timeout=15)

    def get_updates(self, offset: int | None, timeout: int = 30) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        result = self.call("getUpdates", params, timeout=timeout + 15)
        return result if isinstance(result, list) else []

    def send_message(self, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> Any:
        params: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup:
            params["reply_markup"] = reply_markup
        return self.call("sendMessage", params)

    def edit_message_reply_markup(self, chat_id: int, message_id: int, reply_markup: dict[str, Any] | None) -> None:
        try:
            self.call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id, "reply_markup": reply_markup or {"inline_keyboard": []}}, timeout=15)
        except TelegramError:
            pass

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        try:
            self.call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:200]}, timeout=15)
        except TelegramError:
            pass

    def send_document(self, chat_id: int, path: str | Path, caption: str = "") -> Any:
        path = Path(path)
        with path.open("rb") as fh:
            files = {"document": (path.name, fh, "application/octet-stream")}
            data = {"chat_id": str(chat_id)}
            if caption:
                data["caption"] = caption[:1000]
            try:
                resp = requests.post(f"{self.base}/sendDocument", data=data, files=files, timeout=120)
            except requests.RequestException as exc:
                raise TelegramError(self._mask(f"нет связи с Telegram: {exc}")) from exc
        try:
            payload = resp.json()
        except ValueError as exc:
            raise TelegramError(self._mask(f"некорректный ответ Telegram (HTTP {resp.status_code})")) from exc
        if not payload.get("ok"):
            raise TelegramError(self._mask(f"sendDocument: {payload.get('description', 'ошибка Telegram')}"))
        return payload.get("result")

    def download_file(self, file_id: str, max_bytes: int = 25 * 1024 * 1024) -> bytes:
        info = self.call("getFile", {"file_id": file_id}, timeout=20)
        file_path = info.get("file_path") if isinstance(info, dict) else None
        if not file_path:
            raise TelegramError("Telegram не вернул путь к файлу")
        try:
            resp = requests.get(f"{self.file_base}/{file_path}", timeout=60, stream=True)
        except requests.RequestException as exc:
            raise TelegramError(self._mask(f"нет связи с Telegram: {exc}")) from exc
        if resp.status_code != 200:
            raise TelegramError(f"не удалось скачать файл (HTTP {resp.status_code})")
        chunks = []
        total = 0
        for chunk in resp.iter_content(64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise TelegramError("файл больше допустимого размера")
            chunks.append(chunk)
        return b"".join(chunks)


class TelegramRunner:
    def __init__(self, client: TelegramClient, bot: PtoBot, admin_chat_id: int | None = None):
        self.client = client
        self.bot = bot
        self.bot.client = client
        self.admin_chat_id = admin_chat_id
        self._last_error_notice = 0.0

    def _split(self, text: str, limit: int = 3900) -> list[str]:
        if len(text) <= limit:
            return [text]
        parts: list[str] = []
        current = ""
        for line in text.split("\n"):
            if len(current) + len(line) + 1 > limit:
                if current:
                    parts.append(current)
                current = line[:limit]
                while len(line) > limit:
                    line = line[limit:]
                    parts.append(current)
                    current = line[:limit]
            else:
                current = (current + "\n" + line) if current else line
        if current:
            parts.append(current)
        return parts

    def execute(self, chat_id: int, actions: list[dict[str, Any]]) -> None:
        for action in actions:
            kind = action.get("type")
            try:
                if kind == "message":
                    for chunk in self._split(action.get("text", "")):
                        self.client.send_message(chat_id, chunk, action.get("reply_markup"))
                elif kind == "document":
                    self.client.send_document(chat_id, action["path"], action.get("caption", ""))
            except TelegramError as exc:
                log.error("Telegram action failed: %s", exc)
                try:
                    self.client.send_message(chat_id, f"⚠️ Не удалось отправить сообщение/файл: {html.escape(str(exc)[:200])}")
                except TelegramError:
                    pass

    def handle_update(self, update: dict[str, Any]) -> None:
        message = update.get("message") or {}
        chat_id = (update.get("callback_query") or {}).get("message", {}).get("chat", {}).get("id") or message.get("chat", {}).get("id")
        try:
            actions, callback_id = self.bot.handle_update(update)
            if callback_id:
                self.client.answer_callback(callback_id)
            if chat_id is not None:
                self.execute(int(chat_id), actions)
        except Exception as exc:  # noqa: BLE001
            log.exception("update handling failed")
            text = f"⚠️ Внутренняя ошибка: {html.escape(str(exc)[:200])}\nПопробуйте ещё раз или /help."
            if chat_id is not None:
                try:
                    self.client.send_message(int(chat_id), text)
                except TelegramError:
                    pass
            if self.admin_chat_id and time.time() - self._last_error_notice > 300:
                self._last_error_notice = time.time()
                try:
                    self.client.send_message(self.admin_chat_id, f"⚠️ Ошибка бота: {html.escape(str(exc)[:500])}")
                except TelegramError:
                    pass

    def run(self) -> None:
        me = self.client.get_me()
        log.info("Бот запущен: @%s", me.get("username", "?"))
        offset: int | None = None
        while True:
            try:
                updates = self.client.get_updates(offset, timeout=30)
            except TelegramError as exc:
                log.warning("getUpdates: %s", exc)
                time.sleep(3)
                continue
            for update in updates:
                offset = int(update.get("update_id", 0)) + 1
                self.handle_update(update)
