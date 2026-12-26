"""Содержимое актов освидетельствования скрытых работ (АОСР) по приложению № 3 приказа 344/пр."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..models import ProjectAnalysis, ProjectMeta, Signatory
from ..textutil import clean_space, format_qty

MONTHS_GEN = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля", 5: "мая", 6: "июня",
    7: "июля", 8: "августа", 9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}


def date_long_ru(value: str) -> str:
    parts = (value or "").split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        d, m, y = int(parts[0]), int(parts[1]), int(parts[2])
        if m in MONTHS_GEN:
            return f"«{d:02d}» {MONTHS_GEN[m]} {y} г."
    return value or "«___» __________ 20__ г."


@dataclass
class AosrSignerRow:
    role: str
    position: str
    name: str
    document: str
    organization: str = ""
    signature: str = "____________"


@dataclass
class AosrAct:
    number: str
    date: str
    date_long: str
    stage: int
    stage_name: str
    item_name: str
    section: str
    pos_smeta: int | str
    qty_text: str
    unit: str
    design_doc: str
    sheet_ref: str
    project_cipher: str
    materials: list[str]
    next_works: str
    norm_basis: str
    period_start: str
    period_end: str
    object_text: str
    customer: str
    contractor: str
    designer: str
    executor_org: str
    signers: list[AosrSignerRow] = field(default_factory=list)
    copies: int = 5
    appendices: list[str] = field(default_factory=list)
    notes: str = ""


def _short_org(full: str) -> str:
    """«ООО „Академия-Центр“, ИНН …, адрес» → «ООО „Академия-Центр“»."""
    text = clean_space(full)
    if "," in text:
        first = text.split(",")[0].strip()
        if first:
            return first
    return text


def _signer_row(meta: ProjectMeta, key: str, role: str, org: str) -> AosrSignerRow:
    s: Signatory | None = meta.signatories.get(key) if isinstance(meta.signatories, dict) else None
    if isinstance(s, dict):
        s = Signatory(**s)
    if s is None:
        return AosrSignerRow(role=role, position="____________________", name="____________________", document="____________________", organization=org)
    return AosrSignerRow(
        role=role,
        position=s.position or "____________________",
        name=s.name or "____________________",
        document=s.document or "____________________",
        organization=org,
    )


def build_aosr_acts(analysis: ProjectAnalysis) -> list[AosrAct]:
    meta = analysis.meta
    acts: list[AosrAct] = []
    counterparts = [_short_org(meta.customer), _short_org(meta.contractor), _short_org(meta.designer)]
    counterparts = [c for c in counterparts if c]
    object_text = ", ".join([meta.name] + ([meta.object_address] if meta.object_address and meta.object_address not in meta.name else []))
    # если адрес не входит в название — добавляем; в демо object_address — это адрес
    if meta.object_address and meta.object_address not in object_text:
        object_text += f", {meta.object_address}"

    for hw in analysis.hidden_works:
        item = analysis.item(hw.item_uid)
        stage = analysis.stage(hw.stage)
        stage_name = stage.name if stage else f"Этап {hw.stage}"
        period_start = stage.period_start if stage else (meta.period_start or "")
        period_end = stage.period_end if stage else (meta.period_end or "")
        qty_text = format_qty(item.qty) if item else ""
        unit = item.unit if item else ""
        pos_smeta = item.pos_smeta if item else ""
        section = item.section if item else ""
        materials = [clean_space(m) for m in hw.materials if clean_space(m)]
        if not materials:
            materials = ["Материалы и изделия — указать по документам о качестве"]
        sheet = hw.sheet_ref or "лист уточнить"
        if not sheet.lower().startswith(("лист", "л.")):
            sheet = f"лист {sheet}"
        signers = [
            _signer_row(meta, "customer_control", "Представитель застройщика (технического заказчика) по вопросам строительного контроля", _short_org(meta.customer)),
            _signer_row(meta, "builder", "Представитель лица, осуществляющего строительство", _short_org(meta.contractor)),
            _signer_row(meta, "builder_control", "Представитель лица, осуществляющего строительство, по вопросам строительного контроля", _short_org(meta.contractor)),
        ]
        if meta.designer or "designer" in meta.signatories:
            signers.append(_signer_row(meta, "designer", "Представитель лица, осуществляющего подготовку проектной документации", _short_org(meta.designer)))
        signers.append(_signer_row(meta, "executor", "Представитель лица, выполнившего работы", _short_org(meta.contractor)))
        acts.append(
            AosrAct(
                number=hw.act_number or "01",
                date=hw.act_date or period_end or "",
                date_long=date_long_ru(hw.act_date or period_end or ""),
                stage=hw.stage,
                stage_name=stage_name,
                item_name=hw.item_name,
                section=section,
                pos_smeta=pos_smeta,
                qty_text=qty_text,
                unit=unit,
                design_doc=hw.design_doc or f"Рабочая документация, шифр {meta.project_cipher or '___'}, {sheet}",
                sheet_ref=sheet,
                project_cipher=meta.project_cipher or "___",
                materials=materials,
                next_works=hw.next_works,
                norm_basis=hw.norm_basis,
                period_start=period_start,
                period_end=period_end,
                object_text=object_text,
                customer=meta.customer or "____________________",
                contractor=meta.contractor or "____________________",
                designer=meta.designer or "____________________",
                executor_org=_short_org(meta.contractor) or "____________________",
                signers=signers,
                copies=len(signers),
                appendices=[
                    "Исполнительная схема (чертёж) фактического положения конструкций — на ___ л.",
                    "Документы, подтверждающие качество применяемых материалов (паспорта, сертификаты), — на ___ л.",
                    "Результаты экспертиз, обследований, лабораторных и иных испытаний (при наличии) — на ___ л.",
                ],
                notes="Нормативные ссылки и даты освидетельствования проверить по фактическим документам на дату подписания.",
            )
        )
    return acts


def act_points(act: AosrAct) -> list[tuple[str, str]]:
    """Семь пунктов формы АОСР."""
    materials_text = "\n".join(f"— {m}" for m in act.materials)
    return [
        (
            "1. К освидетельствованию предъявлены следующие работы",
            f"{act.item_name}.\nОбъём: {act.qty_text} {act.unit}. Позиция сметы № {act.pos_smeta}. Раздел: {act.section}. Этап: {act.stage_name}.",
        ),
        (
            "2. Работы выполнены по проектной документации",
            f"{act.design_doc}.",
        ),
        (
            "3. При выполнении работ применены",
            materials_text + "\n(реквизиты документов о качестве сверить с фактическими паспортами и сертификатами).",
        ),
        (
            "4. Предъявлены документы, подтверждающие соответствие работ предъявляемым к ним требованиям",
            "Исполнительная схема (чертёж) фактического положения конструкций; документы, подтверждающие качество материалов; результаты экспертиз, обследований, лабораторных и иных испытаний (при наличии). Перечень — в разделе «Приложения».",
        ),
        (
            "5. Даты начала и окончания работ",
            f"с {act.period_start or '__.__.____'} по {act.period_end or '__.__.____'} (указаны по календарному графику этапа — скорректировать по фактическим датам выполнения и освидетельствования).",
        ),
        (
            "6. Работы выполнены в соответствии с",
            f"{act.norm_basis}; рабочей документацией шифр {act.project_cipher}, {act.sheet_ref}; требованиями проектной документации и технических регламентов.",
        ),
        (
            "7. Разрешается производство последующих работ",
            f"{act.next_works}.",
        ),
    ]
