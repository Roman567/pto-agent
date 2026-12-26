from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot_pto.analyzer import analyze_documents  # noqa: E402
from bot_pto.config import Config  # noqa: E402
from bot_pto.parsers.detect import parse_file  # noqa: E402

DEMO_INPUT = ROOT / "demo" / "input"

_CACHE: dict[str, object] = {}


def demo_docs():
    if "docs" not in _CACHE:
        _CACHE["docs"] = [parse_file(p) for p in sorted(DEMO_INPUT.iterdir()) if p.is_file()]
    return _CACHE["docs"]


def demo_analysis():
    if "analysis" not in _CACHE:
        _CACHE["analysis"] = analyze_documents(list(demo_docs()), is_demo=True)
    return _CACHE["analysis"]


def temp_config() -> tuple[Config, Path]:
    tmp = Path(tempfile.mkdtemp(prefix="pto_test_"))
    config = Config.from_env(ROOT)
    config.data_dir = tmp / "data"
    config.llm_api_key = ""
    config.telegram_bot_token = ""
    config.allowed_chat_ids = set()
    config.base_dir = ROOT
    return config, tmp


def demo_file_bytes(name_part: str) -> tuple[str, bytes]:
    for p in DEMO_INPUT.iterdir():
        if name_part in p.name:
            return p.name, p.read_bytes()
    raise FileNotFoundError(name_part)


def cleanup(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
