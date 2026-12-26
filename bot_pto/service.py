"""Сервисный слой: проекты, загрузка файлов, анализ и генерация комплекта.

Все изменяющие операции сериализуются RLock-ом: Flask обрабатывает запросы в нескольких
потоках, а Telegram — в своём. Без блокировки одновременные /api/state, /api/demo/reset и
/api/demo/generate могли пересоздавать папку demo прямо во время сборки комплекта.
"""
from __future__ import annotations

import functools
import os
import re
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, TypeVar

from .ai import AIClient
from .analyzer import AnalysisError, analyze_documents
from .config import Config
from .generators.package import generate_package
from .models import ProjectAnalysis, ProjectMeta
from .parsers.detect import parse_file
from .storage import Storage
from .textutil import clean_space

DEMO_PROJECT_ID = "demo"
KIND_LABELS = {
    "estimate": "Смета",
    "vor": "Ведомость объёмов работ",
    "project": "Проектная документация",
    "contract": "Договор подряда",
    "materials": "Ведомость материалов",
    "drawing": "Чертёж AutoCAD",
    "image": "Скан / изображение",
    "text": "Текст",
    "unknown": "Документ",
}
META_FIELDS = {
    "name", "object_address", "customer", "customer_inn", "contractor", "contractor_inn",
    "designer", "designer_inn", "contract_number", "contract_date", "project_cipher",
    "vat_rate", "vat_included", "investor", "period_start", "period_end",
}

F = TypeVar("F", bound=Callable[..., Any])


def _locked(method: F) -> F:
    @functools.wraps(method)
    def wrapper(self: "PtoService", *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


def safe_filename(name: str) -> str:
    base = Path(str(name or "file")).name
    base = re.sub(r"[^\w\s.\-()\[\]А-Яа-яЁё]", "_", base, flags=re.UNICODE)
    base = re.sub(r"\s+", " ", base).strip(" .")
    if not base:
        base = "file"
    if len(base) > 110:
        stem, suffix = Path(base).stem[:90], Path(base).suffix[:15]
        base = stem + suffix
    return base


class PtoService:
    def __init__(self, config: Config):
        self.config = config
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self.config.projects_dir.mkdir(parents=True, exist_ok=True)
        self.storage = Storage(config.db_path)
        self._lock = threading.RLock()

    # ---------- пути ----------
    def project_dir(self, project_id: str) -> Path:
        return self.config.projects_dir / project_id

    def input_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "input"

    def output_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "output"

    # ---------- проекты ----------
    @_locked
    def create_project(self, name: str, meta: dict[str, Any] | None = None, is_demo: bool = False, project_id: str | None = None) -> dict[str, Any]:
        name = clean_space(name) or "Новый объект"
        if meta is None:
            manual: dict[str, Any] = {}
        else:
            manual = {k: v for k, v in meta.items() if k in META_FIELDS and v not in (None, "")}
            manual.setdefault("name", name)
        project = self.storage.create_project(name, is_demo=is_demo, meta=manual, project_id=project_id)
        self.input_dir(project["id"]).mkdir(parents=True, exist_ok=True)
        return project

    def list_projects(self, limit: int = 30) -> list[dict[str, Any]]:
        out = []
        for p in self.storage.list_projects(limit):
            an = p.get("analysis") or {}
            out.append(
                {
                    "id": p["id"],
                    "name": p["name"],
                    "is_demo": p["is_demo"],
                    "created_at": p["created_at"],
                    "updated_at": p["updated_at"],
                    "items_count": an.get("items_count"),
                    "total_with_vat": an.get("total_with_vat"),
                    "has_result": bool(p.get("result")),
                    "has_analysis": bool(an and not an.get("error")),
                }
            )
        return out

    @_locked
    def update_meta(self, project_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        project = self._require_project(project_id)
        manual = dict(project.get("meta") or {})
        for key, value in (patch or {}).items():
            if key not in META_FIELDS:
                continue
            if key == "vat_rate":
                try:
                    v = float(str(value).replace(",", "."))
                except (TypeError, ValueError):
                    continue
                if 0 <= v <= 100:
                    manual[key] = v
            elif key == "vat_included":
                manual[key] = bool(value)
            else:
                text = clean_space(value)
                manual[key] = text
        update: dict[str, Any] = {"meta_json": manual, "result_json": None}
        if manual.get("name"):
            update["name"] = manual["name"]
        self.storage.update_project(project_id, **update)
        self.analyze(project_id, raise_on_error=False)
        return self.get_state(project_id)

    # ---------- демо ----------
    @_locked
    def ensure_demo_project(self, generate: bool = False, previews: bool = True) -> dict[str, Any]:
        existing = self.storage.get_project(DEMO_PROJECT_ID)
        if existing and self.storage.list_files(DEMO_PROJECT_ID):
            if not existing.get("analysis") or not existing["analysis"].get("meta"):
                self.analyze(DEMO_PROJECT_ID, raise_on_error=False)
            if generate and not existing.get("result"):
                self.generate(DEMO_PROJECT_ID, previews=previews)
            return self.get_state(DEMO_PROJECT_ID)
        return self.reset_demo(generate=generate, previews=previews)

    @_locked
    def reset_demo(self, generate: bool = False, previews: bool = True) -> dict[str, Any]:
        # очищаем демо-проект и его папку
        old = self.storage.get_project(DEMO_PROJECT_ID)
        if old:
            self.storage.delete_project(DEMO_PROJECT_ID)
        demo_dir = self.project_dir(DEMO_PROJECT_ID)
        if demo_dir.exists():
            shutil.rmtree(demo_dir)
        input_dir = self.input_dir(DEMO_PROJECT_ID)
        input_dir.mkdir(parents=True, exist_ok=True)

        # имя и ручные реквизиты не задаём: всё берётся из демо-документов
        self.storage.create_project("Демо: капитальный ремонт учебного корпуса", is_demo=True, meta={}, project_id=DEMO_PROJECT_ID)
        source_dir = self.config.demo_input_dir
        if not source_dir.exists() or not any(source_dir.iterdir()):
            raise AnalysisError(
                "Демо-документы не найдены. Запустите: python demo/generate_demo.py"
            )
        for src in sorted(source_dir.iterdir()):
            if not src.is_file():
                continue
            display = safe_filename(src.name)
            input_dir.mkdir(parents=True, exist_ok=True)
            path = input_dir / display
            shutil.copy2(src, path)
            doc = parse_file(path, display)
            parsed = doc.to_dict()
            parsed["summary"] = doc.summary()
            parsed["kind_label"] = KIND_LABELS.get(doc.kind, "Документ")
            parsed["stored_name"] = display
            self.storage.add_file(DEMO_PROJECT_ID, display, display, path.stat().st_size, parsed)
        self.analyze(DEMO_PROJECT_ID, raise_on_error=False)
        if generate:
            self.generate(DEMO_PROJECT_ID, previews=previews)
        return self.get_state(DEMO_PROJECT_ID)

    @_locked
    def regenerate_demo(self, previews: bool = True) -> tuple[dict[str, Any], dict[str, Any]]:
        """Атомарно: заново загрузить демо-документы и сразу собрать комплект."""
        self.reset_demo(generate=False, previews=False)
        result = self.generate(DEMO_PROJECT_ID, previews=previews)
        return result, self.get_state(DEMO_PROJECT_ID)

    # ---------- файлы ----------
    @_locked
    def ingest_file(self, project_id: str, filename: str, content: bytes, reanalyze: bool = True) -> dict[str, Any]:
        self._require_project(project_id)
        if len(content) > 40 * 1024 * 1024:
            raise ValueError("Файл больше 40 МБ — уменьшите его или загрузите архивом документов (XLSX/PDF).")
        # не даём перезаписать исходники при совпадении имени
        display = safe_filename(filename)
        existing = self.storage.get_file_by_name(project_id, display)
        stored = display if not existing else f"{Path(display).stem}_{uuid.uuid4().hex[:4]}{Path(display).suffix}"
        input_dir = self.input_dir(project_id)
        input_dir.mkdir(parents=True, exist_ok=True)
        path = input_dir / stored
        path.write_bytes(content)
        doc = parse_file(path, display)
        parsed = doc.to_dict()
        parsed["summary"] = doc.summary()
        parsed["kind_label"] = KIND_LABELS.get(doc.kind, "Документ")
        parsed["stored_name"] = stored
        saved = self.storage.add_file(project_id, display, stored, len(content), parsed)
        self.storage.update_project(project_id, result_json=None)
        if reanalyze:
            self.analyze(project_id, raise_on_error=False)
        return {"id": saved["id"], "filename": display, "size": len(content), "kind": doc.kind, "kind_label": KIND_LABELS.get(doc.kind, "Документ"), "summary": doc.summary(), "warnings": doc.warnings}

    @_locked
    def delete_file(self, project_id: str, file_id: str) -> dict[str, Any]:
        f = self.storage.get_file(file_id)
        if not f or f["project_id"] != project_id:
            raise KeyError("Файл не найден")
        try:
            (self.input_dir(project_id) / f["stored_name"]).unlink(missing_ok=True)
        except OSError:
            pass
        self.storage.delete_file(file_id)
        self.storage.update_project(project_id, analysis_json=None, result_json=None)
        self.analyze(project_id, raise_on_error=False)
        return self.get_state(project_id)

    def _load_docs(self, project_id: str):
        docs = []
        for f in self.storage.list_files(project_id):
            path = self.input_dir(project_id) / f["stored_name"]
            if path.exists():
                docs.append(parse_file(path, f["filename"]))
        return docs

    def _build_analysis(self, project_id: str) -> ProjectAnalysis:
        project = self._require_project(project_id)
        docs = self._load_docs(project_id)
        if not docs:
            raise AnalysisError("В проекте нет загруженных документов. Загрузите смету, ведомость объёмов работ, проект и договор.")
        manual = ProjectMeta.from_dict(project.get("meta") or {}) if project.get("meta") else None
        ai = AIClient(self.config)
        return analyze_documents(docs, meta_override=manual, config=self.config, ai=ai, is_demo=project["is_demo"])

    @_locked
    def analyze(self, project_id: str, raise_on_error: bool = False) -> dict[str, Any] | None:
        try:
            analysis = self._build_analysis(project_id)
        except AnalysisError as exc:
            if raise_on_error:
                raise
            return None
        state_analysis = analysis.summary_dict()
        state_analysis["meta"] = analysis.meta.to_dict()
        state_analysis["sources"] = [s.to_dict() for s in analysis.sources]
        state_analysis["materials"] = [m.to_dict() for m in analysis.materials]
        self.storage.update_project(project_id, analysis_json=state_analysis)
        return state_analysis

    @_locked
    def generate(self, project_id: str, previews: bool = True) -> dict[str, Any]:
        project = self._require_project(project_id)
        try:
            analysis = self._build_analysis(project_id)
        except AnalysisError as exc:
            raise AnalysisError(str(exc)) from exc
        state_analysis = analysis.summary_dict()
        state_analysis["meta"] = analysis.meta.to_dict()
        state_analysis["sources"] = [s.to_dict() for s in analysis.sources]
        state_analysis["materials"] = [m.to_dict() for m in analysis.materials]

        project_dir = self.project_dir(project_id)
        out_dir = self.output_dir(project_id)
        final_zip = project_dir / "Комплект_ПТО.zip"
        token = uuid.uuid4().hex[:8]
        tmp_dir = project_dir / f".output_{token}"
        tmp_zip = project_dir / f".zip_{token}.zip"

        # Собираем во временную папку и подменяем output целиком: читатели не увидят
        # полузаписанные файлы, а неудачная сборка не испортит предыдущий комплект.
        try:
            manifest = generate_package(
                analysis,
                tmp_dir,
                zip_path=tmp_zip,
                previews=previews,
                project_slug=project_id if project_id == DEMO_PROJECT_ID else "project",
            )
            if out_dir.exists():
                shutil.rmtree(out_dir)
            tmp_dir.replace(out_dir)
            os.replace(tmp_zip, final_zip)
        except Exception:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            try:
                tmp_zip.unlink(missing_ok=True)
            except OSError:
                pass
            raise

        manifest["dir"] = str(out_dir)
        manifest["zip_path"] = str(final_zip)
        manifest["zip_download_name"] = "Комплект_ПТО.zip"
        manifest["project_id"] = project_id
        manifest["summary"] = state_analysis
        self.storage.update_project(project_id, analysis_json=state_analysis, result_json=manifest)
        return manifest

    # ---------- состояние ----------
    @_locked
    def get_state(self, project_id: str) -> dict[str, Any]:
        project = self._require_project(project_id)
        if not project.get("analysis"):
            files = self.storage.list_files(project_id)
            if files:
                self.analyze(project_id, raise_on_error=False)
                project = self._require_project(project_id)
        analysis = project.get("analysis")
        result = project.get("result")
        meta = {}
        if analysis and analysis.get("meta"):
            meta = analysis["meta"]
        elif project.get("meta"):
            # до анализа показываем ручные реквизиты
            meta = dict(project["meta"])
        files_view = []
        for f in self.storage.list_files(project_id):
            p = f.get("parsed") or {}
            files_view.append(
                {
                    "id": f["id"],
                    "filename": f["filename"],
                    "size": f["size"],
                    "kind": f.get("kind") or p.get("kind") or "unknown",
                    "kind_label": p.get("kind_label") or KIND_LABELS.get(f.get("kind"), "Документ"),
                    "summary": p.get("summary") or "файл загружен",
                    "warnings": p.get("warnings") or [],
                    "method": p.get("method", "table"),
                    "created_at": f.get("created_at"),
                }
            )
        return {
            "id": project["id"],
            "name": project["name"],
            "is_demo": project["is_demo"],
            "created_at": project["created_at"],
            "updated_at": project["updated_at"],
            "meta": meta,
            "manual_meta": project.get("meta") or {},
            "files": files_view,
            "analysis": analysis,
            "result": result,
            "ai": {"enabled": self.config.ai_enabled, "model": self.config.llm_model if self.config.ai_enabled else ""},
        }

    def _require_project(self, project_id: str) -> dict[str, Any]:
        project = self.storage.get_project(project_id)
        if not project:
            raise KeyError(f"Проект {project_id} не найден")
        return project
