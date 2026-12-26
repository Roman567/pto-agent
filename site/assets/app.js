/* ПТО-Агент — клиентская логика веб-интерфейса */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  const STATIC = !!(window.PTO_STATIC_DEMO && window.PTO_STATIC_DEMO.state);
  const app = {
    static: window.PTO_STATIC_DEMO || null,
    state: null,
    projects: [],
    ai: { enabled: false, model: "" },
    dirty: false,
    busy: false,
    uploading: false,
    overlayTimer: null,
    overlayStep: 0,
  };

  const KIND_BADGE = {
    estimate: ["СМЕТА", "badge-estimate"],
    vor: ["ВЕДОМОСТЬ", "badge-vor"],
    project: ["ПРОЕКТ", "badge-project"],
    contract: ["ДОГОВОР", "badge-contract"],
    materials: ["МАТЕРИАЛЫ", "badge-materials"],
    drawing: ["DXF", "badge-vor"],
    image: ["СКАН", "badge-other"],
    text: ["ТЕКСТ", "badge-other"],
    unknown: ["ФАЙЛ", "badge-other"],
  };
  const SEVERITY_ORDER = { important: 0, check: 1, info: 2 };

  // ---------- утилиты ----------
  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function fmtMoney(value) {
    if (value == null || isNaN(Number(value))) return "—";
    return Number(value).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).replace(/\u00a0/g, " ");
  }
  function fmtInt(value) {
    if (value == null || isNaN(Number(value))) return "—";
    return Number(value).toLocaleString("ru-RU").replace(/\u00a0/g, " ");
  }
  function fmtSize(bytes) {
    const n = Number(bytes || 0);
    if (!n) return "—";
    if (n < 1024) return n + " Б";
    if (n < 1024 * 1024) return Math.max(1, Math.round(n / 1024)) + " КБ";
    return (n / 1024 / 1024).toFixed(1).replace(".", ",") + " МБ";
  }
  function plural(n, one, few, many) {
    const mod10 = n % 10, mod100 = n % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
    return many;
  }
  function formatDateTime(iso) {
    if (!iso) return "";
    const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/);
    if (m) return `${m[3]}.${m[2]}.${m[1]}, ${m[4]}:${m[5]}`;
    return String(iso);
  }
  function encodeRel(rel) {
    return String(rel).split("/").map(encodeURIComponent).join("/");
  }
  function pdfUrl(rel) {
    if (STATIC) return String(rel);
    return `/api/projects/${encodeURIComponent(app.state.id)}/preview/${encodeRel(rel)}`;
  }
  function previewUrl(rel) {
    if (STATIC) return String(rel);
    return pdfUrl(rel) + "#view=FitH";
  }
  function downloadUrl(rel) {
    if (STATIC) return (app.static.files && app.static.files[rel]) || "#";
    return `/api/projects/${encodeURIComponent(app.state.id)}/download?rel=${encodeURIComponent(rel)}`;
  }
  function zipUrl() {
    if (STATIC) return (app.static && app.static.zip) || "#";
    return `/api/projects/${encodeURIComponent(app.state.id)}/download/zip`;
  }
  function initialsFor(kindLabel) {
    return String(kindLabel || "ФАЙЛ").toUpperCase();
  }

  function toast(message, type, ms) {
    const root = $("#toast-root");
    const el = document.createElement("div");
    el.className = "toast" + (type ? " " + type : "");
    el.textContent = message;
    root.appendChild(el);
    while (root.children.length > 4) root.removeChild(root.firstElementChild);
    window.setTimeout(() => { if (el.parentNode) el.parentNode.removeChild(el); }, ms || 4800);
  }

  async function api(url, options) {
    const opts = Object.assign({ headers: {} }, options || {});
    if (opts.body && typeof opts.body === "string") opts.headers["Content-Type"] = "application/json";
    let resp;
    try {
      resp = await fetch(url, opts);
    } catch (e) {
      const err = new Error("Нет связи с сервером. Похоже, сервер не запущен или был перезапущен. Выполните «python run.py web» в терминале и обновите страницу.");
      err.network = true;
      throw err;
    }
    let data = null;
    try { data = await resp.json(); } catch (e) { data = { ok: false, error: "Сервер вернул некорректный ответ (HTTP " + resp.status + ")" }; }
    if (!resp.ok || !data || data.ok === false) {
      const err = new Error((data && data.error) || ("Ошибка запроса (HTTP " + resp.status + ")"));
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  // ---------- загрузка ----------
  async function init() {
    bindEvents();
    if (STATIC) {
      const st = JSON.parse(JSON.stringify(app.static.state));
      st.result = null; // результат откроется после нажатия «Собрать демо-комплект»
      app.ai = app.static.ai || { enabled: false, model: "" };
      app.projects = [{ id: st.id, name: st.name, is_demo: true }];
      applyStaticMode();
      setState(st, { refreshProjects: false, silent: true });
      return;
    }
    try {
      const data = await api("/api/state");
      app.ai = data.ai || app.ai;
      app.projects = data.projects || [];
      renderAiChip();
      if (data.demo) {
        setState(data.demo, { refreshProjects: false, silent: true });
      } else {
        renderAll();
        if (data.demo_error) toast("Демо-проект не подготовлен: " + data.demo_error, "error", 7000);
      }
    } catch (err) {
      showConnectionError(err.message || "Нет связи с сервером");
      toast("Не удалось загрузить состояние: " + err.message, "error", 9000);
    }
  }

  function applyStaticMode() {
    document.body.classList.add("static-mode");
    const dz = $("#dropzone");
    if (dz) {
      dz.removeAttribute("tabindex");
      dz.classList.remove("busy");
      dz.innerHTML = `<div class="dz-text"><strong>Это статичное демо комплекта</strong><span>Загрузка своих документов, ИИ-разбор и новые проекты доступны в локальной версии: <code>python run.py web</code></span></div>`;
    }
    const note = $("#demo-note");
    if (note) {
      note.classList.remove("hidden");
      const p = note.querySelector("p");
      if (p) p.innerHTML = "Открыт учебный демо-проект «Капитальный ремонт учебного корпуса». Организации, ФИО, сертификаты и цены вымышлены; специально заложены два расхождения смета ↔ ведомость объёмов работ. Нажмите <strong>«Собрать демо-комплект»</strong> — интерфейс покажет готовый комплект и даст скачать все файлы.";
    }
  }

  function showConnectionError(message) {
    if (document.querySelector(".connection-error")) return;
    const main = document.querySelector("main");
    if (!main) return;
    const div = document.createElement("div");
    div.className = "connection-error";
    div.innerHTML = `<div class="container"><span>⛔</span><div><strong>Интерфейс не подключён к серверу.</strong> ${esc(message)}<br>Запустите сервер командой <code>python run.py web</code> в папке <code>bot-pto</code> — в консоли будет адрес вида <code>http://127.0.0.1:8095</code>. Если окно уже открыто по старому адресу, обновите его или откройте адрес из консоли.</div></div>`;
    main.prepend(div);
  }

  function setState(state, opts) {
    opts = opts || {};
    if (!state) return;
    app.state = state;
    app.dirty = false;
    const idx = app.projects.findIndex((p) => p.id === state.id);
    const summary = {
      id: state.id,
      name: state.name,
      is_demo: state.is_demo,
      updated_at: state.updated_at,
      created_at: state.created_at,
      has_result: !!(state.result),
      has_analysis: !!(state.analysis && !state.analysis.error),
      items_count: state.analysis ? state.analysis.items_count : null,
      total_with_vat: state.analysis ? state.analysis.total_with_vat : null,
    };
    if (idx >= 0) app.projects[idx] = Object.assign({}, app.projects[idx], summary);
    else app.projects.unshift(summary);
    renderAll();
    if (opts.refreshProjects !== false) refreshProjects();
  }

  async function refreshProjects() {
    try {
      const data = await api("/api/projects");
      app.projects = data.projects || app.projects;
      renderProjectSelect();
    } catch (e) { /* тихо */ }
  }

  async function loadProject(id) {
    if (!id || (app.state && id === app.state.id)) return;
    try {
      const data = await api("/api/projects/" + encodeURIComponent(id));
      setState(data.state, { refreshProjects: false });
    } catch (err) {
      toast("Не удалось открыть проект: " + err.message, "error");
    }
  }

  // ---------- рендер: шапка и проект ----------
  function renderAiChip() {
    const chip = $("#ai-chip");
    if (!chip) return;
    if (app.ai.enabled) {
      chip.textContent = "ИИ: онлайн";
      chip.title = "Подключён ИИ-слой: " + (app.ai.model || "") + ". Нестандартные PDF и договоры разбираются с помощью модели.";
      chip.classList.remove("chip-off");
    } else {
      chip.textContent = "ИИ: офлайн-режим";
      chip.classList.add("chip-off");
      chip.title = "Ключ LLM не задан. Таблицы XLSX/PDF разбираются детерминированно, демо работает без ключей.";
    }
  }

  function renderProjectSelect() {
    const sel = $("#project-select");
    if (!sel) return;
    if (STATIC) {
      sel.innerHTML = `<option value="demo">🧪 Демо-комплект · капитальный ремонт учебного корпуса</option>`;
      sel.value = "demo";
      sel.disabled = true;
      return;
    }
    const seen = new Set();
    const opts = [];
    (app.projects || []).forEach((p) => {
      if (!p || seen.has(p.id)) return;
      seen.add(p.id);
      const label = p.is_demo ? "🧪 Демо: " + (p.name || "").replace(/^Демо:\s*/, "") : (p.name || "Проект");
      opts.push({ id: p.id, label: label });
    });
    if (app.state && !seen.has(app.state.id)) {
      const meta = app.state.meta || {};
      opts.unshift({ id: app.state.id, label: app.state.is_demo ? "🧪 Демо-комплект" : (meta.name || app.state.name || "Проект") });
    }
    sel.innerHTML = opts.map((o) => `<option value="${esc(o.id)}">${esc(o.label)}</option>`).join("") +
      `<option value="__new__">+ Новый проект…</option>`;
    sel.value = app.state ? app.state.id : "__new__";
  }

  function renderAll() {
    renderAiChip();
    renderProjectSelect();
    const demo = !!(app.state && app.state.is_demo);
    $("#demo-note").classList.toggle("hidden", !demo);
    renderMeta();
    renderFiles();
    renderAnalysis();
    renderPackage();
    renderResult();
  }

  // ---------- мета ----------
  const META_FIELDS = {
    "meta-name": "name",
    "meta-address": "object_address",
    "meta-customer": "customer",
    "meta-contractor": "contractor",
    "meta-contract-number": "contract_number",
    "meta-contract-date": "contract_date",
    "meta-vat": "vat_rate",
    "meta-cipher": "project_cipher",
  };

  function renderMeta() {
    const state = app.state;
    const meta = (state && state.meta) || {};
    Object.keys(META_FIELDS).forEach((id) => {
      const input = document.getElementById(id);
      if (!input) return;
      const key = META_FIELDS[id];
      let value = meta[key];
      if (key === "vat_rate") value = meta.vat_included === false ? 0 : (value == null ? 22 : value);
      input.value = value == null ? "" : value;
    });
    if (STATIC) {
      Object.keys(META_FIELDS).forEach((id) => {
        const input = document.getElementById(id);
        if (input) input.disabled = true;
      });
    }
    app.dirty = false;
    syncMetaDirty();
  }

  function markDirty() {
    app.dirty = true;
    syncMetaDirty();
  }

  function syncMetaDirty() {
    const btn = $("#btn-save-meta");
    const grid = $(".meta-grid");
    if (btn) {
      btn.disabled = !app.dirty || app.busy;
      btn.textContent = app.dirty ? "Сохранить изменения" : "Сохранить";
    }
    if (grid) grid.classList.toggle("dirty", app.dirty);
  }

  function metaPatchFromForm() {
    const patch = {};
    Object.keys(META_FIELDS).forEach((id) => {
      const input = document.getElementById(id);
      if (!input) return;
      const key = META_FIELDS[id];
      if (key === "vat_rate") {
        const num = parseFloat(String(input.value).replace(",", "."));
        if (!isNaN(num) && num >= 0 && num <= 100) {
          patch.vat_rate = num;
          patch.vat_included = num > 0;
        }
      } else {
        patch[key] = input.value.trim();
      }
    });
    return patch;
  }

  async function saveMeta(opts) {
    opts = opts || {};
    if (!app.state) return true;
    if (!app.dirty && !opts.force) return true;
    const btn = $("#btn-save-meta");
    if (btn) { btn.disabled = true; btn.textContent = "Сохраняю…"; }
    try {
      const data = await api("/api/projects/" + encodeURIComponent(app.state.id), {
        method: "PATCH",
        body: JSON.stringify(metaPatchFromForm()),
      });
      setState(data.state, { refreshProjects: false });
      if (!opts.silent) toast("Реквизиты сохранены, анализ обновлён", "ok");
      return true;
    } catch (err) {
      syncMetaDirty();
      toast("Не удалось сохранить реквизиты: " + err.message, "error", 7000);
      return false;
    }
  }

  // ---------- файлы ----------
  function renderFiles() {
    const state = app.state;
    const files = (state && state.files) || [];
    const list = $("#file-list");
    const counter = $("#files-count");
    counter.textContent = files.length + " " + plural(files.length, "файл", "файла", "файлов");
    if (!files.length) {
      list.innerHTML = `<div class="empty-files">Пока нет документов. Для первого комплекта достаточно сметы и ведомости объёмов работ (XLSX). Можно добавить проект, договор и ведомость материалов.</div>`;
    } else {
      list.innerHTML = files.map((f) => {
        const badge = KIND_BADGE[f.kind] || KIND_BADGE.unknown;
        const warn = (f.warnings || [])[0];
        return `<div class="file-row">
          <span class="file-badge ${badge[1]}">${esc(badge[0])}</span>
          <div class="file-info">
            <div class="file-name">${esc(f.filename)}</div>
            <div class="file-meta">${esc(f.kind_label)} · ${esc(f.summary)} · ${fmtSize(f.size)}</div>
            ${warn ? `<div class="file-warn">⚠ ${esc(warn)}</div>` : ""}
          </div>
          ${STATIC ? "" : `<button type="button" class="file-remove" data-remove-file="${esc(f.id)}" title="Удалить файл" aria-label="Удалить файл ${esc(f.filename)}">×</button>`}
        </div>`;
      }).join("");
    }
    const hint = $("#demo-load-hint");
    if (hint) hint.classList.toggle("hidden", STATIC || files.length > 0);
  }

  async function handleFiles(fileList) {
    if (!app.state || !fileList || !fileList.length) return;
    if (app.uploading) return;
    if (app.dirty) {
      const saved = await saveMeta({ silent: true });
      if (!saved) return;
    }
    const files = Array.from(fileList);
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f, f.name));
    app.uploading = true;
    $("#upload-progress").classList.remove("hidden");
    $("#dropzone").classList.add("busy");
    try {
      const data = await api(`/api/projects/${encodeURIComponent(app.state.id)}/files`, { method: "POST", body: fd });
      setState(data.state, { refreshProjects: true });
      const accepted = (data.accepted || []).length;
      const errors = data.errors || [];
      if (accepted) toast(`Принято ${accepted} ${plural(accepted, "файл", "файла", "файлов")}. Анализ обновлён.`, "ok");
      errors.forEach((e) => toast(e, "error", 8000));
    } catch (err) {
      toast("Ошибка загрузки: " + err.message, "error", 8000);
    } finally {
      app.uploading = false;
      $("#upload-progress").classList.add("hidden");
      $("#dropzone").classList.remove("busy");
      $("#file-input").value = "";
    }
  }

  async function removeFile(fileId) {
    if (!app.state) return;
    const f = (app.state.files || []).find((x) => x.id === fileId);
    if (!window.confirm("Удалить файл «" + (f ? f.filename : "файл") + "» из проекта? Комплект придётся пересобрать.")) return;
    try {
      const data = await api(`/api/projects/${encodeURIComponent(app.state.id)}/files/${encodeURIComponent(fileId)}`, { method: "DELETE" });
      setState(data.state, { refreshProjects: true });
      toast("Файл удалён", "", 2500);
    } catch (err) {
      toast("Не удалось удалить файл: " + err.message, "error");
    }
  }

  // ---------- анализ ----------
  function sortedIssues(issues) {
    return (issues || []).slice().sort((a, b) => (SEVERITY_ORDER[a.severity] == null ? 3 : SEVERITY_ORDER[a.severity]) - (SEVERITY_ORDER[b.severity] == null ? 3 : SEVERITY_ORDER[b.severity]));
  }

  function renderAnalysis() {
    const state = app.state;
    const files = (state && state.files) || [];
    const an = state && state.analysis;
    const status = $("#analysis-status");
    const body = $("#analysis-body");
    status.className = "count-pill count-muted";
    if (!files.length) {
      status.textContent = "ожидаю документы";
      body.innerHTML = `<div class="an-empty">Загрузите смету и ведомость объёмов работ — агент проверит объёмы, найдёт скрытые работы и покажет расхождения. Можно сначала нажать «Загрузить демо-документы».</div>`;
      return;
    }
    if (!an) {
      status.textContent = "нужна смета или ведомость объёмов работ";
      body.innerHTML = `<div class="an-empty">Файлы загружены, но позиций для расчёта пока нет. Добавьте смету или ведомость объёмов работ в XLSX/PDF с колонками «Наименование», «Ед. изм.», «Количество».</div>`;
      return;
    }
    if (an.error) {
      status.textContent = "нужны данные";
      body.innerHTML = `<div class="an-empty">${esc(an.error)}</div>`;
      return;
    }
    const issues = sortedIssues(an.issues || []);
    const important = (an.issues || []).filter((i) => i.severity === "important").length;
    status.textContent = issues.length ? `${issues.length} ${plural(issues.length, "замечание", "замечания", "замечаний")}` : "замечаний нет";
    status.className = "count-pill " + (important ? "count-warn" : issues.length ? "count-muted" : "count-ok");
    const cards = [
      { v: fmtInt(an.items_count), l: "позиций в комплекте" },
      { v: fmtInt(an.hidden_works_count), l: "скрытых работ · АОСР" },
      { v: `${fmtInt(an.total_with_vat)} ₽`, l: "всего с НДС" },
    ];
    let html = `<div class="an-stats">` + cards.map((c) => `<div class="an-stat"><strong>${esc(c.v)}</strong><span>${esc(c.l)}</span></div>`).join("") + `</div>`;
    html += issues.slice(0, 3).map((i) => {
      const sev = i.severity || "info";
      const dot = sev === "important" ? "dot-warn" : sev === "check" ? "dot-ok" : "dot-ok";
      const dotStyle = sev === "check" ? "background:#c88a24;box-shadow:0 0 0 4px #fbefd8" : sev === "info" ? "background:#9aa5b1;box-shadow:0 0 0 4px #e8e4dc" : "";
      return `<div class="issue-mini ${esc(sev)}">
        <span class="dot ${dot}" style="${dotStyle}"></span>
        <div><strong>${esc(i.title || i.category || "Замечание")}</strong>${i.recommendation ? `<small>${esc(i.recommendation)}</small>` : (i.detail ? `<small>${esc(i.detail)}</small>` : "")}</div>
      </div>`;
    }).join("");
    if (issues.length > 3) html += `<div class="an-empty">Ещё ${issues.length - 3} ${plural(issues.length - 3, "замечание", "замечания", "замечаний")} — в сводном файле и в разделе результата.</div>`;
    body.innerHTML = html;
  }

  // ---------- пакет ----------
  function renderPackage() {
    const state = app.state;
    const an = state && state.analysis;
    const hasFiles = !!(state && state.files && state.files.length);
    const box = $("#analysis-summary");
    if (an && !an.error) {
      const rows = [
        ["Позиций в комплекте", fmtInt(an.items_count)],
        ["Скрытых работ (АОСР)", fmtInt(an.hidden_works_count)],
        ["Сумма без НДС", fmtMoney(an.total_no_vat) + " ₽"],
      ];
      if (an.vat_amount) rows.push([`НДС ${an.vat_rate}%`, fmtMoney(an.vat_amount) + " ₽"]);
      rows.push(["Всего с НДС", fmtMoney(an.total_with_vat) + " ₽"]);
      box.innerHTML = rows.map((r, i) => `<div class="as-row${i === rows.length - 1 ? " as-total" : ""}"><span>${esc(r[0])}</span><strong>${esc(r[1])}</strong></div>`).join("");
    } else {
      box.innerHTML = `<div class="as-row"><span>Расчёт появится после загрузки сметы и ведомости объёмов работ</span><strong>—</strong></div>`;
    }
    const btn = $("#btn-generate");
    btn.disabled = !hasFiles || app.busy;
    btn.innerHTML = app.busy
      ? `<span class="spinner" style="border-color:rgba(255,255,255,.35);border-top-color:#fff"></span> Собираю комплект…`
      : `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4 7.5 12 3l8 4.5v9L12 21l-8-4.5v-9Zm0 0L12 12m0 0 8-4.5M12 12v9" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg> ${STATIC ? "Собрать демо-комплект" : "Сформировать комплект"}`;
    const quick = $("#quick-result");
    const result = state && state.result;
    if (result) {
      quick.classList.remove("hidden");
      quick.innerHTML = `
        <a href="${zipUrl()}" download="Комплект_ПТО_demo.zip">
          <span>Скачать комплект (ZIP)<small>Готов ${esc(formatDateTime(result.generated_at))} · ${result.files.length} файлов · ${fmtSize(result.zip_size)}</small></span>
          <span>↓</span>
        </a>
        <button type="button" class="btn btn-outline btn-sm btn-block" id="btn-scroll-result">Показать результат ниже</button>`;
    } else {
      quick.classList.add("hidden");
      quick.innerHTML = "";
    }
  }

  // ---------- результат ----------
  function previewFor(file, previews) {
    previews = previews || [];
    let p = previews.find((x) => x.source === file.rel || x.source === file.name);
    if (!p && file.ext === "pdf" && /Исполнительная_схема/i.test(file.rel)) {
      p = previews.find((x) => /Исполнительная_схема/i.test(x.source || ""));
    }
    return p;
  }

  function renderResult() {
    const state = app.state;
    const result = state && state.result;
    const section = $("#result");
    if (!result) { section.classList.add("hidden"); return; }
    section.classList.remove("hidden");
    const an = result.summary || state.analysis || {};
    const meta = an.meta || state.meta || {};
    const stages = an.stages || [];
    $("#result-date").textContent = result.generated_at ? "· " + formatDateTime(result.generated_at) : "";
    $("#result-subtitle").textContent = [meta.name, meta.object_address].filter(Boolean).join(" · ");
    const zipLink = $("#btn-download-zip");
    zipLink.href = zipUrl();
    $("#zip-size").textContent = `${fmtSize(result.zip_size)} · ${result.files.length} ${plural(result.files.length, "файл", "файла", "файлов")}`;

    // метрики
    const metrics = [
      { label: "Позиций в комплекте", value: fmtInt(an.items_count), note: "смета + ведомость объёмов работ, после сверки" },
      { label: "Этапов · АОСР", value: `${fmtInt(an.stages_count)} · ${fmtInt(an.hidden_works_count)}`, note: "акты КС-2/КС-3 и скрытые работы" },
      { label: "Сумма без НДС", value: fmtMoney(an.total_no_vat) + " ₽", note: an.vat_amount ? `НДС ${an.vat_rate}%: ${fmtMoney(an.vat_amount)} ₽` : "без НДС" },
      { label: "Всего с НДС", value: fmtMoney(an.total_with_vat) + " ₽", note: "сверьте расхождения перед подписанием", cls: "metric-orange" },
    ];
    $("#result-metrics").innerHTML = metrics.map((m) => `<div class="metric-card ${m.cls || ""}"><span>${esc(m.label)}</span><strong>${esc(m.value)}</strong><small>${esc(m.note)}</small></div>`).join("");

    // файлы
    const previews = result.previews || [];
    $("#result-files").innerHTML = (result.files || []).map((f) => {
      const ext = (f.ext || "").toLowerCase();
      const cls = ["xlsx", "docx", "dxf", "pdf", "txt"].includes(ext) ? ext : "txt";
      const p = previewFor(f, previews);
      return `<div class="rf-row">
        <div class="rf-icon ${cls}">${esc((ext || "file").toUpperCase())}</div>
        <div class="rf-info">
          <div class="rf-title">${esc(f.title)} <code>${esc(f.rel)}</code></div>
          <div class="rf-desc">${esc(f.description)}</div>
          ${f.note ? `<div class="rf-note">${esc(f.note)}</div>` : ""}
        </div>
        <div class="rf-actions">
          <span class="rf-size">${fmtSize(f.size)}</span>
          ${p ? `<button type="button" class="btn btn-outline" data-preview-rel="${esc(p.rel)}" data-preview-title="${esc(p.title || f.title)}">PDF-превью</button>` : ""}
          <a class="btn btn-primary" href="${downloadUrl(f.rel)}" download="${esc(f.name || "")}">Скачать</a>
        </div>
      </div>`;
    }).join("");

    // замечания
    const issues = sortedIssues(an.issues || []);
    $("#issues-count-pill").textContent = issues.length ? `${issues.length} ${plural(issues.length, "замечание", "замечания", "замечаний")}` : "замечаний нет";
    $("#issues-count-pill").className = "count-pill " + (issues.some((i) => i.severity === "important") ? "count-warn" : issues.length ? "count-muted" : "count-ok");
    $("#result-issues").innerHTML = issues.length ? issues.map((i) => {
      const sev = ["important", "check", "info"].includes(i.severity) ? i.severity : "info";
      const label = sev === "important" ? "Важно" : sev === "check" ? "Проверить" : "Инфо";
      return `<div class="issue-full ${sev}">
        <div class="issue-top">
          <span class="issue-label">${label}</span>
          <div class="issue-title">${esc(i.title)}${i.category ? `<span class="issue-cat">${esc(i.category)}</span>` : ""}</div>
        </div>
        ${i.detail ? `<div class="issue-detail">${esc(i.detail)}</div>` : ""}
        ${i.recommendation ? `<div class="issue-rec"><b>Что сделать:</b> ${esc(i.recommendation)}</div>` : ""}
        ${i.source ? `<div class="issue-src">Источник: ${esc(i.source)}</div>` : ""}
      </div>`;
    }).join("") : `<div class="an-empty">Замечаний нет. Всё равно проверьте реквизиты, подписи и фактические объёмы перед подписанием.</div>`;

    // этапы
    let stagesHtml = stages.map((st) => `<div class="stage-row">
      <div class="stage-top"><strong>${esc(st.name)}</strong><b>${fmtMoney(st.total)} ₽</b></div>
      <div class="stage-meta"><span>${esc(st.period_start)} — ${esc(st.period_end)} · Акт № ${esc(st.act_number)} от ${esc(st.act_date)}</span><span>${st.items_count} ${plural(st.items_count, "позиция", "позиции", "позиций")}</span></div>
    </div>`).join("");
    stagesHtml += `<div class="stage-total"><span>Итого без НДС</span><strong>${fmtMoney(an.total_no_vat)} ₽</strong></div>`;
    if (an.vat_amount) stagesHtml += `<div class="stage-total" style="border-top:none;padding-top:2px;margin-top:0;color:var(--muted);font-size:12px"><span>НДС ${esc(an.vat_rate)}%</span><span style="font-family:var(--mono)">${fmtMoney(an.vat_amount)} ₽</span></div>`;
    stagesHtml += `<div class="stage-total" style="border-top:1px solid var(--line);margin-top:8px;padding-top:9px"><span>Всего с НДС</span><strong>${fmtMoney(an.total_with_vat)} ₽</strong></div>`;
    $("#result-stages").innerHTML = stagesHtml;

    // превью
    $("#result-previews").innerHTML = previews.length ? previews.map((p) => `<button type="button" class="preview-btn" data-preview-rel="${esc(p.rel)}" data-preview-title="${esc(p.title || p.pdf_name)}">
      <span>${esc(p.title || p.pdf_name)}<small>${esc(p.pdf_name)}</small></span><span>Открыть →</span>
    </button>`).join("") : `<div class="an-empty">PDF-превью недоступны: не найден LibreOffice. Файлы Excel и Word можно скачать и открыть напрямую.</div>`;
  }

  // ---------- предпросмотр ----------
  function openPreview(rel, title) {
    const modal = $("#preview-modal");
    const previews = (app.state && app.state.result && app.state.result.previews) || [];
    const p = previews.find((x) => x.rel === rel || x.pdf_name === rel);
    const pagesBox = $("#preview-pages");
    const frame = $("#preview-frame");
    const pdfRel = p ? p.rel : rel;
    $("#preview-title").textContent = title || "PDF-предпросмотр";
    const dl = $("#preview-download");
    dl.href = pdfUrl(pdfRel);
    dl.setAttribute("download", String(pdfRel).split("/").pop() || "preview.pdf");
    if (p && p.pages && p.pages.length) {
      frame.classList.add("hidden");
      frame.src = "about:blank";
      pagesBox.classList.remove("hidden");
      pagesBox.innerHTML = p.pages.map((pg, idx) => `<div class="preview-page-label">${esc(title || "")} · стр. ${idx + 1}</div><img src="${esc(previewUrl(pg))}" alt="${esc(title || "Предпросмотр")} — страница ${idx + 1}" loading="lazy">`).join("");
      pagesBox.scrollTop = 0;
    } else {
      pagesBox.classList.add("hidden");
      pagesBox.innerHTML = "";
      frame.classList.remove("hidden");
      frame.src = previewUrl(pdfRel);
    }
    modal.classList.remove("hidden");
    document.body.classList.add("no-scroll");
  }
  function closePreview() {
    const modal = $("#preview-modal");
    modal.classList.add("hidden");
    $("#preview-frame").src = "about:blank";
    const pagesBox = $("#preview-pages");
    if (pagesBox) { pagesBox.innerHTML = ""; pagesBox.classList.add("hidden"); }
    maybeUnlockScroll();
  }
  function maybeUnlockScroll() {
    const anyOpen = ["#preview-modal", "#new-project-modal", "#overlay"].some((s) => { const el = $(s); return el && !el.classList.contains("hidden"); });
    if (!anyOpen) document.body.classList.remove("no-scroll");
  }

  // ---------- overlay ----------
  function startOverlay(title) {
    const overlay = $("#overlay");
    $("#overlay-title").textContent = title || "Собираю документы…";
    overlay.classList.remove("hidden");
    document.body.classList.add("no-scroll");
    app.overlayStep = 0;
    const steps = $$(".ostep", overlay);
    steps.forEach((s, i) => { s.classList.remove("active", "done"); if (i === 0) s.classList.add("active"); });
    $("#overlay-progress").style.width = "6%";
    clearInterval(app.overlayTimer);
    app.overlayTimer = window.setInterval(() => {
      const next = Math.min(app.overlayStep + 1, steps.length - 1);
      if (next !== app.overlayStep) {
        steps.forEach((s, i) => {
          s.classList.toggle("done", i < next);
          s.classList.toggle("active", i === next);
        });
        app.overlayStep = next;
        const pct = Math.min(90, 14 + next * 19);
        $("#overlay-progress").style.width = pct + "%";
      }
    }, 1050);
  }
  function finishOverlay() {
    clearInterval(app.overlayTimer);
    const steps = $$(".ostep");
    steps.forEach((s) => { s.classList.remove("active"); s.classList.add("done"); });
    $("#overlay-progress").style.width = "100%";
    window.setTimeout(() => {
      $("#overlay").classList.add("hidden");
      app.busy = false;
      maybeUnlockScroll();
      renderPackage();
      syncMetaDirty();
    }, 380);
  }
  function cancelOverlay() {
    clearInterval(app.overlayTimer);
    $("#overlay").classList.add("hidden");
    app.busy = false;
    maybeUnlockScroll();
    renderPackage();
    syncMetaDirty();
  }

  // ---------- генерация ----------
  async function generateCurrent(demo) {
    if (app.busy) return;
    if (!demo && (!app.state || !(app.state.files || []).length)) {
      toast("Сначала загрузите документы: смету и ведомость объёмов работ.", "", 4000);
      return;
    }
    if (STATIC) {
      app.busy = true;
      syncMetaDirty();
      renderPackage();
      startOverlay("Собираю демо-комплект…");
      window.setTimeout(() => {
        app.busy = false;
        app.state.result = JSON.parse(JSON.stringify(app.static.result));
        finishOverlay();
        renderAll();
        toast("Демо-комплект готов: 10 файлов, 2 расхождения смета ↔ ведомость объёмов работ", "ok", 5500);
        window.setTimeout(() => {
          const section = $("#result");
          if (section) section.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 480);
      }, 4200);
      return;
    }
    app.busy = true;
    syncMetaDirty();
    renderPackage();
    startOverlay(demo ? "Собираю демо-комплект…" : "Собираю комплект…");
    try {
      let data;
      if (demo) {
        // один запрос: сервер под замком перезальёт демо-документы и соберёт комплект
        data = await api("/api/demo/generate", { method: "POST", body: JSON.stringify({ reset: true, previews: true }) });
        app.busy = false;
        finishOverlay();
        setState(data.state, { refreshProjects: true });
        toast("Демо-комплект готов: 10 файлов, 2 расхождения смета ↔ ведомость объёмов работ", "ok", 5500);
      } else {
        if (app.dirty) {
          const saved = await saveMeta({ silent: true });
          if (!saved) { cancelOverlay(); return; }
        }
        data = await api(`/api/projects/${encodeURIComponent(app.state.id)}/generate`, {
          method: "POST",
          body: JSON.stringify({ previews: true }),
        });
        app.busy = false;
        finishOverlay();
        setState(data.state, { refreshProjects: true });
        toast("Комплект готов. Проверьте замечания и скачайте файлы.", "ok", 5000);
      }
      window.setTimeout(() => {
        const section = $("#result");
        if (section && !section.classList.contains("hidden")) section.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 480);
    } catch (err) {
      cancelOverlay();
      toast("Не удалось собрать комплект: " + err.message, "error", 9000);
      if (/позици|смет|ведомост/i.test(err.message)) {
        const panel = $("#panel-files");
        if (panel) panel.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }
  }

  async function loadDemoFiles() {
    if (app.busy) return;
    app.busy = true;
    try {
      const data = await api("/api/demo/reset", { method: "POST", body: "{}" });
      app.busy = false;
      setState(data.state, { refreshProjects: true });
      toast("Демо-документы загружены: смета, ведомость объёмов работ, проект, договор. Нажмите «Сформировать комплект».", "ok", 5500);
    } catch (err) {
      app.busy = false;
      toast("Не удалось загрузить демо-документы: " + err.message, "error", 8000);
    }
  }

  // ---------- новый проект ----------
  function openNewProject() {
    $("#new-project-form").reset();
    $("#np-vat").value = "22";
    $("#new-project-modal").classList.remove("hidden");
    document.body.classList.add("no-scroll");
    window.setTimeout(() => { const el = $("#np-name"); if (el) el.focus(); }, 60);
  }
  function closeModal(id) {
    const modal = document.getElementById(id);
    if (modal) modal.classList.add("hidden");
    maybeUnlockScroll();
  }

  async function submitNewProject(ev) {
    ev.preventDefault();
    const name = $("#np-name").value.trim();
    if (!name) { toast("Укажите название объекта", "error"); return; }
    const meta = {
      name: name,
      object_address: $("#np-address").value.trim(),
      customer: $("#np-customer").value.trim(),
      contractor: $("#np-contractor").value.trim(),
      contract_number: $("#np-contract").value.trim(),
      contract_date: $("#np-contract-date").value.trim(),
      vat_rate: parseFloat($("#np-vat").value || "22") || 0,
    };
    meta.vat_included = meta.vat_rate > 0;
    const btn = ev.submitter || $('#new-project-form button[type="submit"]');
    if (btn) { btn.disabled = true; btn.textContent = "Создаю…"; }
    try {
      const data = await api("/api/projects", { method: "POST", body: JSON.stringify(meta) });
      closeModal("new-project-modal");
      setState(data.state, { refreshProjects: true });
      toast("Проект создан. Загрузите смету, ведомость объёмов работ, проект и договор.", "ok", 5000);
      const panel = $("#panel-files");
      if (panel) panel.scrollIntoView({ behavior: "smooth", block: "center" });
    } catch (err) {
      toast("Не удалось создать проект: " + err.message, "error", 7000);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "Создать проект →"; }
    }
  }

  // ---------- события ----------
  function bindEvents() {
    // hero demo + основная кнопка (работают и в локальной, и в статичной версии)
    $("#btn-hero-demo").addEventListener("click", () => generateCurrent(true));
    $("#btn-generate").addEventListener("click", () => generateCurrent(false));

    // делегирование: удаление файла, превью, скролл
    document.addEventListener("click", (ev) => {
      const removeBtn = ev.target.closest("[data-remove-file]");
      if (removeBtn && !STATIC) { removeFile(removeBtn.getAttribute("data-remove-file")); return; }
      const previewBtn = ev.target.closest("[data-preview-rel]");
      if (previewBtn) { openPreview(previewBtn.getAttribute("data-preview-rel"), previewBtn.getAttribute("data-preview-title")); return; }
      if (ev.target.id === "btn-scroll-result") { const s = $("#result"); if (s) s.scrollIntoView({ behavior: "smooth", block: "start" }); return; }
      const closeBtn = ev.target.closest("[data-close]");
      if (closeBtn) { closeModal(closeBtn.getAttribute("data-close")); return; }
      if (ev.target.classList && ev.target.classList.contains("modal")) closeModal(ev.target.id);
      if (ev.target.classList && ev.target.classList.contains("preview-modal")) closePreview();
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        if (!$("#preview-modal").classList.contains("hidden")) closePreview();
        else if (!$("#new-project-modal").classList.contains("hidden")) closeModal("new-project-modal");
      }
    });

    if (STATIC) return; // в статичном демо нет API: загрузка, проекты и реквизиты отключены

    // project switcher
    $("#project-select").addEventListener("change", (ev) => {
      const value = ev.target.value;
      if (value === "__new__") {
        renderProjectSelect();
        openNewProject();
      } else {
        loadProject(value);
      }
    });
    $("#btn-new-project").addEventListener("click", openNewProject);
    $("#new-project-form").addEventListener("submit", submitNewProject);

    // meta
    Object.keys(META_FIELDS).forEach((id) => {
      const input = document.getElementById(id);
      if (input) input.addEventListener("input", markDirty);
    });
    $("#btn-save-meta").addEventListener("click", () => saveMeta({}));

    // dropzone
    const dz = $("#dropzone");
    const input = $("#file-input");
    dz.addEventListener("click", () => input.click());
    dz.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); input.click(); } });
    $("#btn-choose-files").addEventListener("click", (ev) => { ev.stopPropagation(); input.click(); });
    input.addEventListener("change", () => handleFiles(input.files));
    ["dragenter", "dragover"].forEach((name) => dz.addEventListener(name, (ev) => { ev.preventDefault(); ev.stopPropagation(); dz.classList.add("dragover"); }));
    ["dragleave", "drop"].forEach((name) => dz.addEventListener(name, (ev) => { ev.preventDefault(); ev.stopPropagation(); dz.classList.remove("dragover"); }));
    dz.addEventListener("drop", (ev) => {
      const files = ev.dataTransfer && ev.dataTransfer.files;
      if (files && files.length) handleFiles(files);
    });
    // не даём браузеру открыть файл, если бросили мимо
    window.addEventListener("dragover", (ev) => ev.preventDefault());
    window.addEventListener("drop", (ev) => ev.preventDefault());

    $("#btn-load-demo-files").addEventListener("click", loadDemoFiles);

    // предупреждение при уходе с несохранёнными реквизитами
    window.addEventListener("beforeunload", (ev) => {
      if (app.dirty) { ev.preventDefault(); ev.returnValue = ""; }
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
