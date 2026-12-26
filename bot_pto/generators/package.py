"""Сборка полного комплекта документов и ZIP-архива."""
from __future__ import annotations

import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from ..models import ProjectAnalysis
from ..textutil import format_money
from .acts import build_ks2_workbook, build_ks3_workbook
from .aosr_docx import build_aosr_docx
from .aosr_excel import build_aosr_workbook
from .registry import build_registry_workbook
from .schemes import build_schemes
from .summary import build_summary_workbook
from .vor import build_vor_workbook

SUMMARY_NAME = "00_Сводка_и_проверка.xlsx"
VOR_NAME = "01_Ведомость_объемов_работ.xlsx"
KS2_NAME = "02_КС-2_акты_по_этапам.xlsx"
KS3_NAME = "03_КС-3_справки_по_этапам.xlsx"
AOSR_XLSX = "04_АОСР_акты_скрытых_работ.xlsx"
AOSR_DOCX = "04_АОСР_акты_скрытых_работ.docx"
REGISTRY_NAME = "05_Реестр_исполнительной_документации.xlsx"
SCHEMES_DIR = "06_Исполнительные_схемы"
PREVIEW_DIR = "_preview"

FILE_TITLES = {
    SUMMARY_NAME: ("Сводка и проверка", "Главный файл для проверки: итоги, этапы, состав комплекта, все замечания и источники", "Начните с листа «Проверка»"),
    VOR_NAME: ("Ведомость объёмов работ", "Объёмы, цены, суммы по этапам, скрытые работы и пометки расхождений", "Объёмы сверены: смета ↔ ведомость объёмов работ"),
    KS2_NAME: ("Акты КС-2 по этапам", "Отдельный лист на каждый этап: 8 граф, итоги, НДС, подписи", "Печать A4, альбомная"),
    KS3_NAME: ("Справки КС-3 по этапам", "Нарастающие итоги с начала работ и с начала года, НДС, подписи", "Печать A4, альбомная"),
    AOSR_XLSX: ("АОСР — акты скрытых работ (Excel)", "По листу на каждый акт: 7 пунктов формы, материалы, приложения, подписи", "Форма приложения № 3 к приказу 344/пр"),
    AOSR_DOCX: ("АОСР — акты скрытых работ (Word)", "Тот же состав в Word для правки и печати", "Форма приложения № 3 к приказу 344/пр"),
    REGISTRY_NAME: ("Реестр исполнительной документации", "Реестр ИД по этапам и работам + состав из 13 позиций приказа 344/пр + ведомость скрытых работ", "Что есть в комплекте и что добрать на объекте"),
}


def generate_package(
    analysis: ProjectAnalysis,
    out_dir: Path,
    zip_path: Path | None = None,
    *,
    previews: bool = True,
    project_slug: str = "project",
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    built: list[Path] = []

    built.append(build_vor_workbook(analysis, out_dir / VOR_NAME))
    built.append(build_ks2_workbook(analysis, out_dir / KS2_NAME))
    built.append(build_ks3_workbook(analysis, out_dir / KS3_NAME))
    built.append(build_aosr_workbook(analysis, out_dir / AOSR_XLSX))
    built.append(build_aosr_docx(analysis, out_dir / AOSR_DOCX))
    built.append(build_registry_workbook(analysis, out_dir / REGISTRY_NAME))

    schemes_dir = out_dir / SCHEMES_DIR
    scheme_files = build_schemes(analysis, schemes_dir)
    built.extend(scheme_files)

    # перечень для сводки
    summary_manifest: list[dict[str, Any]] = []
    for f in built:
        rel = f.relative_to(out_dir).as_posix()
        title, desc, note = FILE_TITLES.get(rel, _scheme_title(rel))
        summary_manifest.append({"name": rel, "title": title, "description": desc, "note": note, "size": f.stat().st_size})
    summary_path = out_dir / SUMMARY_NAME
    build_summary_workbook(analysis, summary_path, summary_manifest)

    # собираем манифест файлов для интерфейса
    ordered_paths = [summary_path] + [out_dir / n for n in (VOR_NAME, KS2_NAME, KS3_NAME, AOSR_DOCX, AOSR_XLSX, REGISTRY_NAME)] + scheme_files
    files_meta: list[dict[str, Any]] = []
    for f in ordered_paths:
        rel = f.relative_to(out_dir).as_posix()
        title, desc, note = FILE_TITLES.get(rel, _scheme_title(rel))
        files_meta.append({
            "id": _file_id(rel),
            "name": f.name,
            "rel": rel,
            "title": title,
            "description": desc,
            "note": note,
            "size": f.stat().st_size,
            "ext": f.suffix.lower().lstrip("."),
        })

    # ZIP
    if zip_path is None:
        zip_path = out_dir.parent / f"Комплект_ПТО_{project_slug}.zip"
    zip_path = Path(zip_path)
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in [summary_path] + built:
            rel = f.relative_to(out_dir).as_posix()
            zf.write(f, arcname=f"Комплект_ПТО/{rel}")

    # PDF-превью для интерфейса
    previews_meta: list[dict[str, Any]] = []
    if previews:
        preview_dir = out_dir / PREVIEW_DIR
        preview_dir.mkdir(parents=True, exist_ok=True)
        targets = [SUMMARY_NAME, VOR_NAME, KS2_NAME, KS3_NAME, AOSR_DOCX, REGISTRY_NAME]
        for name in targets:
            src = out_dir / name
            pdf = _convert_to_pdf(src, preview_dir)
            if pdf:
                previews_meta.append({
                    "source": name,
                    "pdf_name": pdf.name,
                    "rel": f"{PREVIEW_DIR}/{pdf.name}",
                    "title": _preview_title(name),
                    "pages": _render_pages(pdf, preview_dir),
                })
        # PDF схемы уже готов
        scheme_pdf = schemes_dir / "Исполнительная_схема_полов_шаблон.pdf"
        if scheme_pdf.exists():
            dest = preview_dir / scheme_pdf.name
            shutil.copy2(scheme_pdf, dest)
            previews_meta.append({
                "source": f"{SCHEMES_DIR}/{scheme_pdf.name}",
                "pdf_name": dest.name,
                "rel": f"{PREVIEW_DIR}/{dest.name}",
                "title": "Исполнительная схема полов (PDF-шаблон)",
                "pages": _render_pages(dest, preview_dir, max_pages=1, dpi=1.2),
            })

    manifest = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "dir": str(out_dir),
        "zip_path": str(zip_path),
        "zip_name": f"Комплект_ПТО_{_safe_slug(project_slug)}.zip",
        "zip_size": zip_path.stat().st_size,
        "files": files_meta,
        "previews": previews_meta,
        "totals": {
            "items": len(analysis.items),
            "stages": len(analysis.stages),
            "hidden": len(analysis.hidden_works),
            "total_no_vat": analysis.total_no_vat,
            "vat_amount": analysis.vat_amount,
            "total_with_vat": analysis.total_with_vat,
        },
    }
    return manifest


def _file_id(rel: str) -> str:
    return rel.replace("/", "__").replace(" ", "_")


def _safe_slug(value: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in value)[:40].strip("_")
    return safe or "project"


def _scheme_title(rel: str) -> tuple[str, str, str]:
    if rel.endswith(".dxf"):
        return ("Исполнительная схема полов — DXF", "Шаблон для AutoCAD: оси, помещения, таблица фактических отметок, штамп", "Внести фактические отметки по съёмке")
    if rel.endswith(".pdf"):
        return ("Исполнительная схема полов — PDF", "Шаблон для просмотра и печати (A3)", "Геометрия условная — заменить на рабочий чертёж")
    if rel.endswith(".txt"):
        return ("Инструкция к исполнительной схеме", "Как открыть DXF и заполнить таблицу отметок", "ГОСТ Р 51872-2024")
    return ("Файл комплекта", "Документ комплекта ПТО", "")


def _preview_title(name: str) -> str:
    return {
        SUMMARY_NAME: "Сводка и проверка",
        VOR_NAME: "Ведомость объёмов работ",
        KS2_NAME: "КС-2 по этапам",
        KS3_NAME: "КС-3 по этапам",
        AOSR_DOCX: "АОСР (Word)",
        REGISTRY_NAME: "Реестр ИД",
    }.get(name, name)


def _find_soffice() -> str | None:
    import os

    for candidate in (
        shutil.which("soffice"),
        "/opt/homebrew/bin/soffice",
        "/usr/local/bin/soffice",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        "/usr/bin/libreoffice",
    ):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def _render_pages(pdf_path: Path, preview_dir: Path, max_pages: int = 3, dpi: float = 1.5) -> list[str]:
    """PNG-страницы для встроенного предпросмотра (не зависят от PDF-плагина браузера)."""
    try:
        try:
            import pymupdf as fitz
        except ImportError:  # pragma: no cover
            import fitz  # type: ignore[no-redef]

        pdf = fitz.open(pdf_path)
    except Exception:  # noqa: BLE001
        return []
    pages: list[str] = []
    try:
        count = min(pdf.page_count, max_pages)
        for i in range(count):
            try:
                pix = pdf[i].get_pixmap(matrix=fitz.Matrix(dpi, dpi))
                name = f"{pdf_path.stem}__p{i + 1}.png"
                pix.save(preview_dir / name)
                pages.append(f"{PREVIEW_DIR}/{name}")
            except Exception:  # noqa: BLE001
                continue
    finally:
        pdf.close()
    return pages


def _convert_to_pdf(src: Path, preview_dir: Path) -> Path | None:
    soffice = _find_soffice()
    if not soffice:
        return None
    try:
        subprocess.run(
            [soffice, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(preview_dir), str(src)],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=90,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    pdf = preview_dir / (src.stem + ".pdf")
    return pdf if pdf.exists() and pdf.stat().st_size > 0 else None
