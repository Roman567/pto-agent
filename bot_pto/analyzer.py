"""Сверка документов и сборка аналитической модели проекта."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from typing import Any

from .ai import AIClient, items_from_ai
from .config import Config
from .models import (
    DocumentSource,
    HiddenWork,
    HiddenWorkDoc,
    Issue,
    Material,
    ParsedDoc,
    ParsedItem,
    ProjectAnalysis,
    ProjectMeta,
    Signatory,
    StageInfo,
    WorkItem,
    money,
    qty as round_qty,
)
from .normbase import (
    DEFAULT_STAGES,
    HIDDEN_WORK_RULES,
    clean_section,
    hidden_rule_for,
    normalize_unit,
    okei_for,
    stage_for,
)
from .textutil import clean_space, format_money, format_qty, normalize_name, today_ru


class AnalysisError(Exception):
    """Недостаточно данных для формирования комплекта."""


@dataclass
class AnalysisOutcome:
    analysis: ProjectAnalysis
    issues: list[Issue] = field(default_factory=list)


def name_similarity(a: str, b: str) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    base = SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    if ta and tb:
        jac = len(ta & tb) / len(ta | tb)
        base = max(base, 0.65 * base + 0.35 * jac + 0.1 * jac)
    return min(base, 1.0)


def _strip_prefix_words(name: str) -> str:
    words = normalize_name(name).split()
    stop = {"устройство", "монтаж", "установка", "прокладка", "демонтаж", "разборка", "работы", "работ"}
    return " ".join(w for w in words if w not in stop)


def works_match(a: str, b: str) -> bool:
    if name_similarity(a, b) >= 0.8:
        return True
    sa, sb = set(_strip_prefix_words(a).split()), set(_strip_prefix_words(b).split())
    if not sa or not sb:
        return False
    inter = len(sa & sb)
    return inter / min(len(sa), len(sb)) >= 0.75 and inter >= 2


def analyze_documents(
    docs: list[ParsedDoc],
    meta_override: ProjectMeta | dict[str, Any] | None = None,
    config: Config | None = None,
    ai: AIClient | None = None,
    is_demo: bool = False,
) -> ProjectAnalysis:
    config = config or Config.from_env()
    ai = ai or AIClient(config)
    issues: list[Issue] = []

    def issue(severity: str, category: str, title: str, detail: str = "", source: str = "", recommendation: str = "") -> None:
        issues.append(Issue(severity, category, title, detail, source, recommendation))

    sources = [
        DocumentSource(
            filename=d.filename,
            kind=d.kind,
            kind_label=d.kind_label,
            summary=d.summary(),
            method=d.method,
            warnings=list(d.warnings),
            stats=d.stats,
        )
        for d in docs
    ]

    # ---------- 1. Метаданные ----------
    meta, raw_meta = _merge_meta(docs, meta_override, config, issues, is_demo)

    # ---------- 2. Позиции сметы и ВОР ----------
    estimate_docs = [d for d in docs if d.kind == "estimate" and d.items]
    vor_docs = [d for d in docs if d.kind == "vor" and d.items]
    est_items: list[ParsedItem] = []
    for d in estimate_docs:
        est_items.extend(d.items)
    vor_items: list[ParsedItem] = []
    for d in vor_docs:
        vor_items.extend(d.items)

    # Если табличный разбор не дал позиций — пробуем ИИ по тексту PDF/проекта
    if not est_items and not vor_items and ai.available:
        for d in docs:
            if d.raw_text and d.kind in ("estimate", "vor", "project", "unknown", "text"):
                data = ai.extract_items_from_text(d.raw_text, d.filename)
                if data:
                    parsed_items, warns = items_from_ai(data, d.filename)
                    if parsed_items:
                        d.items = parsed_items
                        d.kind = data.get("kind") if data.get("kind") in ("estimate", "vor") else ("estimate" if any(i.unit_price for i in parsed_items) else "vor")
                        d.warnings.extend(warns)
                        if d.kind == "estimate":
                            estimate_docs.append(d)
                            est_items.extend(parsed_items)
                        else:
                            vor_docs.append(d)
                            vor_items.extend(parsed_items)
                        d.method = "ai"
                        ai.used = True
                        ai.notes.append(f"ИИ извлёк позиции из «{d.filename}»: {len(parsed_items)}")
                        # обновим источник
                        for s in sources:
                            if s.filename == d.filename:
                                s.kind = d.kind
                                s.kind_label = d.kind_label
                                s.method = "ai"
                                s.summary = d.summary()
                                s.warnings = list(d.warnings)
                        break

    if not est_items and not vor_items:
        raise AnalysisError(
            "Не найдено ни одной позиции сметы или ведомости объёмов работ. Загрузите Excel/PDF с таблицей, где есть колонки "
            "«Наименование», «Ед. изм.», «Количество» (и «Цена» для сметы)."
        )
    if not estimate_docs and vor_items:
        issue(
            "important",
            "Комплектность",
            "Смета не найдена — цены в КС-2 не заполнены",
            "Позиции взяты из ведомости объёмов работ, цена за единицу принята 0,00 ₽. Акт КС-2 и справка КС-3 будут с нулевыми суммами до загрузки сметы.",
            recommendation="Загрузите смету (локальный сметный расчёт) с ценами и пересоберите комплект.",
        )
    if not vor_docs and estimate_docs:
        issue(
            "check",
            "Комплектность",
            "Ведомость объёмов работ не загружена",
            "Объёмы приняты по смете. Сверить их с технической ведомостью объёмов работ невозможно.",
            recommendation="Загрузите ведомость объёмов работ, чтобы бот проверил расхождения объёмов.",
        )

    # ---------- 3. Сверка сметы и ВОР ----------
    merged = _merge_estimate_and_vor(est_items, vor_items, estimate_docs, vor_docs, issues)

    # ---------- 4. Скрытые работы: из проекта, ИИ или эвристик ----------
    hidden_docs: list[HiddenWorkDoc] = []
    for d in docs:
        hidden_docs.extend(d.hidden_works)
    # текст всех документов с текстовым слоем — для ИИ-поиска скрытых работ
    # (в т.ч. PDF, который после ИИ-разбора стал сметой)
    project_text = "\n".join(d.raw_text for d in docs if d.raw_text)

    # если перечня скрытых работ нет, а ИИ доступен — просим ИИ определить по проекту
    if not hidden_docs and ai.available and project_text:
        candidate_names = [m.item.name for m in merged if hidden_rule_for(m.item.name)]
        if candidate_names:
            suggested = ai.suggest_hidden_works(candidate_names, project_text)
            if suggested:
                for s in suggested:
                    if not isinstance(s, dict) or not s.get("work"):
                        continue
                    hidden_docs.append(
                        HiddenWorkDoc(
                            name=clean_space(s.get("work")),
                            materials=clean_space(s.get("materials") or ""),
                            next_works=clean_space(s.get("next_works") or ""),
                            norm_basis=clean_space(s.get("norm_basis") or ""),
                            sheet_ref=clean_space(s.get("sheet_ref") or ""),
                            source="ИИ-анализ проектной документации",
                        )
                    )
                if hidden_docs:
                    ai.used = True
                    ai.notes.append(f"ИИ определил скрытые работы по проекту: {len(hidden_docs)}")

    used_hidden: set[int] = set()
    hidden_works: list[HiddenWork] = []
    items: list[WorkItem] = []
    hidden_candidates: list[tuple[int, int, float]] = []  # (merged_idx, hidden_idx, score)

    for mi, m in enumerate(merged):
        best: tuple[int, float] | None = None
        item_norm = normalize_name(m.item.name)
        is_demolition = any(k in item_norm for k in ("демонтаж", "разборка", "снос"))
        if not is_demolition:
            for hi, hd in enumerate(hidden_docs):
                if hi in used_hidden:
                    continue
                score = name_similarity(m.item.name, hd.name)
                if score >= 0.62 or works_match(m.item.name, hd.name):
                    if best is None or score > best[1]:
                        best = (hi, score)
        item_uid = f"w{mi + 1:03d}"
        stage_idx = m.stage
        wi = WorkItem(
            uid=item_uid,
            pos_smeta=m.item.pos if m.item.pos is not None else mi + 1,
            section=m.section,
            name=m.item.name,
            unit=normalize_unit(m.item.unit),
            okei=okei_for(m.item.unit),
            qty=round_qty(m.item.qty),
            unit_price=money(m.item.unit_price or 0.0),
            total=money((m.item.unit_price or 0.0) * m.item.qty),
            stage=stage_idx,
            code=m.item.code,
            qty_vor=m.vor_qty,
            stage_name="",
            source=m.item.source,
            flags=list(m.flags),
        )
        if best is not None:
            used_hidden.add(best[0])
            hd = hidden_docs[best[0]]
            wi.is_hidden = True
            hw = _make_hidden_work(wi, hd, len(hidden_works) + 1, from_doc=True)
            wi.hidden_uid = hw.uid
            hidden_works.append(hw)
        else:
            rule = hidden_rule_for(m.item.name)
            if rule:
                wi.is_hidden = True
                hw = _make_hidden_work(wi, None, len(hidden_works) + 1, from_doc=False)
                wi.hidden_uid = hw.uid
                hw.source = "Эвристика по наименованию работы"
                wi.flags.append("Скрытая работа определена по наименованию — проверьте")
                hidden_works.append(hw)
        items.append(wi)

    # скрытые работы из проекта, которым не нашлось позиции в смете/ВОР
    for hi, hd in enumerate(hidden_docs):
        if hi not in used_hidden:
            issue(
                "check",
                "Скрытые работы",
                f"В перечне скрытых работ есть позиция «{hd.name}», но её нет в смете/ведомости объёмов работ",
                f"Источник: {hd.source or 'проектная документация'}. АОСР по ней не сформирован.",
                recommendation="Проверьте, входит ли работа в объём подряда; при необходимости добавьте её в смету/ведомость объёмов работ.",
            )

    if not hidden_docs and not project_text:
        issue(
            "check",
            "Скрытые работы",
            "Проектная документация не загружена",
            "Перечень скрытых работ и АОСР собраны по наименованиям работ (эвристика). Состав, материалы и нормативные ссылки нужно проверить по проекту.",
            recommendation="Загрузите проектную документацию (PDF с текстом или DOCX) с перечнем скрытых работ.",
        )
    elif not hidden_docs:
        issue(
            "check",
            "Скрытые работы",
            "В проекте не найден готовый перечень скрытых работ",
            "АОСР собраны по наименованиям работ; материалы и нормативные ссылки требуют проверки.",
        )
    heuristic_count = sum(1 for h in hidden_works if not h.matched)
    if heuristic_count:
        issue(
            "check",
            "Скрытые работы",
            f"АОСР по эвристике: {heuristic_count}",
            "Для этих работ не было описания в проекте. Материалы, последующие работы и нормативы заполнены по справочнику.",
            recommendation="Сверьте состав АОСР с проектной документацией и фактическими сертификатами.",
        )
    if not hidden_works:
        issue(
            "check",
            "Скрытые работы",
            "Скрытые работы не обнаружены",
            "Среди позиций сметы/ведомости объёмов работ не найдено работ, которые обычно закрываются последующими конструкциями.",
            recommendation="Проверьте перечень скрытых работ вручную: возможно, они есть в проекте, но отсутствуют в смете.",
        )

    # ---------- 5. Материалы ----------
    materials = _merge_materials(docs)
    # дополняем материалы АОСР из спецификации, если в проекте не было списка
    for hw in hidden_works:
        hw.materials = _enrich_materials(hw, materials, items)

    # ---------- 6. Этапы и итоги ----------
    stages = _build_stages(items, hidden_works, docs, meta, issues)
    for wi in items:
        st = next((s for s in stages if s.index == wi.stage), None)
        if st:
            wi.stage_name = st.name
            st.items.append(wi)
    for wi in items:
        st = next((s for s in stages if s.index == wi.stage), None)
        if st:
            wi.pos_act = st.items.index(wi) + 1
    for hi, hw in enumerate(hidden_works):
        st = next((s for s in stages if s.index == hw.stage), None)
        if st:
            hw.act_date = st.period_end or meta.period_end or today_ru()
            hw.act_number = f"{hi + 1:02d}"
        cipher = meta.project_cipher or "проект"
        sheet = hw.sheet_ref or "лист уточнить"
        if not sheet.lower().startswith("лист") and not sheet.lower().startswith("л."):
            sheet = f"лист {sheet}"
        hw.design_doc = f"Рабочая документация, шифр {cipher}, {sheet}"

    # ---------- 7. Проверки и примечания ----------
    _add_general_issues(issues, meta, docs, items, hidden_works, stages, is_demo, ai)

    analysis = ProjectAnalysis(
        meta=meta,
        items=items,
        stages=stages,
        hidden_works=hidden_works,
        materials=materials,
        issues=issues,
        sources=sources,
        ai_used=ai.used,
        ai_notes=list(ai.notes),
    )
    return analysis


# ======================= вспомогательные функции =======================


@dataclass
class _MergedItem:
    item: ParsedItem
    section: str
    stage: int
    vor_qty: float | None = None
    flags: list[str] = field(default_factory=list)


def _merge_estimate_and_vor(
    est_items: list[ParsedItem],
    vor_items: list[ParsedItem],
    estimate_docs: list[ParsedDoc],
    vor_docs: list[ParsedDoc],
    issues: list[Issue],
) -> list[_MergedItem]:
    merged: list[_MergedItem] = []
    used_vor: set[int] = set()
    vor_src = vor_docs[0].filename if vor_docs else ""
    est_src = estimate_docs[0].filename if estimate_docs else ""

    for e in est_items:
        best_idx = -1
        best_score = 0.0
        for vi, v in enumerate(vor_items):
            if vi in used_vor:
                continue
            if normalize_unit(e.unit) != normalize_unit(v.unit) and normalize_unit(v.unit) not in normalize_unit(e.unit):
                # допускаем «м» и «м.п.» как совместимые
                if {normalize_unit(e.unit), normalize_unit(v.unit)} - {"м", "м.п."}:
                    continue
            score = name_similarity(e.name, v.name)
            if works_match(e.name, v.name):
                score = max(score, 0.85)
            if score > best_score:
                best_score = score
                best_idx = vi
        section = clean_section(e.section or "Без раздела")
        flags: list[str] = []
        vor_qty = None
        if best_idx >= 0 and best_score >= 0.72:
            used_vor.add(best_idx)
            v = vor_items[best_idx]
            vor_qty = v.qty
            if abs(e.qty - v.qty) > 0.001:
                flags.append(f"Расхождение с ведомостью объёмов работ: смета {format_qty(e.qty)} {e.unit}, ведомость объёмов работ {format_qty(v.qty)} {v.unit}")
                issues.append(
                    Issue(
                        severity="important",
                        category="Расхождение объёмов",
                        title=f"«{_short(e.name)}»: смета {format_qty(e.qty)} {e.unit} ≠ ведомость объёмов работ {format_qty(v.qty)} {v.unit}",
                        detail=(
                            f"В смете — {format_qty(e.qty)} {e.unit}, в ведомости объёмов работ — {format_qty(v.qty)} {v.unit}. "
                            f"В комплект принят объём по смете ({format_qty(e.qty)} {e.unit})."
                        ),
                        source=f"{e.source} ↔ {v.source}",
                        recommendation=(
                            "Сверьте объём с проектом и фактическими обмерами. Если верен объём ведомости объёмов работ — "
                            "исправьте смету/ведомость объёмов работ и пересоберите комплект; если верна смета — поправьте ведомость объёмов работ."
                        ),
                    )
                )
        else:
            flags.append("Отсутствует в ведомости объёмов работ — позиция взята из сметы")
            if vor_items:
                issues.append(
                    Issue(
                        severity="check",
                        category="Комплектность",
                        title=f"Позиция «{_short(e.name)}» есть в смете, но отсутствует в ведомости объёмов работ",
                        detail=(
                            f"Позиция № {e.pos or '—'} на сумму {format_money((e.unit_price or 0) * e.qty)} ₽ включена "
                            "в комплект по смете."
                        ),
                        source=e.source or est_src,
                        recommendation="Проверьте, согласована ли эта работа с заказчиком, и добавьте её в ведомость объёмов работ.",
                    )
                )
        merged.append(_MergedItem(item=e, section=section, stage=stage_for(section, e.name), vor_qty=vor_qty, flags=flags))

    # позиции ВОР, которых нет в смете
    for vi, v in enumerate(vor_items):
        if vi in used_vor:
            continue
        section = clean_section(v.section or "Без раздела")
        flags = ["Отсутствует в смете — цена не найдена"]
        if est_items:
            issues.append(
                Issue(
                    severity="important",
                    category="Комплектность",
                    title=f"Позиция «{_short(v.name)}» есть в ведомости объёмов работ, но отсутствует в смете",
                    detail=f"Объём {format_qty(v.qty)} {v.unit}. В комплект включена с ценой 0,00 ₽ — стоимость занижена.",
                    source=v.source or vor_src,
                    recommendation="Добавьте позицию в смету (или удалите из ведомости объёмов работ), затем пересоберите комплект.",
                )
            )
        merged.append(_MergedItem(item=v, section=section, stage=stage_for(section, v.name), flags=flags))

    return merged


def _short(text: str, limit: int = 70) -> str:
    text = clean_space(text)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _merge_meta(
    docs: list[ParsedDoc],
    override: ProjectMeta | dict[str, Any] | None,
    config: Config,
    issues: list[Issue],
    is_demo: bool,
) -> tuple[ProjectMeta, dict[str, Any]]:
    collected: dict[str, Any] = {}
    names: dict[str, list[str]] = {}
    addresses: dict[str, str] = {}
    # порядок применения: менее приоритетные → более приоритетные
    order = {"materials": 0, "vor": 1, "estimate": 2, "project": 3, "contract": 4}
    for d in sorted(docs, key=lambda x: order.get(x.kind, 0)):
        m = d.meta or {}
        for key in (
            "name", "object_address", "address", "customer", "customer_inn", "contractor", "contractor_inn",
            "designer", "designer_inn", "contract_number", "contract_date", "project_cipher",
            "vat_rate", "vat_included", "investor",
        ):
            if key in ("name", "address", "object_address"):
                continue
            val = m.get(key)
            if val not in (None, ""):
                collected[key] = val
        if m.get("name"):
            names.setdefault("name", []).append(clean_space(m["name"]))
        if m.get("address"):
            addresses["address"] = clean_space(m["address"])
        if m.get("object_address"):
            addresses["object_address"] = clean_space(m["object_address"])
        if m.get("signatories"):
            collected.setdefault("signatories", {}).update(m["signatories"])

    # объект: из договора/проекта; если адрес отдельно — склеиваем
    object_name = ""
    for candidate in (names.get("name") or []):
        if len(candidate) >= 5:
            object_name = candidate
    object_address = addresses.get("object_address") or ""
    if not object_address:
        parts = [p for p in (object_name, addresses.get("address", "")) if p]
        object_address = ", ".join(parts)
    # если object_address уже содержит название объекта — не дублируем
    name = object_name or (object_address.split(",")[0] if object_address else "")
    if name and object_address and object_address.startswith(name):
        pass

    meta = ProjectMeta(
        name=name or "Объект капитального ремонта",
        object_address=object_address or "адрес не указан",
        customer=collected.get("customer", ""),
        customer_inn=collected.get("customer_inn", ""),
        contractor=collected.get("contractor", ""),
        contractor_inn=collected.get("contractor_inn", ""),
        designer=collected.get("designer", ""),
        designer_inn=collected.get("designer_inn", ""),
        contract_number=collected.get("contract_number", ""),
        contract_date=collected.get("contract_date", ""),
        vat_rate=float(collected.get("vat_rate", config.vat_rate_default)),
        vat_included=bool(collected.get("vat_included", True)),
        project_cipher=collected.get("project_cipher", ""),
        investor=collected.get("investor", ""),
        signatories=collected.get("signatories", {}) or {},
    )

    # ручные переопределения из карточки проекта / диалога Telegram
    if override is not None:
        od = override.to_dict() if isinstance(override, ProjectMeta) else dict(override)
        for key, val in od.items():
            if key == "signatories":
                if val:
                    for k, v in val.items():
                        meta.signatories[k] = v if isinstance(v, Signatory) else Signatory(**v)
                continue
            if val in (None, "", []):
                continue
            if key == "vat_rate":
                try:
                    meta.vat_rate = float(val)
                except (TypeError, ValueError):
                    pass
            elif key == "vat_included":
                meta.vat_included = bool(val)
            else:
                setattr(meta, key, val)
        # если пользователь поменял название, а адрес остался старым — не трогаем, он правится отдельно

    # договор: номер и дата
    if not meta.contract_number:
        issues.append(
            Issue("check", "Реквизиты", "Не указан номер договора подряда", "В шапке КС-2/КС-3 поле «Договор подряда» останется незаполненным.", recommendation="Укажите номер и дату договора в карточке проекта.")
        )
    if not meta.customer:
        issues.append(
            Issue("important", "Реквизиты", "Не указан заказчик", "В шапке КС-2/КС-3 и АОСР не заполнены реквизиты заказчика.", recommendation="Укажите заказчика (наименование, ИНН) в карточке проекта.")
        )
    if not meta.contractor:
        issues.append(
            Issue("important", "Реквизиты", "Не указан подрядчик", "В шапке КС-2/КС-3 и АОСР не заполнены реквизиты подрядчика.", recommendation="Укажите подрядчика (наименование, ИНН) в карточке проекта.")
        )
    if not meta.signatories:
        issues.append(
            Issue("check", "Подписанты", "Не указаны подписанты", "В АОСР подписи останутся с прочерками.", recommendation="Загрузите выписку договора/приказы или заполните подписантов вручную.")
        )
    return meta, collected


def _merge_materials(docs: list[ParsedDoc]) -> list[Material]:
    out: list[Material] = []
    # сначала документы-ведомости материалов, затем проект и остальные
    ordered = sorted(docs, key=lambda d: 0 if d.kind == "materials" else 1)
    for d in ordered:
        for m in d.materials:
            unit = normalize_unit(m.unit)
            duplicate = False
            for existing in out:
                if normalize_unit(existing.unit) == unit and (
                    normalize_name(existing.name) == normalize_name(m.name)
                    or name_similarity(existing.name, m.name) >= 0.88
                ):
                    # дополняем пустые поля из второго источника
                    if not existing.quality_doc and m.quality_doc:
                        existing.quality_doc = m.quality_doc
                    if not existing.application and m.application:
                        existing.application = m.application
                    duplicate = True
                    break
            if duplicate:
                continue
            out.append(
                Material(
                    name=m.name,
                    unit=unit,
                    qty=m.qty,
                    quality_doc=m.quality_doc,
                    application=m.application,
                    source=m.source,
                )
            )
    return out


def _make_hidden_work(wi: WorkItem, hd: HiddenWorkDoc | None, seq: int, from_doc: bool) -> HiddenWork:
    rule = hidden_rule_for(wi.name) or {}
    if hd is not None:
        materials = _split_materials(hd.materials)
        next_works = hd.next_works
        norm = hd.norm_basis
        sheet_ref = hd.sheet_ref
        name = wi.name
        matched = True
        source = hd.source
    else:
        materials = list(rule.get("materials", []))
        next_works = rule.get("next", "Производство последующих работ по проекту")
        norm = rule.get("norm", "Проектная и рабочая документация; действующие СП и ГОСТ")
        sheet_ref = ""
        name = wi.name
        matched = False
        source = "Эвристика по наименованию работы"
    if not materials:
        materials = list(rule.get("materials", []))
    if not next_works:
        next_works = rule.get("next", "Производство последующих работ по проекту")
    if not norm:
        norm = rule.get("norm", "Проектная и рабочая документация; действующие СП и ГОСТ")
    return HiddenWork(
        uid=f"h{seq:02d}",
        item_uid=wi.uid,
        name=name,
        item_name=wi.name,
        stage=wi.stage,
        act_number=f"{seq:02d}",
        sheet_ref=sheet_ref,
        design_doc="",  # заполним после сборки стадий (нужен шифр)
        materials=materials,
        next_works=next_works,
        norm_basis=norm,
        source=source,
        matched=matched,
    )


def _split_materials(text: str) -> list[str]:
    if not text:
        return []
    parts = re.split(r"[;\n]+", text)
    return [clean_space(p).strip(" .") for p in parts if clean_space(p).strip(" .")]


def _enrich_materials(hw: HiddenWork, materials: list[Material], items: list[WorkItem]) -> list[str]:
    """Если в АОСР не хватает материалов — ищем в спецификации по применению."""
    result = [clean_space(m) for m in hw.materials if clean_space(m)]
    # если в строках нет реквизитов документа качества, пробуем дополнить из спецификации
    for mat in materials:
        if not mat.application:
            continue
        if works_match(mat.application, hw.item_name) or name_similarity(mat.application, hw.item_name) >= 0.72:
            label = mat.name
            if mat.quality_doc:
                label += f" — {mat.quality_doc}"
            if not any(normalize_name(mat.name) in normalize_name(r) for r in result):
                # не добавляем все материалы спецификации, только если список пуст или это явно тот же материал
                if not result:
                    result.append(label)
    return result


def _build_stages(
    items: list[WorkItem],
    hidden_works: list[HiddenWork],
    docs: list[ParsedDoc],
    meta: ProjectMeta,
    issues: list[Issue],
) -> list[StageInfo]:
    contract_stages: list[dict[str, Any]] = []
    for d in docs:
        if d.kind == "contract" and d.stages:
            contract_stages.extend(d.stages)
    stage_indices = sorted({wi.stage for wi in items})
    stages: list[StageInfo] = []
    today = today_ru()
    year_start = f"01.01.{today[-4:]}"
    default_start = meta.period_start or year_start
    default_end = meta.period_end or today

    for ordinal, idx in enumerate(stage_indices, start=1):
        cs = next((c for c in contract_stages if int(c.get("index", 0)) == idx), None)
        if cs:
            name = clean_space(cs.get("name")) or DEFAULT_STAGES.get(idx, f"Этап {idx}")
            start = cs.get("period_start") or default_start
            end = cs.get("period_end") or default_end
            act_number = int(cs.get("index", idx))
        else:
            name = DEFAULT_STAGES.get(idx, f"Этап {idx}")
            start, end = default_start, default_end
            act_number = ordinal
        st = StageInfo(
            index=idx,
            name=name,
            period_start=start,
            period_end=end,
            act_number=act_number,
            act_date=end,
        )
        stages.append(st)

    if not contract_stages:
        issues.append(
            Issue(
                "check",
                "Этапы и даты",
                "Календарный график этапов не найден",
                f"Этапы определены по разделам сметы/ведомости объёмов работ, отчётный период принят: {default_start} — {default_end}. "
                "Номера и даты актов КС-2/КС-3 нужно проверить.",
                recommendation="Загрузите договор с календарным графиком (DOCX/PDF) или укажите период в карточке проекта.",
            )
        )
    else:
        # сверяем суммы этапов по договору с расчётом
        for st in stages:
            cs = next((c for c in contract_stages if int(c.get("index", 0)) == st.index), None)
            if cs and cs.get("amount") is not None:
                amount = float(cs["amount"])
                calc = sum(wi.total for wi in items if wi.stage == st.index)
                if abs(amount - calc) > 1.0:
                    issues.append(
                        Issue(
                            "check",
                            "Этапы и суммы",
                            f"Сумма «{st.name}» по договору не совпадает с расчётом",
                            f"По договору — {format_money(amount)} ₽, по позициям сметы — {format_money(calc)} ₽ (разница {format_money(calc - amount)} ₽).",
                            recommendation="Проверьте состав работ этапа и расхождения сметы/ведомости объёмов работ.",
                        )
                    )
        extra = [c for c in contract_stages if int(c.get("index", 0)) not in stage_indices]
        if extra:
            issues.append(
                Issue(
                    "info",
                    "Этапы и даты",
                    f"В договоре {len(contract_stages)} этапов, работы распределены на {len(stage_indices)}",
                    "Этапы без позиций в смете/ведомости объёмов работ не включены в акты. Проверьте, не пропущены ли работы.",
                )
            )
        issues.append(
            Issue(
                "info",
                "Этапы и даты",
                "Даты актов КС-2/КС-3 проставлены по календарному графику",
                "Номера актов равны номеру этапа; дата акта — дата окончания этапа по договору. Скорректируйте по фактическим датам приёмки.",
                source=", ".join(d.filename for d in docs if d.kind == "contract" and d.stages),
            )
        )
    # незаполненный период
    for st in stages:
        if not st.period_start or not st.period_end:
            issues.append(
                Issue("check", "Этапы и даты", f"Не заполнен период этапа «{st.name}»", "В КС-2/КС-3 отчётный период будет пустым.")
            )
    return stages


def _add_general_issues(
    issues: list[Issue],
    meta: ProjectMeta,
    docs: list[ParsedDoc],
    items: list[WorkItem],
    hidden_works: list[HiddenWork],
    stages: list[StageInfo],
    is_demo: bool,
    ai: AIClient,
) -> None:
    if is_demo:
        issues.insert(
            0,
            Issue(
                "info",
                "Демо-данные",
                "Учебный демо-проект: реквизиты, сертификаты и подписанты вымышлены",
                "Перед использованием шаблонов на реальном объекте замените реквизиты сторон, договор, подписи, номера сертификатов и даты на фактические.",
                recommendation="Загрузите свои документы или отредактируйте карточку проекта.",
            ),
        )
    issues.append(
        Issue(
            "info",
            "Нормативная проверка",
            "Нормативные ссылки в АОСР носят справочный характер",
            "Перед подписанием сверьте действующие редакции СП/ГОСТ, номера пунктов и листов рабочей документации на дату освидетельствования.",
            source="Приказ Минстроя № 344/пр (прил. № 3), ГОСТ Р 51872-2024",
        )
    )
    issues.append(
        Issue(
            "info",
            "Проверка инженером ПТО",
            "Комплект является черновиком для проверки",
            "Объёмы, цены, даты, подписанты и фактические отметки должны быть подтверждены инженером ПТО по первичным документам и обмерам. ИИ не заменяет строительный контроль.",
        )
    )
    if ai.notes:
        for note in ai.notes[:5]:
            issues.append(Issue("info", "ИИ-слой", "Примечание ИИ", note))
    # если в смете есть позиции с нулевой ценой
    zero_price = [wi for wi in items if wi.unit_price <= 0]
    if zero_price:
        issues.append(
            Issue(
                "important",
                "Цены",
                f"Позиций с нулевой ценой: {len(zero_price)}",
                "; ".join(f"№ {wi.pos_smeta} «{_short(wi.name, 45)}»" for wi in zero_price[:8]),
                recommendation="Заполните цены в смете или в карточке проекта.",
            )
        )
