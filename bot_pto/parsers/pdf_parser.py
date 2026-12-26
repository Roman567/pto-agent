from __future__ import annotations

import re
from pathlib import Path
from typing import Any

try:  # PyMuPDF ≥ 1.24: новый пакет pymupdf, старый fitz оставлен для совместимости
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz  # type: ignore[no-redef]

from ..models import ParsedDoc
from ..textutil import clean_space, parse_date, parse_number
from .table_parser import parse_table


def _clean_matrix(rows: list[list[Any]]) -> list[list[str]]:
    out: list[list[str]] = []
    for row in rows:
        cells = []
        for cell in row:
            text = clean_space(str(cell or "").replace("\n", " "))
            text = re.sub(r"\s+([,;])", r"\1", text)
            text = re.sub(r"\s*-\s*(ДЕМО|С-|П-)", r"-\1", text)
            cells.append(text)
        out.append(cells)
    return out


def _merge_broken_lines(text: str) -> str:
    # PDF иногда переносит слова: «наименова-\nние» → «наименование»
    text = re.sub(r"([а-яa-z])-\s*\n\s*([а-яa-z])", r"\1\2", text, flags=re.I)
    return text


def _cell_text(page: "fitz.Page", bbox: Any) -> str:
    if not bbox:
        return ""
    text = page.get_text("text", clip=fitz.Rect(bbox)) or ""
    text = _merge_broken_lines(text)
    return clean_space(text.replace("\n", " "))


def _table_matrix(page: "fitz.Page", table: Any) -> list[list[str]]:
    """Текст таблицы по координатам ячеек: сохраняет пробелы и порядок слов.

    table.extract() в PyMuPDF иногда склеивает слова и переставляет знаки препинания;
    вырезка текста по bbox каждой ячейки даёт чистый читаемый текст.
    """
    rows: list[list[str]] = []
    for trow in getattr(table, "rows", []):
        cells = getattr(trow, "cells", None)
        if not cells:
            continue
        rows.append([_cell_text(page, bbox) for bbox in cells])
    if len(rows) >= 2 and max((len(r) for r in rows), default=0) >= 2:
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        return rows
    raise ValueError("table.rows недоступны")


def parse_pdf(path: str | Path, filename: str | None = None) -> ParsedDoc:
    path = Path(path)
    filename = filename or path.name
    doc = ParsedDoc(filename=filename, method="table")
    try:
        pdf = fitz.open(path)
    except Exception as exc:  # noqa: BLE001
        doc.warnings.append(f"Не удалось открыть PDF: {exc}")
        return doc

    text_pages: list[str] = []
    all_items = []
    all_materials = []
    all_hidden = []
    warnings: list[str] = []
    table_stats: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    sections: list[str] = []

    try:
        doc.pages = pdf.page_count
        for pno, page in enumerate(pdf):
            page_text = _merge_broken_lines(page.get_text("text") or "")
            text_pages.append(page_text)
            # метаданные со страницы
            _extract_meta_from_text(page_text, meta)

            try:
                finder = page.find_tables()
                tables = list(getattr(finder, "tables", []) or [])
            except Exception as exc:  # noqa: BLE001
                tables = []
                warnings.append(f"Стр. {pno + 1}: таблицы не распознаны автоматически ({exc})")

            for tno, table in enumerate(tables):
                try:
                    matrix = _table_matrix(page, table)
                except Exception:  # noqa: BLE001
                    try:
                        matrix = _clean_matrix(table.extract())
                    except Exception:  # noqa: BLE001
                        continue
                if len(matrix) < 2:
                    continue
                parsed = parse_table(matrix, source=f"{filename} / стр. {pno + 1} / таблица {tno + 1}")
                if parsed["kind"] == "unknown":
                    continue
                table_stats.append(
                    {
                        "page": pno + 1,
                        "kind": parsed["kind"],
                        "items": len(parsed["items"]),
                        "materials": len(parsed["materials"]),
                        "hidden_works": len(parsed["hidden_works"]),
                        "header": parsed["header"][:8],
                    }
                )
                all_items.extend(parsed["items"])
                all_materials.extend(parsed["materials"])
                all_hidden.extend(parsed["hidden_works"])
                warnings.extend(parsed["warnings"])
                for s in parsed["sections"]:
                    if s not in sections:
                        sections.append(s)
    finally:
        pdf.close()

    raw_text = "\n\n".join(text_pages)
    doc.raw_text = raw_text[:120_000]
    doc.items = all_items
    doc.materials = all_materials
    doc.hidden_works = all_hidden
    doc.warnings = warnings
    doc.meta = meta
    doc.sections = sections
    doc.stats = {"tables": table_stats, "text_length": len(raw_text), "pages": doc.pages}

    name_low = filename.lower()
    if any(k in name_low for k in ("смет", "лср")):
        doc.kind = "estimate" if any(i.unit_price is not None for i in all_items) else "vor"
    elif any(k in name_low for k in ("вор", "объем", "объём")) or "ведомость объемов" in raw_text[:500].lower():
        doc.kind = "vor"
    elif "договор" in name_low or "контракт" in name_low:
        doc.kind = "contract"
    elif all_hidden or all_materials or any(k in name_low for k in ("проект", "документац", "кр", "рд", "альбом", "чертеж")):
        doc.kind = "project"
    elif all_items and any(i.unit_price is not None for i in all_items):
        doc.kind = "estimate"
    elif all_items:
        doc.kind = "vor"
    else:
        doc.kind = "project" if len(raw_text) > 100 else "unknown"
        if doc.kind == "unknown":
            doc.warnings.append("В PDF не найден текстовый слой. Скан нужно распознать (OCR) или загрузить XLSX/PDF с текстом.")
        else:
            doc.warnings.append("В PDF не найдены таблицы — данные попробует извлечь ИИ (если подключён).")

    doc.title = meta.get("name", "")
    doc.stats["items_count"] = len(doc.items)
    doc.stats["materials_count"] = len(doc.materials)
    doc.stats["hidden_works_count"] = len(doc.hidden_works)
    return doc


def _extract_meta_from_text(text: str, meta: dict[str, Any]) -> None:
    if not text:
        return
    flat = clean_space(text)
    m = re.search(r"Объект(?:\s+капитального\s+строительства)?\s*:\s*(.+?)(?:\s+Адрес|$)", flat, re.I)
    if m and "name" not in meta and len(m.group(1)) > 5:
        meta["name"] = clean_space(m.group(1))[:260]
    m = re.search(r"Адрес(?:\s+объекта)?\s*:\s*(.+?)(?:\s+Шифр|\s+Застройщик|\s+Заказчик|\s+Подрядчик|\s+Проектировщик|$)", flat, re.I)
    if m and "address" not in meta and len(m.group(1)) > 5:
        meta["address"] = clean_space(m.group(1))[:240]
    m = re.search(r"Шифр(?:\s+проекта)?\s*[:—-]\s*([A-Za-zА-Яа-я0-9./_-]+)", flat)
    if m and "project_cipher" not in meta:
        meta["project_cipher"] = m.group(1).strip(".,")
    m = re.search(r"Заказчик\s*:\s*(.+?)(?:\s+Подрядчик|\s+Проектировщик|$)", flat, re.I)
    if m and "customer" not in meta and len(m.group(1)) > 3:
        meta["customer"] = clean_space(m.group(1))[:200]
    m = re.search(r"Подрядчик\s*:\s*(.+?)(?:\s+Проектировщик|\s+Заказчик|$)", flat, re.I)
    if m and "contractor" not in meta and len(m.group(1)) > 3:
        meta["contractor"] = clean_space(m.group(1))[:200]
    m = re.search(r"Проектировщик\s*:\s*(.+?)(?:\s+Заказчик|\s+Подрядчик|$)", flat, re.I)
    if m and "designer" not in meta and len(m.group(1)) > 3:
        meta["designer"] = clean_space(m.group(1))[:200]
    m = re.search(r"Наименование объекта\s*:\s*(.+?)(?:\s+Адрес|$)", flat, re.I)
    if m and "name" not in meta and len(m.group(1)) > 5:
        meta["name"] = clean_space(m.group(1))[:200]


def extract_pdf_text(path: str | Path, max_chars: int = 60_000) -> str:
    pdf = fitz.open(path)
    try:
        chunks = []
        for i, page in enumerate(pdf):
            chunks.append(f"=== Страница {i + 1} ===\n{page.get_text('text') or ''}")
        return "\n".join(chunks)[:max_chars]
    finally:
        pdf.close()
