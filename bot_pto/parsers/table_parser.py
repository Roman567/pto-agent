"""Табличный разбор: превращает матрицу строк (из XLSX/PDF/DOCX) в позиции сметы, ВОР или материалов."""
from __future__ import annotations

import re
from typing import Any

from ..models import HiddenWorkDoc, Material, ParsedItem
from ..normbase import normalize_unit
from ..textutil import clean_space, normalize_name, parse_number

SECTION_RE = re.compile(r"^(раздел|глава|часть)\s*\d+", re.I)
TOTAL_RE = re.compile(r"^(итого|всего|ндс|в том числе|сметная стоимость|всего по|всего с|итого по)", re.I)
STOP_RE = re.compile(r"^(всего по смете|всего с ндс|ндс\b|сметная стоимость|итого по смете|всего по акту|итого по акту)", re.I)


def _norm_cell(value: Any) -> str:
    return normalize_name(value)


def find_header(rows: list[list[Any]]) -> tuple[int, dict[str, int], list[str]] | None:
    """Ищет строку заголовка таблицы. Возвращает (индекс, карта колонок, подписи)."""
    best: tuple[int, dict[str, int], list[str]] | None = None
    best_score = 0
    limit = min(len(rows), 80)
    for idx in range(limit):
        row = rows[idx]
        cells = [clean_space(c) for c in row]
        if sum(1 for c in cells if c) < 3:
            continue
        # иногда заголовок занимает две строки: склеиваем со следующей
        variants = [cells]
        if idx + 1 < len(rows):
            nxt = [clean_space(c) for c in rows[idx + 1]]
            if sum(1 for c in nxt if c) >= 2 and not any(parse_number(c) is not None and len(c) < 15 for c in nxt[:3]):
                joined = []
                for a, b in zip(cells + [""] * len(nxt), nxt + [""] * len(cells)):
                    joined.append((a + " " + b).strip())
                variants.append(joined)
        for variant in variants:
            colmap = map_columns(variant)
            score = 0
            if "name" in colmap:
                score += 3
            if "unit" in colmap:
                score += 2
            if "qty" in colmap:
                score += 2
            if "price" in colmap:
                score += 2
            if "quality" in colmap:
                score += 2
            if "materials" in colmap:
                score += 3
            if "next_works" in colmap:
                score += 3
            if "num" in colmap:
                score += 1
            if score > best_score and score >= 6:
                best_score = score
                best = (idx, colmap, variant)
    return best


def map_columns(header: list[str]) -> dict[str, int]:
    colmap: dict[str, int] = {}
    header_joined = " ".join(_norm_cell(h) for h in header)
    is_hidden_header = "скрыт" in header_joined or "последующ" in header_joined or "разрешается" in header_joined
    for i, raw in enumerate(header):
        h = _norm_cell(raw)
        if not h:
            continue
        # скрытые работы / специальные таблицы
        if is_hidden_header:
            if "наименован" in h and ("скрыт" in h or "работ" in h) and "материал" not in h:
                colmap.setdefault("hidden_name", i)
                continue
            if "материал" in h:
                colmap.setdefault("materials", i)
                continue
            if "последующ" in h or "разрешается" in h:
                colmap.setdefault("next_works", i)
                continue
            if "норматив" in h or "основани" in h:
                colmap.setdefault("norm", i)
                continue
            if "лист" in h or "чертеж" in h:
                colmap.setdefault("sheet_ref", i)
                continue
        if "документ" in h and ("качеств" in h or "соответств" in h):
            colmap.setdefault("quality", i)
        if "сертификат" in h or "паспорт" in h:
            colmap.setdefault("quality", i)
        if "применен" in h:
            colmap.setdefault("application", i)
        if "раздел" in h or "этап" in h or "глава" in h:
            colmap.setdefault("section", i)
        if h in ("№", "n", "№ п/п", "п/п", "номер по порядку", "номер") or h.startswith("№ "):
            colmap.setdefault("num", i)
        if "позиц" in h and "смет" in h:
            colmap.setdefault("pos", i)
        if "шифр" in h or "расценк" in h or "норматив" in h or h == "код":
            if "океи" not in h:
                colmap.setdefault("code", i)
        if "наименован" in h and "раздел" not in h and "объект" not in h:
            colmap.setdefault("name", i)
        if "ед" in h and ("изм" in h or h in ("ед", "ед.", "единица")):
            colmap.setdefault("unit", i)
        if "кол" in h and "позиц" not in h:
            colmap.setdefault("qty", i)
        if ("цена" in h or "за единицу" in h or "единичн" in h) and "стоимост" not in h:
            colmap.setdefault("price", i)
        if ("сумма" in h or ("стоимост" in h and "за единицу" not in h) or "всего" in h) and "цена" not in h:
            if "позиц" not in h:
                colmap.setdefault("total", i)
        if "примечан" in h:
            colmap.setdefault("note", i)
    # эвристики, если заголовки нестандартные
    if "name" not in colmap:
        for i, raw in enumerate(header):
            h = _norm_cell(raw)
            if any(k in h for k in ("работы", "затрат", "материал", "оборудован")) and i not in colmap.values():
                colmap["name"] = i
                break
    if "unit" not in colmap and "name" in colmap:
        for i, raw in enumerate(header):
            h = _norm_cell(raw)
            if h in ("ед", "ед.", "единица", "единицы") and i not in colmap.values():
                colmap["unit"] = i
                break
    return colmap


def detect_table_kind(colmap: dict[str, int], header: list[str], hint: str | None = None) -> str:
    header_text = " ".join(_norm_cell(h) for h in header)
    if "hidden_name" in colmap or "next_works" in colmap or "norm" in colmap:
        return "hidden"
    if "quality" in colmap or "application" in colmap:
        return "materials"
    if "price" in colmap and ("total" in colmap or "qty" in colmap):
        return "estimate"
    if hint == "materials":
        return "materials"
    if hint in ("estimate", "vor"):
        return "estimate" if "price" in colmap else "vor"
    if "цена" in header_text or "расценк" in header_text:
        return "estimate"
    if "материал" in header_text and "кол" in header_text:
        return "materials"
    return "vor"


def _cell(row: list[Any], colmap: dict[str, int], key: str) -> Any:
    i = colmap.get(key)
    if i is None or i >= len(row):
        return None
    return row[i]


def parse_table(
    rows: list[list[Any]],
    source: str,
    hint_kind: str | None = None,
    default_section: str = "",
) -> dict[str, Any]:
    """Разбирает одну таблицу. Возвращает словарь с kind, items/materials/hidden_works, warnings."""
    result: dict[str, Any] = {
        "kind": "unknown",
        "items": [],
        "materials": [],
        "hidden_works": [],
        "sections": [],
        "warnings": [],
        "header_idx": None,
        "header": [],
        "colmap": {},
        "rows_seen": 0,
    }
    found = find_header(rows)
    if not found:
        return result
    header_idx, colmap, header = found
    kind = detect_table_kind(colmap, header, hint_kind)
    result.update(kind=kind, header_idx=header_idx, header=header, colmap=colmap)
    section = default_section
    items: list[ParsedItem] = []
    materials: list[Material] = []
    hidden: list[HiddenWorkDoc] = []
    warnings: list[str] = []
    seq = 0

    for ridx in range(header_idx + 1, len(rows)):
        row = [c for c in rows[ridx]]
        if not any(clean_space(c) for c in row):
            continue
        joined = " ".join(clean_space(c) for c in row if clean_space(c))
        first_vals = [clean_space(c) for c in row[:3] if clean_space(c)]
        first = first_vals[0] if first_vals else ""

        # строка раздела
        section_cell = clean_space(_cell(row, colmap, "section"))
        if section_cell and not parse_number(_cell(row, colmap, "qty")) is not None:
            section = re.sub(r"^(раздел|глава|часть)\s*\d+[.:)\s-]*", "", section_cell, flags=re.I).strip() or section_cell
            if section not in result["sections"]:
                result["sections"].append(section)
            continue
        if SECTION_RE.match(joined) and parse_number(_cell(row, colmap, "qty")) is None:
            section = re.sub(r"^(раздел|глава|часть)\s*\d+[.:)\s-]*", "", joined, flags=re.I).strip()
            if section and section not in result["sections"]:
                result["sections"].append(section)
            continue

        if STOP_RE.match(joined):
            # «Всего по смете», «НДС», «Всего с НДС» — конец таблицы
            if not _cell(row, colmap, "name") or not parse_number(_cell(row, colmap, "qty")) is not None:
                break
        if TOTAL_RE.match(joined) and parse_number(_cell(row, colmap, "qty")) is None:
            continue

        if kind == "hidden":
            name = clean_space(_cell(row, colmap, "hidden_name") or _cell(row, colmap, "name"))
            if not name or TOTAL_RE.match(name) or name.lower().startswith("наименование"):
                continue
            hidden.append(
                HiddenWorkDoc(
                    name=name,
                    materials=clean_space(_cell(row, colmap, "materials")),
                    next_works=clean_space(_cell(row, colmap, "next_works")),
                    norm_basis=clean_space(_cell(row, colmap, "norm")),
                    sheet_ref=clean_space(_cell(row, colmap, "sheet_ref")),
                    source=f"{source}, строка {ridx + 1}",
                )
            )
            continue

        name = clean_space(_cell(row, colmap, "name"))
        unit_raw = clean_space(_cell(row, colmap, "unit"))
        qty_val = parse_number(_cell(row, colmap, "qty"))
        if not name:
            # возможно, строка-подзаголовок (текст в первой колонке); служебные примечания пропускаем
            candidate = first_vals[0] if first_vals else ""
            low_candidate = candidate.lower()
            looks_like_note = bool(
                re.search(r"[.;:]$", candidate)
                or any(k in low_candidate for k in ("демо-проект", "примечан", "проверк", "сформирован", "итого", "всего"))
            )
            if candidate and 3 < len(candidate) <= 70 and qty_val is None and not looks_like_note and not re.search(r"\d", joined[-6:]):
                section = candidate.strip(" .:-")
                if section not in result["sections"]:
                    result["sections"].append(section)
            continue
        if TOTAL_RE.match(name) or TOTAL_RE.match(first):
            continue
        if qty_val is None:
            if len(name) > 3 and not unit_raw:
                # подзаголовок без количества — считаем разделом
                section = name.strip(" .:-")
                if section not in result["sections"]:
                    result["sections"].append(section)
            elif any(ch.isdigit() for ch in name):
                warnings.append(f"Строка {ridx + 1}: не распознано количество для «{name[:60]}» — пропущено")
            continue
        if not unit_raw:
            warnings.append(f"Строка {ridx + 1}: не указана единица измерения для «{name[:60]}» — пропущено")
            continue
        unit = normalize_unit(unit_raw)
        seq += 1
        num_raw = _cell(row, colmap, "num")
        pos_num = parse_number(num_raw)
        pos = int(pos_num) if pos_num is not None and abs(pos_num - round(pos_num)) < 1e-9 else seq
        code = clean_space(_cell(row, colmap, "code"))
        if kind == "materials":
            quality = clean_space(_cell(row, colmap, "quality"))
            application = clean_space(_cell(row, colmap, "application"))
            materials.append(
                Material(
                    name=name,
                    unit=unit,
                    qty=qty_val,
                    quality_doc=quality,
                    application=application,
                    source=f"{source}, строка {ridx + 1}",
                )
            )
        else:
            price_val = parse_number(_cell(row, colmap, "price")) if "price" in colmap else None
            total_val = parse_number(_cell(row, colmap, "total")) if "total" in colmap else None
            if kind == "estimate" and price_val is None:
                warnings.append(f"Строка {ridx + 1}: не распознана цена для «{name[:60]}»")
            items.append(
                ParsedItem(
                    name=name,
                    unit=unit,
                    qty=qty_val,
                    section=section,
                    pos=pos,
                    code=code,
                    unit_price=price_val,
                    total=total_val if total_val is not None else (round(qty_val * price_val, 2) if price_val is not None else None),
                    source=f"{source}, строка {ridx + 1}",
                    kind="work",
                )
            )
    result["items"] = items
    result["materials"] = materials
    result["hidden_works"] = hidden
    result["warnings"] = warnings
    result["rows_seen"] = len(rows)
    return result


def extract_meta_from_rows(rows: list[list[Any]]) -> dict[str, Any]:
    """Ищет в шапке таблицы название объекта, заказчика, подрядчика, договор."""
    meta: dict[str, Any] = {}
    lines: list[str] = []
    for row in rows[:30]:
        for cell in row:
            text = clean_space(cell)
            if text:
                lines.append(text)
    for text in lines:
        low = text.lower()
        m = re.search(r"объект[:\s]+(.+)", text, re.I)
        if m and "object_address" not in meta and len(m.group(1)) > 4:
            meta["object_address"] = clean_space(m.group(1))
        m = re.search(r"заказчик[:\s]+(.+)", text, re.I)
        if m and "customer" not in meta and len(m.group(1)) > 2:
            meta["customer"] = clean_space(m.group(1))
        m = re.search(r"подрядчик[:\s]+(.+)", text, re.I)
        if m and "contractor" not in meta and len(m.group(1)) > 2:
            meta["contractor"] = clean_space(m.group(1))
        m = re.search(r"договор[^\d№]*№\s*([^\s]+)\s+от\s+(\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4})", text, re.I)
        if m and "contract_number" not in meta:
            meta["contract_number"] = m.group(1).strip(",")
            meta["contract_date"] = m.group(2)
        if ("капитальный ремонт" in low or "ремонт" in low or "строительство" in low) and "name" not in meta:
            candidate = ""
            if ":" in text and re.search(r"ремонт\s*:", text, re.I):
                tail = clean_space(text.split(":", 1)[1]).strip(" .")
                if len(tail) > 8:
                    candidate = tail
            if not candidate:
                m2 = re.search(r"((?:капитальный|текущий)\s+ремонт\s+[^,\n]{4,120}|строительство\s+[^,\n]{4,120})", text, re.I)
                if m2:
                    candidate = clean_space(m2.group(1)).strip(" .")
            if candidate and not re.search(r"смета|ведомость|расч[её]т", candidate.lower()):
                meta["name"] = candidate[0].upper() + candidate[1:]
    return meta
