#!/usr/bin/env python3
"""Запуск ПТО-Агента.

Команды:
  python run.py web            — локальный веб-интерфейс (демо + загрузка своих документов)
  python run.py telegram       — Telegram-бот (long polling)
  python run.py demo           — собрать демо-комплект в demo/output
  python run.py check          — проверить настройки и окружение
  python run.py reset-demo --yes — очистить демо-проект в рабочей папке data
  python run.py generate <id>  — пересобрать комплект проекта из data
"""
from __future__ import annotations

import argparse
import logging
import shutil
import socket
import sys
import threading
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

from bot_pto.analyzer import AnalysisError, analyze_documents  # noqa: E402
from bot_pto.config import Config  # noqa: E402
from bot_pto.generators.package import _find_soffice, generate_package  # noqa: E402
from bot_pto.parsers.detect import parse_file  # noqa: E402
from bot_pto.service import DEMO_PROJECT_ID, PtoService  # noqa: E402
from bot_pto.textutil import format_money  # noqa: E402

log = logging.getLogger("run")


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("werkzeug").setLevel(logging.WARNING)


def _port_free(host: str, port: int) -> bool:
    """Проверяет, можно ли занять порт (заодно ловит чужие сервисы на 127.0.0.1)."""
    check_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((check_host, port))
            return True
        except OSError:
            return False


def _pick_port(host: str, preferred: int, attempts: int = 25) -> int:
    for port in range(preferred, preferred + attempts):
        if _port_free(host, port):
            return port
    raise RuntimeError(f"Не найден свободный порт в диапазоне {preferred}–{preferred + attempts - 1}")


def cmd_web(args, config: Config) -> int:
    from bot_pto.web_app import create_web_app

    config.web_host = args.host or config.web_host
    requested_port = args.port or config.web_port
    config.web_port = _pick_port(config.web_host, requested_port)
    service = PtoService(config)
    try:
        service.ensure_demo_project(generate=False, previews=False)
    except Exception as exc:  # noqa: BLE001
        print(f"Демо-проект не подготовлен: {exc}")
    app = create_web_app(config, service)
    url = f"http://{config.web_host}:{config.web_port}"
    print()
    if config.web_port != requested_port:
        print(f"  Порт {requested_port} занят другим приложением — запускаю на {config.web_port}.")
    print(f"  ПТО-Агент · веб-интерфейс: {url}")
    print(f"  ИИ-слой: {'подключён · ' + config.llm_model if config.ai_enabled else 'не подключён (табличный разбор, демо работает без ключей)'}")
    print(f"  Данные проектов: {config.data_dir}")
    print("  Остановить — Ctrl+C.")
    print()
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        app.run(host=config.web_host, port=config.web_port, debug=False, threaded=True, use_reloader=False)
    except OSError as exc:
        print(f"Не удалось запустить сервер на {url}: {exc}")
        print("Попробуйте другой порт: python run.py web --port 8095")
        return 1
    return 0


def cmd_telegram(args, config: Config) -> int:
    from bot_pto.telegram_bot import PtoBot, TelegramClient, TelegramRunner

    if not config.telegram_bot_token:
        print(
            "Не указан TELEGRAM_BOT_TOKEN.\n"
            "Создайте бота в @BotFather, скопируйте токен в .env и запустите снова.\n"
            "Без токена доступен веб-интерфейс: python run.py web"
        )
        return 2
    service = PtoService(config)
    client = TelegramClient(config.telegram_bot_token)
    try:
        me = client.get_me()
    except Exception as exc:  # noqa: BLE001
        print(f"Не удалось подключиться к Telegram: {exc}")
        return 1
    bot = PtoBot(config, service, client=client, previews=not args.no_previews)
    runner = TelegramRunner(client, bot, admin_chat_id=config.admin_chat_id)
    print(f"Бот запущен: @{me.get('username', '?')}. Остановить — Ctrl+C.")
    if not config.allowed_chat_ids:
        print("ВНИМАНИЕ: ALLOWED_CHAT_IDS не задан — бот доступен любому, кто его найдёт. Для личного бота заполните белый список.")
    try:
        runner.run()
    except KeyboardInterrupt:
        print("\nБот остановлен.")
    return 0


def cmd_demo(args, config: Config) -> int:
    input_dir = config.demo_input_dir
    if not input_dir.exists() or not any(input_dir.iterdir()):
        print("Демо-документы не найдены. Сначала выполните: python demo/generate_demo.py")
        return 2
    docs = [parse_file(p) for p in sorted(input_dir.iterdir()) if p.is_file()]
    analysis = analyze_documents(docs, config=config, is_demo=True)
    out_dir = config.demo_output_dir
    zip_path = out_dir / "Комплект_ПТО_demo.zip"
    print("Собираю демо-комплект…")
    manifest = generate_package(analysis, out_dir, zip_path=zip_path, previews=not args.no_previews, project_slug="demo")
    an = analysis.summary_dict()
    print()
    print(f"  Объект: {analysis.meta.name}")
    print(f"  Позиций: {an['items_count']} · этапов: {an['stages_count']} · АОСР: {an['hidden_works_count']}")
    print(f"  Сумма без НДС: {format_money(an['total_no_vat'])} ₽ · НДС: {format_money(an['vat_amount'])} ₽ · всего: {format_money(an['total_with_vat'])} ₽")
    print(f"  Замечаний в проверке: {an['issues_count']} (важных: {an['important_issues']})")
    for issue in an["issues"]:
        print(f"    [{issue['severity_label']}] {issue['title']}")
    print()
    print(f"  Комплект: {out_dir}")
    print(f"  Архив:   {zip_path} ({manifest['zip_size'] / 1024:.0f} КБ)")
    for f in manifest["files"]:
        print(f"    · {f['rel']}")
    if manifest.get("previews"):
        print(f"  PDF-превью: {out_dir / '_preview'}")
    return 0


def cmd_check(args, config: Config) -> int:
    ok = True
    print("Проверка ПТО-Агента\n")
    print(f"  Рабочая папка: {config.base_dir}")
    print(f"  Данные: {config.data_dir}")
    print(f"  ИИ-слой: {'подключён' if config.ai_enabled else 'не подключён (это нормально для табличного разбора)'}")
    if config.ai_enabled:
        print(f"    модель: {config.llm_model}")
        print(f"    API: {config.llm_base_url} · ключ: {config.masked_key()}")
    print(f"  Telegram-токен: {'задан' if config.telegram_bot_token else 'не задан (веб-режим доступен)'}")
    if config.telegram_bot_token:
        print(f"  Белый список chat_id: {len(config.allowed_chat_ids) if config.allowed_chat_ids else 'не задан (доступ всем)'}")
    soffice = _find_soffice()
    print(f"  LibreOffice для PDF-превью: {soffice or 'не найден (превью в веб-интерфейсе будут недоступны)'}")
    demo_files = sorted(p.name for p in config.demo_input_dir.glob("*")) if config.demo_input_dir.exists() else []
    print(f"  Демо-документы: {len(demo_files)} шт. в {config.demo_input_dir}")
    if not demo_files:
        print("    запустите: python demo/generate_demo.py")
        ok = False
    try:
        import openpyxl  # noqa: F401
        import docx  # noqa: F401
        import pymupdf  # noqa: F401
        import reportlab  # noqa: F401
        import ezdxf  # noqa: F401
        import flask  # noqa: F401
        print("  Python-зависимости: ОК")
    except ImportError as exc:
        print(f"  Python-зависимости: не хватает модуля {exc.name}. Выполните pip install -r requirements.txt")
        ok = False
    print()
    print("Итог:", "всё готово." if ok else "есть замечания — смотрите выше.")
    return 0 if ok else 1


def cmd_reset_demo(args, config: Config) -> int:
    if not args.yes:
        print(
            "Будут удалены демо-проект в рабочей базе и его файлы:\n"
            f"  {config.projects_dir / DEMO_PROJECT_ID}\n"
            "Для подтверждения запустите: python run.py reset-demo --yes"
        )
        return 2
    service = PtoService(config)
    old = service.storage.get_project(DEMO_PROJECT_ID)
    if old:
        service.storage.delete_project(DEMO_PROJECT_ID)
    demo_dir = service.project_dir(DEMO_PROJECT_ID)
    if demo_dir.exists():
        shutil.rmtree(demo_dir)
    print("Демо-проект очищен. При следующем запуске веб-интерфейса или /demo он будет создан заново.")
    return 0


def cmd_generate(args, config: Config) -> int:
    service = PtoService(config)
    try:
        manifest = service.generate(args.project_id, previews=not args.no_previews)
    except AnalysisError as exc:
        print(f"Ошибка: {exc}")
        return 1
    except KeyError as exc:
        print(exc)
        return 1
    print(f"Комплект готов: {manifest['zip_path']} ({manifest['zip_size'] / 1024:.0f} КБ)")
    for f in manifest["files"]:
        print(f"  · {f['rel']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ПТО-Агент: комплект документов ПТО из проекта, сметы и ВОР")
    parser.add_argument("-v", "--verbose", action="store_true", help="подробные логи")
    sub = parser.add_subparsers(dest="command", required=True)

    web = sub.add_parser("web", help="локальный веб-интерфейс")
    web.add_argument("--host", default=None)
    web.add_argument("--port", type=int, default=None)
    web.add_argument("--no-browser", action="store_true", help="не открывать браузер автоматически")
    web.set_defaults(func=cmd_web)

    tg = sub.add_parser("telegram", help="Telegram-бот (long polling)")
    tg.add_argument("--no-previews", action="store_true", help="не делать PDF-превью (быстрее)")
    tg.set_defaults(func=cmd_telegram)

    demo = sub.add_parser("demo", help="собрать демо-комплект в demo/output")
    demo.add_argument("--no-previews", action="store_true", help="не делать PDF-превью")
    demo.set_defaults(func=cmd_demo)

    check = sub.add_parser("check", help="проверить настройки и окружение")
    check.set_defaults(func=cmd_check)

    reset = sub.add_parser("reset-demo", help="очистить демо-проект в data")
    reset.add_argument("--yes", action="store_true", help="подтвердить очистку")
    reset.set_defaults(func=cmd_reset_demo)

    gen = sub.add_parser("generate", help="пересобрать комплект проекта в data по id")
    gen.add_argument("project_id")
    gen.add_argument("--no-previews", action="store_true")
    gen.set_defaults(func=cmd_generate)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.verbose)
    config = Config.from_env(BASE_DIR)
    try:
        return int(args.func(args, config) or 0)
    except KeyboardInterrupt:
        print("\nОстановлено.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
