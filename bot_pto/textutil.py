from __future__ import annotations

import re
from datetime import date, datetime

MONTHS_RU = {
    "января": 1, "январь": 1,
    "февраля": 2, "февраль": 2,
    "марта": 3, "март": 3,
    "апреля": 4, "апрель": 4,
    "мая": 5, "май": 5,
    "июня": 6, "июнь": 6,
    "июля": 7, "июль": 7,
    "августа": 8, "август": 8,
    "сентября": 9, "сентябрь": 9,
    "октября": 10, "октябрь": 10,
    "ноября": 11, "ноябрь": 11,
    "декабря": 12, "декабрь": 12,
}


def clean_space(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ")).strip()


def parse_number(value: object) -> float | None:
    """Число из ячейки/текста: «1 234,56», «1 234 567,89 руб.», 12.5."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = clean_space(value)
    if not text:
        return None
    text = text.replace("₽", "").replace("руб.", "").replace("руб", "").replace(" ", "")
    text = text.replace("−", "-").replace("–", "-").replace("—", "-")
    text = re.sub(r"[^0-9,.\-]", "", text)
    if not text or text in ("-", ".", ","):
        return None
    neg = text.startswith("-")
    text = text.lstrip("-")
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        if text.count(",") > 1:
            # 1,234,567 — разделители тысяч
            text = text.replace(",", "")
        else:
            text = text.replace(",", ".")
    elif text.count(".") > 1:
        text = text.replace(".", "")
    try:
        number = float(text)
    except ValueError:
        return None
    return -number if neg else number


def normalize_name(value: object) -> str:
    text = clean_space(value).lower().replace("ё", "е")
    text = text.replace("«", '"').replace("»", '"').replace("“", '"').replace("”", '"')
    text = re.sub(r"[^a-zа-я0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_date(value: object) -> str:
    """Вернуть дату в формате ДД.ММ.ГГГГ или пустую строку."""
    text = clean_space(value).lower()
    if not text:
        return ""
    m = re.search(r"(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})", text)
    if m:
        d, mo, y = map(int, m.groups())
        try:
            return date(y, mo, d).strftime("%d.%m.%Y")
        except ValueError:
            return ""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        y, mo, d = map(int, m.groups())
        try:
            return date(y, mo, d).strftime("%d.%m.%Y")
        except ValueError:
            return ""
    m = re.search(r"(\d{1,2})\s+([а-я]+)\s+(\d{4})", text)
    if m:
        d = int(m.group(1))
        mo = MONTHS_RU.get(m.group(2))
        y = int(m.group(3))
        if mo:
            try:
                return date(y, mo, d).strftime("%d.%m.%Y")
            except ValueError:
                return ""
    return ""


def parse_period(text: object) -> tuple[str, str]:
    """«с 01.09.2026 по 31.10.2026» → ('01.09.2026', '31.10.2026')."""
    raw = clean_space(text).lower()
    dates = re.findall(r"\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4}", raw)
    if len(dates) >= 2:
        return parse_date(dates[0]), parse_date(dates[1])
    return "", ""


def date_from_iso(value: str) -> str:
    if not value:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
    if m:
        return f"{m.group(3)}.{m.group(2)}.{m.group(1)}"
    return parse_date(value)


def today_ru() -> str:
    return datetime.now().strftime("%d.%m.%Y")


def format_money(value: float | None, decimals: int = 2) -> str:
    if value is None:
        return "—"
    sign = "-" if value < 0 else ""
    number = abs(float(value))
    text = f"{number:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return sign + text


def format_qty(value: float | None) -> str:
    if value is None:
        return "—"
    number = round(float(value), 4)
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number)):,}".replace(",", " ")
    text = f"{number:,.4f}".replace(",", " ").replace(".", ",").rstrip("0").rstrip(",")
    return text


def format_number_short(value: float | None) -> str:
    if value is None:
        return "—"
    if abs(value) >= 1_000_000:
        text = f"{value / 1_000_000:.2f}".replace(".", ",").rstrip("0").rstrip(",")
        return f"{text} млн"
    if abs(value) >= 10_000:
        text = f"{value / 1_000:.0f}".replace(".", ",")
        return f"{text} тыс."
    return format_money(value, 0)
