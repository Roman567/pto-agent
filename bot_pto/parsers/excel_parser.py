from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from ..models import ParsedDoc
from .table_parser import extract_meta_from_rows, parse_table


def guess_kind_from_filename(filename: str) -> str | None:
    name = filename.lower().replace("ё", "е")
    if "смет" in name or "лср" in name or "расчет" in name or "расчёт" in name:
        return "estimate"
    if "вор" in name or "объем" in name or "объём" in name or ("ведомост" in name and "работ" in name):
        return "vor"
    if "материал" in name or "спецификац" in name or "ведомост" in name and "ресурс" in name:
        return "materials"
    return None


def parse_excel(path: str | Path, filename: str | None = None) -> ParsedDoc:
    path = Path(path)
    filename = filename or path.name
    doc = ParsedDoc(filename=filename, method="table")
    hint = guess_kind_from_filename(filename)
    try:
        wb = load_workbook(path, data_only=True, read_only=False)
    except Exception as exc:  # noqa: BLE001
        doc.kind = "unknown"
        doc.warnings.append(f"Не удалось открыть Excel: {exc}")
        return doc

    all_items = []
    all_materials = []
    all_hidden = []
    all_sections: list[str] = []
    warnings: list[str] = []
    meta: dict[str, Any] = {}
    kinds: list[str] = []
    sheet_infos = []

    for ws in wb.worksheets:
        rows = [[cell.value for cell in row] for row in ws.iter_rows()]
        if not rows:
            continue
        # ищем таблицу на листе; если на листе несколько таблиц — берём первую с данными
        table = parse_table(rows, source=f"{filename} / {ws.title}", hint_kind=hint)
        sheet_meta = extract_meta_from_rows(rows)
        for k, v in sheet_meta.items():
            meta.setdefault(k, v)
        if table["kind"] == "unknown":
            continue
        kinds.append(table["kind"])
        sheet_infos.append(
            {
                "sheet": ws.title,
                "kind": table["kind"],
                "rows": len(rows),
                "items": len(table["items"]),
                "materials": len(table["materials"]),
            }
        )
        all_items.extend(table["items"])
        all_materials.extend(table["materials"])
        all_hidden.extend(table["hidden_works"])
        for s in table["sections"]:
            if s not in all_sections:
                all_sections.append(s)
        warnings.extend(table["warnings"])

    doc.items = all_items
    doc.materials = all_materials
    doc.hidden_works = all_hidden
    doc.sections = all_sections
    doc.meta = meta
    doc.warnings = warnings
    doc.stats = {"sheets": sheet_infos, "sheets_count": len(sheet_infos)}

    # итоговый тип документа
    if hint in ("estimate", "vor", "materials") and all_items or hint == "materials" and all_materials:
        doc.kind = hint
    elif "estimate" in kinds and all_items:
        doc.kind = "estimate"
    elif all_materials and not all_items:
        doc.kind = "materials"
    elif all_items:
        doc.kind = "vor"
    else:
        doc.kind = "unknown"
        doc.warnings.append("В файле не найдена таблица с позициями (нужны колонки: наименование, ед. изм., количество)")

    # если смета без цен — это ВОР
    if doc.kind == "estimate" and all_items and all(i.unit_price is None for i in all_items):
        doc.kind = "vor"
        doc.warnings.append("В таблице нет цен — документ распознан как ведомость объёмов работ")

    if doc.sections:
        doc.title = doc.sections[0]
    total = sum(i.total or 0 for i in doc.items)
    doc.stats["total"] = round(total, 2)
    doc.stats["items_count"] = len(doc.items)
    doc.stats["materials_count"] = len(doc.materials)
    _dedupe_items(doc)
    return doc


def _dedupe_items(doc: ParsedDoc) -> None:
    """Убирает полные дубли, если один и тот же лист был прочитан дважды."""
    seen = set()
    unique = []
    for item in doc.items:
        key = (item.source, item.name, item.qty, item.unit_price)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    doc.items = unique


def extract_text_from_excel(path: str | Path, max_rows: int = 400) -> str:
    """Текстовое представление книги — для ИИ-разбора нестандартных файлов."""
    wb = load_workbook(path, data_only=True, read_only=True)
    chunks: list[str] = []
    for ws in wb.worksheets:
        chunks.append(f"=== Лист: {ws.title} ===")
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= max_rows:
                chunks.append("… (обрезано)")
                break
            vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
            if vals:
                chunks.append(" | ".join(vals))
    return "\n".join(chunks)
