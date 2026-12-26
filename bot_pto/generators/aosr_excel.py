"""АОСР в Excel — по листу на каждый акт (для печати и редактирования)."""
from __future__ import annotations

import math
from pathlib import Path

from openpyxl import Workbook

from ..models import ProjectAnalysis
from ..normbase import AOSR_BASIS
from . import styles as S
from .aosr_content import AosrAct, act_points, build_aosr_acts
from .styles import cell, merge, row_height, set_widths, setup_print


def build_aosr_workbook(analysis: ProjectAnalysis, path: Path) -> Path:
    acts = build_aosr_acts(analysis)
    wb = Workbook()
    if not acts:
        ws = wb.active
        ws.title = "АОСР"
        merge(ws, 1, 1, 1, 6, "Скрытые работы не обнаружены", bold=True, size=14)
        merge(ws, 2, 1, 2, 6, "Проверьте перечень скрытых работ по проекту и добавьте проектные данные.", size=10)
        wb.save(path)
        return path
    first = True
    for act in acts:
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = f"АОСР №{act.number}"
        _fill_act(ws, analysis, act)
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return path


def _fill_act(ws, analysis: ProjectAnalysis, act: AosrAct) -> None:
    meta = analysis.meta
    set_widths(ws, {1: 24, 2: 24, 3: 18, 4: 14, 5: 28, 6: 22})
    r = 1
    merge(ws, r, 1, r, 6, AOSR_BASIS, size=7.2, color=S.MUTED, align="left", border=False)
    row_height(ws, r, 18)
    r += 1
    merge(ws, r, 1, r, 6, f"АКТ ОСВИДЕТЕЛЬСТВОВАНИЯ СКРЫТЫХ РАБОТ № {act.number}", bold=True, size=14, color=S.BLUE, align="center", border=False)
    row_height(ws, r, 26)
    r += 1
    merge(ws, r, 1, r, 6, f"от {act.date_long}   ·   {act.stage_name}", size=9.5, align="center", border=False)
    row_height(ws, r, 18)
    r += 2

    fields = [
        ("Объект капитального строительства", act.object_text),
        ("Застройщик (технический заказчик, лицо, ответственное за эксплуатацию, или региональный оператор)", act.customer),
        ("Лицо, осуществляющее строительство", act.contractor),
        ("Лицо, осуществляющее подготовку проектной документации", act.designer),
    ]
    for s in act.signers:
        label = s.role
        value = f"{s.organization}; {s.position}; {s.name}; {s.document}" if s.organization else f"{s.position}; {s.name}; {s.document}"
        fields.append((label, value))
    fields.append(("Произвели осмотр работ, выполненных", act.executor_org))

    for label, value in fields:
        merge(ws, r, 1, r, 2, label, bold=True, size=8, align="left", bg=S.BLUE_LIGHT)
        merge(ws, r, 3, r, 6, value, size=8.5, align="left")
        lines = max(math.ceil(len(label) / 34), math.ceil(len(value) / 80), 1)
        row_height(ws, r, max(20, 11 * lines + 9))
        r += 1
    r += 1

    for title, body in act_points(act):
        merge(ws, r, 1, r, 6, title, bold=True, size=9, color=S.BLUE, bg=S.BLUE_LIGHT, align="left")
        row_height(ws, r, 20)
        r += 1
        # каждая строка материалов — с новой строки
        merge(ws, r, 1, r, 6, body, size=9, align="left_top")
        lines = sum(max(1, math.ceil(len(line) / 95)) for line in body.split("\n"))
        row_height(ws, r, max(22, 12.5 * lines + 8))
        r += 1
    r += 1

    merge(ws, r, 1, r, 6, f"Акт составлен в {act.copies} экземплярах (по числу подписантов).", size=9, align="left", border=False)
    r += 1
    merge(ws, r, 1, r, 6, "Приложения:", bold=True, size=9, align="left", border=False)
    r += 1
    for i, appendix in enumerate(act.appendices, start=1):
        merge(ws, r, 1, r, 6, f"{i}. {appendix}", size=8.5, align="left", border=False)
        r += 1
    r += 1

    header = ["Представитель", "Должность", "ФИО", "Подпись", "Документ-основание", "Организация"]
    for j, h in enumerate(header, start=1):
        cell(ws, r, j, h, bold=True, size=8, color=S.WHITE, bg=S.BLUE, align="center")
    row_height(ws, r, 24)
    r += 1
    for s in act.signers:
        vals = [s.role, s.position, s.name, "____________", s.document, s.organization]
        for j, v in enumerate(vals, start=1):
            cell(ws, r, j, v, size=8, align="center" if j == 4 else "left")
        lines = max(2, math.ceil(len(s.role) / 22), math.ceil(len(s.document) / 28), math.ceil(len(s.organization) / 20))
        row_height(ws, r, max(26, 10 * lines + 8))
        r += 1
    r += 1
    merge(ws, r, 1, r, 6, act.notes, size=7.5, color=S.ACCENT, align="left", border=False)
    r += 1
    merge(
        ws, r, 1, r, 6,
        "Черновик ПТО-Агента. Перед подписанием проверьте состав работ, материалы и документы о качестве, даты, "
        "нормативные ссылки и полномочия подписантов (ч. 4–6 ст. 53 ГрК РФ).",
        size=7.5, color=S.MUTED, align="left", border=False,
    )

    setup_print(
        ws, landscape=False, fit_height=1, print_area=f"A1:F{r}",
        header_left=f"АОСР № {act.number} от {act.date} · {meta.name}",
        header_right="Приказ Минстроя России № 344/пр, прил. № 3",
    )
