from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_int(name: str, default: int | None = None) -> int | None:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip().replace(",", ".")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _parse_ids(raw: str) -> set[int]:
    ids: set[int] = set()
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if chunk.lstrip("-").isdigit():
            ids.add(int(chunk))
    return ids


@dataclass
class Config:
    base_dir: Path
    data_dir: Path
    llm_api_key: str = ""
    llm_base_url: str = "https://routerai.ru/api/v1"
    llm_model: str = "deepseek/deepseek-v4.1-flash-1214"
    llm_timeout: int = 90
    telegram_bot_token: str = ""
    allowed_chat_ids: set[int] = field(default_factory=set)
    admin_chat_id: int | None = None
    web_host: str = "127.0.0.1"
    web_port: int = 8095
    vat_rate_default: float = 22.0

    @classmethod
    def from_env(cls, base_dir: Path | None = None) -> "Config":
        base = Path(base_dir or Path(__file__).resolve().parent.parent)
        data_raw = (os.environ.get("DATA_DIR") or "data").strip()
        data_dir = Path(data_raw)
        if not data_dir.is_absolute():
            data_dir = base / data_dir
        return cls(
            base_dir=base,
            data_dir=data_dir,
            llm_api_key=(os.environ.get("LLM_API_KEY") or os.environ.get("ROUTERAI_API_KEY") or "").strip(),
            llm_base_url=(os.environ.get("LLM_BASE_URL") or "https://routerai.ru/api/v1").strip().rstrip("/"),
            llm_model=(os.environ.get("LLM_MODEL") or "deepseek/deepseek-v4.1-flash-1214").strip(),
            llm_timeout=_env_int("LLM_TIMEOUT", 90) or 90,
            telegram_bot_token=(os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip(),
            allowed_chat_ids=_parse_ids(os.environ.get("ALLOWED_CHAT_IDS") or ""),
            admin_chat_id=_env_int("ADMIN_CHAT_ID"),
            web_host=(os.environ.get("WEB_HOST") or "127.0.0.1").strip(),
            web_port=_env_int("WEB_PORT", 8095) or 8095,
            vat_rate_default=_env_float("VAT_RATE", 22.0),
        )

    @property
    def ai_enabled(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def projects_dir(self) -> Path:
        return self.data_dir / "projects"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "pto.sqlite3"

    @property
    def demo_input_dir(self) -> Path:
        return self.base_dir / "demo" / "input"

    @property
    def demo_output_dir(self) -> Path:
        return self.base_dir / "demo" / "output"

    def is_allowed(self, chat_id: int) -> bool:
        if not self.allowed_chat_ids:
            return True
        return chat_id in self.allowed_chat_ids

    def masked_key(self) -> str:
        if not self.llm_api_key:
            return ""
        if len(self.llm_api_key) <= 8:
            return "•" * len(self.llm_api_key)
        return f"{self.llm_api_key[:4]}…{self.llm_api_key[-4:]}"
