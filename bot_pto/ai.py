"""Опциональный ИИ-слой (OpenAI-совместимый API: RouterAI, OpenRouter и др.).

ИИ используется только там, где детерминированный табличный разбор не справился:
- извлечение позиций из PDF без таблиц / нестандартных таблиц;
- поиск скрытых работ и их описаний, если в проекте нет готового перечня;
- разбор договора в свободной форме.
Все числовые данные проходят валидацию; при сомнении ставится пометка «Проверить».
"""
from __future__ import annotations

import json
import re
from typing import Any

import requests

from .config import Config
from .models import HiddenWorkDoc, Issue, ParsedItem
from .normbase import normalize_unit
from .textutil import clean_space, parse_number

SYSTEM_PROMPT = (
    "Ты — старший инженер ПТО в России. Разбираешь строительную документацию строго по тексту источника. "
    "Никогда не выдумываешь объёмы, цены, реквизиты, номера сертификатов и даты: если данных нет — null. "
    "Отвечай только валидным JSON без пояснений и markdown."
)


class AIClient:
    def __init__(self, config: Config):
        self.config = config
        self.notes: list[str] = []
        self.used = False

    @property
    def available(self) -> bool:
        return bool(self.config.llm_api_key and self.config.llm_base_url and self.config.llm_model)

    def chat_json(self, user_prompt: str, max_tokens: int = 3000, temperature: float = 0.1) -> Any | None:
        if not self.available:
            return None
        url = f"{self.config.llm_base_url}/chat/completions"
        payload = {
            "model": self.config.llm_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.config.llm_api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://local.pto-agent",
            "X-Title": "PTO-Agent",
        }
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=self.config.llm_timeout)
            if resp.status_code >= 400:
                self.notes.append(f"ИИ вернул HTTP {resp.status_code}: {resp.text[:180]}")
                return None
            data = resp.json()
            self.used = True
            content = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )
            return _parse_json_loose(content)
        except (requests.RequestException, ValueError, KeyError, IndexError) as exc:
            self.notes.append(f"ИИ недоступен: {type(exc).__name__}: {str(exc)[:160]}")
            return None

    # --- Извлечение сметы / ВОР из текста ---
    def extract_items_from_text(self, text: str, filename: str) -> dict[str, Any] | None:
        if not self.available or not text.strip():
            return None
        prompt = f"""Извлеки из документа «{filename}» позиции сметы или ведомости объёмов работ.
Верни JSON:
{{
  "kind": "estimate" | "vor",
  "title": "название документа или null",
  "items": [
    {{"section": "раздел или null", "code": "шифр/расценка или null", "name": "наименование точно как в тексте",
      "unit": "ед. изм. как в тексте", "qty": число или null, "unit_price": число или null}}
  ]
}}
Правила:
- только позиции, которые явно есть в тексте; ничего не добавляй и не округляй;
- если цены нет — kind="vor" и unit_price=null;
- числа записывай как числа (десятичный разделитель — точка), без пробелов и валюты;
- разделы («Раздел 1…») указывай в section у следующих за ними позиций;
- строки «Итого», «НДС», «Всего» позициями не считай.

ТЕКСТ ДОКУМЕНТА:
{text[:45000]}
"""
        data = self.chat_json(prompt, max_tokens=5000)
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return None
        return data

    # --- Скрытые работы ---
    def suggest_hidden_works(self, work_names: list[str], project_text: str) -> list[dict[str, Any]] | None:
        if not self.available:
            return None
        names = "\n".join(f"- {n}" for n in work_names[:80])
        prompt = f"""По проектной документации определи, какие из перечисленных работ являются скрытыми
(их результат закрывается последующими конструкциями/слоями и недоступен для осмотра без разборки).
Не считай скрытыми демонтажные работы, окраску, установку дверей, светильников, радиаторов, пусконаладку.

Верни JSON:
{{"hidden": [{{"work": "точное наименование из списка", "materials": "материалы и документы о качестве (только из текста проекта, иначе null)",
  "next_works": "что разрешается делать после (из текста проекта, иначе null)",
  "norm_basis": "конкретные разделы/пункты нормативов и рабочей документации (из текста, иначе null)",
  "sheet_ref": "лист рабочей документации (из текста, иначе null)"}}]}}

СПИСОК РАБОТ:
{names}

ПРОЕКТНАЯ ДОКУМЕНТАЦИЯ (фрагменты):
{project_text[:30000] if project_text.strip() else "(текст проекта не загружен — заполняй только work и next_works, остальное null)"}
"""
        data = self.chat_json(prompt, max_tokens=3500)
        if not isinstance(data, dict) or not isinstance(data.get("hidden"), list):
            return None
        return data["hidden"]


def _parse_json_loose(content: str) -> Any | None:
    if not content:
        return None
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # ищем самый внешний JSON-объект/массив
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = text.find(open_ch)
        end = text.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                continue
    return None


def items_from_ai(data: dict[str, Any], filename: str) -> tuple[list[ParsedItem], list[str]]:
    """Валидирует ответ ИИ и превращает в ParsedItem."""
    items: list[ParsedItem] = []
    warnings: list[str] = []
    kind = data.get("kind") or "vor"
    section = ""
    for i, raw in enumerate(data.get("items") or []):
        if not isinstance(raw, dict):
            continue
        name = clean_space(raw.get("name"))
        if not name:
            continue
        if raw.get("section"):
            section = clean_space(raw.get("section"))
        unit_raw = clean_space(raw.get("unit"))
        qty_val = parse_number(raw.get("qty"))
        price_val = parse_number(raw.get("unit_price"))
        if qty_val is None or not unit_raw:
            warnings.append(f"ИИ: позиция «{name[:50]}» без объёма/единицы — пропущена")
            continue
        if kind == "estimate" and price_val is None and "ИИ" not in " ".join(warnings):
            warnings.append("ИИ: у части позиций нет цены — проверьте")
        unit = normalize_unit(unit_raw)
        items.append(
            ParsedItem(
                name=name,
                unit=unit,
                qty=qty_val,
                section=section or "Без раздела",
                pos=i + 1,
                code=clean_space(raw.get("code")),
                unit_price=price_val,
                total=round(qty_val * price_val, 2) if price_val is not None else None,
                source=f"{filename} / ИИ-разбор",
            )
        )
    return items, warnings
