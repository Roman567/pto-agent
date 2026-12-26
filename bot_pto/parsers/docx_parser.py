from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from docx import Document

from ..models import ParsedDoc, Signatory
from ..textutil import clean_space, parse_date
from .table_parser import parse_table

SIGNER_ROLE_KEYS = {
    "customer_control": "customer_control",
    "builder_control": "builder_control",
    "builder": "builder",
    "designer": "designer",
    "executor": "executor",
}


def parse_docx(path: str | Path, filename: str | None = None) -> ParsedDoc:
    path = Path(path)
    filename = filename or path.name
    doc = ParsedDoc(filename=filename, method="table")
    try:
        document = Document(str(path))
    except Exception as exc:  # noqa: BLE001
        doc.warnings.append(f"Не удалось открыть DOCX: {exc}")
        return doc

    paragraphs = [clean_space(p.text) for p in document.paragraphs if clean_space(p.text)]
    full_text = "\n".join(paragraphs)
    doc.raw_text = full_text[:120_000]
    doc.stats["tables"] = len(document.tables)
    doc.stats["paragraphs"] = len(paragraphs)

    meta: dict[str, Any] = {}
    stages: list[dict[str, Any]] = []
    items = []
    materials = []
    warnings: list[str] = []

    _extract_contract_meta(paragraphs, full_text, meta)

    for tno, table in enumerate(document.tables):
        rows = [[cell.text for cell in row.cells] for row in table.rows]
        if not rows:
            continue
        stage_rows = _try_parse_stages(rows)
        if stage_rows:
            stages.extend(stage_rows)
            continue
        signer_rows = _try_parse_signatories(rows)
        if signer_rows:
            meta.setdefault("signatories", {}).update(signer_rows)
            continue
        parsed = parse_table(rows, source=f"{filename} / таблица {tno + 1}")
        if parsed["kind"] in ("estimate", "vor", "materials") and parsed["kind"] != "unknown":
            items.extend(parsed["items"])
            materials.extend(parsed["materials"])
            warnings.extend(parsed["warnings"])

    doc.items = items
    doc.materials = materials
    doc.meta = meta
    doc.stages = stages
    doc.warnings = warnings

    low_name = filename.lower()
    if "договор" in low_name or "контракт" in low_name or "договор подряда" in full_text[:500].lower() or stages or meta.get("contract_number"):
        doc.kind = "contract"
    elif materials and not items:
        doc.kind = "materials"
    elif items:
        doc.kind = "estimate" if any(i.unit_price is not None for i in items) else "vor"
    else:
        doc.kind = "unknown"
        if not full_text:
            doc.warnings.append("DOCX пустой или содержит только изображения")
    doc.title = meta.get("name", "")
    doc.stats["items_count"] = len(doc.items)
    doc.stats["stages_count"] = len(stages)
    return doc


def _extract_contract_meta(paragraphs: list[str], full_text: str, meta: dict[str, Any]) -> None:
    flat = full_text
    m = re.search(r"Договор(?:а)?(?:\s+подряда)?\s*№\s*([^\s,]+)(?:\s+от\s+(\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4}))?", flat, re.I)
    if m:
        meta["contract_number"] = m.group(1).strip(".,")
        if m.group(2):
            meta["contract_date"] = parse_date(m.group(2)) or m.group(2)
        else:
            # дата может стоять отдельной строкой ниже («г. Москва … 10.08.2026»)
            dm = re.search(r"(\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4})", flat[: m.end() + 250])
            if dm:
                meta["contract_date"] = parse_date(dm.group(1)) or dm.group(1)
    m = re.search(r"г\.\s*([А-Яа-яЁё-]+)\s*,?\s*«?(\d{1,2})»?\s+([а-я]+)\s+(\d{4})\s*г?\.?", flat)
    if m:
        pass
    m = re.search(r"(?:Объект|Объект капитального строительства)\s*:\s*(.+)", flat, re.I)
    if m:
        meta["name"] = clean_space(m.group(1)).strip(" .;")
    m = re.search(r"Адрес(?:\s+объекта)?\s*:\s*(.+)", flat, re.I)
    if m:
        meta["object_address"] = clean_space(m.group(1)).strip(" .;")
    for label, key in (("Заказчик", "customer"), ("Подрядчик", "contractor"), ("Проектировщик", "designer")):
        val = None
        for line in paragraphs:
            mm = re.match(rf"^{label}\s*:\s*(.+)$", line, re.I)
            if mm:
                val = clean_space(mm.group(1)).strip(" .;")
                break
        if not val:
            mm = re.search(rf"{label}\s*:\s*(.+?)(?:\n|$)", flat, re.I)
            if mm:
                val = clean_space(mm.group(1)).strip(" .;")
        if val:
            meta[key] = val
            inn = re.search(r"ИНН\s*(\d{10,12})", val)
            if inn:
                meta[f"{key}_inn"] = inn.group(1)
    # НДС
    if re.search(r"без\s+НДС|НДС\s+не\s+облагается|не\s+облагается\s+НДС", flat, re.I):
        meta["vat_included"] = False
        meta["vat_rate"] = 0.0
    else:
        m = re.search(r"НДС[^.\n]{0,30}?(\d{1,2}(?:[.,]\d+)?)\s*%", flat, re.I)
        if m:
            meta["vat_rate"] = float(m.group(1).replace(",", "."))
            meta["vat_included"] = True
        elif re.search(r"в\s+том\s+числе\s+НДС", flat, re.I):
            meta["vat_included"] = True
    m = re.search(r"Шифр(?:\s+проекта)?\s*[:—-]\s*([A-Za-zА-Яа-я0-9./_-]+)", flat)
    if m:
        meta["project_cipher"] = m.group(1).strip(".,")
    m = re.search(r"в\s+том\s+числе\s+НДС[^0-9]{0,20}([\d\s]+[.,]\d{2})", flat, re.I)
    if m:
        meta["vat_amount"] = m.group(1)


def _try_parse_stages(rows: list[list[str]]) -> list[dict[str, Any]]:
    header = " ".join(clean_space(c).lower() for c in rows[0])
    if not ("этап" in header and ("начало" in header or "срок" in header or "дата" in header)):
        return []
    stages: list[dict[str, Any]] = []
    for row in rows[1:]:
        cells = [clean_space(c) for c in row]
        if len(cells) < 4 or not any(cells):
            continue
        # № | Наименование этапа | Начало | Окончание | Стоимость
        num_raw = re.search(r"\d+", cells[0])
        start = parse_date(cells[2])
        end = parse_date(cells[3])
        if not num_raw or not start or not end:
            continue
        amount = None
        if len(cells) > 4:
            from ..textutil import parse_number

            amount = parse_number(cells[4])
        name = cells[1]
        index = int(num_raw.group())
        stages.append(
            {
                "index": index,
                "name": name,
                "period_start": start,
                "period_end": end,
                "amount": amount,
            }
        )
    return stages


def _try_parse_signatories(rows: list[list[str]]) -> dict[str, Signatory]:
    header = " ".join(clean_space(c).lower() for c in rows[0])
    if not ("роль" in header or "представитель" in header) or not ("должность" in header or "фио" in header):
        return {}
    result: dict[str, Signatory] = {}
    for row in rows[1:]:
        cells = [clean_space(c) for c in row]
        if len(cells) < 3 or not cells[0]:
            continue
        role = cells[0]
        low = role.lower()
        if "заказчик" in low:
            key = "customer_control"
        elif "проектировщик" in low:
            key = "designer"
        elif "выполнивш" in low or "исполнител" in low or "производител" in low:
            key = "executor"
        elif "по вопросам строительного контроля" in low or "строительному контролю" in low:
            key = "builder_control"
        elif "осуществляющего строительство" in low:
            key = "builder"
        else:
            key = ""
        if not key:
            continue
        position = cells[1] if len(cells) > 1 else ""
        name = cells[2] if len(cells) > 2 else ""
        document = cells[3] if len(cells) > 3 else ""
        result[key] = Signatory(role=role, name=name, position=position, document=document)
    return result
