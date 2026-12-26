"""Общие стили и настройки печати Excel-документов."""
from __future__ import annotations

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.properties import PageSetupProperties

FONT = "Arial"

INK = "1F2933"
MUTED = "52606D"
BLUE = "1F3A5F"
BLUE_LIGHT = "E8EEF5"
PAPER = "F7F5F0"
ACCENT = "C8552B"
ACCENT_LIGHT = "FBEDE7"
AMBER = "FFF4D6"
GREEN = "1E6B4F"
GREEN_LIGHT = "E6F2EC"
RED = "A61B1B"
RED_LIGHT = "FBE7E7"
GRID = "9AA5B1"
WHITE = "FFFFFF"

THIN = Side(style="thin", color=GRID)
MED = Side(style="medium", color=BLUE)
HAIR = Side(style="hair", color="C7D0D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
BORDER_NONE = Border()
BOX_MED = Border(left=MED, right=MED, top=MED, bottom=MED)

MONEY_FMT = '#,##0.00'
QTY_FMT = '#,##0.####'
INT_FMT = '#,##0'

ALIGN_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
ALIGN_LEFT_TOP = Alignment(horizontal="left", vertical="top", wrap_text=True)
ALIGN_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
ALIGN_RIGHT = Alignment(horizontal="right", vertical="center", wrap_text=True)


def fill(color: str) -> PatternFill:
    return PatternFill("solid", fgColor=color)


def font(size: float = 9.5, bold: bool = False, color: str = INK, italic: bool = False) -> Font:
    return Font(name=FONT, size=size, bold=bold, color=color, italic=italic)


def cell(
    ws,
    row: int,
    col: int,
    value=None,
    *,
    bold: bool = False,
    size: float = 9.5,
    color: str = INK,
    bg: str | None = None,
    align: str | Alignment = "left",
    border: bool | Border = True,
    number_format: str | None = None,
    italic: bool = False,
):
    c = ws.cell(row, col, value)
    c.font = font(size=size, bold=bold, color=color, italic=italic)
    if isinstance(align, str):
        c.alignment = {
            "left": ALIGN_LEFT,
            "left_top": ALIGN_LEFT_TOP,
            "center": ALIGN_CENTER,
            "right": ALIGN_RIGHT,
        }.get(align, ALIGN_LEFT)
    else:
        c.alignment = align
    if bg:
        c.fill = fill(bg)
    if border is True:
        c.border = BORDER
    elif isinstance(border, Border):
        c.border = border
    if number_format:
        c.number_format = number_format
    return c


def merge(
    ws,
    row1: int,
    col1: int,
    row2: int,
    col2: int,
    value=None,
    *,
    bold: bool = False,
    size: float = 9.5,
    color: str = INK,
    bg: str | None = None,
    align: str | Alignment = "center",
    border: bool | Border = True,
    number_format: str | None = None,
    italic: bool = False,
):
    if row1 != row2 or col1 != col2:
        ws.merge_cells(start_row=row1, start_column=col1, end_row=row2, end_column=col2)
    c = ws.cell(row1, col1, value)
    c.font = font(size=size, bold=bold, color=color, italic=italic)
    if isinstance(align, str):
        c.alignment = {
            "left": ALIGN_LEFT,
            "left_top": ALIGN_LEFT_TOP,
            "center": ALIGN_CENTER,
            "right": ALIGN_RIGHT,
        }.get(align, ALIGN_LEFT)
    else:
        c.alignment = align
    if bg:
        c.fill = fill(bg)
    if border is True:
        for r in range(row1, row2 + 1):
            for cc in range(col1, col2 + 1):
                ws.cell(r, cc).border = BORDER
    elif isinstance(border, Border):
        for r in range(row1, row2 + 1):
            for cc in range(col1, col2 + 1):
                ws.cell(r, cc).border = border
    if number_format:
        c.number_format = number_format
    return c


def set_widths(ws, widths: dict[int, float]) -> None:
    for col, width in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = width


def row_height(ws, row: int, height: float) -> None:
    ws.row_dimensions[row].height = height


def setup_print(
    ws,
    *,
    landscape: bool = True,
    fit_height: int = 0,
    print_area: str | None = None,
    title_rows: str | None = None,
    header_left: str = "",
    header_right: str = "",
    footer_text: str = "ПТО-Агент · черновик для проверки инженером ПТО",
    gridlines: bool = False,
) -> None:
    ws.sheet_view.showGridLines = gridlines
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = fit_height
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins = PageMargins(left=0.35, right=0.35, top=0.55, bottom=0.5, header=0.2, footer=0.2)
    ws.print_options.horizontalCentered = True
    if print_area:
        ws.print_area = print_area
    if title_rows:
        ws.print_title_rows = title_rows
    ws.oddHeader.left.text = header_left[:120]
    ws.oddHeader.left.size = 8
    ws.oddHeader.left.color = MUTED
    ws.oddHeader.right.text = header_right[:120]
    ws.oddHeader.right.size = 8
    ws.oddHeader.right.color = MUTED
    ws.oddFooter.left.text = footer_text
    ws.oddFooter.left.size = 8
    ws.oddFooter.left.color = MUTED
    ws.oddFooter.right.text = "Стр. &P из &N"
    ws.oddFooter.right.size = 8
    ws.oddFooter.right.color = MUTED


def money_formula(row: int, qty_col: str, price_col: str) -> str:
    return f"=ROUND({qty_col}{row}*{price_col}{row},2)"
