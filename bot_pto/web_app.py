"""Flask-приложение: API и локальный веб-интерфейс ПТО-Агента."""
from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory

from .analyzer import AnalysisError
from .config import Config
from .service import DEMO_PROJECT_ID, PtoService


def create_web_app(config: Config | None = None, service: PtoService | None = None) -> Flask:
    config = config or Config.from_env()
    service = service or PtoService(config)
    web_dir = Path(config.base_dir) / "web"
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 120 * 1024 * 1024
    app.config["JSON_AS_ASCII"] = False
    app.config["SERVICE"] = service
    app.config["PTO_CONFIG"] = config

    def json_error(message: str, status: int = 400):
        return jsonify({"ok": False, "error": message}), status

    # ---------- статика ----------
    @app.get("/")
    def index():
        return send_from_directory(web_dir, "index.html")

    @app.get("/assets/<path:filename>")
    def assets(filename: str):
        return send_from_directory(web_dir, filename)

    @app.get("/health")
    def health():
        return jsonify({"ok": True, "ai": config.ai_enabled})

    # ---------- состояние и демо ----------
    @app.get("/api/state")
    def api_state():
        demo_state = None
        try:
            demo_state = service.ensure_demo_project(generate=False, previews=False)
        except Exception as exc:  # noqa: BLE001
            demo_error = str(exc)
        else:
            demo_error = None
        projects = service.list_projects()
        return jsonify(
            {
                "ok": True,
                "ai": {"enabled": config.ai_enabled, "model": config.llm_model if config.ai_enabled else ""},
                "demo": demo_state,
                "demo_error": demo_error,
                "projects": projects,
                "norm_base": {
                    "ks2": "Постановление Госкомстата РФ от 11.11.1999 № 100 (ОКУД 0322005)",
                    "ks3": "Постановление Госкомстата РФ от 11.11.1999 № 100 (ОКУД 0322001)",
                    "aosr": "Приказ Минстроя России от 16.05.2023 № 344/пр, прил. № 3",
                    "id": "Приказ Минстроя России № 344/пр · ГОСТ Р 51872-2024",
                },
            }
        )

    @app.post("/api/demo/reset")
    def api_demo_reset():
        try:
            state = service.reset_demo(generate=False, previews=False)
            return jsonify({"ok": True, "state": state})
        except Exception as exc:  # noqa: BLE001
            app.logger.exception("demo reset failed")
            return json_error(str(exc), 500)

    @app.post("/api/demo/generate")
    def api_demo_generate():
        payload = request.get_json(silent=True) or {}
        try:
            previews = bool(payload.get("previews", True))
            if payload.get("reset"):
                # атомарно: перезалить демо-документы и собрать комплект под одним замком
                result, state = service.regenerate_demo(previews=previews)
            else:
                service.ensure_demo_project(generate=False, previews=False)
                result = service.generate(DEMO_PROJECT_ID, previews=previews)
                state = service.get_state(DEMO_PROJECT_ID)
            return jsonify({"ok": True, "result": result, "state": state})
        except AnalysisError as exc:
            return json_error(str(exc), 400)
        except Exception as exc:  # noqa: BLE001
            app.logger.exception("demo generate failed")
            return json_error(f"Не удалось сформировать комплект: {exc}", 500)

    # ---------- проекты ----------
    @app.get("/api/projects")
    def api_projects():
        return jsonify({"ok": True, "projects": service.list_projects()})

    @app.post("/api/projects")
    def api_create_project():
        payload = request.get_json(silent=True) or {}
        name = (payload.get("name") or "").strip() or "Новый объект"
        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        meta.pop("name", None)
        meta["name"] = name
        project = service.create_project(name, meta=meta)
        return jsonify({"ok": True, "state": service.get_state(project["id"])})

    @app.get("/api/projects/<project_id>")
    def api_project(project_id: str):
        try:
            return jsonify({"ok": True, "state": service.get_state(project_id)})
        except KeyError:
            return json_error("Проект не найден", 404)

    @app.patch("/api/projects/<project_id>")
    def api_update_project(project_id: str):
        payload = request.get_json(silent=True) or {}
        try:
            state = service.update_meta(project_id, payload)
            return jsonify({"ok": True, "state": state})
        except KeyError:
            return json_error("Проект не найден", 404)
        except Exception as exc:  # noqa: BLE001
            app.logger.exception("update project failed")
            return json_error(f"Не удалось сохранить реквизиты: {exc}", 500)

    @app.post("/api/projects/<project_id>/files")
    def api_upload(project_id: str):
        try:
            service._require_project(project_id)
        except KeyError:
            return json_error("Проект не найден", 404)
        uploads = request.files.getlist("files")
        if not uploads:
            return json_error("Не выбраны файлы для загрузки", 400)
        accepted = []
        errors = []
        for storage_file in uploads:
            filename = storage_file.filename or "file"
            try:
                content = storage_file.read()
                if not content:
                    errors.append(f"{filename}: пустой файл")
                    continue
                info = service.ingest_file(project_id, filename, content, reanalyze=False)
                accepted.append(info)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{filename}: {exc}")
        service.analyze(project_id, raise_on_error=False)
        state = service.get_state(project_id)
        return jsonify({"ok": True, "accepted": accepted, "errors": errors, "state": state})

    @app.delete("/api/projects/<project_id>/files/<file_id>")
    def api_delete_file(project_id: str, file_id: str):
        try:
            state = service.delete_file(project_id, file_id)
            return jsonify({"ok": True, "state": state})
        except KeyError:
            return json_error("Файл не найден", 404)
        except Exception as exc:  # noqa: BLE001
            return json_error(str(exc), 500)

    @app.post("/api/projects/<project_id>/generate")
    def api_generate(project_id: str):
        payload = request.get_json(silent=True) or {}
        try:
            result = service.generate(project_id, previews=bool(payload.get("previews", True)))
            state = service.get_state(project_id)
            return jsonify({"ok": True, "result": result, "state": state})
        except AnalysisError as exc:
            return json_error(str(exc), 400)
        except KeyError:
            return json_error("Проект не найден", 404)
        except Exception as exc:  # noqa: BLE001
            app.logger.exception("generate failed")
            return json_error(f"Не удалось сформировать комплект: {exc}", 500)

    # ---------- скачивание ----------
    def _safe_output_path(project_id: str, rel: str) -> Path | None:
        base = service.output_dir(project_id).resolve()
        target = (base / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return None
        return target if target.exists() and target.is_file() else None

    @app.get("/api/projects/<project_id>/download/zip")
    def api_download_zip(project_id: str):
        try:
            project = service._require_project(project_id)
        except KeyError:
            return json_error("Проект не найден", 404)
        result = project.get("result")
        zip_path = Path(result["zip_path"]) if result and result.get("zip_path") else None
        if not zip_path or not zip_path.exists():
            return json_error("Комплект ещё не сформирован", 404)
        return send_file(zip_path, as_attachment=True, download_name="Комплект_ПТО.zip", mimetype="application/zip")

    @app.get("/api/projects/<project_id>/download")
    def api_download_file(project_id: str):
        rel = request.args.get("rel") or ""
        target = _safe_output_path(project_id, rel)
        if not target:
            return json_error("Файл не найден", 404)
        return send_file(target, as_attachment=True, download_name=target.name)

    @app.get("/api/projects/<project_id>/preview/<path:rel>")
    def api_preview(project_id: str, rel: str):
        target = _safe_output_path(project_id, rel)
        if not target:
            return json_error("Файл предпросмотра не найден", 404)
        return send_file(target, mimetype="application/pdf", as_attachment=False, download_name=target.name)

    @app.errorhandler(413)
    def too_large(_):
        return json_error("Слишком большой запрос. Загрузите файлы по одному (до 40 МБ каждый).", 413)

    return app
