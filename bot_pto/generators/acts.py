"""Акты КС-2 и справки КС-3 по этапам (формы постановления Госкомстата № 100)."""
from __future__ import annotations

import math
from pathlib import Path

from openpyxl import Workbook

from ..models import ProjectAnalysis, ProjectMeta, StageInfo
from ..normbase import FORM_KS2_BASIS, FORM_KS3_BASIS, OKUD_KS2, OKUD_KS3
from ..textutil import format_money, format_qty
from . import styles as S
from .styles import cell, merge, row_height, set_widths, setup_print


def _short(value: str) -> str:
    text = (value or "").strip()
    return text.split(",")[0] if "," in text else text


def _signer(meta: ProjectMeta, key: str, default_pos: str = "____________________", default_name: str = "____________________"):
    s = meta.signatories.get(key) if isinstance(meta.signatories, dict) else None
    if isinstance(s, dict):
        from ..models import Signatory

        s = Signatory(**s)
    if s is None:
        return default_pos, default_name
    return s.position or default_pos, s.name or default_name


def _common_header(ws, analysis: ProjectAnalysis, last_col: int, form_title: str, basis: str, okud: str, wide_values: bool = False) -> None:
    meta = analysis.meta
    merge(ws, 1, 1, 1, max(1, last_col - 3), "", border=False)
    merge(ws, 1, last_col - 2, 1, last_col, form_title, bold=True, size=8.5, align="center", border=False)
    merge(ws, 2, last_col - 2, 2, last_col, "Утверждена постановлением Госкомстата России от 11.11.1999 № 100", size=7.5, align="center", border=False)
    merge(ws, 3, last_col - 2, 3, last_col - 1, "Форма по ОКУД", size=7.5, align="right", border=False)
    cell(ws, 3, last_col, okud, size=8, bold=True, align="center")

    # шапка: A:B — название поля, C:... — значение, последние 2 колонки — код
    rows = [
        ("Инвестор", meta.investor or meta.customer or "—", "по ОКПО", "—"),
        ("Заказчик (Генподрядчик)", meta.customer or "—", "по ОКПО", "—"),
        ("Подрядчик (Субподрядчик)", meta.contractor or "—", "по ОКПО", "—"),
        ("Стройка", f"{meta.name}, {meta.object_address}" if meta.object_address else meta.name, "", ""),
        ("Объект", meta.name, "Вид деятельности по ОКДП", "—"),
        ("Договор подряда (контракт)", f"номер {meta.contract_number or '—'}   от {meta.contract_date or '—'}", "Вид операции", "—"),
    ]
    r = 4
    val_end = last_col if wide_values else last_col - 2
    chars_per_line = 110 if wide_values else 72
    for label, value, code_label, code_val in rows:
        merge(ws, r, 1, r, 2, label, bold=True, size=8, align="left", bg=S.BLUE_LIGHT)
        if val_end >= 3:
            merge(ws, r, 3, r, val_end, value, size=8, align="left")
        if not wide_values:
            if code_label:
                merge(ws, r, last_col - 1, r, last_col - 1, code_label, size=7.2, align="left")
                cell(ws, r, last_col, code_val, size=8, align="center")
            else:
                merge(ws, r, last_col - 1, r, last_col, "", size=8)
        lines = max(1, math.ceil(len(str(value)) / chars_per_line))
        row_height(ws, r, max(17, 11.5 * lines + 7))
        r += 1


def _doc_number_block(ws, analysis: ProjectAnalysis, stage: StageInfo, last_col: int, with_contract_value: bool) -> None:
    meta = analysis.meta
    # строка 11 — подписи, строка 12 — значения
    merge(ws, 11, 1, 11, 2, "Номер документа", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    cell(ws, 11, 3, "Дата составления", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    if with_contract_value:
        merge(ws, 11, 4, 11, 6, "Отчётный период", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
        merge(ws, 11, 7, 11, 8, "Сметная (договорная) стоимость в соответствии с договором подряда, руб.", bold=True, size=7.2, align="center", bg=S.BLUE_LIGHT)
    else:
        merge(ws, 11, 4, 11, 6, "Отчётный период", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    merge(ws, 12, 1, 12, 2, stage.act_number, bold=True, size=11, align="center")
    cell(ws, 12, 3, stage.act_date or "—", size=9.5, align="center")
    if with_contract_value:
        merge(ws, 12, 4, 12, 5, f"с {stage.period_start or '—'}", size=8.5, align="center")
        cell(ws, 12, 6, f"по {stage.period_end or '—'}", size=7.6, align="center")
        merge(ws, 12, 7, 12, 8, analysis.total_with_vat if meta.vat_included else analysis.total_no_vat, bold=True, size=9, align="right", number_format=S.MONEY_FMT)
    else:
        merge(ws, 12, 4, 12, 5, f"с {stage.period_start or '—'}", size=8.5, align="center")
        merge(ws, 12, 6, 12, 6, f"по {stage.period_end or '—'}", size=8.5, align="center")
    row_height(ws, 11, 26)
    row_height(ws, 12, 22)


# ============================== КС-2 ==============================


def build_ks2_workbook(analysis: ProjectAnalysis, path: Path) -> Path:
    wb = Workbook()
    first = True
    for stage in analysis.stages:
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = f"КС-2 №{stage.act_number}"
        _fill_ks2(ws, analysis, stage)
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return path


def _fill_ks2(ws, analysis: ProjectAnalysis, stage: StageInfo) -> None:
    meta = analysis.meta
    set_widths(ws, {1: 6.5, 2: 8.5, 3: 52, 4: 17, 5: 10, 6: 9.5, 7: 12.5, 8: 15})
    _common_header(ws, analysis, 8, "Унифицированная форма № КС-2", FORM_KS2_BASIS, OKUD_KS2)
    _doc_number_block(ws, analysis, stage, 8, True)
    merge(ws, 13, 1, 13, 8, "АКТ О ПРИЁМКЕ ВЫПОЛНЕННЫХ РАБОТ", bold=True, size=14, align="center", border=False)
    row_height(ws, 13, 25)
    merge(ws, 14, 1, 14, 8, f"Вид работ (этап): {stage.name}", size=9, align="left", border=False)
    row_height(ws, 14, 16)
    row_height(ws, 15, 4)

    h1, h2, h3 = 16, 17, 18
    merge(ws, h1, 1, h2, 1, "Номер по порядку", bold=True, size=7.2, align="center", bg=S.BLUE_LIGHT)
    merge(ws, h1, 2, h2, 2, "Позиция по смете", bold=True, size=7.2, align="center", bg=S.BLUE_LIGHT)
    merge(ws, h1, 3, h2, 3, "Наименование работ", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    merge(ws, h1, 4, h2, 4, "Номер единичной расценки", bold=True, size=7.2, align="center", bg=S.BLUE_LIGHT)
    merge(ws, h1, 5, h2, 5, "Единица измерения", bold=True, size=7.2, align="center", bg=S.BLUE_LIGHT)
    merge(ws, h1, 6, h1, 8, "Выполнено работ", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    cell(ws, h2, 6, "количество", bold=True, size=7.5, align="center", bg=S.BLUE_LIGHT)
    cell(ws, h2, 7, "цена за единицу, руб.", bold=True, size=7.5, align="center", bg=S.BLUE_LIGHT)
    cell(ws, h2, 8, "стоимость, руб.", bold=True, size=7.5, align="center", bg=S.BLUE_LIGHT)
    for j in range(1, 9):
        cell(ws, h3, j, j, bold=True, size=7.5, align="center", bg=S.BLUE_LIGHT)
    row_height(ws, h1, 18)
    row_height(ws, h2, 20)
    row_height(ws, h3, 14)

    r = h3 + 1
    start = r
    for wi in stage.items:
        vals = [wi.pos_act, wi.pos_smeta, wi.name, wi.code or "—", wi.unit, wi.qty, wi.unit_price, None]
        for j, v in enumerate(vals, start=1):
            c = cell(
                ws, r, j, v, size=8.5,
                align="center" if j in (1, 2, 4, 5) else "right" if j in (6, 7, 8) else "left",
                bg=S.AMBER if wi.flags and j in (2, 3) else None,
            )
            if j == 6:
                c.number_format = S.QTY_FMT
            if j in (7, 8):
                c.number_format = S.MONEY_FMT
            if j == 8:
                c.value = f"=ROUND(F{r}*G{r},2)"
        lines = max(1, math.ceil(len(wi.name) / 58), math.ceil(len(wi.code or "") / 18))
        row_height(ws, r, max(21, 11.5 * lines + 9))
        r += 1
    end = r - 1

    # итоги
    total_row = r
    merge(ws, r, 1, r, 7, "Итого по акту (без НДС)", bold=True, size=9.5, align="right", bg=S.BLUE_LIGHT)
    cell(ws, r, 8, f"=ROUND(SUM(H{start}:H{end}),2)", bold=True, size=10, align="right", bg=S.BLUE_LIGHT, number_format=S.MONEY_FMT)
    row_height(ws, r, 21)
    r += 1
    if meta.vat_included and meta.vat_rate > 0:
        vat_row = r
        merge(ws, r, 1, r, 7, f"Сумма НДС {meta.vat_rate:g}% (справочно)", size=9, align="right")
        cell(ws, r, 8, f"=ROUND(H{total_row}*{meta.vat_rate}/100,2)", size=9.5, align="right", number_format=S.MONEY_FMT)
        row_height(ws, r, 19)
        r += 1
        merge(ws, r, 1, r, 7, "Всего по акту с НДС", bold=True, size=9.5, align="right", bg="D9E2EC")
        cell(ws, r, 8, f"=ROUND(H{total_row}+H{vat_row},2)", bold=True, size=10, align="right", bg="D9E2EC", number_format=S.MONEY_FMT)
        row_height(ws, r, 21)
        r += 1
    else:
        merge(ws, r, 1, r, 8, "НДС не облагается", size=8.5, align="left")
        r += 1

    r += 1
    pos1, name1 = _signer(meta, "builder")
    pos2, name2 = _signer(meta, "customer_control")
    pos3, name3 = _signer(meta, "builder_control")
    merge(ws, r, 1, r, 8, "Сдал (Подрядчик)", bold=True, size=8.5, align="left", border=False)
    r += 1
    merge(ws, r, 1, r, 8, f"{pos1}    ______________    / {name1} /    М.П.", size=9, align="left", border=False)
    r += 1
    merge(ws, r, 1, r, 8, "Принял (Заказчик)", bold=True, size=8.5, align="left", border=False)
    r += 1
    merge(ws, r, 1, r, 8, f"{pos2}    ______________    / {name2} /    М.П.", size=9, align="left", border=False)
    r += 1
    merge(ws, r, 1, r, 8, f"Строительный контроль: {pos3}    ______________    / {name3} /", size=8.5, align="left", border=False)
    r += 2
    merge(
        ws, r, 1, r, 8,
        "Форма КС-2 (ОКУД 0322005). Сумма НДС выделена справочно; итоговая стоимость по договору — в шапке акта. "
        "Проверьте объёмы, цены, реквизиты и подписантов перед подписанием.",
        size=7.3, color=S.MUTED, align="left", border=False,
    )
    ws.freeze_panes = "A19"
    setup_print(
        ws, landscape=True, fit_height=1, print_area=f"A1:H{r}",
        header_left=f"КС-2 № {stage.act_number} от {stage.act_date} · {meta.name}",
        header_right=f"Договор № {meta.contract_number or '—'}",
    )


# ============================== КС-3 ==============================


def _stage_year(stage: StageInfo) -> int:
    raw = stage.period_end or stage.period_start or stage.act_date
    parts = (raw or "").split(".")
    if len(parts) == 3 and parts[2].isdigit():
        return int(parts[2])
    if len(raw or "") == 4 and raw.isdigit():
        return int(raw)
    from datetime import date

    return date.today().year


def build_ks3_workbook(analysis: ProjectAnalysis, path: Path) -> Path:
    wb = Workbook()
    first = True
    for stage in analysis.stages:
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = f"КС-3 №{stage.act_number}"
        _fill_ks3(ws, analysis, stage)
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return path


def _fill_ks3(ws, analysis: ProjectAnalysis, stage: StageInfo) -> None:
    meta = analysis.meta
    set_widths(ws, {1: 5, 2: 58, 3: 10, 4: 17, 5: 17, 6: 19})
    _common_header(ws, analysis, 6, "Унифицированная форма № КС-3", FORM_KS3_BASIS, OKUD_KS3, wide_values=True)
    _doc_number_block(ws, analysis, stage, 6, False)
    merge(ws, 13, 1, 13, 6, "СПРАВКА О СТОИМОСТИ ВЫПОЛНЕННЫХ РАБОТ И ЗАТРАТ", bold=True, size=14, align="center", border=False)
    row_height(ws, 13, 25)
    merge(ws, 14, 1, 14, 6, f"Этап: {stage.name}", size=9, align="left", border=False)
    row_height(ws, 14, 16)
    row_height(ws, 15, 4)

    h1, h2, h3 = 16, 17, 18
    merge(ws, h1, 1, h2, 1, "Номер по порядку", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    merge(ws, h1, 2, h2, 2, "Наименование пусковых комплексов, этапов, объектов, видов выполненных работ, оборудования, затрат", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    merge(ws, h1, 3, h2, 3, "Код", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    merge(ws, h1, 4, h1, 6, "Стоимость выполненных работ и затрат, руб.", bold=True, size=7.8, align="center", bg=S.BLUE_LIGHT)
    cell(ws, h2, 4, "с начала проведения работ", bold=True, size=7.5, align="center", bg=S.BLUE_LIGHT)
    cell(ws, h2, 5, "с начала года", bold=True, size=7.5, align="center", bg=S.BLUE_LIGHT)
    cell(ws, h2, 6, "в том числе за отчётный период", bold=True, size=7.5, align="center", bg=S.BLUE_LIGHT)
    for j in range(1, 7):
        cell(ws, h3, j, j, bold=True, size=7.5, align="center", bg=S.BLUE_LIGHT)
    row_height(ws, h1, 18)
    row_height(ws, h2, 24)
    row_height(ws, h3, 14)

    rate = meta.vat_rate if meta.vat_included else 0.0
    prev = [s for s in analysis.stages if s.index <= stage.index]
    year = _stage_year(stage)
    cumulative = round(sum(s.total for s in prev), 2)
    same_year = round(sum(s.total for s in prev if _stage_year(s) == year), 2)
    current = stage.total
    cum_vat = round(cumulative * rate / 100, 2)
    year_vat = round(same_year * rate / 100, 2)
    cur_vat = round(current * rate / 100, 2)

    r = h3 + 1
    # Всего работ и затрат
    cell(ws, r, 1, "—", size=9, align="center")
    cell(ws, r, 2, "Всего работ и затрат, включаемых в стоимость работ", bold=True, size=9.5, align="left", bg=S.BLUE_LIGHT)
    cell(ws, r, 3, "—", size=9, align="center", bg=S.BLUE_LIGHT)
    for j, v in ((4, cumulative), (5, same_year), (6, current)):
        cell(ws, r, j, v, bold=True, size=9.5, align="right", bg=S.BLUE_LIGHT, number_format=S.MONEY_FMT)
    row_height(ws, r, 22)
    r += 1
    merge(ws, r, 2, r, 6, "в том числе:", size=8.5, bold=True, align="left")
    r += 1
    cell(ws, r, 1, 1, size=9, align="center")
    cell(ws, r, 2, stage.name, size=9.5, align="left")
    cell(ws, r, 3, "—", size=9, align="center")
    for j, v in ((4, cumulative), (5, same_year), (6, current)):
        cell(ws, r, j, v, size=9.5, align="right", number_format=S.MONEY_FMT)
    r += 1
    # Итого
    merge(ws, r, 1, r, 3, "Итого", bold=True, size=9.5, align="right")
    for j, v in ((4, cumulative), (5, same_year), (6, current)):
        cell(ws, r, j, v, bold=True, size=9.5, align="right", number_format=S.MONEY_FMT)
    row_height(ws, r, 20)
    r += 1
    if rate > 0:
        merge(ws, r, 1, r, 3, f"Сумма НДС {rate:g}%", size=9.5, align="right")
        for j, v in ((4, cum_vat), (5, year_vat), (6, cur_vat)):
            cell(ws, r, j, v, size=9.5, align="right", number_format=S.MONEY_FMT)
        row_height(ws, r, 20)
        r += 1
        merge(ws, r, 1, r, 3, "Всего с учётом НДС", bold=True, size=10, align="right", bg="D9E2EC")
        for j, v in ((4, round(cumulative + cum_vat, 2)), (5, round(same_year + year_vat, 2)), (6, round(current + cur_vat, 2))):
            cell(ws, r, j, v, bold=True, size=10, align="right", bg="D9E2EC", number_format=S.MONEY_FMT)
        row_height(ws, r, 22)
        r += 1
    else:
        merge(ws, r, 1, r, 6, "НДС не облагается", size=8.5, align="left")
        r += 1

    r += 1
    merge(
        ws, r, 1, r, 6,
        f"Графы 4 и 5 — нарастающим итогом (с начала работ / с начала {year} года), включая отчётный период. "
        "Графа 6 равна итогу акта КС-2 за отчётный период без НДС.",
        size=8, color=S.MUTED, align="left", border=False,
    )
    r += 2
    pos1, name1 = _signer(meta, "customer_control")
    pos2, name2 = _signer(meta, "builder")
    merge(ws, r, 1, r, 6, "Заказчик (Генподрядчик)", bold=True, size=8.5, align="left", border=False)
    r += 1
    merge(ws, r, 1, r, 6, f"{pos1}    ______________    / {name1} /    М.П.", size=9, align="left", border=False)
    r += 1
    merge(ws, r, 1, r, 6, "Подрядчик (Субподрядчик)", bold=True, size=8.5, align="left", border=False)
    r += 1
    merge(ws, r, 1, r, 6, f"{pos2}    ______________    / {name2} /    М.П.", size=9, align="left", border=False)
    r += 2
    merge(
        ws, r, 1, r, 6,
        "Форма КС-3 (ОКУД 0322001). Проверьте нарастающие итоги по ранее подписанным справкам и даты отчётного периода.",
        size=7.3, color=S.MUTED, align="left", border=False,
    )
    setup_print(
        ws, landscape=True, fit_height=1, print_area=f"A1:F{r}",
        header_left=f"КС-3 № {stage.act_number} от {stage.act_date} · {meta.name}",
        header_right=f"Договор № {meta.contract_number or '—'}",
    )
