from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


def money(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def qty(value: float) -> float:
    return round(float(value) + 1e-12, 4)


@dataclass
class Signatory:
    role: str
    name: str = ""
    position: str = ""
    document: str = ""

    def as_line(self) -> str:
        parts = [p for p in (self.position, self.name) if p]
        line = ", ".join(parts)
        if self.document:
            line += f" ({self.document})"
        return line or "____________________"


@dataclass
class ProjectMeta:
    name: str = ""
    object_address: str = ""
    customer: str = ""
    customer_inn: str = ""
    contractor: str = ""
    contractor_inn: str = ""
    designer: str = ""
    designer_inn: str = ""
    contract_number: str = ""
    contract_date: str = ""
    vat_rate: float = 22.0
    vat_included: bool = True
    project_cipher: str = ""
    period_start: str = ""
    period_end: str = ""
    investor: str = ""
    signatories: dict[str, Signatory] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["signatories"] = {
            k: (v.to_dict() if hasattr(v, "to_dict") else asdict(v)) for k, v in self.signatories.items()
        }
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ProjectMeta":
        data = dict(data or {})
        signatories = {}
        for key, value in (data.pop("signatories", None) or {}).items():
            if isinstance(value, Signatory):
                signatories[key] = value
            elif isinstance(value, dict):
                signatories[key] = Signatory(**value)
        known = {f for f in cls.__dataclass_fields__} - {"signatories"}
        clean = {k: v for k, v in data.items() if k in known}
        return cls(signatories=signatories, **clean)

    def signer(self, key: str, default: str = "") -> Signatory:
        if key not in self.signatories:
            return Signatory(role=default or key)
        s = self.signatories[key]
        if not isinstance(s, Signatory):
            s = Signatory(**s)
        return s


# Ключи подписантов в АОСР (приказ Минстроя 344/пр, приложение № 3)
SIGNER_CUSTOMER = "customer_control"
SIGNER_BUILDER = "builder"
SIGNER_BUILDER_CONTROL = "builder_control"
SIGNER_DESIGNER = "designer"
SIGNER_EXECUTOR = "executor"


@dataclass
class ParsedItem:
    name: str
    unit: str
    qty: float
    section: str = ""
    pos: int | None = None
    code: str = ""
    unit_price: float | None = None
    total: float | None = None
    source: str = ""
    kind: str = "work"  # work | material
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Material:
    name: str
    unit: str = ""
    qty: float | None = None
    quality_doc: str = ""
    application: str = ""
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HiddenWorkDoc:
    """Скрытая работа, описанная в проектной документации / ведомости."""

    name: str
    materials: str = ""
    next_works: str = ""
    norm_basis: str = ""
    sheet_ref: str = ""
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParsedDoc:
    filename: str
    kind: str = "unknown"  # estimate | vor | project | contract | materials | unknown
    title: str = ""
    method: str = "table"  # table | ai | text
    items: list[ParsedItem] = field(default_factory=list)
    materials: list[Material] = field(default_factory=list)
    hidden_works: list[HiddenWorkDoc] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    stages: list[dict[str, Any]] = field(default_factory=list)
    pages: int = 0
    sections: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: str = ""
    raw_text: str = ""
    stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        # raw_text не храним в JSON проекта, чтобы не раздувать базу
        data.pop("raw_text", None)
        return data

    @property
    def kind_label(self) -> str:
        return {
            "estimate": "Смета",
            "vor": "Ведомость объёмов работ",
            "project": "Проектная документация",
            "contract": "Договор подряда",
            "materials": "Ведомость материалов",
            "unknown": "Документ",
        }.get(self.kind, "Документ")

    def summary(self) -> str:
        if self.kind in ("estimate", "vor"):
            total = ""
            if self.kind == "estimate" and self.items:
                total = f" · {sum((i.total or 0) for i in self.items):,.2f} ₽".replace(",", " ")
            return f"{len(self.items)} позиций{total}"
        if self.kind == "materials":
            return f"{len(self.materials)} материалов"
        if self.kind == "project":
            bits = []
            if self.pages:
                bits.append(f"{self.pages} стр.")
            if self.hidden_works:
                bits.append(f"скрытых работ: {len(self.hidden_works)}")
            if self.materials:
                bits.append(f"материалов: {len(self.materials)}")
            return " · ".join(bits) or "текст распознан"
        if self.kind == "contract":
            bits = []
            if self.stages:
                bits.append(f"этапов: {len(self.stages)}")
            if self.meta.get("contract_number"):
                bits.append(f"договор № {self.meta['contract_number']}")
            return " · ".join(bits) or "реквизиты распознаны"
        return self.notes or "файл сохранён"


@dataclass
class WorkItem:
    uid: str
    pos_smeta: int | str
    section: str
    name: str
    unit: str
    okei: str
    qty: float
    unit_price: float
    total: float
    stage: int
    kind: str = "work"
    code: str = ""
    qty_vor: float | None = None
    stage_name: str = ""
    is_hidden: bool = False
    hidden_uid: str | None = None
    source: str = ""
    flags: list[str] = field(default_factory=list)
    pos_act: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkItem":
        return cls(**data)


@dataclass
class StageInfo:
    index: int
    name: str
    period_start: str = ""
    period_end: str = ""
    act_number: int = 1
    act_date: str = ""
    items: list[WorkItem] = field(default_factory=list)

    @property
    def total(self) -> float:
        return money(sum(i.total for i in self.items))

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "act_number": self.act_number,
            "act_date": self.act_date,
            "items_count": len(self.items),
            "total": self.total,
        }


@dataclass
class HiddenWork:
    uid: str
    item_uid: str
    name: str
    item_name: str
    stage: int
    act_number: str = ""
    act_date: str = ""
    sheet_ref: str = ""
    design_doc: str = ""
    materials: list[str] = field(default_factory=list)
    next_works: str = ""
    norm_basis: str = ""
    source: str = ""
    matched: bool = True
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Issue:
    severity: str = "check"  # important | check | info
    category: str = ""
    title: str = ""
    detail: str = ""
    source: str = ""
    recommendation: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["severity_label"] = self.severity_label
        return data

    @property
    def severity_label(self) -> str:
        return {"important": "Важно", "check": "Проверить", "info": "Инфо"}.get(self.severity, self.severity)


@dataclass
class DocumentSource:
    filename: str
    kind: str
    kind_label: str
    summary: str
    size: int = 0
    method: str = "table"
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProjectAnalysis:
    meta: ProjectMeta
    items: list[WorkItem] = field(default_factory=list)
    stages: list[StageInfo] = field(default_factory=list)
    hidden_works: list[HiddenWork] = field(default_factory=list)
    materials: list[Material] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    sources: list[DocumentSource] = field(default_factory=list)
    ai_used: bool = False
    ai_notes: list[str] = field(default_factory=list)

    @property
    def total_no_vat(self) -> float:
        return money(sum(i.total for i in self.items))

    @property
    def vat_amount(self) -> float:
        if not self.meta.vat_included:
            return 0.0
        return money(self.total_no_vat * self.meta.vat_rate / 100.0)

    @property
    def total_with_vat(self) -> float:
        return money(self.total_no_vat + self.vat_amount)

    def stage(self, index: int) -> StageInfo | None:
        for s in self.stages:
            if s.index == index:
                return s
        return None

    def item(self, uid: str) -> WorkItem | None:
        for i in self.items:
            if i.uid == uid:
                return i
        return None

    def summary_dict(self) -> dict[str, Any]:
        return {
            "items_count": len(self.items),
            "stages_count": len(self.stages),
            "hidden_works_count": len(self.hidden_works),
            "materials_count": len(self.materials),
            "issues_count": len(self.issues),
            "important_issues": sum(1 for i in self.issues if i.severity == "important"),
            "total_no_vat": self.total_no_vat,
            "vat_rate": self.meta.vat_rate,
            "vat_amount": self.vat_amount,
            "total_with_vat": self.total_with_vat,
            "ai_used": self.ai_used,
            "ai_notes": self.ai_notes,
            "stages": [
                {
                    **s.to_dict(),
                    "total_with_vat": money(s.total * (1 + (self.meta.vat_rate / 100 if self.meta.vat_included else 0))),
                }
                for s in self.stages
            ],
            "issues": [i.to_dict() for i in self.issues],
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "meta": self.meta.to_dict(),
            "items": [i.to_dict() for i in self.items],
            "stages": [s.to_dict() for s in self.stages],
            "hidden_works": [h.to_dict() for h in self.hidden_works],
            "materials": [m.to_dict() for m in self.materials],
            "issues": [i.to_dict() for i in self.issues],
            "sources": [s.to_dict() for s in self.sources],
            "ai_used": self.ai_used,
            "ai_notes": self.ai_notes,
        }


DEFAULT_META = ProjectMeta(
    name="Капитальный ремонт учебного корпуса",
    object_address="г. Москва, ул. Профсоюзная, д. 15, стр. 1 (учебный корпус, 2 этаж, крыло Б)",
)
