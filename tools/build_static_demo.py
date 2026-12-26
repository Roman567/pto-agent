#!/usr/bin/env python3
"""Собирает статичную версию демо для выкладки на обычный хостинг (aiacademiya.ru/demo/pto/).

Что делает:
1. Пересобирает demo/output (документы + PDF/PNG-превью через LibreOffice).
2. Копирует web/ и документы в site/ с ASCII-именами файлов и превью.
3. Генерирует site/assets/demo-data.js — предрассчитанное состояние демо-проекта
   (интерфейс в статичном режиме работает без Python-сервера: кнопка «Собрать
   демо-комплект» проигрывает анимацию и открывает готовый комплект).

Запуск: python tools/build_static_demo.py
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot_pto.analyzer import analyze_documents  # noqa: E402
from bot_pto.config import Config  # noqa: E402
from bot_pto.generators.package import generate_package  # noqa: E402
from bot_pto.parsers.detect import parse_file  # noqa: E402
from bot_pto.service import KIND_LABELS, safe_filename  # noqa: E402

SITE = ROOT / "site"
DEMO_INPUT = ROOT / "demo" / "input"
DEMO_OUTPUT = ROOT / "demo" / "output"
ZIP_NAME = "Комплект_ПТО_demo.zip"

# rel в комплекте → ASCII-путь на статичном хостинге
FILE_SLUGS = {
    "00_Сводка_и_проверка.xlsx": "files/00_svodka_i_proverka.xlsx",
    "01_Ведомость_объемов_работ.xlsx": "files/01_vedomost_obemov_rabot.xlsx",
    "02_КС-2_акты_по_этапам.xlsx": "files/02_ks2_akty.xlsx",
    "03_КС-3_справки_по_этапам.xlsx": "files/03_ks3_spravki.xlsx",
    "04_АОСР_акты_скрытых_работ.docx": "files/04_aosr_akty.docx",
    "04_АОСР_акты_скрытых_работ.xlsx": "files/04_aosr_akty.xlsx",
    "05_Реестр_исполнительной_документации.xlsx": "files/05_reestr_id.xlsx",
    "06_Исполнительные_схемы/Исполнительная_схема_полов_шаблон.dxf": "files/06_shema_polov.dxf",
    "06_Исполнительные_схемы/Исполнительная_схема_полов_шаблон.pdf": "files/06_shema_polov.pdf",
    "06_Исполнительные_схемы/README_как_заполнять_схему.txt": "files/06_README.txt",
}
PREVIEW_SLUGS = ["00_svodka", "01_vedomost", "02_ks2", "03_ks3", "04_aosr", "05_reestr", "06_shema"]


def main() -> int:
    config = Config.from_env(ROOT)
    docs = [parse_file(p) for p in sorted(DEMO_INPUT.iterdir()) if p.is_file()]
    if not docs:
        print("Нет демо-документов в demo/input. Запустите python demo/generate_demo.py")
        return 1
    analysis = analyze_documents(docs, config=config, is_demo=True)

    print("1/4 Собираю демо-комплект и превью…")
    zip_path = DEMO_OUTPUT / ZIP_NAME
    manifest = generate_package(analysis, DEMO_OUTPUT, zip_path=zip_path, previews=True, project_slug="demo")
    if not manifest.get("previews"):
        print("ВНИМАНИЕ: PDF-превью не сгенерированы (нужен LibreOffice). Статичное демо будет без предпросмотра.")
    manifest["zip_download_name"] = "Комплект_ПТО.zip"
    manifest["project_id"] = "demo"

    analysis_state = analysis.summary_dict()
    analysis_state["meta"] = analysis.meta.to_dict()
    analysis_state["sources"] = [s.to_dict() for s in analysis.sources]
    analysis_state["materials"] = [m.to_dict() for m in analysis.materials]

    print("2/4 Готовлю site/…")
    if SITE.exists():
        shutil.rmtree(SITE)
    (SITE / "assets" / "fonts").mkdir(parents=True)
    (SITE / "files").mkdir(parents=True)
    (SITE / "previews").mkdir(parents=True)

    # --- статика интерфейса ---
    for name in ("styles.css", "app.js", "favicon.svg"):
        shutil.copy2(ROOT / "web" / name, SITE / "assets" / name)
    for f in (ROOT / "web" / "fonts").glob("*.woff2"):
        shutil.copy2(f, SITE / "assets" / "fonts" / f.name)

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    import re as _re
    html = _re.sub(r"<title>.*?</title>", "<title>ПТО-Агент — демо комплекта документов ПТО</title>", html, count=1, flags=_re.S)
    html = html.replace('<meta name="description"', '<meta name="robots" content="noindex, nofollow">\n  <meta name="description"')
    html = html.replace('<body>', '<body class="static-mode">')
    html = html.replace('<script src="assets/app.js?v=2"></script>',
                        '<script src="assets/demo-data.js"></script>\n  <script src="assets/app.js?v=2"></script>')
    (SITE / "index.html").write_text(html, encoding="utf-8")

    # --- файлы комплекта ---
    static_files_map: dict[str, str] = {}
    static_manifest_files = []
    for f in manifest["files"]:
        rel = f["rel"]
        slug = FILE_SLUGS.get(rel)
        if not slug:
            raise SystemExit(f"Не задан ASCII-путь для файла {rel} — добавьте в FILE_SLUGS")
        src = DEMO_OUTPUT / rel
        dest = SITE / slug
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        static_files_map[rel] = slug
        item = dict(f)
        static_manifest_files.append(item)

    shutil.copy2(zip_path, SITE / "files" / "komplekt_pto_demo.zip")

    # --- превью ---
    static_previews = []
    for idx, p in enumerate(manifest.get("previews", [])):
        slug = PREVIEW_SLUGS[idx] if idx < len(PREVIEW_SLUGS) else f"preview_{idx:02d}"
        src_pdf = DEMO_OUTPUT / p["rel"]
        dest_pdf = SITE / "previews" / f"{slug}.pdf"
        shutil.copy2(src_pdf, dest_pdf)
        pages_static = []
        for pno, page_rel in enumerate(p.get("pages", []), start=1):
            src_png = DEMO_OUTPUT / page_rel
            dest_png = SITE / "previews" / f"{slug}__p{pno}.png"
            shutil.copy2(src_png, dest_png)
            pages_static.append(f"previews/{slug}__p{pno}.png")
        static_previews.append({
            "source": p["source"],
            "pdf_name": p["pdf_name"],
            "title": p["title"],
            "rel": f"previews/{slug}.pdf",
            "pages": pages_static,
        })

    # --- состояние для интерфейса ---
    now = datetime.now().isoformat(timespec="seconds")
    files_view = []
    for i, (src, doc) in enumerate(zip(sorted(DEMO_INPUT.iterdir()), docs), start=1):
        files_view.append({
            "id": f"demo-file-{i}",
            "filename": src.name,
            "size": src.stat().st_size,
            "kind": doc.kind,
            "kind_label": doc.kind_label,
            "summary": doc.summary(),
            "warnings": doc.warnings,
            "method": doc.method,
            "created_at": now,
        })
    state = {
        "id": "demo",
        "name": "Демо: капитальный ремонт учебного корпуса",
        "is_demo": True,
        "created_at": now,
        "updated_at": now,
        "meta": analysis.meta.to_dict(),
        "manual_meta": {},
        "files": files_view,
        "analysis": analysis_state,
        "result": None,
        "ai": {"enabled": False, "model": ""},
    }
    static_result = {
        "generated_at": manifest["generated_at"],
        "zip_name": manifest["zip_name"],
        "zip_size": manifest["zip_size"],
        "files": static_manifest_files,
        "previews": static_previews,
        "totals": manifest["totals"],
        "summary": analysis_state,
        "project_id": "demo",
    }

    data = {
        "ai": {"enabled": False, "model": ""},
        "state": state,
        "result": static_result,
        "zip": "files/komplekt_pto_demo.zip",
        "zip_name": ZIP_NAME,
        "files": static_files_map,
    }
    js = "/* Сгенерировано tools/build_static_demo.py — статичное демо ПТО-Агента */\nwindow.PTO_STATIC_DEMO = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n"
    (SITE / "assets" / "demo-data.js").write_text(js, encoding="utf-8")

    # --- версионирование ассетов, чтобы браузер не держал старый JS после обновления ---
    import hashlib
    import re as _re2

    digest_src = b""
    for name in ("styles.css", "app.js", "demo-data.js"):
        digest_src += (SITE / "assets" / name).read_bytes()
    ver = hashlib.md5(digest_src).hexdigest()[:8]
    html_path = SITE / "index.html"
    html = html_path.read_text(encoding="utf-8")
    html = _re2.sub(r"assets/styles\.css(?:\?v=[^\"]+)?", f"assets/styles.css?v={ver}", html)
    html = _re2.sub(r"assets/app\.js(?:\?v=[^\"]+)?", f"assets/app.js?v={ver}", html)
    html = _re2.sub(r"assets/demo-data\.js(?:\?v=[^\"]+)?", f"assets/demo-data.js?v={ver}", html)
    html_path.write_text(html, encoding="utf-8")

    # --- служебные файлы для хостинга ---
    (SITE / ".htaccess").write_text(
        "DirectoryIndex index.html\n"
        "AddDefaultCharset UTF-8\n"
        "Options -Indexes\n"
        "<IfModule mod_headers.c>\n"
        "  Header set X-Robots-Tag \"noindex, nofollow\"\n"
        "  <FilesMatch \"\\.(html|js|css)$\">\n"
        "    Header set Cache-Control \"no-cache, must-revalidate\"\n"
        "  </FilesMatch>\n"
        "</IfModule>\n",
        encoding="utf-8",
    )

    files_count = sum(1 for _ in SITE.rglob("*") if _.is_file())
    size_mb = sum(f.stat().st_size for f in SITE.rglob("*") if f.is_file()) / 1024 / 1024
    print(f"3/4 site/ готов: {files_count} файлов, {size_mb:.1f} МБ")
    print(f"    — документы: {len(static_files_map)} + ZIP")
    print(f"    — превью: {len(static_previews)} PDF, {sum(len(p['pages']) for p in static_previews)} PNG-страниц")
    print("4/4 Готово. Локальная проверка: python -m http.server 8100 --directory site")
    print('    Деплой: DEPLOY_TARGET="user@host:/path/to/demo/pto/" bash tools/deploy_static_demo.sh')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
