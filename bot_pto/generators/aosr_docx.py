"""АОСР в Word — все акты одним документом, каждый с новой страницы."""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.shared import Cm, Pt, RGBColor

from ..models import ProjectAnalysis
from ..normbase import AOSR_BASIS
from .aosr_content import AosrAct, act_points, build_aosr_acts

INK = RGBColor(0x1F, 0x29, 0x33)
BLUE = RGBColor(0x1F, 0x3A, 0x5F)
MUTED = RGBColor(0x52, 0x60, 0x6D)
ACCENT = RGBColor(0xC8, 0x55, 0x2B)


def _run(p, text: str, *, bold: bool = False, size: float = 9.5, color: RGBColor = INK, italic: bool = False):
    run = p.add_run(text)
    run.bold = bold
    run.italic = italic
    run.font.size = Pt(size)
    run.font.name = "Arial"
    run.font.color.rgb = color
    return run


def _para(doc, text: str = "", *, bold: bool = False, size: float = 9.5, color: RGBColor = INK,
          align=WD_ALIGN_PARAGRAPH.LEFT, space_after: float = 3, space_before: float = 0):
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.line_spacing = 1.05
    if text:
        _run(p, text, bold=bold, size=size, color=color)
    return p


def _label_value(doc, label: str, value: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.line_spacing = 1.0
    _run(p, label + ": ", bold=True, size=7.9, color=BLUE)
    _run(p, value, size=8.2, color=INK)


def _shade(cell, hex_color: str):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tcPr.append(shd)


def _set_cell_margins(table, top=20, bottom=20, left=50, right=50):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tblPr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tblPr.append(mar)


def build_aosr_docx(analysis: ProjectAnalysis, path: Path) -> Path:
    acts = build_aosr_acts(analysis)
    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.PORTRAIT
    sec.page_width = Cm(21)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(1.1)
    sec.bottom_margin = Cm(1.0)
    sec.left_margin = Cm(1.6)
    sec.right_margin = Cm(1.2)

    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(8.5)
    normal.paragraph_format.space_after = Pt(1)

    # верхний колонтитул
    header = sec.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _run(header, "ПТО-Агент · черновик для проверки инженером ПТО", size=7.5, color=MUTED)
    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _run(footer, "Приказ Минстроя России от 16.05.2023 № 344/пр, приложение № 3", size=7.5, color=MUTED)

    if not acts:
        _para(doc, "Скрытые работы не обнаружены", bold=True, size=14, color=BLUE, align=WD_ALIGN_PARAGRAPH.CENTER)
        _para(doc, "Проверьте перечень скрытых работ по проекту и загрузите проектную документацию.", size=10)
        doc.save(path)
        return path

    for idx, act in enumerate(acts):
        if idx > 0:
            doc.add_page_break()
        _render_act(doc, act)

    doc.save(path)
    return path



def _short_role(role: str) -> str:
    low = (role or "").lower()
    if "заказчик" in low:
        return "Застройщик (стройконтроль)"
    if "выполнивш" in low:
        return "Исполнитель работ"
    if "проектной" in low or "проектировщ" in low:
        return "Проектировщик"
    if "по вопросам строительного контроля" in low or "строительному контролю" in low:
        return "Стройконтроль подрядчика"
    return "Подрядчик"


def _render_act(doc, act: AosrAct) -> None:
    _para(doc, AOSR_BASIS, size=6.5, color=MUTED, align=WD_ALIGN_PARAGRAPH.LEFT, space_after=2)
    _para(doc, f"АКТ ОСВИДЕТЕЛЬСТВОВАНИЯ СКРЫТЫХ РАБОТ № {act.number}", bold=True, size=12.5, color=BLUE, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    _para(doc, f"от {act.date_long}   ·   {act.stage_name}", size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=4)

    _label_value(doc, "Объект капитального строительства", act.object_text)
    _label_value(doc, "Застройщик (технический заказчик, лицо, ответственное за эксплуатацию, или региональный оператор)", act.customer)
    _label_value(doc, "Лицо, осуществляющее строительство", act.contractor)
    _label_value(doc, "Лицо, осуществляющее подготовку проектной документации", act.designer)
    for s in act.signers:
        value = f"{s.organization}; {s.position}; {s.name}; {s.document}" if s.organization else f"{s.position}; {s.name}; {s.document}"
        _label_value(doc, s.role, value)
    _label_value(doc, "Произвели осмотр работ, выполненных", act.executor_org)
    _para(doc, "", space_after=1)

    for title, body in act_points(act):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(2.5)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        _run(p, title, bold=True, size=8.7, color=BLUE)
        lines = body.split("\n")
        for li, line in enumerate(lines):
            _para(doc, line, size=8.3, space_after=0.5 if li < len(lines) - 1 else 2)

    _para(doc, f"Акт составлен в {act.copies} экземплярах (по числу подписантов).", size=8.4, space_before=2, space_after=1)
    _para(doc, "Приложения:", bold=True, size=8.4, space_after=0.5)
    for i, appendix in enumerate(act.appendices, start=1):
        _para(doc, f"{i}. {appendix}", size=8.2, space_after=0.5)
    _para(doc, "", space_after=2)

    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_cell_margins(table)
    widths = [Cm(4.2), Cm(3.3), Cm(2.7), Cm(2.0), Cm(5.6)]
    headers = ["Представитель", "Должность", "ФИО", "Подпись", "Документ-основание"]
    for i, h in enumerate(headers):
        c = table.rows[0].cells[i]
        c.width = widths[i]
        c.text = ""
        p = c.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run(p, h, bold=True, size=7.0, color=RGBColor(0xFF, 0xFF, 0xFF))
        _shade(c, "1F3A5F")
    for s in act.signers:
        cells = table.add_row().cells
        role_text = _short_role(s.role)
        vals = [role_text, s.position, s.name, "__________", s.document]
        for i, v in enumerate(vals):
            cells[i].width = widths[i]
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if i == 3 else WD_ALIGN_PARAGRAPH.LEFT
            _run(p, v, size=6.8)
        if s.organization:
            p = cells[0].paragraphs[0]
            _run(p, f"\n{s.organization}", size=6.2, color=MUTED)

    _para(doc, "", space_after=1)
    _para(doc, act.notes, size=7.0, color=ACCENT, space_before=2, space_after=1)
    _para(
        doc,
        "Черновик ПТО-Агента. Перед подписанием проверьте состав работ, материалы и документы о качестве, даты, "
        "нормативные ссылки и полномочия подписантов (ч. 4–6 ст. 53 ГрК РФ).",
        size=7.0,
        color=MUTED,
        space_after=0,
    )
