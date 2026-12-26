"""Реестр исполнительной документации и состав по приказу 344/пр."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook

from ..models import ProjectAnalysis
from ..normbase import REGISTRY_344, registry_documents_for_work
from ..textutil import format_qty, normalize_name
from . import styles as S
from .styles import cell, merge, row_height, set_widths, setup_print

FLOOR_SCHEME_KEYS = ("стяжк", "покрыт", "гидроизоляц", "керамогранит", "линолеум")


def build_registry_workbook(analysis: ProjectAnalysis, path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Реестр ИД"
    meta = analysis.meta

    widths = {1: 5, 2: 18, 3: 48, 4: 13, 5: 9, 6: 38, 7: 11, 8: 22, 9: 34, 10: 38}
    set_widths(ws, widths)
    merge(ws, 1, 1, 1, 10, "РЕЕСТР ИСПОЛНИТЕЛЬНОЙ ДОКУМЕНТАЦИИ", bold=True, size=15, color=S.BLUE, border=False)
    row_height(ws, 1, 24)
    merge(ws, 2, 1, 2, 10, f"{meta.name} · {meta.object_address}", bold=True, size=10, border=False)
    merge(ws, 3, 1, 3, 10, f"Договор подряда № {meta.contract_number or '—'} от {meta.contract_date or '—'} · Заказчик: {_short(meta.customer)} · Подрядчик: {_short(meta.contractor)}", size=8.5, color=S.MUTED, border=False)
    merge(ws, 4, 1, 4, 10, "Состав — приложение № 1 к приказу Минстроя России от 16.05.2023 № 344/пр (13 позиций). Реестр — черновик: конкретный состав уточняется договором и проектом.", size=8, color=S.MUTED, border=False)
    merge(ws, 5, 1, 5, 10, "Статусы: «Черновик сформирован» — файл в комплекте; «Шаблон сформирован» — заполнить по фактическим данным; «Требуется оформить / собрать» — документа пока нет.", size=8, color=S.ACCENT, border=False)
    header_row = 7
    headers = ["№", "Этап", "Документ", "Тип", "Пункт 344/пр", "Основание (работа / позиция)", "Номер / кол-во", "Статус", "Файл / лист", "Комментарий"]
    for j, h in enumerate(headers, start=1):
        cell(ws, header_row, j, h, bold=True, size=8.5, color=S.WHITE, bg=S.BLUE, align="center")
    row_height(ws, header_row, 30)

    rows: list[dict] = []
    # --- общеобъектные документы ---
    rows += [
        {"stage": "Объект", "doc": "Акт освидетельствования геодезической разбивочной основы объекта капитального строительства", "type": "Акт", "ref": "п. 1", "basis": "Объект в целом", "num": "—", "status": "Требуется оформить", "file": "—", "comment": "Рекомендуемый образец — прил. № 1 к приказу 344/пр; знаки, координаты, отметки"},
        {"stage": "Объект", "doc": "Акты разбивки осей объекта капитального строительства на местности", "type": "Акт", "ref": "п. 2", "basis": "Объект в целом", "num": "—", "status": "Требуется оформить", "file": "—", "comment": "Рекомендуемый образец — прил. № 2 к приказу 344/пр"},
        {"stage": "Объект", "doc": "Комплект рабочих чертежей с надписями о соответствии выполненных в натуре работ (или о согласованных изменениях)", "type": "Чертежи", "ref": "п. 7", "basis": "Весь объект", "num": "—", "status": "Требуется оформить", "file": "Рабочая документация, шифр " + (meta.project_cipher or "—"), "comment": "Надписи вносит лицо, осуществляющее строительство, по распорядительному документу"},
        {"stage": "Объект", "doc": "Документы, подтверждающие контроль качества и входной контроль материалов, изделий, конструкций и оборудования", "type": "Входной контроль", "ref": "п. 12", "basis": f"Ведомость материалов: {len(analysis.materials)} наим.", "num": "—", "status": "Требуется собрать", "file": "01_Ведомость_объемов_работ…xlsx / лист «Материалы»", "comment": "Паспорта, сертификаты, журнал входного контроля (СП 543.1325800.2024)"},
        {"stage": "Объект", "doc": "Общий журнал работ (ОЖР)", "type": "Журнал", "ref": "п. 13", "basis": "Весь объект", "num": "—", "status": "Требуется вести", "file": "—", "comment": "Записи ведутся непрерывно с начала работ; даты сверяются с актами"},
        {"stage": "Объект", "doc": "Специальные журналы учёта выполнения работ (по видам работ)", "type": "Журнал", "ref": "п. 13", "basis": "Электромонтаж, отопление, вентиляция", "num": "—", "status": "Требуется вести", "file": "—", "comment": "Состав определяется по видам работ и требованиям проекта"},
    ]

    # --- по этапам ---
    for stage in analysis.stages:
        rows.append({"stage": f"Этап {stage.index}", "doc": f"Замечания застройщика / технического заказчика о недостатках выполнения работ ({stage.name})", "type": "Замечания", "ref": "п. 6", "basis": stage.name, "num": "—", "status": "При наличии", "file": "—", "comment": "Ч. 7 ст. 53 ГрК РФ; устраняются до составления актов освидетельствования"})
        rows.append({"stage": f"Этап {stage.index}", "doc": "Документы входного контроля материалов этапа", "type": "Входной контроль", "ref": "п. 12", "basis": stage.name, "num": "—", "status": "Требуется собрать", "file": "—", "comment": "Сверить с ведомостью материалов и фактическими поставками"})
        # АОСР этапа
        for hw in [h for h in analysis.hidden_works if h.stage == stage.index]:
            item = analysis.item(hw.item_uid)
            pos = item.pos_smeta if item else "—"
            rows.append({
                "stage": f"Этап {stage.index}",
                "doc": f"Акт освидетельствования скрытых работ № {hw.act_number}",
                "type": "АОСР",
                "ref": "п. 3",
                "basis": f"{hw.item_name} (поз. сметы № {pos})",
                "num": hw.act_number,
                "status": "Черновик сформирован",
                "file": f"04_АОСР_акты_скрытых_работ.docx / АОСР № {hw.act_number}",
                "comment": "Проверить материалы, нормативы и даты; приложить исполнительную схему и документы о качестве",
            })
        # документы по позициям (для демонтажных работ отдельные схемы/испытания не требуются)
        for wi in stage.items:
            if any(k in normalize_name(wi.name) for k in ("демонтаж", "разборка", "снос")):
                continue
            docs = registry_documents_for_work(wi.name, wi.is_hidden, wi.stage)
            for doc in docs:
                if doc["type"] == "АОСР":
                    continue
                is_floor_scheme = (
                    doc["type"] == "Схема"
                    and any(k in normalize_name(wi.name) for k in FLOOR_SCHEME_KEYS)
                    and "сети" not in doc["title"].lower()
                )
                if is_floor_scheme:
                    status = "Шаблон сформирован"
                    file = "06_Исполнительные_схемы/Исполнительная_схема_полов_шаблон.dxf (+ PDF)"
                    comment = "Заполнить фактические отметки и отклонения по исполнительной съёмке (ГОСТ Р 51872-2024)"
                elif doc["type"] == "Схема":
                    status = "Требуется оформить"
                    file = "—"
                    comment = "Выполнить исполнительную съёмку фактического положения (ГОСТ Р 51872-2024)"
                elif doc["type"] == "Испытание":
                    status = "Требуется оформить"
                    file = "—"
                    comment = "Провести испытания/измерения, оформить акт или протокол"
                else:
                    status = "При необходимости"
                    file = "—"
                    comment = "Определяется проектом и перечнем ответственных конструкций"
                rows.append({
                    "stage": f"Этап {stage.index}",
                    "doc": doc["title"],
                    "type": doc["type"],
                    "ref": doc["ref"],
                    "basis": f"{wi.name} (поз. сметы № {wi.pos_smeta})",
                    "num": "—",
                    "status": status,
                    "file": file,
                    "comment": comment,
                })

    r = header_row + 1
    for i, row in enumerate(rows, start=1):
        vals = [i, row["stage"], row["doc"], row["type"], row["ref"], row["basis"], row["num"], row["status"], row["file"], row["comment"]]
        for j, v in enumerate(vals, start=1):
            bg = None
            if j == 8:
                if "Черновик" in str(v) or "Шаблон" in str(v):
                    bg = S.GREEN_LIGHT
                elif "Требуется" in str(v):
                    bg = S.AMBER
            c = cell(ws, r, j, v, size=8.5, bg=bg, align="center" if j in (1, 2, 4, 5, 7) else "left")
            if j == 8:
                c.font = S.font(size=8, bold=True, color=S.GREEN if bg == S.GREEN_LIGHT else S.ACCENT if bg == S.AMBER else S.MUTED)
        lines = max(1, (len(row["doc"]) // 50) + 1, (len(row["basis"]) // 40) + 1, (len(row["comment"]) // 42) + 1, (len(row["file"]) // 34) + 1)
        row_height(ws, r, max(24, 11.5 * lines + 8))
        r += 1
    last_row = r - 1
    ws.freeze_panes = f"C{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:J{last_row}"
    setup_print(
        ws, landscape=True, print_area=f"A1:J{last_row}", title_rows=f"{header_row}:{header_row}",
        header_left=f"Реестр ИД · {meta.name}", header_right=f"Приказ Минстроя № 344/пр · {len(rows)} документов",
    )

    _build_composition_sheet(wb, analysis)
    _build_hidden_sheet(wb, analysis)
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return path


def _short(value: str) -> str:
    text = (value or "").strip()
    return text.split(",")[0] if "," in text else text


def _build_composition_sheet(wb: Workbook, analysis: ProjectAnalysis) -> None:
    ws = wb.create_sheet("Состав по приказу 344")
    set_widths(ws, {1: 8, 2: 62, 3: 30, 4: 56})
    merge(ws, 1, 1, 1, 4, "СОСТАВ ИСПОЛНИТЕЛЬНОЙ ДОКУМЕНТАЦИИ — 13 ПОЗИЦИЙ", bold=True, size=14, color=S.BLUE, border=False)
    merge(ws, 2, 1, 2, 4, "Приложение № 1 к приказу Минстроя России от 16.05.2023 № 344/пр (ред. от 23.06.2025 № 369/пр). Конкретный состав для объекта утверждает застройщик / технический заказчик.", size=8.5, color=S.MUTED, border=False)
    r = 4
    for j, h in enumerate(["Пункт", "Наименование по приказу 344/пр", "Статус в комплекте", "Где в комплекте / что сделать"], start=1):
        cell(ws, r, j, h, bold=True, size=9, color=S.WHITE, bg=S.BLUE, align="center")
    r += 1
    hcount = len(analysis.hidden_works)
    statuses = [
        ("Не генерируется", "Оформить по рекомендуемому образцу приложения № 1 к приказу 344/пр; приложить схему и ведомость координат/отметок."),
        ("Не генерируется", "Оформить по рекомендуемому образцу приложения № 2; приложить схему разбивки осей."),
        ("Черновики сформированы", f"Файлы 04_АОСР_акты_скрытых_работ.docx и .xlsx — {hcount} актов (по одному на скрытую работу). Проверить и подписать."),
        ("Требуется по проекту", "Определить перечень ответственных конструкций; форма — приложение № 4 к приказу 344/пр."),
        ("Требуется для сетей", "Оформить для участков сетей инженерно-технического обеспечения (отопление, вентиляция, электроснабжение); форма — приложение № 5."),
        ("Собирается на объекте", "Замечания застройщика/техзаказчика по ч. 7 ст. 53 ГрК РФ; фиксировать письменно и отмечать об устранении."),
        ("Требуется оформить", "Комплект рабочих чертежей с надписями о соответствии выполненных в натуре работ (или о согласованных изменениях)."),
        ("Шаблон сформирован", "Файл 06_Исполнительные_схемы/Исполнительная_схема_полов_шаблон.dxf (+ PDF). Заполнить фактические отметки по съёмке; для остальных работ — оформить схемы по ГОСТ Р 51872-2024."),
        ("Требуется оформить", "Исполнительные схемы и профили участков сетей с согласованными отступлениями (кабельные трассы, отопление, вентиляция)."),
        ("Требуется оформить", "Акты испытания электроустановок, гидравлических испытаний отопления, испытаний вентиляции."),
        ("По программе контроля", "Результаты экспертиз, обследований, лабораторных и иных испытаний в процессе строительного контроля."),
        ("Требуется собрать", "Паспорта, сертификаты, протоколы входного контроля; ведомость материалов — в файле 01_Ведомость_объемов_работ…xlsx (лист «Материалы»)."),
        ("Требуется вести", "Общий журнал работ и специальные журналы по видам работ; записи должны согласовываться с датами актов."),
    ]
    for (ref, name), (status, where) in zip(REGISTRY_344, statuses):
        cell(ws, r, 1, ref, bold=True, size=9.5, align="center")
        cell(ws, r, 2, name, size=9)
        bg = S.GREEN_LIGHT if "сформирован" in status.lower() else S.AMBER if "требуется" in status.lower() or "собирается" in status.lower() or "по программе" in status.lower() else None
        cell(ws, r, 3, status, size=9, bold=True, bg=bg, color=S.GREEN if bg == S.GREEN_LIGHT else S.ACCENT if bg == S.AMBER else S.INK)
        cell(ws, r, 4, where, size=9)
        row_height(ws, r, max(28, 12 * max((len(name) // 58) + 1, (len(where) // 52) + 1) + 8))
        r += 1
    setup_print(ws, landscape=True, print_area=f"A1:D{r - 1}", title_rows="4:4", header_left="Состав ИД по приказу 344/пр", header_right=analysis.meta.name)


def _build_hidden_sheet(wb: Workbook, analysis: ProjectAnalysis) -> None:
    ws = wb.create_sheet("Скрытые работы")
    set_widths(ws, {1: 5, 2: 8, 3: 11, 4: 22, 5: 38, 6: 8, 7: 9, 8: 9, 9: 16, 10: 44, 11: 36, 12: 34, 13: 14})
    merge(ws, 1, 1, 1, 13, "ВЕДОМОСТЬ СКРЫТЫХ РАБОТ И АКТОВ ОСВИДЕТЕЛЬСТВОВАНИЯ", bold=True, size=14, color=S.BLUE, border=False)
    merge(ws, 2, 1, 2, 13, f"{analysis.meta.name} · {analysis.meta.object_address}", size=9, color=S.MUTED, border=False)
    r = 4
    headers = ["№", "АОСР", "Дата", "Этап", "Скрытая работа", "Поз. сметы", "Кол-во", "Ед.", "Лист РД", "Материалы и документы о качестве", "Разрешается производство последующих работ", "Нормативное основание", "Статус"]
    for j, h in enumerate(headers, start=1):
        cell(ws, r, j, h, bold=True, size=8, color=S.WHITE, bg=S.BLUE, align="center")
    row_height(ws, r, 30)
    header_row = r
    r += 1
    for i, hw in enumerate(analysis.hidden_works, start=1):
        item = analysis.item(hw.item_uid)
        stage = analysis.stage(hw.stage)
        vals = [
            i, f"№ {hw.act_number}", hw.act_date, f"Этап {hw.stage}",
            hw.item_name, item.pos_smeta if item else "—", item.qty if item else "—", item.unit if item else "—",
            hw.sheet_ref or "уточнить", "; ".join(hw.materials), hw.next_works, hw.norm_basis,
            "Черновик сформирован" if hw.matched else "Проверить (эвристика)",
        ]
        for j, v in enumerate(vals, start=1):
            c = cell(ws, r, j, v, size=8, align="center" if j in (1, 2, 3, 4, 6, 7, 8, 9, 13) else "left",
                     bg=(S.GREEN_LIGHT if j == 13 and hw.matched else S.AMBER if j == 13 else None))
            if j == 7:
                c.number_format = S.QTY_FMT
        lines = max(1, (len("; ".join(hw.materials)) // 42) + 1, (len(hw.next_works) // 34) + 1, (len(hw.item_name) // 36) + 1, (len(hw.norm_basis) // 32) + 1)
        row_height(ws, r, max(28, 11.5 * lines + 8))
        r += 1
    ws.freeze_panes = f"C{header_row + 1}"
    setup_print(ws, landscape=True, print_area=f"A1:M{r - 1}", title_rows=f"{header_row}:{header_row}", header_left="Скрытые работы · реестр АОСР", header_right=analysis.meta.name)
