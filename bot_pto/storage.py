"""SQLite-хранилище проектов, файлов и диалогов Telegram."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Storage:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    is_demo INTEGER DEFAULT 0,
                    meta_json TEXT DEFAULT '{}',
                    analysis_json TEXT,
                    result_json TEXT,
                    created_at TEXT,
                    updated_at TEXT
                );
                CREATE TABLE IF NOT EXISTS files (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    stored_name TEXT NOT NULL,
                    size INTEGER DEFAULT 0,
                    kind TEXT DEFAULT 'unknown',
                    parsed_json TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    chat_id TEXT PRIMARY KEY,
                    state_json TEXT DEFAULT '{}',
                    updated_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_files_project ON files(project_id);
                """
            )

    # ---------- проекты ----------
    def create_project(self, name: str, is_demo: bool = False, meta: dict[str, Any] | None = None, project_id: str | None = None) -> dict[str, Any]:
        pid = project_id or uuid.uuid4().hex[:10]
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO projects(id, name, is_demo, meta_json, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (pid, name, 1 if is_demo else 0, json.dumps(meta or {}, ensure_ascii=False), now, now),
            )
        return self.get_project(pid)

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return self._project_row(row) if row else None

    def get_demo_project(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE is_demo=1 ORDER BY created_at DESC LIMIT 1").fetchone()
        return self._project_row(row) if row else None

    def list_projects(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
        return [self._project_row(r) for r in rows]

    def update_project(self, project_id: str, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get_project(project_id)
        allowed = {"name", "meta_json", "analysis_json", "result_json", "updated_at"}
        sets = []
        vals = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key in ("meta_json", "analysis_json", "result_json") and not isinstance(value, str):
                value = json.dumps(value, ensure_ascii=False) if value is not None else None
            sets.append(f"{key}=?")
            vals.append(value)
        sets.append("updated_at=?")
        vals.append(_now())
        vals.append(project_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE projects SET {', '.join(sets)} WHERE id=?", vals)
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM files WHERE project_id=?", (project_id,))
            conn.execute("DELETE FROM projects WHERE id=?", (project_id,))

    def _project_row(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["is_demo"] = bool(data.get("is_demo"))
        data["meta"] = _loads(data.pop("meta_json", None), {})
        data["analysis"] = _loads(data.pop("analysis_json", None), None)
        data["result"] = _loads(data.pop("result_json", None), None)
        return data

    # ---------- файлы ----------
    def add_file(self, project_id: str, filename: str, stored_name: str, size: int, parsed: dict[str, Any]) -> dict[str, Any]:
        fid = uuid.uuid4().hex[:10]
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO files(id, project_id, filename, stored_name, size, kind, parsed_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (fid, project_id, filename, stored_name, size, parsed.get("kind", "unknown"), json.dumps(parsed, ensure_ascii=False), now),
            )
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
        return {"id": fid, "project_id": project_id, "filename": filename, "stored_name": stored_name, "size": size, "parsed": parsed}

    def list_files(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM files WHERE project_id=? ORDER BY created_at ASC, rowid ASC", (project_id,)).fetchall()
        out = []
        for row in rows:
            data = dict(row)
            data["parsed"] = _loads(data.pop("parsed_json", None), {})
            out.append(data)
        return out

    def get_file_by_name(self, project_id: str, filename: str) -> dict[str, Any] | None:
        for f in self.list_files(project_id):
            if f["filename"] == filename:
                return f
        return None

    def get_file(self, file_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["parsed"] = _loads(data.pop("parsed_json", None), {})
        return data

    def delete_file(self, file_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM files WHERE id=?", (file_id,))

    # ---------- сессии Telegram ----------
    def get_session(self, chat_id: int | str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT state_json FROM sessions WHERE chat_id=?", (str(chat_id),)).fetchone()
        return _loads(row["state_json"], {}) if row else {}

    def set_session(self, chat_id: int | str, state: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions(chat_id, state_json, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(chat_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
                (str(chat_id), json.dumps(state, ensure_ascii=False), _now()),
            )

    def clear_session(self, chat_id: int | str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE chat_id=?", (str(chat_id),))


def _loads(raw: Any, default: Any) -> Any:
    if raw in (None, ""):
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default
