from __future__ import annotations

from pathlib import Path

from ..models import ParsedDoc
from .docx_parser import parse_docx
from .excel_parser import extract_text_from_excel, parse_excel
from .pdf_parser import parse_pdf

SUPPORTED_EXTENSIONS = {".xlsx", ".xlsm", ".pdf", ".docx", ".csv", ".txt", ".dxf", ".dwg", ".png", ".jpg", ".jpeg"}


def parse_file(path: str | Path, filename: str | None = None) -> ParsedDoc:
    path = Path(path)
    filename = filename or path.name
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        return parse_excel(path, filename)
    if ext == ".pdf":
        return parse_pdf(path, filename)
    if ext == ".docx":
        return parse_docx(path, filename)
    if ext == ".csv":
        return _parse_csv(path, filename)
    if ext == ".txt":
        return _parse_txt(path, filename)
    if ext in (".dxf", ".dwg"):
        doc = ParsedDoc(filename=filename, kind="drawing", notes="Чертёж AutoCAD")
        doc.warnings.append(
            "DWG/DXF принят как чертёж. Автоматическое чтение штампов и выносок DWG появится в следующей версии; "
            "для расчёта объёмов загрузите ВОР/смету, а чертёж используйте как основание для исполнительных схем."
        )
        return doc
    if ext in (".png", ".jpg", ".jpeg"):
        doc = ParsedDoc(filename=filename, kind="image", notes="Скан/изображение")
        doc.warnings.append("Изображение сохранено. Для надёжного распознавания загрузите PDF с текстовым слоем или XLSX.")
        return doc
    doc = ParsedDoc(filename=filename, kind="unknown")
    doc.warnings.append(f"Формат {ext or 'без расширения'} не поддерживается. Поддерживаются: XLSX, PDF, DOCX, CSV, TXT, DXF.")
    return doc


def _parse_csv(path: Path, filename: str) -> ParsedDoc:
    from openpyxl import Workbook
    import csv
    import tempfile

    doc = ParsedDoc(filename=filename)
    try:
        raw = path.read_bytes()
        text = None
        for enc in ("utf-8-sig", "cp1251", "utf-8"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise ValueError("не удалось определить кодировку")
        rows = list(csv.reader(text.splitlines(), delimiter=";"))
        if len(rows) < 2 or all(len(r) <= 1 for r in rows):
            rows = list(csv.reader(text.splitlines(), delimiter=","))
        # сохраняем как xlsx во временный файл и переиспользуем excel-парсер
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        wb = Workbook()
        ws = wb.active
        ws.title = "Лист1"
        for row in rows:
            ws.append(row)
        wb.save(tmp_path)
        doc = parse_excel(tmp_path, filename)
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return doc
    except Exception as exc:  # noqa: BLE001
        doc.kind = "unknown"
        doc.warnings.append(f"Не удалось разобрать CSV: {exc}")
        return doc


def _parse_txt(path: Path, filename: str) -> ParsedDoc:
    doc = ParsedDoc(filename=filename, kind="text" if "проект" not in filename.lower() else "project")
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1251", "utf-8"):
        try:
            doc.raw_text = raw.decode(enc)[:120_000]
            break
        except UnicodeDecodeError:
            continue
    doc.notes = f"Текст, {len(doc.raw_text)} символов"
    doc.stats["text_length"] = len(doc.raw_text)
    return doc
