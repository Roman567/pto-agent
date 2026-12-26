"""Ведомость объёмов работ — Excel."""
from __future__ import annotations

import math
from pathlib import Path

from openpyxl import Workbook

from ..models import ProjectAnalysis, money
from ..textutil import format_money, format_qty
from . import styles as S
from .styles import cell, merge, row_height, set_widths, setup_print


def build_vor_workbook(analysis: ProjectAnalysis, path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ведомость объёмов работ"
    meta = analysis.meta
    set_widths(ws, {1: 5, 2: 24, 3: 54, 4: 8.5, 5: 10, 6: 13, 7: 15, 8: 9, 9: 13, 10: 36})

    merge(ws, 1, 1, 1, 10, "ВЕДОМОСТЬ ОБЪЁМОВ РАБОТ", bold=True, size=16, color=S.BLUE, border=False)
    row_height(ws, 1, 26)
    merge(ws, 2, 1, 2, 10, f"по объекту: {meta.name}", bold=True, size=11, border=False)
    merge(ws, 3, 1, 3, 10, f"Адрес: {meta.object_address}", size=9, color=S.MUTED, border=False)
    contract = f"Договор подряда № {meta.contract_number or '—'} от {meta.contract_date or '—'}"
    merge(ws, 4, 1, 4, 10, f"{contract}   ·   Заказчик: {_short(meta.customer)}   ·   Подрядчик: {_short(meta.contractor)}", size=9, color=S.MUTED, border=False)
    merge(ws, 5, 1, 5, 10, "Основание: локальный сметный расчёт, ведомость объёмов работ, проектная документация. Цены — по смете; объёмы сверены с ведомостью объёмов работ.", size=8.5, color=S.MUTED, border=False)
    merge(ws, 6, 1, 6, 10, "Черновик ПТО-Агента. Позиции с пометкой в колонке «Проверка» требуют решения инженера ПТО.", size=8.5, color=S.ACCENT, border=False)

    header_row = 8
    headers = [
        "№ п/п", "Раздел", "Наименование работ", "Ед. изм.", "Кол-во", "Цена за ед., руб.",
        "Сумма, руб.", "Этап", "Скрытая работа", "Проверка / примечание",
    ]
    for j, h in enumerate(headers, start=1):
        cell(ws, header_row, j, h, bold=True, size=9, color=S.WHITE, bg=S.BLUE, align="center")
    row_height(ws, header_row, 32)

    r = header_row + 1
    stage_subtotal_rows: list[str] = []
    first_item_row = r
    for stage in analysis.stages:
        merge(
            ws, r, 1, r, 10,
            f"{stage.name}   ·   {stage.period_start} — {stage.period_end}   ·   акт КС-2 № {stage.act_number} от {stage.act_date}",
            bold=True, size=10, color=S.BLUE, bg=S.BLUE_LIGHT, align="left",
        )
        row_height(ws, r, 22)
        r += 1
        start = r
        for wi in stage.items:
            bg = S.AMBER if wi.flags else None
            hidden = f"АОСР № {_act_no(analysis, wi)}" if wi.is_hidden else "—"
            note = "; ".join(wi.flags) if wi.flags else "—"
            vals = [
                wi.pos_act, wi.section, wi.name, wi.unit, wi.qty, wi.unit_price, None, f"Этап {wi.stage}", hidden, note,
            ]
            for j, v in enumerate(vals, start=1):
                c = cell(ws, r, j, v, size=9, bg=bg, align="center" if j in (1, 4, 5) else ("right" if j in (6, 7) else "left"))
                if j == 5:
                    c.number_format = S.QTY_FMT
                if j in (6, 7):
                    c.number_format = S.MONEY_FMT
                if j == 7:
                    c.value = f"=ROUND(E{r}*F{r},2)"
                if j == 10 and wi.flags:
                    c.font = S.font(size=8.5, color=S.ACCENT)
            lines = max(
                1,
                math.ceil(len(wi.name) / 54),
                math.ceil(len(wi.section) / 22),
                math.ceil(len(note) / 34),
            )
            row_height(ws, r, max(22, 11.5 * lines + 8))
            r += 1
        end = r - 1
        merge(ws, r, 1, r, 6, f"Итого по этапу {stage.index}", bold=True, size=9.5, bg=S.BLUE_LIGHT, align="right")
        c = cell(ws, r, 7, f"=ROUND(SUM(G{start}:G{end}),2)", bold=True, size=9.5, bg=S.BLUE_LIGHT, align="right", number_format=S.MONEY_FMT)
        merge(ws, r, 8, r, 10, f"позиций: {len(stage.items)}", size=9, bg=S.BLUE_LIGHT, align="left")
        stage_subtotal_rows.append(f"G{r}")
        r += 1

    total_no_vat = analysis.total_no_vat
    merge(ws, r, 1, r, 6, "ИТОГО по ведомости (без НДС)", bold=True, size=10, bg="D9E2EC", align="right")
    cell(ws, r, 7, f"=ROUND(SUM({','.join(stage_subtotal_rows)}),2)", bold=True, size=10, bg="D9E2EC", align="right", number_format=S.MONEY_FMT)
    merge(ws, r, 8, r, 10, f"позиций: {len(analysis.items)}", bold=True, size=9, bg="D9E2EC", align="left")
    total_row = r
    r += 1
    if meta.vat_included and meta.vat_rate > 0:
        merge(ws, r, 1, r, 6, f"НДС {meta.vat_rate:g}%", bold=False, size=9.5, align="right")
        cell(ws, r, 7, f"=ROUND(G{total_row}*{meta.vat_rate}/100,2)", size=9.5, align="right", number_format=S.MONEY_FMT)
        r += 1
        merge(ws, r, 1, r, 6, "ВСЕГО с НДС", bold=True, size=10, bg="D9E2EC", align="right")
        cell(ws, r, 7, f"=ROUND(G{total_row}+G{total_row + 1},2)", bold=True, size=10, bg="D9E2EC", align="right", number_format=S.MONEY_FMT)
        r += 1

    r += 1
    merge(ws, r, 1, r, 10, "Проверено: суммы без НДС и НДС рассчитаны по формулам. При изменении объёмов/цен в колонках E–F суммы пересчитаются автоматически.", size=8, color=S.MUTED, border=False)
    ws.freeze_panes = f"A{header_row + 1}"
    setup_print(
        ws, landscape=True, print_area=f"A1:J{r}", title_rows=f"{header_row}:{header_row}",
        header_left=f"Ведомость объёмов работ · {meta.name}", header_right=f"Договор № {meta.contract_number or '—'}",
    )

    _build_summary_sheet(wb, analysis)
    if analysis.materials:
        _build_materials_sheet(wb, analysis)
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return path


def _short(value: str) -> str:
    text = (value or "").strip()
    return text.split(",")[0] if "," in text else text


def _act_no(analysis: ProjectAnalysis, wi):
    for hw in analysis.hidden_works:
        if hw.item_uid == wi.uid:
            return hw.act_number
    return "—"


def _build_summary_sheet(wb: Workbook, analysis: ProjectAnalysis) -> None:
    ws = wb.create_sheet("Сводка")
    set_widths(ws, {1: 6, 2: 46, 3: 22, 4: 11, 5: 16, 6: 14, 7: 16})
    merge(ws, 1, 1, 1, 7, "СВОДКА ПО ВЕДОМОСТИ ОБЪЁМОВ РАБОТ", bold=True, size=14, color=S.BLUE, border=False)
    merge(ws, 2, 1, 2, 7, f"{analysis.meta.name} · {analysis.meta.object_address}", size=9, color=S.MUTED, border=False)
    r = 4
    merge(ws, r, 1, r, 7, "По этапам", bold=True, size=11, color=S.BLUE, bg=S.BLUE_LIGHT, align="left")
    r += 1
    for j, h in enumerate(["№", "Этап", "Период", "Позиций", "Сумма без НДС, руб.", f"НДС {analysis.meta.vat_rate:g}%", "Всего с НДС, руб."], start=1):
        cell(ws, r, j, h, bold=True, size=9, color=S.WHITE, bg=S.BLUE, align="center")
    r += 1
    for stage in analysis.stages:
        vals = [stage.index, stage.name, f"{stage.period_start} — {stage.period_end}", len(stage.items), stage.total]
        for j, v in enumerate(vals, start=1):
            c = cell(ws, r, j, v, size=9.5, align="left" if j == 2 else "center" if j in (1, 3, 4) else "right")
            if j == 5:
                c.number_format = S.MONEY_FMT
        vat = money(stage.total * analysis.meta.vat_rate / 100) if analysis.meta.vat_included else 0.0
        cell(ws, r, 6, vat, size=9.5, align="right", number_format=S.MONEY_FMT)
        cell(ws, r, 7, money(stage.total + vat), size=9.5, align="right", number_format=S.MONEY_FMT, bold=True)
        r += 1
    cell(ws, r, 1, "", bg="D9E2EC")
    merge(ws, r, 2, r, 2, "ИТОГО", bold=True, size=10, bg="D9E2EC", align="left")
    cell(ws, r, 3, "", bg="D9E2EC")
    cell(ws, r, 4, len(analysis.items), bold=True, size=9.5, bg="D9E2EC", align="center")
    for j, val in ((5, analysis.total_no_vat), (6, analysis.vat_amount), (7, analysis.total_with_vat)):
        cell(ws, r, j, val, bold=True, size=10, bg="D9E2EC", align="right", number_format=S.MONEY_FMT)
    r += 2

    merge(ws, r, 1, r, 7, "По разделам", bold=True, size=11, color=S.BLUE, bg=S.BLUE_LIGHT, align="left")
    r += 1
    for j, h in enumerate(["№", "Раздел", "Этап", "Позиций", "Сумма без НДС, руб.", "Доля, %", ""], start=1):
        cell(ws, r, j, h, bold=True, size=9, color=S.WHITE, bg=S.BLUE, align="center")
    r += 1
    sections: list[tuple[str, str, list]] = []
    for wi in analysis.items:
        key = (wi.section, wi.stage_name)
        found = next((s for s in sections if s[0] == key[0] and s[1] == key[1]), None)
        if found:
            found[2].append(wi)
        else:
            sections.append((key[0], key[1], [wi]))
    for idx, (sec, stage_name, sec_items) in enumerate(sections, start=1):
        total = money(sum(i.total for i in sec_items))
        share = (total / analysis.total_no_vat * 100) if analysis.total_no_vat else 0
        vals = [idx, sec, stage_name, len(sec_items), total, round(share, 1)]
        for j, v in enumerate(vals, start=1):
            c = cell(ws, r, j, v, size=9.5, align="left" if j == 2 else "center" if j in (1, 4) else "right")
            if j == 5:
                c.number_format = S.MONEY_FMT
            if j == 6:
                c.number_format = "0.0"
        r += 1
    merge(ws, r, 1, r, 7, "Суммы по разделам и этапам рассчитаны по позициям сметы; расхождения с ведомостью объёмов работ отмечены в листе «Проверка» сводного файла.", size=8, color=S.MUTED, border=False)
    setup_print(ws, landscape=True, print_area=f"A1:G{r}", header_left="Ведомость объёмов работ · сводка", header_right=analysis.meta.name)


def _build_materials_sheet(wb: Workbook, analysis: ProjectAnalysis) -> None:
    ws = wb.create_sheet("Материалы")
    set_widths(ws, {1: 5, 2: 42, 3: 9, 4: 10, 5: 34, 6: 46, 7: 34})
    merge(ws, 1, 1, 1, 7, "ВЕДОМОСТЬ МАТЕРИАЛОВ (по данным проекта и спецификации)", bold=True, size=13, color=S.BLUE, border=False)
    merge(ws, 2, 1, 2, 7, f"{analysis.meta.name} · используется для входного контроля и АОСР", size=9, color=S.MUTED, border=False)
    r = 4
    headers = ["№", "Наименование материала", "Ед. изм.", "Кол-во", "Документ качества", "Применение (вид работ)", "Источник"]
    for j, h in enumerate(headers, start=1):
        cell(ws, r, j, h, bold=True, size=9, color=S.WHITE, bg=S.BLUE, align="center")
    row_height(ws, r, 28)
    r += 1
    for i, m in enumerate(analysis.materials, start=1):
        vals = [i, m.name, m.unit, m.qty, m.quality_doc, m.application, m.source]
        for j, v in enumerate(vals, start=1):
            c = cell(ws, r, j, v, size=9, align="center" if j in (1, 3, 4) else "left")
            if j == 4:
                c.number_format = S.QTY_FMT
            if j == 7:
                c.font = S.font(size=8, color=S.MUTED)
        row_height(ws, r, max(20, 12.5 * ((max(len(m.name), len(m.quality_doc), len(m.application)) // 42) + 1)))
        r += 1
    merge(ws, r + 1, 1, r + 1, 7, "Проверьте актуальность паспортов и сертификатов на дату входного контроля (СП 543.1325800.2024).", size=8.5, color=S.ACCENT, border=False)
    ws.freeze_panes = f"A5"
    setup_print(ws, landscape=True, print_area=f"A1:G{r + 1}", title_rows="4:4", header_left="Ведомость объёмов работ · материалы", header_right=analysis.meta.name)
