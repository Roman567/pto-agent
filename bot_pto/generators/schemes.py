"""Шаблоны исполнительной схемы полов: DXF для AutoCAD и PDF для печати/просмотра.

Геометрия — условная схема-шаблон (сетка осей, помещения, таблица фактических отметок,
основная надпись). Фактические отметки и отклонения вносятся по результатам исполнительной
съёмки; программа их не выдумывает.
"""
from __future__ import annotations

from pathlib import Path

from ..models import ProjectAnalysis
from ..textutil import format_qty, format_money

# Условная планировка: (номер, наименование, площадь м²)
PLAN_ROOMS_TOP = [
    ("203", "Учебный кабинет", 48),
    ("204", "Учебный кабинет", 48),
    ("205", "Учебный кабинет", 48),
    ("206", "Учебный кабинет", 48),
]
PLAN_ROOMS_BOTTOM = [
    ("207", "Санузел", 12),
    ("208", "Санузел", 10),
    ("201", "Холл", 36),
    ("202", "Коридор", 58),
    ("209", "Коридор", 62),
    ("210", "Кладовая", 8),
    ("211", "Учительская", 42),
]
PLAN_ROOMS = PLAN_ROOMS_BOTTOM + PLAN_ROOMS_TOP

# Геометрия плана в мм
X0, X1 = 0.0, 36000.0
Y0, Y1 = 0.0, 13000.0
WALL = 300.0
CORR_Y0, CORR_Y1 = 5500.0, 7500.0


def _room_rects() -> list[dict]:
    rects: list[dict] = []
    # верхний ряд: 4 кабинета
    inner_x0, inner_x1 = X0 + WALL, X1 - WALL
    top_y0, top_y1 = CORR_Y1 + 150.0, Y1 - WALL
    n = len(PLAN_ROOMS_TOP)
    w = (inner_x1 - inner_x0) / n
    for i, (num, name, area) in enumerate(PLAN_ROOMS_TOP):
        rects.append({"num": num, "name": name, "area": area, "x0": inner_x0 + i * w, "x1": inner_x0 + (i + 1) * w, "y0": top_y0, "y1": top_y1, "row": "top"})
    # нижний ряд: пропорционально площадям
    bot_y0, bot_y1 = Y0 + WALL, CORR_Y0 - 150.0
    total_area = sum(a for _, _, a in PLAN_ROOMS_BOTTOM)
    x = inner_x0
    for num, name, area in PLAN_ROOMS_BOTTOM:
        w = (inner_x1 - inner_x0) * area / total_area
        rects.append({"num": num, "name": name, "area": area, "x0": x, "x1": x + w, "y0": bot_y0, "y1": bot_y1, "row": "bottom"})
        x += w
    return rects


def _axes() -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    xs = [("1", X0 + WALL), ("2", 12000.0), ("3", 24000.0), ("4", X1 - WALL)]
    ys = [("А", Y0 + WALL), ("Б", CORR_Y0), ("В", CORR_Y1), ("Г", Y1 - WALL)]
    return xs, ys


# ============================== DXF ==============================


def build_floor_scheme_dxf(analysis: ProjectAnalysis, path: Path) -> Path:
    import logging

    import ezdxf

    logging.getLogger("ezdxf").setLevel(logging.WARNING)
    meta = analysis.meta
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    try:
        doc.styles.add("PTO", font="arial.ttf")
    except Exception:  # noqa: BLE001
        pass
    layers = {
        "AXIS": (1, "DASHDOT"),
        "WALLS": (7, "CONTINUOUS"),
        "ROOMS": (8, "CONTINUOUS"),
        "TEXT": (7, "CONTINUOUS"),
        "DIM": (3, "CONTINUOUS"),
        "MARKS": (4, "CONTINUOUS"),
        "TABLE": (6, "CONTINUOUS"),
        "STAMP": (2, "CONTINUOUS"),
    }
    for name, (color, ltype) in layers.items():
        if name not in doc.layers:
            try:
                doc.layers.add(name, color=color, linetype=ltype)
            except Exception:  # noqa: BLE001
                doc.layers.add(name, color=color)
    msp = doc.modelspace()

    def text(content: str, x: float, y: float, height: float = 260, layer: str = "TEXT", align: str = "LEFT", rotation: float = 0):
        t = msp.add_text(str(content), dxfattribs={"height": height, "layer": layer, "style": "PTO", "rotation": rotation})
        if align == "CENTER":
            t.set_placement((x, y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        elif align == "RIGHT":
            t.set_placement((x, y), align=ezdxf.enums.TextEntityAlignment.RIGHT)
        else:
            t.set_placement((x, y))

    def line(x1, y1, x2, y2, layer="WALLS", ltype=None):
        attrs = {"layer": layer}
        if ltype:
            attrs["linetype"] = ltype
        msp.add_line((x1, y1), (x2, y2), dxfattribs=attrs)

    def rect(x0, y0, x1, y1, layer="WALLS"):
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})

    # наружные стены (двойной контур)
    rect(X0, Y0, X1, Y1, "WALLS")
    rect(X0 + WALL, Y0 + WALL, X1 - WALL, Y1 - WALL, "WALLS")
    # стены коридора
    line(X0 + WALL, CORR_Y0, X1 - WALL, CORR_Y0, "WALLS")
    line(X0 + WALL, CORR_Y1, X1 - WALL, CORR_Y1, "WALLS")
    # помещения
    rooms = _room_rects()
    for rm in rooms:
        line(rm["x0"], rm["y0"], rm["x0"], rm["y1"], "WALLS")
        if rm["num"] == "206":
            line(rm["x1"], rm["y0"], rm["x1"], rm["y1"], "WALLS")
        cx, cy = (rm["x0"] + rm["x1"]) / 2, (rm["y0"] + rm["y1"]) / 2
        area = format_qty(rm["area"]).replace(" ", " ")
        text(f"{rm['num']}", cx, cy + 420, height=380, layer="TEXT", align="CENTER")
        text(rm["name"], cx, cy + 40, height=230, layer="TEXT", align="CENTER")
        text(f"{area} м²", cx, cy - 330, height=230, layer="TEXT", align="CENTER")
        # отметка уровня (проектная) в центре помещения
        msp.add_circle((cx, cy - 900), 80, dxfattribs={"layer": "MARKS"})
        line(cx - 190, cy - 900, cx + 190, cy - 900, "MARKS")
        text("±0,000", cx + 230, cy - 960, height=170, layer="MARKS")
    # коридор
    text("КОРИДОР / ХОЛЛ", (X0 + X1) / 2, (CORR_Y0 + CORR_Y1) / 2 + 260, height=280, layer="TEXT", align="CENTER")
    text("отм. чистого пола ±0,000", (X0 + X1) / 2, (CORR_Y0 + CORR_Y1) / 2 - 380, height=180, layer="MARKS", align="CENTER")

    # оси
    xs, ys = _axes()
    for label, x in xs:
        line(x, -1400, x, 15300, "AXIS", "DASHDOT")
        msp.add_circle((x, 16050), 550, dxfattribs={"layer": "AXIS"})
        text(label, x, 16050, height=420, layer="AXIS", align="CENTER")
        line(x, 16050 - 550, x, 15300, "AXIS")
    for label, y in ys:
        line(-2600, y, 37300, y, "AXIS", "DASHDOT")
        msp.add_circle((-3200, y), 550, dxfattribs={"layer": "AXIS"})
        text(label, -3200, y, height=420, layer="AXIS", align="CENTER")
        line(-3200 + 550, y, -2600, y, "AXIS")

    # размеры (упрощённые)
    def dim_h(x1, x2, y, label):
        line(x1, y, x2, y, "DIM")
        line(x1, y - 120, x1, y + 120, "DIM")
        line(x2, y - 120, x2, y + 120, "DIM")
        text(label, (x1 + x2) / 2, y + 160, height=200, layer="DIM", align="CENTER")

    def dim_v(y1, y2, x, label):
        line(x, y1, x, y2, "DIM")
        line(x - 120, y1, x + 120, y1, "DIM")
        line(x - 120, y2, x + 120, y2, "DIM")
        text(label, x - 160, (y1 + y2) / 2, height=200, layer="DIM", align="CENTER", rotation=90)

    dim_h(X0, X1, 17600, "36000")
    dim_h(X0, 12000, 14100, "12000")
    dim_h(12000, 24000, 14100, "12000")
    dim_h(24000, X1, 14100, "12000")
    dim_v(Y0, Y1, -4100, "13000")
    dim_v(Y0, CORR_Y0, -1300, "5500")
    dim_v(CORR_Y0, CORR_Y1, -1300, "2000")
    dim_v(CORR_Y1, Y1, -1300, "5500")

    # Ведомость фактических отметок (таблица справа внизу)
    tx0, ty0 = 15600.0, -12500.0
    col_w = [1400, 5600, 2600, 2600, 2200, 2600]  # сумма 17000
    row_h = 520.0
    rows = len(PLAN_ROOMS) + 2
    table_w = sum(col_w)
    table_h = rows * row_h
    rect(tx0, ty0, tx0 + table_w, ty0 + table_h, "TABLE")
    text("ВЕДОМОСТЬ ФАКТИЧЕСКИХ ОТМЕТОК И ОТКЛОНЕНИЙ", tx0 + table_w / 2, ty0 + table_h + 300, height=240, layer="TABLE", align="CENTER")
    headers = ["№", "Помещение", "Проект. отм., м", "Факт. отм., м", "Откл., мм", "Примечание"]
    for i in range(1, rows):
        line(tx0, ty0 + table_h - i * row_h, tx0 + table_w, ty0 + table_h - i * row_h, "TABLE")
    x = tx0
    for w in [0] + col_w[:-1]:
        x += w
        line(x, ty0, x, ty0 + table_h, "TABLE")
    x = tx0
    for w, h in zip(col_w, headers):
        text(h, x + w / 2, ty0 + table_h - row_h / 2, height=150, layer="TABLE", align="CENTER")
        x += w
    for i, (num, name, area) in enumerate(PLAN_ROOMS):
        y = ty0 + table_h - (i + 1.5) * row_h
        x = tx0
        vals = [num, name, "±0,000", "", "", ""]
        for w, v in zip(col_w, vals):
            if v:
                text(v, x + w / 2, y, height=150, layer="TABLE", align="CENTER" if v != name else "LEFT")
            x += w

    # Примечания
    nx, ny = -3500.0, -4200.0
    notes = [
        "ПРИМЕЧАНИЯ:",
        "1. Шаблон исполнительной схемы полов. Геометрия и нумерация помещений условные — заменить на рабочий чертёж.",
        "2. Фактические отметки и отклонения внести по результатам исполнительной съёмки (ГОСТ Р 51872-2024).",
        "3. Схема подписывается представителями лица, осуществляющего строительство, и строительного контроля.",
        f"4. Объект: {meta.name}",
        f"5. Договор № {meta.contract_number or '—'} от {meta.contract_date or '—'}",
    ]
    for i, line_text in enumerate(notes):
        text(line_text, nx, ny - i * 430, height=200 if i else 230, layer="TEXT")

    # Основная надпись (штамп) — упрощённая
    sx0, sy0, sx1, sy1 = 19000.0, -18600.0, 36000.0, -13000.0
    rect(sx0, sy0, sx1, sy1, "STAMP")
    line(sx0, sy0 + 1400, sx1, sy0 + 1400, "STAMP")
    line(sx0 + 6000, sy0, sx0 + 6000, sy1, "STAMP")
    line(sx0 + 13500, sy0, sx0 + 13500, sy1, "STAMP")
    text("ИСПОЛНИТЕЛЬНАЯ СХЕМА ПОЛОВ", sx0 + 10200, sy1 - 900, height=300, layer="STAMP", align="CENTER")
    text(meta.name, sx0 + 10200, sy1 - 2200, height=220, layer="STAMP", align="CENTER")
    text(f"Шифр {meta.project_cipher or '—'}", sx0 + 10200, sy1 - 3100, height=220, layer="STAMP", align="CENTER")
    text("Стадия", sx0 + 3000, sy1 - 4300, height=180, layer="STAMP", align="CENTER")
    text("Лист", sx0 + 3000, sy1 - 4900, height=180, layer="STAMP", align="CENTER")
    text("Листов", sx0 + 3000, sy0 + 700, height=180, layer="STAMP", align="CENTER")
    text("ПТО-Агент", sx0 + 16500, sy0 + 700, height=180, layer="STAMP", align="CENTER")
    text("Шаблон · проверить инженером ПТО", sx0 + 3000, sy0 + 700, height=170, layer="STAMP", align="CENTER")

    try:
        doc.header["$EXTMIN"] = (-5000, -19500, 0)
        doc.header["$EXTMAX"] = (37500, 17500, 0)
    except Exception:  # noqa: BLE001
        pass
    doc.saveas(path)
    return path


# ============================== PDF ==============================


def build_floor_scheme_pdf(analysis: ProjectAnalysis, path: Path) -> Path:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font_dir = Path("/System/Library/Fonts/Supplemental")
    try:
        pdfmetrics.registerFont(TTFont("Arial", str(font_dir / "Arial.ttf")))
        pdfmetrics.registerFont(TTFont("Arial-Bold", str(font_dir / "Arial Bold.ttf")))
        f_reg, f_bold = "Arial", "Arial-Bold"
    except Exception:  # noqa: BLE001
        f_reg, f_bold = "Helvetica", "Helvetica-Bold"

    w_pt, h_pt = landscape(A3)
    c = canvas.Canvas(str(path), pagesize=landscape(A3))
    c.setTitle(f"Исполнительная схема полов — шаблон — {analysis.meta.name}")
    c.setAuthor("ПТО-Агент")

    ink = HexColor("#1F2933")
    blue = HexColor("#1F3A5F")
    muted = HexColor("#52606D")
    accent = HexColor("#C8552B")
    axis_color = HexColor("#C0392B")
    wall_color = HexColor("#1F2933")
    dim_color = HexColor("#1E6B4F")
    mark_color = HexColor("#1F6FB2")
    grid_color = HexColor("#9AA5B1")

    # масштаб 1:150 (1 мм бумаги = 150 мм объекта)
    scale = (1.0 / 150.0) * mm
    ox, oy = 42 * mm, 132 * mm

    def X(x):
        return ox + x * scale

    def Y(y):
        return oy + y * scale

    def text(x, y, s, size=7, color=ink, font=f_reg, align="left", rotate=0):
        c.setFillColor(color)
        c.setFont(font, size)
        px, py = X(x), Y(y)
        if rotate:
            c.saveState()
            c.translate(px, py)
            c.rotate(rotate)
            if align == "center":
                c.drawCentredString(0, 0, s)
            else:
                c.drawString(0, 0, s)
            c.restoreState()
            return
        if align == "center":
            c.drawCentredString(px, py, s)
        elif align == "right":
            c.drawRightString(px, py, s)
        else:
            c.drawString(px, py, s)

    # фоновая сетка
    c.setStrokeColor(HexColor("#E8ECF1"))
    c.setLineWidth(0.3)
    for gx in range(0, int(w_pt), int(10 * mm)):
        c.line(gx, 0, gx, h_pt)
    for gy in range(0, int(h_pt), int(10 * mm)):
        c.line(0, gy, w_pt, gy)

    # рамка листа
    c.setStrokeColor(blue)
    c.setLineWidth(1.2)
    c.rect(10 * mm, 10 * mm, w_pt - 20 * mm, h_pt - 20 * mm)
    c.setFillColor(accent)
    c.setFont(f_bold, 7.2)
    c.drawString(16 * mm, h_pt - 15 * mm, "УЧЕБНЫЙ ШАБЛОН · геометрия условная · ФАКТИЧЕСКИЕ ОТМЕТКИ ВНОСЯТСЯ ПО ИСПОЛНИТЕЛЬНОЙ СЪЁМКЕ")
    c.setFillColor(blue)
    c.setFont(f_bold, 13)
    c.drawString(16 * mm, h_pt - 24 * mm, "ИСПОЛНИТЕЛЬНАЯ СХЕМА ПОЛОВ (шаблон)")
    c.setFillColor(muted)
    c.setFont(f_reg, 8.5)
    c.drawString(16 * mm, h_pt - 31 * mm, f"{analysis.meta.name} · {analysis.meta.object_address}")
    c.drawRightString(w_pt - 16 * mm, h_pt - 31 * mm, f"Шифр {analysis.meta.project_cipher or '—'}")

    # наружные стены
    c.setStrokeColor(wall_color)
    c.setLineWidth(2.0)
    c.rect(X(X0), Y(Y0), (X1 - X0) * scale, (Y1 - Y0) * scale)
    c.setLineWidth(0.8)
    c.rect(X(X0 + WALL), Y(Y0 + WALL), (X1 - X0 - 2 * WALL) * scale, (Y1 - Y0 - 2 * WALL) * scale)
    c.line(X(X0 + WALL), Y(CORR_Y0), X(X1 - WALL), Y(CORR_Y0))
    c.line(X(X0 + WALL), Y(CORR_Y1), X(X1 - WALL), Y(CORR_Y1))

    rooms = _room_rects()
    for rm in rooms:
        c.setLineWidth(0.7)
        c.setStrokeColor(wall_color)
        c.line(X(rm["x0"]), Y(rm["y0"]), X(rm["x0"]), Y(rm["y1"]))
        if rm["num"] == "206":
            c.line(X(rm["x1"]), Y(rm["y0"]), X(rm["x1"]), Y(rm["y1"]))
        cx, cy = (rm["x0"] + rm["x1"]) / 2, (rm["y0"] + rm["y1"]) / 2
        text(cx, cy + 600, rm["num"], size=9.5, color=blue, font=f_bold, align="center")
        text(cx, cy + 120, rm["name"], size=6.4, color=ink, align="center")
        text(cx, cy - 430, f"{format_qty(rm['area'])} м²", size=6.2, color=muted, align="center")
        # отметка уровня
        c.setStrokeColor(mark_color)
        c.setLineWidth(0.5)
        mx, my = X(cx), Y(cy - 1000)
        c.circle(mx, my, 3.2, stroke=1, fill=0)
        c.line(mx - 7, my, mx + 7, my)
        c.setFillColor(mark_color)
        c.setFont(f_reg, 5.6)
        c.drawString(mx + 9, my - 2, "±0,000")
    text((X0 + X1) / 2, (CORR_Y0 + CORR_Y1) / 2 + 250, "КОРИДОР / ХОЛЛ", size=9, color=blue, font=f_bold, align="center")
    text((X0 + X1) / 2, (CORR_Y0 + CORR_Y1) / 2 - 520, "отметка чистого пола ±0,000", size=6.2, color=mark_color, align="center")

    # оси
    xs, ys = _axes()
    c.setStrokeColor(axis_color)
    c.setLineWidth(0.5)
    c.setDash([7, 3, 1.5, 3], 0)
    for label, x in xs:
        c.line(X(x), Y(-1300), X(x), Y(15300))
    for label, y in ys:
        c.line(X(-2500), Y(y), X(37200), Y(y))
    c.setDash()
    for label, x in xs:
        px, py = X(x), Y(16050)
        c.setStrokeColor(axis_color)
        c.setLineWidth(0.5)
        c.circle(px, py, 4.2 * mm, stroke=1, fill=0)
        text(x, 16050, label, size=9, color=axis_color, font=f_bold, align="center")
        c.line(px, py - 4.2 * mm, px, Y(15300))
    for label, y in ys:
        px, py = X(-3200), Y(y)
        c.setStrokeColor(axis_color)
        c.setLineWidth(0.5)
        c.circle(px, py, 4.2 * mm, stroke=1, fill=0)
        text(-3200, y, label, size=9, color=axis_color, font=f_bold, align="center")
        c.line(px + 4.2 * mm, py, X(-2500), py)

    # размеры
    def dim_h(x1, x2, y, label):
        c.setStrokeColor(dim_color)
        c.setLineWidth(0.45)
        c.line(X(x1), Y(y), X(x2), Y(y))
        for xx in (x1, x2):
            c.line(X(xx), Y(y) - 1.6 * mm, X(xx), Y(y) + 1.6 * mm)
        text((x1 + x2) / 2, y + 260, label, size=5.6, color=dim_color, align="center")

    def dim_v(y1, y2, x, label):
        c.setStrokeColor(dim_color)
        c.setLineWidth(0.45)
        c.line(X(x), Y(y1), X(x), Y(y2))
        for yy in (y1, y2):
            c.line(X(x) - 1.6 * mm, Y(yy), X(x) + 1.6 * mm, Y(yy))
        text(x - 160, (y1 + y2) / 2, label, size=5.6, color=dim_color, align="center", rotate=90)

    dim_h(X0, X1, 17600, "36 000")
    dim_h(X0, 12000, 14100, "12 000")
    dim_h(12000, 24000, 14100, "12 000")
    dim_h(24000, X1, 14100, "12 000")
    dim_v(Y0, Y1, -4300, "13 000")
    dim_v(Y0, CORR_Y0, -1400, "5 500")
    dim_v(CORR_Y0, CORR_Y1, -1400, "2 000")
    dim_v(CORR_Y1, Y1, -1400, "5 500")

    # Таблица фактических отметок (внизу слева)
    tx, ty = 42 * mm, 22 * mm
    col_w = [10 * mm, 44 * mm, 28 * mm, 28 * mm, 22 * mm, 42 * mm]
    tw = sum(col_w)
    rh = 5.0 * mm
    rows = len(PLAN_ROOMS) + 2
    th = rows * rh
    c.setStrokeColor(grid_color)
    c.setLineWidth(0.5)
    c.rect(tx, ty, tw, th)
    c.setFillColor(blue)
    c.setFont(f_bold, 7)
    c.drawString(tx, ty + th + 2.2 * mm, "ВЕДОМОСТЬ ФАКТИЧЕСКИХ ОТМЕТОК И ОТКЛОНЕНИЙ")
    headers = ["№", "Помещение", "Проект. отм., м", "Факт. отм., м", "Откл., мм", "Примечание"]
    for i in range(1, rows):
        c.line(tx, ty + th - i * rh, tx + tw, ty + th - i * rh)
    xx = tx
    for w in [0] + col_w[:-1]:
        xx += w
        c.line(xx, ty, xx, ty + th)
    xx = tx
    for w, h in zip(col_w, headers):
        c.setFillColor(HexColor("#E8EEF5"))
        c.rect(xx + 0.3, ty + th - rh + 0.3, w - 0.6, rh - 0.6, stroke=0, fill=1)
        c.setFillColor(blue)
        c.setFont(f_bold, 6.2)
        c.drawCentredString(xx + w / 2, ty + th - rh / 2 - 2, h)
        xx += w
    for i, (num, name, area) in enumerate(PLAN_ROOMS):
        yy = ty + th - (i + 1.5) * rh
        vals = [num, name, "±0,000", "", "", ""]
        xx = tx
        for w, v in zip(col_w, vals):
            if i % 2 == 0:
                c.setFillColor(HexColor("#F7F9FB"))
                c.rect(xx + 0.3, yy - rh / 2 + 0.2, w - 0.6, rh - 0.4, stroke=0, fill=1)
            c.setFillColor(ink)
            c.setFont(f_reg, 6.2)
            if v:
                if v == name:
                    c.drawString(xx + 1.5 * mm, yy - 2, v)
                else:
                    c.drawCentredString(xx + w / 2, yy - 2, v)
            xx += w
    yy = ty + th - (len(PLAN_ROOMS) + 1.5) * rh
    c.setFillColor(muted)
    c.setFont(f_bold, 6.2)
    c.drawString(tx + 11 * mm, yy - 2, "Итого / среднее отклонение (заполняется по съёмке)")
    xx = tx + sum(col_w[:4])
    c.line(xx, ty, xx, ty + rh)
    c.line(xx + col_w[4], ty, xx + col_w[4], ty + rh)

    # Примечания (справа вверху, над штампом)
    nx, ny = 236 * mm, 121 * mm
    notes = [
        ("ПРИМЕЧАНИЯ", f_bold, accent, 7.2),
        ("1. Геометрия, оси и нумерация помещений — условные.", f_reg, ink, 6.4),
        ("   Замените на рабочий чертёж проекта (КР-14).", f_reg, ink, 6.4),
        ("2. Фактические отметки и отклонения внесите по", f_reg, ink, 6.4),
        ("   результатам исполнительной съёмки.", f_reg, ink, 6.4),
        ("3. Схема выполняется по ГОСТ Р 51872-2024 и подписывается", f_reg, ink, 6.4),
        ("   представителями подрядчика и строительного контроля.", f_reg, ink, 6.4),
        ("4. DXF-версия: Исполнительная_схема_полов_шаблон.dxf", f_reg, muted, 6.2),
        ("5. Черновик ПТО-Агента. Проверить перед подписанием.", f_bold, accent, 6.2),
    ]
    for i, (line_, font_, color_, size_) in enumerate(notes):
        c.setFont(font_, size_)
        c.setFillColor(color_)
        c.drawString(nx, ny - i * 4.4 * mm, line_)

    # Основная надпись (штамп) внизу справа
    sx, sy, sw, sh = 236 * mm, 22 * mm, 170 * mm, 42 * mm
    c.setStrokeColor(blue)
    c.setLineWidth(1.0)
    c.rect(sx, sy, sw, sh)
    c.setLineWidth(0.5)
    c.line(sx, sy + 26 * mm, sx + sw, sy + 26 * mm)
    c.line(sx + 34 * mm, sy, sx + 34 * mm, sy + 26 * mm)
    c.setFillColor(blue)
    c.setFont(f_bold, 8.2)
    c.drawCentredString(sx + sw / 2, sy + sh - 5.2 * mm, "ИСПОЛНИТЕЛЬНАЯ СХЕМА ПОЛОВ")
    c.setFont(f_reg, 6.8)
    c.setFillColor(ink)
    c.drawCentredString(sx + sw / 2, sy + 32.2 * mm, analysis.meta.name[:82])
    c.drawCentredString(sx + sw / 2, sy + 28.4 * mm, f"Шифр {analysis.meta.project_cipher or '—'} · Договор № {analysis.meta.contract_number or '—'} · {analysis.meta.object_address[:70]}")
    c.setFillColor(muted)
    c.setFont(f_bold, 6.3)
    c.drawCentredString(sx + 17 * mm, sy + 20.5 * mm, "Стадия РД")
    c.drawCentredString(sx + 17 * mm, sy + 13.0 * mm, "Лист 1 · Листов 1")
    c.setFillColor(accent)
    c.setFont(f_bold, 5.8)
    c.drawCentredString(sx + 17 * mm, sy + 4.5 * mm, "ШАБЛОН · ПТО-Агент")
    for i, role in enumerate(["Выполнил", "Проверил", "Согласовано"]):
        yy = sy + 20.5 * mm - i * 8.0 * mm
        c.setFillColor(muted)
        c.setFont(f_bold, 6.3)
        c.drawString(sx + 38 * mm, yy, role)
        c.setStrokeColor(grid_color)
        c.setLineWidth(0.4)
        c.line(sx + 72 * mm, yy - 1.0 * mm, sx + 124 * mm, yy - 1.0 * mm)
        c.line(sx + 132 * mm, yy - 1.0 * mm, sx + 166 * mm, yy - 1.0 * mm)
        c.setFillColor(muted)
        c.setFont(f_reg, 5.2)
        c.drawString(sx + 72 * mm, yy - 3.8 * mm, "подпись")
        c.drawString(sx + 132 * mm, yy - 3.8 * mm, "ФИО / дата")

    c.setFont(f_reg, 6.2)
    c.setFillColor(muted)
    c.drawRightString(w_pt - 14 * mm, 14 * mm, "ПТО-Агент · шаблон исполнительной схемы · стр. 1")
    c.showPage()
    c.save()
    return path


def build_schemes(analysis: ProjectAnalysis, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    dxf = build_floor_scheme_dxf(analysis, out_dir / "Исполнительная_схема_полов_шаблон.dxf")
    pdf = build_floor_scheme_pdf(analysis, out_dir / "Исполнительная_схема_полов_шаблон.pdf")
    readme = out_dir / "README_как_заполнять_схему.txt"
    readme.write_text(
        "ИСПОЛНИТЕЛЬНАЯ СХЕМА ПОЛОВ — ШАБЛОН\n"
        "====================================\n\n"
        "1. Исполнительная_схема_полов_шаблон.dxf откройте в AutoCAD (или nanoCAD, BricsCAD, LibreCAD).\n"
        "   Слои: AXIS (оси), WALLS (стены), ROOMS, TEXT, DIM (размеры), MARKS (отметки), TABLE, STAMP.\n"
        "2. Геометрия и нумерация помещений в шаблоне условные. Подложите рабочий чертёж КР-14\n"
        "   (или актуальный план этажа) и перенесите контуры помещений.\n"
        "3. Внесите фактические отметки чистого пола по результатам исполнительной съёмки\n"
        "   в таблицу «Ведомость фактических отметок и отклонений» и на план.\n"
        "4. Проверьте допуски и отклонения по рабочей документации и СП 29.13330.2011 / СП 71.13330.2017.\n"
        "5. Подпишите схему у представителей лица, осуществляющего строительство, и строительного контроля.\n\n"
        "Требования к исполнительным геодезическим схемам — ГОСТ Р 51872-2024.\n"
        "Состав исполнительной документации — приказ Минстроя России от 16.05.2023 № 344/пр.\n\n"
        "PDF-версия шаблона приложена для просмотра и печати: Исполнительная_схема_полов_шаблон.pdf.\n"
        "Шаблон не содержит фактических отметок: их нельзя получить из сметы или ведомости объёмов работ — только из исполнительной съёмки.\n",
        encoding="utf-8",
    )
    return [dxf, pdf, readme]
