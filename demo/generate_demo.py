#!/usr/bin/env python3
"""Генерирует учебные входные документы демо-проекта в demo/input.

Запуск: python demo/generate_demo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from demo import demo_spec as S

OUT = ROOT / "demo" / "input"
FONT = "Arial"

INK = "1F2933"
BLUE = "1F3A5F"
LIGHT = "EDF1F5"
ACCENT = "C8552B"
THIN = Side(style="thin", color="9AA5B1")
MED = Side(style="medium", color="1F3A5F")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

MONEY_FMT = '#,##0.00'
QTY_FMT = '#,##0.##'


def _style_cell(cell, bold=False, size=10, color=INK, fill=None, align="left", wrap=False, border=True):
    cell.font = Font(name=FONT, bold=bold, size=size, color=color)
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    if fill:
        cell.fill = PatternFill("solid", fgColor=fill)
    if border:
        cell.border = BORDER


def _title_rows(ws, ncols, title, subtitle, meta_rows):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c = ws.cell(1, 1, title)
    _style_cell(c, bold=True, size=14, color=BLUE, align="center", border=False)
    ws.row_dimensions[1].height = 26
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
    c = ws.cell(2, 1, subtitle)
    _style_cell(c, bold=True, size=11, align="center", border=False)
    ws.row_dimensions[2].height = 20
    r = 3
    for line in meta_rows:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        c = ws.cell(r, 1, line)
        _style_cell(c, size=9, color="52606D", border=False)
        r += 1
    return r + 1


def build_estimate(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Смета"
    widths = [6, 20, 62, 10, 10, 14, 16]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    row = _title_rows(
        ws,
        7,
        "СМЕТА (локальный сметный расчёт) в текущих ценах",
        f"на капитальный ремонт: {S.PROJECT['name']}",
        [
            f"Объект: {S.PROJECT['object_address']}",
            f"Заказчик: {S.PROJECT['customer']}",
            f"Подрядчик: {S.PROJECT['contractor']}",
            f"Основание: рабочая документация шифр {S.PROJECT['project_cipher']}   |   Договор: № {S.PROJECT['contract_number']} от {S.PROJECT['contract_date']}",
            f"Ставка НДС: {S.PROJECT['vat_rate']:.0f}%   |   Учебный демо-проект (данные вымышлены)",
        ],
    )
    headers = ["№ п/п", "Шифр, расценка", "Наименование работ", "Ед. изм.", "Кол-во", "Цена за ед., руб.", "Сумма, руб."]
    header_row = row
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row, j, h)
        _style_cell(c, bold=True, size=9, color="FFFFFF", fill=BLUE, align="center", wrap=True)
    ws.row_dimensions[row].height = 32
    row += 1
    pos = 0
    subtotal_rows = []
    for sec in S.ESTIMATE_SECTIONS:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=7)
        c = ws.cell(row, 1, f"Раздел {S.ESTIMATE_SECTIONS.index(sec) + 1}. {sec['name']}")
        _style_cell(c, bold=True, size=10, fill=LIGHT)
        row += 1
        start = row
        for code, name, unit, qty, price in sec["items"]:
            pos += 1
            vals = [pos, code, name, unit.replace("м2", "м²").replace("м3", "м³"), qty, price, round(qty * price, 2)]
            for j, v in enumerate(vals, start=1):
                c = ws.cell(row, j, v)
                _style_cell(c, size=9.5, align="center" if j in (1, 4, 5) else "left", wrap=(j == 3))
                if j == 5:
                    c.number_format = QTY_FMT
                if j in (6, 7):
                    c.number_format = MONEY_FMT
                    c.alignment = Alignment(horizontal="right", vertical="center")
            row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        c = ws.cell(row, 1, f"Итого по разделу {S.ESTIMATE_SECTIONS.index(sec) + 1}")
        _style_cell(c, bold=True, size=9.5, align="right", fill=LIGHT)
        total = round(sum(round(q * p, 2) for _, _, _, q, p in sec["items"]), 2)
        c = ws.cell(row, 7, total)
        _style_cell(c, bold=True, size=9.5, align="right", fill=LIGHT)
        c.number_format = MONEY_FMT
        subtotal_rows.append(row)
        row += 1
    # итоги
    t = S.totals()
    rows = [
        ("Итого по смете", t["no_vat"]),
        (f"НДС {S.PROJECT['vat_rate']:.0f}%", t["vat"]),
        ("Всего с НДС", t["with_vat"]),
    ]
    for label, amount in rows:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        c = ws.cell(row, 1, label)
        _style_cell(c, bold=True, size=10, align="right", fill="D9E2EC" if label.startswith("Всего") else None)
        c = ws.cell(row, 7, amount)
        _style_cell(c, bold=True, size=10, align="right", fill="D9E2EC" if label.startswith("Всего") else None)
        c.number_format = MONEY_FMT
        row += 1
    ws.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=7)
    c = ws.cell(row + 1, 1, "УЧЕБНЫЙ ДЕМО-ПРОЕКТ. Наименования организаций, шифры расценок, цены и объёмы условны и предназначены только для проверки работы бота.")
    _style_cell(c, size=8, color=ACCENT, border=False)
    ws.freeze_panes = ws.cell(header_row + 1, 1)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{header_row}:{header_row}"
    wb.save(path)


def build_vor(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ведомость объёмов работ"
    widths = [6, 72, 10, 12, 34]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    row = _title_rows(
        ws,
        5,
        "ВЕДОМОСТЬ ОБЪЁМОВ РАБОТ",
        f"на капитальный ремонт: {S.PROJECT['name']}",
        [
            f"Объект: {S.PROJECT['object_address']}",
            f"Заказчик: {S.PROJECT['customer_short']}   |   Подрядчик: {S.PROJECT['contractor_short']}",
            f"Основание: рабочая документация шифр {S.PROJECT['project_cipher']}   |   Договор: № {S.PROJECT['contract_number']} от {S.PROJECT['contract_date']}",
            "Учебный демо-проект (данные вымышлены)",
        ],
    )
    headers = ["№ п/п", "Наименование работ", "Ед. изм.", "Кол-во", "Примечание"]
    header_row = row
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row, j, h)
        _style_cell(c, bold=True, size=9, color="FFFFFF", fill=BLUE, align="center", wrap=True)
    ws.row_dimensions[row].height = 28
    row += 1
    pos = 0
    for sec in S.ESTIMATE_SECTIONS:
        sec_no = S.ESTIMATE_SECTIONS.index(sec) + 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        c = ws.cell(row, 1, f"Раздел {sec_no}. {sec['name']}")
        _style_cell(c, bold=True, size=10, fill=LIGHT)
        row += 1
        for code, name, unit, qty, _price in sec["items"]:
            if name in S.VOR_SKIP:
                continue
            pos += 1
            qty = S.VOR_QTY_OVERRIDES.get(name, qty)
            vals = [pos, name, unit.replace("м2", "м²").replace("м3", "м³"), qty, "Объём по проекту"]
            for j, v in enumerate(vals, start=1):
                c = ws.cell(row, j, v)
                _style_cell(c, size=9.5, align="center" if j in (1, 3, 4) else "left", wrap=(j == 2))
                if j == 4:
                    c.number_format = QTY_FMT
            row += 1
    ws.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=5)
    c = ws.cell(row + 1, 1, "УЧЕБНЫЙ ДЕМО-ПРОЕКТ. Ведомость объёмов работ является техническим заданием подрядчику; цены — в смете.")
    _style_cell(c, size=8, color=ACCENT, border=False)
    ws.freeze_panes = ws.cell(header_row + 1, 1)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{header_row}:{header_row}"
    wb.save(path)


def build_materials(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Материалы"
    widths = [6, 44, 10, 10, 36, 58]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    row = _title_rows(
        ws,
        6,
        "ВЕДОМОСТЬ МАТЕРИАЛОВ",
        f"на капитальный ремонт: {S.PROJECT['name']}",
        [
            f"Объект: {S.PROJECT['object_address']}",
            f"Основание: рабочая документация шифр {S.PROJECT['project_cipher']}",
            "Учебный демо-проект: номера паспортов и сертификатов условные (ДЕМО-…)",
        ],
    )
    headers = ["№", "Наименование материала", "Ед. изм.", "Кол-во", "Документ качества", "Применение (вид работ)"]
    header_row = row
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row, j, h)
        _style_cell(c, bold=True, size=9, color="FFFFFF", fill=BLUE, align="center", wrap=True)
    ws.row_dimensions[row].height = 28
    row += 1
    for i, (name, unit, qty, quality, application) in enumerate(S.MATERIALS, start=1):
        vals = [i, name, unit.replace("м2", "м²").replace("м3", "м³"), qty, quality, application]
        for j, v in enumerate(vals, start=1):
            c = ws.cell(row, j, v)
            _style_cell(c, size=9.5, align="center" if j in (1, 3, 4) else "left", wrap=(j in (2, 5, 6)))
            if j == 4:
                c.number_format = QTY_FMT
        row += 1
    ws.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=6)
    c = ws.cell(row + 1, 1, "УЧЕБНЫЙ ДЕМО-ПРОЕКТ. Документы качества приведены условно; при работе на объекте приложите фактические паспорта и сертификаты.")
    _style_cell(c, size=8, color=ACCENT, border=False)
    ws.freeze_panes = ws.cell(header_row + 1, 1)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    wb.save(path)


# ============================ PDF ============================
def build_pdf(path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        BaseDocTemplate,
        Frame,
        KeepTogether,
        NextPageTemplate,
        PageBreak,
        PageTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
    )

    font_dir = Path("/System/Library/Fonts/Supplemental")
    pdfmetrics.registerFont(TTFont("Arial", str(font_dir / "Arial.ttf")))
    pdfmetrics.registerFont(TTFont("Arial-Bold", str(font_dir / "Arial Bold.ttf")))
    pdfmetrics.registerFont(TTFont("Arial-Italic", str(font_dir / "Arial Italic.ttf")))

    styles = getSampleStyleSheet()
    st_cover = ParagraphStyle("cover", parent=styles["Normal"], fontName="Arial-Bold", fontSize=26, leading=32, alignment=TA_CENTER, textColor=colors.HexColor("#1F3A5F"))
    st_cover_sub = ParagraphStyle("cover_sub", parent=styles["Normal"], fontName="Arial", fontSize=13, leading=18, alignment=TA_CENTER, textColor=colors.HexColor("#1F2933"))
    st_h1 = ParagraphStyle("h1", parent=styles["Normal"], fontName="Arial-Bold", fontSize=14, leading=18, alignment=TA_LEFT, textColor=colors.HexColor("#1F3A5F"), spaceAfter=4)
    st_h2 = ParagraphStyle("h2", parent=styles["Normal"], fontName="Arial-Bold", fontSize=10.5, leading=14, alignment=TA_LEFT, textColor=colors.HexColor("#1F2933"), spaceBefore=6, spaceAfter=3)
    st_body = ParagraphStyle("body", parent=styles["Normal"], fontName="Arial", fontSize=9.2, leading=12.5, alignment=TA_LEFT, textColor=colors.HexColor("#1F2933"))
    st_small = ParagraphStyle("small", parent=styles["Normal"], fontName="Arial", fontSize=8, leading=10.5, textColor=colors.HexColor("#52606D"))
    st_tbl = ParagraphStyle("tbl", parent=styles["Normal"], fontName="Arial", fontSize=7.6, leading=9.4, textColor=colors.HexColor("#1F2933"))
    st_tbl_b = ParagraphStyle("tbl_b", parent=st_tbl, fontName="Arial-Bold")
    st_tbl_c = ParagraphStyle("tbl_c", parent=st_tbl, alignment=TA_CENTER)
    st_tbl_h = ParagraphStyle("tbl_h", parent=st_tbl, fontName="Arial-Bold", textColor=colors.white, alignment=TA_CENTER)

    def P(text, style=st_body):
        return Paragraph(str(text), style)

    def header_footer(canvas, doc):
        canvas.saveState()
        w, h = canvas._pagesize
        canvas.setStrokeColor(colors.HexColor("#C8552B"))
        canvas.setLineWidth(0.8)
        canvas.line(18 * mm, h - 12 * mm, w - 18 * mm, h - 12 * mm) if w > 600 else canvas.line(20 * mm, h - 12 * mm, w - 20 * mm, h - 12 * mm)
        canvas.setFont("Arial", 7)
        canvas.setFillColor(colors.HexColor("#C8552B"))
        canvas.drawString(18 * mm, h - 10 * mm, "УЧЕБНЫЙ ДЕМО-ПРОЕКТ · данные вымышлены")
        canvas.drawRightString(w - 18 * mm, h - 10 * mm, f"Шифр {S.PROJECT['project_cipher']} · Рабочая документация")
        canvas.setFillColor(colors.HexColor("#7B8794"))
        canvas.drawString(18 * mm, 8 * mm, f"{S.PROJECT['name']} · {S.PROJECT['object_address']}")
        canvas.drawRightString(w - 18 * mm, 8 * mm, f"стр. {doc.page}")
        canvas.restoreState()

    doc = BaseDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=15 * mm,
        title="Рабочая документация 24/08-КР",
        author=S.PROJECT["designer_short"],
    )
    pw, ph = A4
    lw, lh = landscape(A4)
    frame_p = Frame(doc.leftMargin, doc.bottomMargin, pw - doc.leftMargin - doc.rightMargin, ph - doc.topMargin - doc.bottomMargin, id="p")
    frame_l = Frame(doc.leftMargin, doc.bottomMargin, lw - doc.leftMargin - doc.rightMargin, lh - doc.topMargin - doc.bottomMargin, id="l")
    doc.addPageTemplates([
        PageTemplate(id="portrait", frames=[frame_p], pagesize=A4, onPage=header_footer),
        PageTemplate(id="landscape", frames=[frame_l], pagesize=landscape(A4), onPage=header_footer),
    ])

    story = []
    # ----- Обложка -----
    story.append(Spacer(1, 32 * mm))
    story.append(P("РАБОЧАЯ ДОКУМЕНТАЦИЯ", st_cover))
    story.append(Spacer(1, 5 * mm))
    story.append(P("Капитальный ремонт учебного корпуса", st_cover_sub))
    story.append(Spacer(1, 4 * mm))
    story.append(P(S.PROJECT["object_address"], st_cover_sub))
    story.append(Spacer(1, 22 * mm))
    cover_data = [
        ["Шифр проекта", S.PROJECT["project_cipher"]],
        ["Разделы", "КР · ЭОМ · ОВ"],
        ["Заказчик", S.PROJECT["customer_short"]],
        ["Проектировщик", S.PROJECT["designer_short"]],
        ["Год выпуска", "2026"],
    ]
    t = Table([[P(a, st_tbl_b), P(b)] for a, b in cover_data], colWidths=[42 * mm, 100 * mm], hAlign="CENTER")
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#9AA5B1")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EDF1F5")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(t)
    story.append(Spacer(1, 32 * mm))
    story.append(P("УЧЕБНЫЙ ДЕМО-ПРОЕКТ<br/>Организации, реквизиты, номера сертификатов и объёмы вымышлены и предназначены только для проверки работы ПТО-Агента.", st_small))
    story.append(NextPageTemplate("portrait"))
    story.append(PageBreak())

    # ----- Общие данные -----
    story.append(P("Общие данные", st_h1))
    story.append(P(f"<b>Объект капитального строительства:</b> {S.PROJECT['name']}", st_body))
    story.append(P(f"<b>Адрес объекта:</b> {S.PROJECT['object_address']}", st_body))
    story.append(P(f"<b>Шифр проекта:</b> {S.PROJECT['project_cipher']}", st_body))
    story.append(P(f"<b>Заказчик:</b> {S.PROJECT['customer']}", st_body))
    story.append(P(f"<b>Подрядчик:</b> {S.PROJECT['contractor']}", st_body))
    story.append(P(f"<b>Проектировщик:</b> {S.PROJECT['designer']}", st_body))
    story.append(Spacer(1, 3 * mm))
    story.append(P("Проектная документация разработана на капитальный ремонт помещений 2-го этажа крыла Б учебного корпуса. В состав работ входят демонтаж существующих конструкций и отделки, устройство перегородок, отделочные работы, замена систем электроснабжения, отопления и вентиляции. Работы выполняются по этапам в соответствии с календарным графиком договора подряда.", st_body))
    story.append(Spacer(1, 3 * mm))
    story.append(P("Ведомость рабочих чертежей", st_h2))

    sheet_rows = [[P("Марка", st_tbl_h), P("Лист", st_tbl_h), P("Наименование", st_tbl_h)]]
    for mark, sheet, title in S.WORK_SHEETS:
        sheet_rows.append([P(mark, st_tbl_c), P(sheet, st_tbl_c), P(title, st_tbl)])
    t = Table(sheet_rows, colWidths=[28 * mm, 30 * mm, 110 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#9AA5B1")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t)
    story.append(Spacer(1, 3 * mm))
    story.append(P("Указания по производству работ", st_h2))
    for txt in [
        "1. Работы выполнять в соответствии с рабочей документацией шифр 24/08-КР (марки КР, ЭОМ, ОВ) и действующими СП и ГОСТ.",
        "2. Применяемые материалы и изделия должны иметь паспорта качества и сертификаты соответствия; входной контроль оформляется по СП 543.1325800.2024.",
        "3. Скрытые работы предъявлять к освидетельствованию до закрытия последующими конструкциями с оформлением АОСР по рекомендуемому образцу приложения № 3 к приказу Минстроя России от 16.05.2023 № 344/пр.",
        "4. Исполнительные геодезические схемы выполнять по ГОСТ Р 51872-2024; фактические отметки и отклонения вносить по результатам исполнительной съёмки.",
        "5. Отклонения от проектной документации допускаются только по согласованию с проектировщиком.",
    ]:
        story.append(P(txt, st_body))
        story.append(Spacer(1, 1.2 * mm))
    story.append(NextPageTemplate("landscape"))
    story.append(PageBreak())

    # ----- Ведомость материалов (landscape) -----
    story.append(P("Ведомость материалов", st_h1))
    mat_rows = [[P("№", st_tbl_h), P("Наименование материала", st_tbl_h), P("Ед. изм.", st_tbl_h), P("Кол-во", st_tbl_h), P("Документ качества", st_tbl_h), P("Применение (вид работ)", st_tbl_h)]]
    for i, (name, unit, qty, quality, application) in enumerate(S.MATERIALS, start=1):
        unit_d = unit.replace("м2", "м²").replace("м3", "м³")
        qty_s = f"{qty:g}".replace(".", ",")
        mat_rows.append([P(i, st_tbl_c), P(name, st_tbl), P(unit_d, st_tbl_c), P(qty_s, st_tbl_c), P(quality, st_tbl), P(application, st_tbl)])
    t = Table(mat_rows, colWidths=[8 * mm, 58 * mm, 14 * mm, 14 * mm, 55 * mm, 112 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9AA5B1")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FA")]),
    ]))
    story.append(t)
    story.append(Spacer(1, 3 * mm))
    story.append(P("Примечание: номера паспортов и сертификатов имеют условный префикс «ДЕМО» и подлежат замене на фактические документы качества при входном контроле.", st_small))
    story.append(PageBreak())

    # ----- Скрытые работы (landscape) -----
    story.append(P("Ведомость работ, подлежащих освидетельствованию (скрытые работы)", st_h1))
    hid_rows = [[P("№", st_tbl_h), P("Наименование скрытой работы", st_tbl_h), P("Материалы и документы о качестве", st_tbl_h), P("Разрешается производство последующих работ", st_tbl_h), P("Нормативное основание", st_tbl_h), P("Лист РД", st_tbl_h)]]
    for i, hw in enumerate(S.HIDDEN_WORKS, start=1):
        hid_rows.append([P(i, st_tbl_c), P(hw["name"], st_tbl_b), P(hw["materials"], st_tbl), P(hw["next_works"], st_tbl), P(hw["norm_basis"], st_tbl), P(hw["sheet_ref"], st_tbl_c)])
    t = Table(hid_rows, colWidths=[8 * mm, 58 * mm, 70 * mm, 55 * mm, 52 * mm, 18 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#9AA5B1")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FA")]),
    ]))
    story.append(t)
    story.append(Spacer(1, 4 * mm))
    story.append(P("Примечание: перечень скрытых работ уточняется производителем работ совместно с техническим надзором до начала освидетельствования. Нормативные ссылки приведены для демонстрации и подлежат проверке на дату подписания актов.", st_small))
    story.append(NextPageTemplate("portrait"))
    story.append(PageBreak())

    # ----- Экспликация помещений -----
    story.append(P("Экспликация помещений 2-го этажа (крыло Б)", st_h1))
    room_rows = [[P("№ пом.", st_tbl_h), P("Наименование", st_tbl_h), P("Площадь пола, м²", st_tbl_h)]]
    total_area = 0
    for num, name, area in S.ROOMS:
        total_area += area
        room_rows.append([P(num, st_tbl_c), P(name, st_tbl), P(f"{area:g}".replace(".", ","), st_tbl_c)])
    room_rows.append([P("", st_tbl_c), P("Итого", st_tbl_b), P(f"{total_area:g}".replace(".", ","), st_tbl_b)])
    t = Table(room_rows, colWidths=[24 * mm, 100 * mm, 44 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#9AA5B1")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EDF1F5")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(t)
    story.append(Spacer(1, 4 * mm))
    story.append(P("Состав отделки и инженерных систем по помещениям — см. листы КР-14, КР-15, ЭОМ-5, ОВ-7, ОВ-11.", st_small))

    doc.build(story)


# ============================ DOCX ============================
def build_contract_docx(path: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(10.5)
    for sec in doc.sections:
        sec.top_margin = Cm(1.8)
        sec.bottom_margin = Cm(1.8)
        sec.left_margin = Cm(2.2)
        sec.right_margin = Cm(1.6)

    def para(text, bold=False, size=10.5, align=None, color=None, space_after=4):
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        run.font.name = "Arial"
        if color:
            run.font.color.rgb = RGBColor.from_string(color)
        if align is not None:
            p.alignment = align
        p.paragraph_format.space_after = Pt(space_after)
        return p

    para("УЧЕБНЫЙ ДЕМО-ПРОЕКТ · все организации, ФИО и реквизиты вымышлены", bold=True, size=8.5, color="C8552B", space_after=10)
    para("ДОГОВОР ПОДРЯДА № 24/08-КР от 10.08.2026", bold=True, size=14, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2)
    para("на выполнение работ по капитальному ремонту", bold=True, size=11, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2)
    para("г. Москва                                                                                       10.08.2026", size=10, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=10)

    para(S.PROJECT["customer_short"] + ", именуемое в дальнейшем «Заказчик», в лице генерального директора, с одной стороны, и " + S.PROJECT["contractor_short"] + ", именуемое в дальнейшем «Подрядчик», в лице генерального директора, с другой стороны, заключили настоящий Договор о нижеследующем.")

    para("1. Предмет договора", bold=True, size=11, space_after=2)
    para(f"1.1. Заказчик поручает, а Подрядчик принимает на себя выполнение работ по капитальному ремонту учебного корпуса (далее — Объект).")
    para(f"Объект: {S.PROJECT['name']}")
    para(f"Адрес объекта: {S.PROJECT['object_address']}")
    para(f"1.2. Работы выполняются в соответствии с рабочей документацией шифр {S.PROJECT['project_cipher']}, ведомостью объёмов работ и локальным сметным расчётом, являющимися приложениями к Договору.")

    para("2. Реквизиты сторон", bold=True, size=11, space_after=2)
    para(f"Заказчик: {S.PROJECT['customer']}")
    para(f"Подрядчик: {S.PROJECT['contractor']}")
    para(f"Проектировщик: {S.PROJECT['designer']}")

    para("3. Цена договора и порядок расчётов", bold=True, size=11, space_after=2)
    def money_ru(v: float) -> str:
        return f"{v:,.2f}".replace(",", " ").replace(".", ",")

    para(f"3.1. Цена Договора составляет {money_ru(S.PROJECT['price_total'])} руб., в том числе НДС 22% — {money_ru(S.PROJECT['vat_amount'])} руб.")
    para("3.2. Стоимость работ по этапам определяется календарным графиком. Расчёты производятся на основании подписанных актов о приёмке выполненных работ (КС-2) и справок о стоимости выполненных работ и затрат (КС-3).")

    para("4. Сроки выполнения работ и календарный график", bold=True, size=11, space_after=4)
    para("Календарный график выполнения работ:", size=10, space_after=4)
    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    hdr = ["№", "Наименование этапа", "Начало работ", "Окончание работ", "Стоимость без НДС, руб."]
    for i, h in enumerate(hdr):
        cell = table.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        run.bold = True
        run.font.size = Pt(9)
        run.font.name = "Arial"
    for st in S.STAGES:
        cells = table.add_row().cells
        vals = [str(st["index"]), st["name"], st["period_start"], st["period_end"], f"{st['amount']:,.2f}".replace(",", " ")]
        for i, v in enumerate(vals):
            cells[i].text = ""
            run = cells[i].paragraphs[0].add_run(v)
            run.font.size = Pt(9)
            run.font.name = "Arial"

    para("5. Полномочия представителей для освидетельствования работ", bold=True, size=11, space_after=4)
    para("Для подписания актов освидетельствования скрытых работ и исполнительной документации Заказчик и Подрядчик определяют следующих представителей:", size=10, space_after=4)
    table2 = doc.add_table(rows=1, cols=4)
    table2.style = "Table Grid"
    hdr2 = ["Роль", "Должность", "ФИО", "Документ-основание"]
    for i, h in enumerate(hdr2):
        cell = table2.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        run.bold = True
        run.font.size = Pt(8.5)
        run.font.name = "Arial"
    for role, position, name, document in S.SIGNATORIES:
        cells = table2.add_row().cells
        for i, v in enumerate([role, position, name, document]):
            cells[i].text = ""
            run = cells[i].paragraphs[0].add_run(v)
            run.font.size = Pt(8.5)
            run.font.name = "Arial"

    para("6. Прочие условия", bold=True, size=11, space_after=2)
    para("6.1. Скрытые работы предъявляются к освидетельствованию до закрытия последующими конструкциями. Акты освидетельствования скрытых работ оформляются по рекомендуемому образцу приложения № 3 к приказу Минстроя России от 16.05.2023 № 344/пр.")
    para("6.2. Исполнительная документация ведётся в соответствии с приказом Минстроя России от 16.05.2023 № 344/пр; исполнительные геодезические схемы — по ГОСТ Р 51872-2024.")
    para("6.3. Во всём, что не предусмотрено Договором, стороны руководствуются законодательством Российской Федерации.", space_after=12)

    para("Приложение № 1 — Ведомость объёмов работ.", size=9.5)
    para("Приложение № 2 — Локальный сметный расчёт.", size=9.5)
    para("Приложение № 3 — Календарный график производства работ.", size=9.5, space_after=14)
    para("УЧЕБНЫЙ ДЕМО-ПРОЕКТ. Документ сгенерирован для проверки ПТО-Агента и не является юридическим документом.", bold=True, size=8.5, color="C8552B")
    doc.save(path)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    build_estimate(OUT / "01_Смета_капитальный_ремонт.xlsx")
    build_vor(OUT / "02_Ведомость_объемов_работ_капитальный_ремонт.xlsx")
    build_materials(OUT / "03_Ведомость_материалов.xlsx")
    build_pdf(OUT / "04_Проектная_документация_КР_24-08.pdf")
    build_contract_docx(OUT / "05_Договор_подряда_24-08-КР_выписка.docx")
    print("Демо-документы созданы в", OUT)
    for p in sorted(OUT.iterdir()):
        print(" ", p.name, f"{p.stat().st_size / 1024:.0f} КБ")


if __name__ == "__main__":
    main()
