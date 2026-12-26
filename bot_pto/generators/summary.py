"""Сводный файл: итоги, проверка, источники, этапы, нормативная база."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook

from ..models import ProjectAnalysis
from ..normbase import SOURCES
from ..textutil import format_money, format_qty
from . import styles as S
from .styles import cell, merge, row_height, set_widths, setup_print


def build_summary_workbook(analysis: ProjectAnalysis, path: Path, file_manifest: list[dict[str, Any]]) -> Path:
    wb = Workbook()
    summary = analysis.summary_dict()
    meta = analysis.meta

    # ---------------- Сводка ----------------
    ws = wb.active
    ws.title = "Сводка"
    set_widths(ws, {1: 5, 2: 38, 3: 28, 4: 38, 5: 16, 6: 38})
    merge(ws, 1, 1, 1, 6, "СВОДКА ПО ПРОЕКТУ И ПРОВЕРКА КОМПЛЕКТА", bold=True, size=16, color=S.BLUE, border=False)
    row_height(ws, 1, 26)
    merge(ws, 2, 1, 2, 6, f"{meta.name}", bold=True, size=11, border=False)
    merge(ws, 3, 1, 3, 6, f"Адрес: {meta.object_address}", size=9, color=S.MUTED, border=False)
    merge(ws, 4, 1, 4, 6, f"Договор подряда № {meta.contract_number or '—'} от {meta.contract_date or '—'} · Заказчик: {_short(meta.customer)} · Подрядчик: {_short(meta.contractor)}", size=8.8, color=S.MUTED, border=False)
    merge(ws, 5, 1, 5, 6, f"Проектировщик: {_short(meta.designer) or '—'} · Шифр проекта: {meta.project_cipher or '—'} · ИИ-слой: {'использован' if analysis.ai_used else 'не требуется (табличный разбор)'}", size=8.8, color=S.MUTED, border=False)
    merge(ws, 6, 1, 6, 6, "Комплект — черновик для проверки инженером ПТО. Не является исполнительной документацией до подписания уполномоченными лицами.", size=8, color=S.ACCENT, border=False)

    r = 8
    merge(ws, r, 1, r, 6, "КЛЮЧЕВЫЕ ПОКАЗАТЕЛИ", bold=True, size=11, color=S.BLUE, bg=S.BLUE_LIGHT, align="left")
    r += 1
    metrics = [
        ("Позиций в комплекте (смета + ведомость объёмов работ)", str(summary["items_count"]), "из них с замечаниями", str(sum(1 for i in analysis.items if i.flags))),
        ("Этапов / актов КС-2 и КС-3", str(summary["stages_count"]), "скрытых работ (АОСР)", str(summary["hidden_works_count"])),
        ("Материалов в ведомости", str(summary["materials_count"]), "замечаний в проверке", f"{summary['issues_count']} (важных: {summary['important_issues']})"),
    ]
    for l1, v1, l2, v2 in metrics:
        merge(ws, r, 1, r, 2, l1, size=9, bg=S.PAPER, align="left")
        cell(ws, r, 3, v1, bold=True, size=11, align="center")
        merge(ws, r, 4, r, 5, l2, size=9, bg=S.PAPER, align="left")
        cell(ws, r, 6, v2, bold=True, size=11, align="center")
        row_height(ws, r, 25)
        r += 1
    for label, value, bg in (
        ("Сумма без НДС, руб.", summary["total_no_vat"], None),
        (f"НДС {meta.vat_rate:g}%, руб.", summary["vat_amount"], None) if meta.vat_included else ("НДС", 0.0, None),
        ("Всего с НДС, руб.", summary["total_with_vat"], "D9E2EC"),
    ):
        merge(ws, r, 1, r, 5, label, bold=True, size=10, bg=bg or S.PAPER, align="right")
        cell(ws, r, 6, value, bold=True, size=11, bg=bg, align="right", number_format=S.MONEY_FMT)
        row_height(ws, r, 21)
        r += 1
    r += 1

    # Этапы
    merge(ws, r, 1, r, 6, "ЭТАПЫ, АКТЫ И СУММЫ", bold=True, size=11, color=S.BLUE, bg=S.BLUE_LIGHT, align="left")
    r += 1
    headers = ["№", "Этап", "Период", "Позиций", "Акт КС-2 / КС-3", "Сумма без НДС, руб."]
    for j, h in enumerate(headers, start=1):
        cell(ws, r, j, h, bold=True, size=8.5, color=S.WHITE, bg=S.BLUE, align="center")
    r += 1
    for st in summary["stages"]:
        vals = [st["index"], st["name"], f"{st['period_start']} — {st['period_end']}", st["items_count"], f"№ {st['act_number']} от {st['act_date']}", st["total"]]
        for j, v in enumerate(vals, start=1):
            c = cell(ws, r, j, v, size=9, align="left" if j == 2 else "center" if j in (1, 3, 4, 5) else "right")
            if j == 6:
                c.number_format = S.MONEY_FMT
        r += 1
    merge(ws, r, 1, r, 1, "", bg="D9E2EC")
    merge(ws, r, 2, r, 3, "ИТОГО", bold=True, size=9.5, bg="D9E2EC", align="left")
    cell(ws, r, 4, summary["items_count"], bold=True, size=9.5, bg="D9E2EC", align="center")
    cell(ws, r, 5, "", bg="D9E2EC")
    cell(ws, r, 6, summary["total_no_vat"], bold=True, size=9.5, bg="D9E2EC", align="right", number_format=S.MONEY_FMT)
    r += 2

    # Состав комплекта
    merge(ws, r, 1, r, 6, "СОСТАВ КОМПЛЕКТА", bold=True, size=11, color=S.BLUE, bg=S.BLUE_LIGHT, align="left")
    r += 1
    for j, h in enumerate(["№", "Файл", "Назначение", "Что внутри", "Размер", "Комментарий"], start=1):
        cell(ws, r, j, h, bold=True, size=8.5, color=S.WHITE, bg=S.BLUE, align="center")
    r += 1
    for i, f in enumerate(file_manifest, start=1):
        vals = [i, f.get("name", ""), f.get("title", ""), f.get("description", ""), _size(f.get("size", 0)), f.get("note", "")]
        for j, v in enumerate(vals, start=1):
            cell(ws, r, j, v, size=8.5, align="left" if j in (2, 3, 4, 6) else "center")
        lines = max(
            1,
            (len(f.get("name", "")) // 30) + 1,
            (len(f.get("title", "")) // 26) + 1,
            (len(f.get("description", "")) // 34) + 1,
            (len(f.get("note", "")) // 34) + 1,
        )
        row_height(ws, r, max(24, 11.5 * lines + 8))
        r += 1
    setup_print(ws, landscape=True, print_area=f"A1:F{r - 1}", header_left="Сводка по проекту", header_right=meta.name)

    # ---------------- Проверка ----------------
    ws2 = wb.create_sheet("Проверка")
    set_widths(ws2, {1: 5, 2: 12, 3: 22, 4: 46, 5: 52, 6: 34, 7: 42})
    merge(ws2, 1, 1, 1, 7, "ПРОВЕРКА КОМПЛЕКТА: ЧТО НУЖНО ПРОВЕРИТЬ ИНЖЕНЕРУ ПТО", bold=True, size=15, color=S.BLUE, border=False)
    merge(ws2, 2, 1, 2, 7, "Замечания отсортированы по важности: «Важно» → «Проверить» → «Инфо». Каждое замечание содержит источник и рекомендацию.", size=8.5, color=S.MUTED, border=False)
    r = 4
    headers = ["№", "Важность", "Категория", "Что проверить", "Подробности", "Источник", "Рекомендация"]
    for j, h in enumerate(headers, start=1):
        cell(ws2, r, j, h, bold=True, size=8.5, color=S.WHITE, bg=S.BLUE, align="center")
    row_height(ws2, r, 28)
    header_row = r
    r += 1
    order = {"important": 0, "check": 1, "info": 2}
    issues = sorted(analysis.issues, key=lambda i: order.get(i.severity, 3))
    for i, issue in enumerate(issues, start=1):
        bg = S.RED_LIGHT if issue.severity == "important" else S.AMBER if issue.severity == "check" else None
        color = S.RED if issue.severity == "important" else S.ACCENT if issue.severity == "check" else S.MUTED
        vals = [i, issue.severity_label, issue.category, issue.title, issue.detail, issue.source, issue.recommendation]
        for j, v in enumerate(vals, start=1):
            c = cell(ws2, r, j, v, size=8.5, bg=bg if j == 2 else None, align="center" if j in (1, 2) else "left")
            if j == 2:
                c.font = S.font(size=8.5, bold=True, color=color)
        lines = max(len(issue.title) / 42, len(issue.detail) / 48, len(issue.recommendation) / 38, len(issue.source) / 30, 1)
        row_height(ws2, r, max(26, 11.5 * int(lines + 0.99) + 8))
        r += 1
    if not issues:
        merge(ws2, r, 1, r, 7, "Замечаний нет — проверьте комплект вручную.", size=9)
        r += 1
    ws2.freeze_panes = f"C{header_row + 1}"
    ws2.auto_filter.ref = f"A{header_row}:G{r - 1}"
    setup_print(ws2, landscape=True, print_area=f"A1:G{r - 1}", title_rows=f"{header_row}:{header_row}", header_left="Проверка комплекта", header_right=meta.name)

    # ---------------- Этапы ----------------
    ws3 = wb.create_sheet("Этапы")
    set_widths(ws3, {1: 5, 2: 32, 3: 13, 4: 13, 5: 12, 6: 12, 7: 14, 8: 14, 9: 18, 10: 22, 11: 20})
    merge(ws3, 1, 1, 1, 11, "ЭТАПЫ, АКТЫ И СКРЫТЫЕ РАБОТЫ", bold=True, size=14, color=S.BLUE, border=False)
    merge(ws3, 2, 1, 2, 11, f"{meta.name} · {meta.object_address}", size=9, color=S.MUTED, border=False)
    r = 4
    headers = ["№", "Этап", "Начало", "Окончание", "Позиций", "Скрытых работ", "Акт КС-2 №", "Акт КС-3 №", "Сумма без НДС, руб.", "НДС, руб.", "Всего с НДС, руб."]
    for j, h in enumerate(headers, start=1):
        cell(ws3, r, j, h, bold=True, size=8.5, color=S.WHITE, bg=S.BLUE, align="center")
    row_height(ws3, r, 30)
    r += 1
    for st in summary["stages"]:
        hidden_in_stage = [h for h in analysis.hidden_works if h.stage == st["index"]]
        vals = [st["index"], st["name"], st["period_start"], st["period_end"], st["items_count"], len(hidden_in_stage), st["act_number"], st["act_number"], st["total"], round(st["total"] * meta.vat_rate / 100, 2) if meta.vat_included else 0.0, st["total_with_vat"]]
        for j, v in enumerate(vals, start=1):
            c = cell(ws3, r, j, v, size=9, align="left" if j == 2 else "center" if j in (1, 3, 4, 5, 6, 7, 8) else "right")
            if j in (9, 10, 11):
                c.number_format = S.MONEY_FMT
        r += 1
    merge(ws3, r, 1, r, 4, "ИТОГО", bold=True, size=9.5, bg="D9E2EC", align="right")
    cell(ws3, r, 5, len(analysis.items), bold=True, size=9.5, bg="D9E2EC", align="center")
    cell(ws3, r, 6, len(analysis.hidden_works), bold=True, size=9.5, bg="D9E2EC", align="center")
    merge(ws3, r, 7, r, 8, "—", bg="D9E2EC", align="center")
    for j, v in ((9, analysis.total_no_vat), (10, analysis.vat_amount), (11, analysis.total_with_vat)):
        cell(ws3, r, j, v, bold=True, size=9.5, bg="D9E2EC", align="right", number_format=S.MONEY_FMT)
    r += 2
    merge(ws3, r, 1, r, 11, "СКРЫТЫЕ РАБОТЫ И АОСР", bold=True, size=11, color=S.BLUE, bg=S.BLUE_LIGHT, align="left")
    r += 1
    headers = ["№", "АОСР", "Дата", "Этап", "Работа", "Поз. сметы", "Кол-во", "Ед.", "Лист РД", "Источник", "Статус"]
    for j, h in enumerate(headers, start=1):
        cell(ws3, r, j, h, bold=True, size=8.5, color=S.WHITE, bg=S.BLUE, align="center")
    r += 1
    for i, hw in enumerate(analysis.hidden_works, start=1):
        item = analysis.item(hw.item_uid)
        vals = [i, hw.act_number, hw.act_date, f"Этап {hw.stage}", hw.item_name, item.pos_smeta if item else "—", item.qty if item else "—", item.unit if item else "—", hw.sheet_ref or "уточнить", hw.source, "Из проекта" if hw.matched else "Эвристика — проверить"]
        for j, v in enumerate(vals, start=1):
            c = cell(ws3, r, j, v, size=8.5, bg=S.AMBER if (j == 11 and not hw.matched) else None, align="center" if j in (1, 2, 3, 4, 6, 7, 8, 9) else "left")
            if j == 7:
                c.number_format = S.QTY_FMT
        row_height(ws3, r, max(22, 11.5 * ((len(hw.item_name) // 28) + 1) + 6))
        r += 1
    setup_print(ws3, landscape=True, print_area=f"A1:K{r - 1}", header_left="Этапы и скрытые работы", header_right=meta.name)

    # ---------------- Источники ----------------
    ws4 = wb.create_sheet("Источники")
    set_widths(ws4, {1: 5, 2: 42, 3: 24, 4: 14, 5: 26, 6: 58, 7: 44})
    merge(ws4, 1, 1, 1, 7, "ИСТОЧНИКИ ДАННЫХ", bold=True, size=14, color=S.BLUE, border=False)
    merge(ws4, 2, 1, 2, 7, "Каждый показатель комплекта прослеживается до загруженного файла (лист/строка/страница PDF).", size=9, color=S.MUTED, border=False)
    r = 4
    headers = ["№", "Файл", "Тип документа", "Метод", "Объём", "Предупреждения", "Статистика"]
    for j, h in enumerate(headers, start=1):
        cell(ws4, r, j, h, bold=True, size=8.5, color=S.WHITE, bg=S.BLUE, align="center")
    r += 1
    method_labels = {"table": "Табличный разбор", "ai": "ИИ-разбор", "text": "Текст"}
    for i, src in enumerate(analysis.sources, start=1):
        stats = src.stats or {}
        stats_bits = []
        for key in ("pages", "items_count", "materials_count", "hidden_works_count", "stages_count", "total"):
            if key in stats and stats[key] not in (None, 0, "", []):
                stats_bits.append(f"{key}: {stats[key]}")
        vals = [i, src.filename, src.kind_label, method_labels.get(src.method, src.method), src.summary, "; ".join(src.warnings) or "—", "; ".join(stats_bits) or "—"]
        for j, v in enumerate(vals, start=1):
            cell(ws4, r, j, v, size=8.5, align="center" if j in (1, 4) else "left")
        row_height(ws4, r, max(24, 11.5 * ((max(len(src.summary), len("; ".join(src.warnings))) // 48) + 1) + 6))
        r += 1
    setup_print(ws4, landscape=True, print_area=f"A1:G{r - 1}", header_left="Источники данных", header_right=meta.name)

    # ---------------- Нормативная база ----------------
    ws5 = wb.create_sheet("Нормативная база")
    set_widths(ws5, {1: 5, 2: 64, 3: 58, 4: 48})
    merge(ws5, 1, 1, 1, 4, "НОРМАТИВНАЯ БАЗА (ПРОВЕРЕНА 24.12.2026)", bold=True, size=14, color=S.BLUE, border=False)
    merge(ws5, 2, 1, 2, 4, "Ссылки открываются из Excel. Перед подписанием актов сверьте действующие редакции на дату подписания.", size=8.8, color=S.MUTED, border=False)
    r = 4
    for j, h in enumerate(["№", "Документ", "Что регулирует / что взято в шаблоне", "Ссылка"], start=1):
        cell(ws5, r, j, h, bold=True, size=8.5, color=S.WHITE, bg=S.BLUE, align="center")
    r += 1
    for i, src in enumerate(SOURCES, start=1):
        cell(ws5, r, 1, i, size=9, align="center")
        cell(ws5, r, 2, src["title"], size=9)
        cell(ws5, r, 3, src["what"], size=9)
        c = cell(ws5, r, 4, src["url"], size=8.5, color="1F5FBF")
        try:
            c.hyperlink = src["url"]
        except Exception:  # noqa: BLE001
            pass
        row_height(ws5, r, max(30, 12 * max((len(src["title"]) // 60) + 1, (len(src["what"]) // 54) + 1) + 8))
        r += 1
    r += 1
    merge(ws5, r, 1, r, 4, "Примечания: ставка НДС 22% применяется с 01.01.2026 (ст. 164 НК РФ в ред. 425-ФЗ); в шаблоне ставка настраивается. Формы КС-2/КС-3 с 2013 года не обязательны по 402-ФЗ, но применяются как отраслевой стандарт, если предусмотрены договором.", size=8, color=S.MUTED, align="left", border=False)
    row_height(ws5, r, 30)
    setup_print(ws5, landscape=True, print_area=f"A1:D{r}", header_left="Нормативная база", header_right="Проверено 24.12.2026")

    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return path


def _short(value: str) -> str:
    text = (value or "").strip()
    return text.split(",")[0] if "," in text else text


def _size(value: int) -> str:
    if not value:
        return "—"
    if value < 1024:
        return f"{value} Б"
    if value < 1024 * 1024:
        return f"{value / 1024:.0f} КБ"
    return f"{value / 1024 / 1024:.1f} МБ"
