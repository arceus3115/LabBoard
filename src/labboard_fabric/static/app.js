/* LabBoard Local Visibility Whiteboard Frontend
 * Zero external dependencies, safe DOM APIs only, pure monochrome SVG visualizations.
 */

(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const THEME_MODES = ["dark", "light"];
  const THEME_LABELS = {
    dark: "Theme: Dark",
    light: "Theme: Whiteboard",
  };
  const SHAPE_KINDS = ["circle-solid", "square-hollow", "triangle-hollow", "diamond-hollow"];
  const SHAPE_GLYPHS = ["●", "□", "△", "◇"];
  const LINE_DASHES = ["", "7 4", "2 3", "9 3 2 3"];
  const MAX_GROUPS_SHOWN = 10;
  const MAX_POINTS_PER_GROUP = 60;

  const state = {
    workspace: null,
    activeTargetId: null,
    visibility: null,
    assocMode: "grouped",
    assocX: "",
    assocY: "",
    assocShape: "",
    showOverlay: true,
    logX: false,
    logY: false,
    distCol: "",
    rowsOffset: 0,
    rowsLimit: 50,
    themeIdx: 0,
    isUploading: false,
    queuedFiles: [],
    logs: [],
    seenWarningKeys: new Set(),
    alignPlan: null,
    linkPlan: null,
    linkKeyOverrideActive: false,
  };

  const el = {
    statDatasets: document.getElementById("stat-datasets"),
    statViews: document.getElementById("stat-views"),
    statLatency: document.getElementById("stat-latency"),
    btnLoadDemo: document.getElementById("btn-load-demo"),
    btnResetWs: document.getElementById("btn-reset-ws"),
    btnThemeToggle: document.getElementById("btn-theme-toggle"),
    uploadForm: document.getElementById("upload-form"),
    uploadSilo: document.querySelector(".upload-silo"),
    dropZone: document.getElementById("drop-zone"),
    btnChooseFiles: document.getElementById("btn-choose-files"),
    fileInput: document.getElementById("file-input"),
    selectedFilesList: document.getElementById("selected-files-list"),
    targetRail: document.getElementById("target-rail"),
    tabs: Array.from(document.querySelectorAll('[role="tab"]')),
    panels: Array.from(document.querySelectorAll('[role="tabpanel"]')),
    graphsEmpty: document.getElementById("graphs-empty"),
    graphsWorkspace: document.getElementById("graphs-workspace"),
    assocTargetBadge: document.getElementById("assoc-target-badge"),
    assocQuickPicks: document.getElementById("assoc-quick-picks"),
    modeGrouped: document.getElementById("mode-grouped"),
    modeScatter: document.getElementById("mode-scatter"),
    modeTemporalWrap: document.getElementById("mode-temporal-wrap"),
    modeTemporal: document.getElementById("mode-temporal"),
    modeCategoricalWrap: document.getElementById("mode-categorical-wrap"),
    modeCategorical: document.getElementById("mode-categorical"),
    assocXLabel: document.getElementById("assoc-x-label"),
    assocXSelect: document.getElementById("assoc-x-select"),
    assocYLabel: document.getElementById("assoc-y-label"),
    assocYSelect: document.getElementById("assoc-y-select"),
    scatterShapeWrap: document.getElementById("scatter-shape-wrap"),
    assocShapeSelect: document.getElementById("assoc-shape-select"),
    assocOverlayWrap: document.getElementById("assoc-overlay-wrap"),
    assocOverlayToggle: document.getElementById("assoc-overlay-toggle"),
    assocOverlayLabel: document.getElementById("assoc-overlay-label"),
    logControlsWrap: document.getElementById("log-controls-wrap"),
    logXWrap: document.getElementById("log-x-wrap"),
    assocLogX: document.getElementById("assoc-log-x"),
    logYWrap: document.getElementById("log-y-wrap"),
    assocLogY: document.getElementById("assoc-log-y"),
    assocSvgHost: document.getElementById("assoc-svg-host"),
    assocFigcaption: document.getElementById("assoc-figcaption"),
    assocSummaryTable: document.getElementById("assoc-summary-table"),
    distRoleBadge: document.getElementById("dist-role-badge"),
    distColSelect: document.getElementById("dist-col-select"),
    kpiTotal: document.getElementById("kpi-total"),
    kpiValid: document.getElementById("kpi-valid"),
    kpiZero: document.getElementById("kpi-zero"),
    kpiNull: document.getElementById("kpi-null"),
    distSvgHost: document.getElementById("dist-svg-host"),
    distFigcaption: document.getElementById("dist-figcaption"),
    covSourcesBadge: document.getElementById("cov-sources-badge"),
    completenessList: document.getElementById("completeness-list"),
    crossFileList: document.getElementById("cross-file-list"),
    btnJumpOrganize: document.getElementById("btn-jump-organize"),
    schemaTargetMeta: document.getElementById("schema-target-meta"),
    schemaTbody: document.getElementById("schema-tbody"),
    alignForm: document.getElementById("align-form"),
    alignTitle: document.getElementById("align-title"),
    alignDatasetsList: document.getElementById("align-datasets-list"),
    alignPlanSummary: document.getElementById("align-plan-summary"),
    alignMismatchWrap: document.getElementById("align-mismatch-wrap"),
    alignMismatchLabel: document.getElementById("align-mismatch-label"),
    alignAllowMismatch: document.getElementById("align-allow-mismatch"),
    alignSuggestionsList: document.getElementById("align-suggestions-list"),
    btnAlignSubmit: document.getElementById("btn-align-submit"),
    linkForm: document.getElementById("link-form"),
    linkTitle: document.getElementById("link-title"),
    linkLeftId: document.getElementById("link-left-id"),
    linkRightId: document.getElementById("link-right-id"),
    linkPlanSummary: document.getElementById("link-plan-summary"),
    linkMnWrap: document.getElementById("link-mn-wrap"),
    linkMnLabel: document.getElementById("link-mn-label"),
    linkAllowMn: document.getElementById("link-allow-mn"),
    linkLeftKey: document.getElementById("link-left-key"),
    linkRightKey: document.getElementById("link-right-key"),
    joinLeft: document.getElementById("join-left"),
    joinInner: document.getElementById("join-inner"),
    btnLinkSubmit: document.getElementById("btn-link-submit"),
    rowsRangeLabel: document.getElementById("rows-range-label"),
    btnRowsPrev: document.getElementById("btn-rows-prev"),
    btnRowsNext: document.getElementById("btn-rows-next"),
    rowsThead: document.getElementById("rows-thead"),
    rowsTbody: document.getElementById("rows-tbody"),
    logsDrawer: document.getElementById("logs-drawer"),
    logsCount: document.getElementById("logs-count"),
    logsBadges: document.getElementById("logs-badges"),
    logsList: document.getElementById("logs-list"),
    btnLogsClear: document.getElementById("btn-logs-clear"),
    footerTargetInfo: document.getElementById("footer-target-info"),
  };

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function svgEl(tag, attrs = {}, text = null) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value !== null && value !== undefined) {
        node.setAttribute(key, String(value));
      }
    }
    if (text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function fmtNum(value) {
    if (value === null || value === undefined || Number.isNaN(value)) {
      return "--";
    }
    const abs = Math.abs(value);
    if (abs === 0) return "0";
    if (abs >= 10000 || abs < 0.001) return value.toExponential(2);
    if (Number.isInteger(value)) return String(value);
    return Number(value.toFixed(3)).toString();
  }

  function formatAttrLabel(attr) {
    if (!attr) return "";
    const unit = attr.unit_hint && attr.unit_hint.normalized_unit;
    if (!unit) return attr.original_name;
    if (attr.original_name.includes(unit)) return attr.original_name;
    return `${attr.original_name} [${unit}]`;
  }

  function allAttributesOf(descriptor) {
    if (!descriptor) return [];
    return [
      ...descriptor.identifiers,
      ...descriptor.dimensions,
      ...descriptor.measures,
      ...descriptor.temporals,
      ...descriptor.metadata_attributes,
    ];
  }

  function isDiscreteGroupable(attr) {
    if (!attr) return false;
    if (attr.is_discrete_groupable) return true;
    if (attr.role === "dimension" || attr.logical_type === "boolean") {
      return attr.n_distinct >= 2;
    }
    return (
      attr.logical_type === "integer" &&
      attr.n_distinct >= 2 &&
      attr.n_distinct <= 15 &&
      attr.n_non_null > attr.n_distinct
    );
  }

  function isTemporalAxis(attr) {
    if (!attr) return false;
    if (attr.is_temporal_axis) return true;
    if (attr.role === "temporal" || attr.logical_type === "temporal") return true;
    return (
      attr.logical_type === "integer" &&
      (attr.column_name.toLowerCase() === "year" || attr.column_name.toLowerCase() === "yr") &&
      attr.numeric_summary !== null &&
      attr.numeric_summary.min >= 1800 &&
      attr.numeric_summary.max <= 2200
    );
  }

  function getGroupableAttributes(descriptor) {
    const attrs = allAttributesOf(descriptor);
    const seen = new Set();
    const out = [];
    for (const a of descriptor.dimensions) {
      if (a.n_distinct >= 2 && !seen.has(a.column_name)) {
        seen.add(a.column_name);
        out.push(a);
      }
    }
    for (const a of attrs) {
      if (!seen.has(a.column_name) && isDiscreteGroupable(a) && a.n_distinct >= 2) {
        seen.add(a.column_name);
        out.push(a);
      }
    }
    if (out.length === 0) {
      for (const a of [...descriptor.identifiers, ...descriptor.metadata_attributes]) {
        if (a.n_distinct >= 2 && a.n_distinct <= 15 && !seen.has(a.column_name)) {
          seen.add(a.column_name);
          out.push(a);
        }
      }
    }
    return out;
  }

  function getTemporalAttributes(descriptor) {
    const attrs = allAttributesOf(descriptor);
    const seen = new Set();
    const out = [];
    for (const a of [...descriptor.temporals, ...attrs]) {
      if (!seen.has(a.column_name) && isTemporalAxis(a) && a.n_distinct >= 2) {
        seen.add(a.column_name);
        out.push(a);
      }
    }
    return out;
  }

  function naturalCompare(a, b) {
    const na = Number(a);
    const nb = Number(b);
    if (Number.isFinite(na) && Number.isFinite(nb) && a.trim() !== "" && b.trim() !== "") {
      return na - nb;
    }
    return a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });
  }

  function computeAverageRanks(arr) {
    const n = arr.length;
    const indexed = arr.map((v, i) => ({ v, i })).sort((a, b) => a.v - b.v);
    const ranks = new Array(n);
    let i = 0;
    while (i < n) {
      let j = i + 1;
      while (j < n && indexed[j].v === indexed[i].v) j += 1;
      const avg = 0.5 * (i + j - 1) + 1;
      for (let k = i; k < j; k += 1) {
        ranks[indexed[k].i] = avg;
      }
      i = j;
    }
    return ranks;
  }

  function computeSpearmanRho(xs, ys) {
    if (xs.length < 3) return null;
    const rx = computeAverageRanks(xs);
    const ry = computeAverageRanks(ys);
    const mx = rx.reduce((a, b) => a + b, 0) / rx.length;
    const my = ry.reduce((a, b) => a + b, 0) / ry.length;
    let vx = 0;
    let vy = 0;
    let cov = 0;
    for (let i = 0; i < rx.length; i += 1) {
      const dx = rx[i] - mx;
      const dy = ry[i] - my;
      vx += dx * dx;
      vy += dy * dy;
      cov += dx * dy;
    }
    if (vx <= 0 || vy <= 0) return null;
    return Math.max(-1, Math.min(1, cov / Math.sqrt(vx * vy)));
  }

  function formatTimestamp(date) {
    const hh = String(date.getHours()).padStart(2, "0");
    const mm = String(date.getMinutes()).padStart(2, "0");
    const ss = String(date.getSeconds()).padStart(2, "0");
    return `${hh}:${mm}:${ss}`;
  }

  // COLLAPSIBLE BOTTOM LOGS & DIAGNOSTICS DRAWER
  function renderLogsDrawer() {
    el.logsCount.textContent = String(state.logs.length);
    clearNode(el.logsBadges);

    const counts = { OK: 0, WARN: 0, ERROR: 0 };
    for (const entry of state.logs) {
      if (counts[entry.level] !== undefined) counts[entry.level] += 1;
    }

    for (const [level, count] of Object.entries(counts)) {
      if (count === 0) continue;
      const badge = document.createElement("span");
      badge.className = level === "ERROR" ? "log-badge log-badge-error" : "log-badge";
      badge.textContent = `[${level}: ${count}]`;
      el.logsBadges.appendChild(badge);
    }

    clearNode(el.logsList);
    if (state.logs.length === 0) {
      const emptyLi = document.createElement("li");
      emptyLi.className = "log-empty";
      emptyLi.textContent = "No events recorded yet.";
      el.logsList.appendChild(emptyLi);
      return;
    }

    for (const entry of state.logs) {
      const li = document.createElement("li");
      li.className = "log-entry";

      const ts = document.createElement("span");
      ts.className = "log-time";
      ts.textContent = entry.time;

      const tag = document.createElement("span");
      tag.className = entry.level === "ERROR" ? "log-tag log-tag-error" : "log-tag";
      tag.textContent = `[${entry.level}]`;

      const msg = document.createElement("span");
      msg.textContent = entry.message;

      li.appendChild(ts);
      li.appendChild(tag);
      li.appendChild(msg);
      el.logsList.appendChild(li);
    }
  }

  function addLog(level, message, dedupeKey = null) {
    if (dedupeKey) {
      if (state.seenWarningKeys.has(dedupeKey)) return;
      state.seenWarningKeys.add(dedupeKey);
    }
    state.logs.unshift({
      level,
      message,
      time: formatTimestamp(new Date()),
    });
    if (state.logs.length > 200) {
      state.logs.length = 200;
    }
    if (level === "ERROR") {
      el.logsDrawer.open = true;
    }
    renderLogsDrawer();
  }

  function logOk(message) {
    addLog("OK", message);
  }

  function logWarn(message, dedupeKey = null) {
    addLog("WARN", message, dedupeKey);
  }

  function logError(message) {
    addLog("ERROR", message);
  }

  el.btnLogsClear.addEventListener("click", () => {
    state.logs = [];
    state.seenWarningKeys.clear();
    renderLogsDrawer();
  });

  function logDescriptorDiagnostics(descriptor) {
    if (!descriptor) return;
    const tid = descriptor.target_id;
    for (const w of descriptor.warnings || []) {
      logWarn(`${tid}: ${w}`, `desc:${tid}:${w}`);
    }
    for (const attr of allAttributesOf(descriptor)) {
      for (const w of attr.coercion_warnings || []) {
        logWarn(`${tid}.${attr.original_name}: ${w}`, `attr:${tid}:${attr.column_name}:${w}`);
      }
    }
  }

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, options);
    const data = await resp.json();
    if (!resp.ok) {
      const err = data && data.error ? data.error : { type: "HTTPError", message: resp.statusText };
      const wrapped = new Error(`${err.type}: ${err.message}`);
      wrapped.apiError = err;
      throw wrapped;
    }
    return data;
  }

  // THEME TOGGLE (Dark / Whiteboard Light)
  function applyTheme(mode) {
    document.documentElement.dataset.theme = mode;
    el.btnThemeToggle.textContent = THEME_LABELS[mode];
    el.btnThemeToggle.setAttribute("aria-pressed", mode === "dark" ? "true" : "false");
  }

  applyTheme(THEME_MODES[state.themeIdx]);

  el.btnThemeToggle.addEventListener("click", () => {
    state.themeIdx = (state.themeIdx + 1) % THEME_MODES.length;
    applyTheme(THEME_MODES[state.themeIdx]);
  });

  // ACCESSIBLE TABS (Selection-follows-focus + hidden="until-found" + beforematch)
  function selectTab(tabEl, { moveFocus = false } = {}) {
    const targetPanelId = tabEl.dataset.panel;
    for (const tab of el.tabs) {
      const active = tab === tabEl;
      tab.setAttribute("aria-selected", active ? "true" : "false");
      tab.tabIndex = active ? 0 : -1;
    }
    for (const panel of el.panels) {
      const active = panel.id === targetPanelId;
      if (active) {
        panel.hidden = false;
        panel.tabIndex = 0;
      } else {
        panel.hidden = "until-found";
        panel.removeAttribute("tabindex");
      }
    }
    if (moveFocus) {
      tabEl.focus();
    }
    tabEl.scrollIntoView({ block: "nearest", inline: "nearest" });
    if (targetPanelId === "panel-rows" && state.activeTargetId) {
      loadRawRows();
    }
    if (targetPanelId === "panel-organize") {
      refreshAlignPlan();
      refreshLinkPlan();
    }
  }

  el.tabs.forEach((tab, idx) => {
    tab.addEventListener("click", () => selectTab(tab));
    tab.addEventListener("keydown", (evt) => {
      let nextIdx = null;
      if (evt.key === "ArrowRight") nextIdx = (idx + 1) % el.tabs.length;
      else if (evt.key === "ArrowLeft") nextIdx = (idx - 1 + el.tabs.length) % el.tabs.length;
      else if (evt.key === "Home") nextIdx = 0;
      else if (evt.key === "End") nextIdx = el.tabs.length - 1;
      if (nextIdx !== null) {
        evt.preventDefault();
        selectTab(el.tabs[nextIdx], { moveFocus: true });
      }
    });
  });

  el.panels.forEach((panel) => {
    panel.addEventListener("beforematch", () => {
      const tab = el.tabs.find((t) => t.dataset.panel === panel.id);
      if (tab) selectTab(tab);
    });
  });

  // COMPACT FILE PICKER & DRAG-AND-DROP (auto-uploads on select or drop, all_sheets=true)
  function formatFileSelectionSummary(files) {
    const list = Array.from(files || []);
    if (list.length === 0) {
      return "No file selected";
    }
    if (list.length === 1) {
      return list[0].name;
    }
    return `${list.length} files: ${list.map((f) => f.name).join(", ")}`;
  }

  el.btnChooseFiles.addEventListener("click", () => {
    if (state.isUploading) return;
    // Clear value prior to opening the OS dialog so re-selecting the same file always fires 'change'.
    el.fileInput.value = "";
    el.fileInput.click();
  });

  el.fileInput.addEventListener("change", () => {
    const picked = Array.from(el.fileInput.files || []);
    if (picked.length > 0) {
      uploadFiles(picked);
    }
  });

  // Prevent accidental file drops outside the bar from navigating away and destroying the session.
  ["dragover", "drop"].forEach((evtName) => {
    window.addEventListener(evtName, (evt) => {
      if (evt.dataTransfer && Array.from(evt.dataTransfer.types || []).includes("Files")) {
        evt.preventDefault();
      }
    });
  });

  const dropContainer = el.uploadSilo || el.dropZone;

  ["dragenter", "dragover"].forEach((evtName) => {
    dropContainer.addEventListener(evtName, (evt) => {
      evt.preventDefault();
      dropContainer.classList.add("is-dragover");
    });
  });

  dropContainer.addEventListener("dragleave", (evt) => {
    evt.preventDefault();
    if (evt.relatedTarget && dropContainer.contains(evt.relatedTarget)) {
      return;
    }
    dropContainer.classList.remove("is-dragover");
  });

  dropContainer.addEventListener("drop", (evt) => {
    evt.preventDefault();
    dropContainer.classList.remove("is-dragover");
    if (evt.dataTransfer && evt.dataTransfer.files && evt.dataTransfer.files.length > 0) {
      uploadFiles(Array.from(evt.dataTransfer.files));
    }
  });

  async function uploadFiles(files) {
    const fileList = Array.from(files || []);
    if (fileList.length === 0 || state.isUploading) {
      return;
    }
    state.isUploading = true;
    state.queuedFiles = fileList;
    const selectionLabel = formatFileSelectionSummary(fileList);
    el.btnChooseFiles.disabled = true;
    el.btnChooseFiles.textContent = "Uploading…";
    el.fileInput.disabled = true;
    el.selectedFilesList.textContent = `Uploading ${selectionLabel}…`;

    try {
      const formData = new FormData();
      for (const file of fileList) {
        formData.append("files", file, file.name);
      }
      formData.append("all_sheets", "true");

      const data = await apiJson("/api/datasets/upload", {
        method: "POST",
        body: formData,
      });

      const names = data.ingested.map((d) => `${d.name} (${d.row_count}x${d.attributes.length})`);
      const totalMs = data.metrics.reduce((acc, m) => acc + m.total_ms, 0);
      const sidecarNote =
        data.paired_sidecars && data.paired_sidecars.length > 0
          ? ` · Paired sidecars: ${data.paired_sidecars.map((s) => s.sidecar_file).join(", ")}`
          : "";
      logOk(`Ingested ${names.join(", ")} in ${totalMs.toFixed(1)} ms${sidecarNote}`);

      const preferredTarget = data.ingested.length > 0 ? data.ingested[0].dataset_id : null;
      await applyWorkspaceUpdate(data.workspace, preferredTarget);
      el.selectedFilesList.textContent = selectionLabel;
    } catch (err) {
      const cleanMsg = err && err.apiError ? err.apiError.message : err.message;
      el.selectedFilesList.textContent = `Upload error: ${cleanMsg}`;
      logError(err.message);
    } finally {
      state.isUploading = false;
      state.queuedFiles = [];
      el.fileInput.value = "";
      el.fileInput.disabled = false;
      el.btnChooseFiles.disabled = false;
      el.btnChooseFiles.textContent = "Choose files";
    }
  }

  el.uploadForm.addEventListener("submit", (evt) => {
    evt.preventDefault();
  });

  el.btnLoadDemo.addEventListener("click", async () => {
    el.btnLoadDemo.disabled = true;
    try {
      const data = await apiJson("/api/datasets/demo", { method: "POST" });
      const totalMs = data.metrics.reduce((acc, m) => acc + m.total_ms, 0);
      logOk(
        `Loaded demo study (${data.ingested.length} datasets) in ${totalMs.toFixed(1)} ms.`
      );
      await applyWorkspaceUpdate(data.workspace, data.ingested[0].dataset_id);
    } catch (err) {
      logError(err.message);
    } finally {
      el.btnLoadDemo.disabled = false;
    }
  });

  el.btnResetWs.addEventListener("click", async () => {
    try {
      const data = await apiJson("/api/workspace/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      });
      state.activeTargetId = null;
      state.visibility = null;
      state.alignPlan = null;
      state.linkPlan = null;
      state.seenWarningKeys.clear();
      el.selectedFilesList.textContent = "No file selected";
      logOk("Session cleared.");
      await applyWorkspaceUpdate(data.workspace, null);
    } catch (err) {
      logError(err.message);
    }
  });

  // WORKSPACE SYNC & TARGET SELECTOR
  function renderTelemetry() {
    const ws = state.workspace;
    if (!ws) return;
    el.statDatasets.textContent = `DATASETS: ${ws.datasets.length}`;
    el.statViews.textContent = `VIEWS: ${ws.views.length}`;
    if (ws.ingestion_metrics && ws.ingestion_metrics.length > 0) {
      const last = ws.ingestion_metrics[ws.ingestion_metrics.length - 1];
      el.statLatency.textContent = `LAST INGEST: ${last.total_ms.toFixed(1)} ms (${Math.round(last.rows_per_second)} rows/s)`;
    } else {
      el.statLatency.textContent = "LAST INGEST: --";
    }
  }

  function renderTargetRail() {
    clearNode(el.targetRail);
    const ws = state.workspace;
    const targets = [
      ...(ws.datasets || []).map((d) => ({
        id: d.dataset_id,
        badge: "DS",
        label: d.name,
        meta: `${d.row_count}x${d.attributes.length} ${d.source_format.toUpperCase()}`,
      })),
      ...(ws.views || []).map((v) => ({
        id: v.target_id,
        badge: v.kind === "aligned_union" ? "ALIGN" : "LINK",
        label: v.title,
        meta: `${v.row_count} rows`,
      })),
    ];

    if (targets.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = 'Upload files or click "Load Demo Study" to inspect visibility graphs.';
      el.targetRail.appendChild(p);
      return;
    }

    for (const item of targets) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "target-btn";
      btn.setAttribute("aria-pressed", item.id === state.activeTargetId ? "true" : "false");
      btn.textContent = `[${item.badge}] ${item.label} (${item.meta})`;
      btn.addEventListener("click", () => selectTarget(item.id));
      el.targetRail.appendChild(btn);
    }
  }

  async function applyWorkspaceUpdate(workspace, preferredTargetId) {
    state.workspace = workspace;
    renderTelemetry();
    renderOrganizeBuilders();
    renderCrossFileAssociations();

    const validIds = new Set([
      ...workspace.datasets.map((d) => d.dataset_id),
      ...workspace.views.map((v) => v.target_id),
    ]);

    let nextTarget = preferredTargetId;
    if (!nextTarget || !validIds.has(nextTarget)) {
      if (state.activeTargetId && validIds.has(state.activeTargetId)) {
        nextTarget = state.activeTargetId;
      } else if (workspace.views.length > 0) {
        nextTarget = workspace.views[workspace.views.length - 1].target_id;
      } else if (workspace.datasets.length > 0) {
        nextTarget = workspace.datasets[0].dataset_id;
      } else {
        nextTarget = null;
      }
    }

    state.activeTargetId = nextTarget;
    renderTargetRail();

    if (nextTarget) {
      await selectTarget(nextTarget);
    } else {
      el.graphsEmpty.hidden = false;
      el.graphsWorkspace.hidden = true;
      clearNode(el.schemaTbody);
      clearNode(el.rowsThead);
      clearNode(el.rowsTbody);
      el.footerTargetInfo.textContent = "LOCALHOST SESSION";
    }
  }

  async function selectTarget(targetId) {
    state.activeTargetId = targetId;
    state.rowsOffset = 0;
    renderTargetRail();
    try {
      const vis = await apiJson(
        `/api/targets/${encodeURIComponent(targetId)}/visibility?limit=1500`
      );
      state.visibility = vis;
      el.graphsEmpty.hidden = true;
      el.graphsWorkspace.hidden = false;
      el.footerTargetInfo.textContent = `ACTIVE TARGET: ${vis.descriptor.target_id} (${vis.descriptor.row_count} rows)`;
      logDescriptorDiagnostics(vis.descriptor);
      initializeTargetSelectors(vis);
      renderAllVisibilityViews();
      renderSchemaTable(vis.descriptor);
      const rowsPanel = document.getElementById("panel-rows");
      if (rowsPanel && !rowsPanel.hidden) {
        loadRawRows();
      }
    } catch (err) {
      logError(err.message);
    }
  }

  function populateSelect(selectEl, items, selectedValue) {
    clearNode(selectEl);
    for (const item of items) {
      const opt = document.createElement("option");
      opt.value = item.value;
      opt.textContent = item.label;
      if (item.value === selectedValue) {
        opt.selected = true;
      }
      selectEl.appendChild(opt);
    }
  }

  function initializeTargetSelectors(vis) {
    const desc = vis.descriptor;
    const attrs = allAttributesOf(desc);
    const measures = desc.measures;
    const groupables = getGroupableAttributes(desc);
    const temporals = getTemporalAttributes(desc);
    const catAssocs = vis.categorical_associations || [];
    const tempAssocs = vis.temporal_associations || [];

    state.logX = false;
    state.logY = false;

    // Pick best initial mode & columns from backend-ranked associations.
    if (vis.grouped_associations.length > 0) {
      const top = vis.grouped_associations[0];
      state.assocMode = "grouped";
      state.assocX = top.group_col;
      state.assocY = top.measure_col;
    } else if (vis.numeric_associations.length > 0) {
      const top = vis.numeric_associations[0];
      state.assocMode = "scatter";
      state.assocX = top.x_col;
      state.assocY = top.y_col;
    } else if (tempAssocs.length > 0) {
      const top = tempAssocs[0];
      state.assocMode = "temporal";
      state.assocX = top.time_col;
      state.assocY = top.measure_col;
    } else if (measures.length === 0 && (catAssocs.length > 0 || groupables.length >= 2)) {
      state.assocMode = "categorical";
      if (catAssocs.length > 0) {
        state.assocX = catAssocs[0].row_col;
        state.assocY = catAssocs[0].col_col;
      } else {
        state.assocX = groupables[0].column_name;
        state.assocY = groupables[1].column_name;
      }
    } else if (groupables.length > 0 && measures.length > 0) {
      state.assocMode = "grouped";
      state.assocX = groupables[0].column_name;
      state.assocY = measures[0].column_name;
    } else if (measures.length >= 2) {
      state.assocMode = "scatter";
      state.assocX = measures[0].column_name;
      state.assocY = measures[1].column_name;
    } else if (temporals.length > 0 && measures.length >= 1) {
      state.assocMode = "temporal";
      state.assocX = temporals[0].column_name;
      state.assocY = measures[0].column_name;
    } else if (measures.length === 1) {
      state.assocMode = "grouped";
      state.assocX = attrs[0] ? attrs[0].column_name : "";
      state.assocY = measures[0].column_name;
    } else {
      state.assocMode = "categorical";
      state.assocX = attrs[0] ? attrs[0].column_name : "";
      state.assocY = attrs[1] ? attrs[1].column_name : state.assocX;
    }

    state.assocShape = "";
    state.distCol = measures.length > 0 ? measures[0].column_name : attrs[0]?.column_name || "";

    syncAssocControls();
    populateSelect(
      el.distColSelect,
      attrs.map((a) => ({
        value: a.column_name,
        label: `[${a.role.toUpperCase()}] ${formatAttrLabel(a)}`,
      })),
      state.distCol
    );
  }

  function updateLogScaleControls() {
    if (!state.visibility || state.assocMode !== "scatter") {
      el.logControlsWrap.hidden = true;
      el.logXWrap.hidden = true;
      el.logYWrap.hidden = true;
      state.logX = false;
      state.logY = false;
      el.assocLogX.checked = false;
      el.assocLogY.checked = false;
      return;
    }

    const desc = state.visibility.descriptor;
    const attrMap = new Map(allAttributesOf(desc).map((a) => [a.column_name, a]));
    const xAttr = attrMap.get(state.assocX);
    const yAttr = attrMap.get(state.assocY);
    const matchNum = (state.visibility.numeric_associations || []).find(
      (n) =>
        (n.x_col === state.assocX && n.y_col === state.assocY) ||
        (n.x_col === state.assocY && n.y_col === state.assocX)
    );

    const canLogAxis = (attr, recommended) => {
      if (recommended) return true;
      if (!attr || !attr.numeric_summary) return false;
      const ns = attr.numeric_summary;
      return ns.min > 0 && ns.max / ns.min > 50;
    };

    const showLogX = matchNum
      ? matchNum.x_col === state.assocX
        ? Boolean(matchNum.x_log_recommended)
        : Boolean(matchNum.y_log_recommended)
      : canLogAxis(xAttr, false);
    const showLogY = matchNum
      ? matchNum.y_col === state.assocY
        ? Boolean(matchNum.y_log_recommended)
        : Boolean(matchNum.x_log_recommended)
      : canLogAxis(yAttr, false);

    if (!showLogX) {
      state.logX = false;
      el.assocLogX.checked = false;
    }
    if (!showLogY) {
      state.logY = false;
      el.assocLogY.checked = false;
    }
    el.logXWrap.hidden = !showLogX;
    el.logYWrap.hidden = !showLogY;
    el.logControlsWrap.hidden = !showLogX && !showLogY;
  }

  function syncAssocControls() {
    if (!state.visibility) return;
    const desc = state.visibility.descriptor;
    const attrs = allAttributesOf(desc);
    const measures = desc.measures;
    const groupables = getGroupableAttributes(desc);
    const temporals = getTemporalAttributes(desc);

    const hasTemporal = temporals.length > 0 && measures.length > 0;
    const hasCategorical = groupables.length >= 2;
    el.modeTemporalWrap.hidden = !hasTemporal;
    el.modeCategoricalWrap.hidden = !hasCategorical;

    if (state.assocMode === "temporal" && !hasTemporal) {
      state.assocMode = measures.length > 0 ? "grouped" : "categorical";
    }
    if (state.assocMode === "categorical" && !hasCategorical && measures.length > 0) {
      state.assocMode = "grouped";
    }

    el.modeGrouped.checked = state.assocMode === "grouped";
    el.modeScatter.checked = state.assocMode === "scatter";
    el.modeTemporal.checked = state.assocMode === "temporal";
    el.modeCategorical.checked = state.assocMode === "categorical";

    if (state.assocMode === "grouped") {
      el.assocXLabel.textContent = "Group Axis";
      el.assocYLabel.textContent = "Y Axis (Measure)";
      el.scatterShapeWrap.hidden = true;
      el.assocOverlayWrap.hidden = false;
      el.assocOverlayLabel.textContent = "Show Mean ± SD Bar & Whisker";
      const xOpts = (groupables.length > 0 ? groupables : attrs).map((a) => ({
        value: a.column_name,
        label: `${a.original_name} (${a.n_distinct} groups)`,
      }));
      if (!xOpts.some((o) => o.value === state.assocX) && xOpts.length > 0) {
        state.assocX = xOpts[0].value;
      }
      populateSelect(el.assocXSelect, xOpts, state.assocX);

      const yOpts = (measures.length > 0 ? measures : attrs).map((a) => ({
        value: a.column_name,
        label: formatAttrLabel(a),
      }));
      if (!yOpts.some((o) => o.value === state.assocY) && yOpts.length > 0) {
        state.assocY = yOpts.find((o) => o.value !== state.assocX)?.value || yOpts[0].value;
      }
      populateSelect(el.assocYSelect, yOpts, state.assocY);
    } else if (state.assocMode === "scatter") {
      el.assocXLabel.textContent = "X Axis (Measure)";
      el.assocYLabel.textContent = "Y Axis (Measure)";
      el.scatterShapeWrap.hidden = false;
      el.assocOverlayWrap.hidden = false;
      el.assocOverlayLabel.textContent = "Show OLS Linear Trend";
      const mOpts = (measures.length > 0 ? measures : attrs).map((a) => ({
        value: a.column_name,
        label: formatAttrLabel(a),
      }));
      if (!mOpts.some((o) => o.value === state.assocX) && mOpts.length > 0) {
        state.assocX = mOpts[0].value;
      }
      populateSelect(el.assocXSelect, mOpts, state.assocX);

      if (!mOpts.some((o) => o.value === state.assocY) && mOpts.length > 0) {
        state.assocY =
          mOpts.length > 1 && mOpts[0].value === state.assocX ? mOpts[1].value : mOpts[0].value;
      }
      populateSelect(el.assocYSelect, mOpts, state.assocY);
    } else if (state.assocMode === "temporal") {
      el.assocXLabel.textContent = "Time / Step Axis";
      el.assocYLabel.textContent = "Y Axis (Measure)";
      el.scatterShapeWrap.hidden = false;
      el.assocOverlayWrap.hidden = false;
      el.assocOverlayLabel.textContent = "Show Observation Points";
      const tOpts = temporals.map((a) => ({
        value: a.column_name,
        label: `${a.original_name} (${a.n_distinct} steps)`,
      }));
      if (!tOpts.some((o) => o.value === state.assocX) && tOpts.length > 0) {
        state.assocX = tOpts[0].value;
      }
      populateSelect(el.assocXSelect, tOpts, state.assocX);

      const mOpts = measures
        .filter((m) => m.column_name !== state.assocX)
        .map((a) => ({ value: a.column_name, label: formatAttrLabel(a) }));
      const finalY = mOpts.length > 0 ? mOpts : attrs.map((a) => ({ value: a.column_name, label: formatAttrLabel(a) }));
      if (!finalY.some((o) => o.value === state.assocY) && finalY.length > 0) {
        state.assocY = finalY[0].value;
      }
      populateSelect(el.assocYSelect, finalY, state.assocY);
    } else {
      el.assocXLabel.textContent = "Row Category";
      el.assocYLabel.textContent = "Column Category";
      el.scatterShapeWrap.hidden = true;
      el.assocOverlayWrap.hidden = true;
      const cOpts = (groupables.length > 0 ? groupables : attrs).map((a) => ({
        value: a.column_name,
        label: `${a.original_name} (${a.n_distinct} values)`,
      }));
      if (!cOpts.some((o) => o.value === state.assocX) && cOpts.length > 0) {
        state.assocX = cOpts[0].value;
      }
      if (!cOpts.some((o) => o.value === state.assocY) && cOpts.length > 0) {
        state.assocY = cOpts.find((o) => o.value !== state.assocX)?.value || cOpts[0].value;
      }
      populateSelect(el.assocXSelect, cOpts, state.assocX);
      populateSelect(el.assocYSelect, cOpts, state.assocY);
    }

    const shapeOpts = [
      { value: "", label: "None (Overall)" },
      ...groupables
        .filter((a) => a.n_distinct <= 4 && a.column_name !== state.assocX && a.column_name !== state.assocY)
        .map((a) => ({ value: a.column_name, label: `${a.original_name} (${a.n_distinct} groups)` })),
    ];
    if (!shapeOpts.some((o) => o.value === state.assocShape)) {
      state.assocShape = "";
    }
    populateSelect(el.assocShapeSelect, shapeOpts, state.assocShape);
    updateLogScaleControls();
  }

  function renderQuickAssociationChips() {
    clearNode(el.assocQuickPicks);
    if (!state.visibility) return;
    const picks = [];

    for (const g of (state.visibility.grouped_associations || []).slice(0, 3)) {
      picks.push({
        mode: "grouped",
        x: g.group_col,
        y: g.measure_col,
        label: `${g.group_label} → ${g.measure_label} (η²=${g.eta_squared.toFixed(2)})`,
      });
    }
    for (const n of (state.visibility.numeric_associations || []).slice(0, 3)) {
      const rhoVal = n.spearman_rho !== null && n.spearman_rho !== undefined ? n.spearman_rho : null;
      const statTxt =
        n.fit_available && n.r !== null
          ? rhoVal !== null && Math.abs(rhoVal) - Math.abs(n.r) > 0.08
            ? `r=${n.r.toFixed(2)}, ρ=${rhoVal.toFixed(2)}`
            : `r=${n.r.toFixed(2)}`
          : `n=${n.n_paired}`;
      picks.push({
        mode: "scatter",
        x: n.x_col,
        y: n.y_col,
        label: `${n.x_label} ↔ ${n.y_label} (${statTxt})`,
      });
    }
    for (const t of (state.visibility.temporal_associations || []).slice(0, 2)) {
      const rhoTxt =
        t.trend_rho !== null && t.trend_rho !== undefined ? `ρ=${t.trend_rho.toFixed(2)}` : `${t.n_timepoints} pts`;
      picks.push({
        mode: "temporal",
        x: t.time_col,
        y: t.measure_col,
        label: `${t.time_label} ↗ ${t.measure_label} (${rhoTxt})`,
      });
    }
    for (const c of (state.visibility.categorical_associations || []).slice(0, 2)) {
      picks.push({
        mode: "categorical",
        x: c.row_col,
        y: c.col_col,
        label: `${c.row_label} × ${c.col_label} (V=${c.cramers_v.toFixed(2)})`,
      });
    }

    if (picks.length === 0) {
      const span = document.createElement("span");
      span.className = "empty-inline";
      span.textContent = "Select any columns below to plot.";
      el.assocQuickPicks.appendChild(span);
      return;
    }

    for (const p of picks) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "assoc-chip";
      const isSelected =
        state.assocMode === p.mode && state.assocX === p.x && state.assocY === p.y;
      btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
      btn.textContent = p.label;
      btn.addEventListener("click", () => {
        state.assocMode = p.mode;
        state.assocX = p.x;
        state.assocY = p.y;
        state.logX = false;
        state.logY = false;
        syncAssocControls();
        renderAssociationGraph();
        renderQuickAssociationChips();
      });
      el.assocQuickPicks.appendChild(btn);
    }
  }

  // GRAPH A: HIGH-CONTRAST MONOCHROME SVG PAIRWISE ASSOCIATION GRAPH
  function computeTicks(minVal, maxVal, count = 5) {
    if (minVal === maxVal) {
      const delta = minVal === 0 ? 1 : Math.abs(minVal) * 0.2;
      return {
        min: minVal - delta,
        max: maxVal + delta,
        ticks: [minVal - delta, minVal, maxVal + delta],
      };
    }
    const pad = (maxVal - minVal) * 0.08;
    const lo = minVal - pad;
    const hi = maxVal + pad;
    const step = (hi - lo) / (count - 1);
    const ticks = Array.from({ length: count }, (_, i) => lo + i * step);
    return { min: lo, max: hi, ticks };
  }

  function appendShapeMarker(svg, kind, cx, cy, r, labelText, onInspect) {
    let shape;
    if (kind === "square-hollow") {
      shape = svgEl("rect", {
        x: cx - r,
        y: cy - r,
        width: r * 2,
        height: r * 2,
        fill: "var(--surface)",
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      });
    } else if (kind === "triangle-hollow") {
      const h = r * 1.15;
      const pts = `${cx},${cy - h} ${cx - h},${cy + h} ${cx + h},${cy + h}`;
      shape = svgEl("polygon", {
        points: pts,
        fill: "var(--surface)",
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      });
    } else if (kind === "diamond-hollow") {
      const d = r * 1.25;
      const pts = `${cx},${cy - d} ${cx + d},${cy} ${cx},${cy + d} ${cx - d},${cy}`;
      shape = svgEl("polygon", {
        points: pts,
        fill: "var(--surface)",
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      });
    } else {
      shape = svgEl("circle", {
        cx,
        cy,
        r,
        fill: "var(--ink)",
        stroke: "var(--surface)",
        "stroke-width": "1.25",
      });
    }
    shape.setAttribute("tabindex", "0");
    shape.setAttribute("role", "img");
    shape.setAttribute("aria-label", labelText);
    if (typeof onInspect === "function") {
      shape.addEventListener("mouseenter", onInspect);
      shape.addEventListener("focus", onInspect);
    }
    svg.appendChild(shape);
  }

  function renderAssociationGraph() {
    clearNode(el.assocSvgHost);
    clearNode(el.assocSummaryTable);
    if (!state.visibility) return;

    const desc = state.visibility.descriptor;
    const rows = state.visibility.rows;
    const attrMap = new Map(allAttributesOf(desc).map((a) => [a.column_name, a]));
    const xAttr = attrMap.get(state.assocX);
    const yAttr = attrMap.get(state.assocY);
    const sampleNote = state.visibility.rows_sampled
      ? ` · plotting ${state.visibility.returned_rows} strided of ${desc.row_count} rows`
      : ` · ${desc.row_count} rows`;
    el.assocTargetBadge.textContent = `${desc.title}${sampleNote}`;

    if (!xAttr || !yAttr) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = "This target needs at least one plottable attribute pair.";
      el.assocSvgHost.appendChild(p);
      return;
    }

    if (state.assocMode === "scatter") {
      renderScatterSvg(rows, xAttr, yAttr, attrMap);
    } else if (state.assocMode === "temporal") {
      renderTemporalTrendSvg(rows, xAttr, yAttr, attrMap);
    } else if (state.assocMode === "categorical") {
      renderCategoricalBreakdownSvg(rows, xAttr, yAttr);
    } else {
      renderGroupedStripSvg(rows, xAttr, yAttr);
    }
  }

  function renderScatterSvg(rows, xAttr, yAttr, attrMap) {
    const W = 760;
    const H = 390;
    const m = { top: 28, right: 32, bottom: 58, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const useLogX = state.logX;
    const useLogY = state.logY;
    const shapeAttr = state.assocShape ? attrMap.get(state.assocShape) : null;
    const shapeOrder = [];
    const points = [];
    let excludedNull = 0;
    let excludedNonPos = 0;

    for (const row of rows) {
      const vx = row[xAttr.column_name];
      const vy = row[yAttr.column_name];
      if (typeof vx !== "number" || typeof vy !== "number" || !Number.isFinite(vx) || !Number.isFinite(vy)) {
        excludedNull += 1;
        continue;
      }
      if ((useLogX && vx <= 0) || (useLogY && vy <= 0)) {
        excludedNonPos += 1;
        continue;
      }
      let shapeKey = "all";
      if (shapeAttr && row[shapeAttr.column_name] !== null && row[shapeAttr.column_name] !== undefined) {
        shapeKey = String(row[shapeAttr.column_name]);
        if (!shapeOrder.includes(shapeKey)) shapeOrder.push(shapeKey);
      }
      points.push({
        rawX: vx,
        rawY: vy,
        x: useLogX ? Math.log10(vx) : vx,
        y: useLogY ? Math.log10(vy) : vy,
        shapeKey,
        sourceRow: row._lb_source_row ?? "?",
      });
    }

    if (points.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No paired finite observations for ${xAttr.original_name} vs ${yAttr.original_name}.`;
      el.assocSvgHost.appendChild(p);
      el.assocFigcaption.textContent = "";
      return;
    }

    const xs = points.map((pt) => pt.x);
    const ys = points.map((pt) => pt.y);
    const xScale = computeTicks(Math.min(...xs), Math.max(...xs), 5);
    const yScale = computeTicks(Math.min(...ys), Math.max(...ys), 5);
    const sx = (v) => m.left + ((v - xScale.min) / (xScale.max - xScale.min)) * plotW;
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;

    const svg = svgEl("svg", {
      viewBox: `0 0 ${W} ${H}`,
      role: "img",
      "aria-labelledby": "assoc-svg-title",
    });
    svg.appendChild(
      svgEl(
        "title",
        { id: "assoc-svg-title" },
        `Scatter plot of ${formatAttrLabel(yAttr)} versus ${formatAttrLabel(xAttr)} (${points.length} plotted points)`
      )
    );

    // L-shaped axes only.
    svg.appendChild(
      svgEl("line", {
        x1: m.left,
        y1: m.top,
        x2: m.left,
        y2: m.top + plotH,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      })
    );
    svg.appendChild(
      svgEl("line", {
        x1: m.left,
        y1: m.top + plotH,
        x2: m.left + plotW,
        y2: m.top + plotH,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      })
    );

    for (const tv of xScale.ticks) {
      const px = sx(tv);
      svg.appendChild(
        svgEl("line", {
          x1: px,
          y1: m.top + plotH,
          x2: px,
          y2: m.top + plotH + 6,
          stroke: "var(--ink)",
          "stroke-width": "1.5",
        })
      );
      svg.appendChild(
        svgEl(
          "text",
          {
            x: px,
            y: m.top + plotH + 22,
            "text-anchor": "middle",
            "font-size": "11",
            fill: "var(--ink)",
          },
          useLogX ? fmtNum(10 ** tv) : fmtNum(tv)
        )
      );
    }

    for (const tv of yScale.ticks) {
      const py = sy(tv);
      svg.appendChild(
        svgEl("line", {
          x1: m.left - 6,
          y1: py,
          x2: m.left,
          y2: py,
          stroke: "var(--ink)",
          "stroke-width": "1.5",
        })
      );
      svg.appendChild(
        svgEl(
          "text",
          {
            x: m.left - 11,
            y: py + 4,
            "text-anchor": "end",
            "font-size": "11",
            fill: "var(--ink)",
          },
          useLogY ? fmtNum(10 ** tv) : fmtNum(tv)
        )
      );
    }

    const xAxisTitle = useLogX ? `log10(${formatAttrLabel(xAttr)})` : formatAttrLabel(xAttr);
    const yAxisTitle = useLogY ? `log10(${formatAttrLabel(yAttr)})` : formatAttrLabel(yAttr);

    svg.appendChild(
      svgEl(
        "text",
        {
          x: m.left + plotW / 2,
          y: H - 12,
          "text-anchor": "middle",
          "font-size": "12",
          "font-weight": "700",
          fill: "var(--ink)",
        },
        xAxisTitle
      )
    );
    svg.appendChild(
      svgEl(
        "text",
        {
          x: 18,
          y: m.top + plotH / 2,
          "text-anchor": "middle",
          "font-size": "12",
          "font-weight": "700",
          fill: "var(--ink)",
          transform: `rotate(-90 18 ${m.top + plotH / 2})`,
        },
        yAxisTitle
      )
    );

    // Prefer exact full-dataset backend stats when in linear mode; compute in transformed space when log-scaled.
    const serverMatch =
      !useLogX && !useLogY
        ? (state.visibility.numeric_associations || []).find(
            (n) =>
              (n.x_col === xAttr.column_name && n.y_col === yAttr.column_name) ||
              (n.x_col === yAttr.column_name && n.y_col === xAttr.column_name)
          )
        : null;

    const meanX = xs.reduce((a, b) => a + b, 0) / xs.length;
    const meanY = ys.reduce((a, b) => a + b, 0) / ys.length;
    let varX = 0;
    let varY = 0;
    let covXY = 0;
    for (let i = 0; i < xs.length; i += 1) {
      const dx = xs[i] - meanX;
      const dy = ys[i] - meanY;
      varX += dx * dx;
      varY += dy * dy;
      covXY += dx * dy;
    }

    const localFitOk = points.length >= 3 && varX > 0 && varY > 0;
    const localSlope = localFitOk ? covXY / varX : null;
    const localIntercept = localFitOk ? meanY - localSlope * meanX : null;
    const localR = localFitOk ? covXY / Math.sqrt(varX * varY) : null;
    const localRho = localFitOk ? computeSpearmanRho(xs, ys) : null;

    const directMatch =
      serverMatch &&
      serverMatch.x_col === xAttr.column_name &&
      serverMatch.y_col === yAttr.column_name;

    const fitOk = serverMatch ? serverMatch.fit_available : localFitOk;
    const pearsonR = serverMatch ? serverMatch.r : localR;
    const spearmanRho = serverMatch ? serverMatch.spearman_rho : localRho;
    const slope = directMatch ? serverMatch.slope : localSlope;
    const intercept = directMatch ? serverMatch.intercept : localIntercept;
    const nPairedDisplay = serverMatch ? serverMatch.n_paired : points.length;
    const nExcludedDisplay = serverMatch ? serverMatch.n_excluded_null : excludedNull;

    if (fitOk && state.showOverlay && slope !== null && intercept !== null) {
      const x1 = Math.min(...xs);
      const x2 = Math.max(...xs);
      svg.appendChild(
        svgEl("line", {
          x1: sx(x1),
          y1: sy(slope * x1 + intercept),
          x2: sx(x2),
          y2: sy(slope * x2 + intercept),
          stroke: "var(--ink)",
          "stroke-width": "1.75",
          "stroke-dasharray": "6 4",
        })
      );
    }

    // Cap focusable marker DOM nodes when plotting dense datasets so SVG stays snappy.
    const maxPlotMarkers = 600;
    const stride = points.length > maxPlotMarkers ? points.length / maxPlotMarkers : 1;
    const markerRadius = points.length > 250 ? 3.2 : 4.5;
    for (let idx = 0; idx < points.length; idx += stride) {
      const pt = points[Math.floor(idx)];
      const shapeIdx = shapeAttr
        ? Math.max(0, shapeOrder.indexOf(pt.shapeKey)) % SHAPE_KINDS.length
        : 0;
      const shapeKind = SHAPE_KINDS[shapeIdx];
      const info = `Row ${pt.sourceRow}: ${xAttr.original_name}=${fmtNum(pt.rawX)}, ${yAttr.original_name}=${fmtNum(pt.rawY)}${shapeAttr ? ` (${shapeAttr.original_name}=${pt.shapeKey})` : ""}`;
      appendShapeMarker(svg, shapeKind, sx(pt.x), sy(pt.y), markerRadius, info);
    }

    if (shapeAttr && shapeOrder.length > 0) {
      const legendText = shapeOrder
        .slice(0, 4)
        .map((k, idx) => `${SHAPE_GLYPHS[idx]} ${k}`)
        .join("   ");
      svg.appendChild(
        svgEl(
          "text",
          {
            x: m.left + plotW,
            y: 16,
            "text-anchor": "end",
            "font-size": "11",
            "font-weight": "700",
            fill: "var(--ink)",
          },
          legendText
        )
      );
    }

    el.assocSvgHost.appendChild(svg);

    const logNote = excludedNonPos > 0 ? ` · ${excludedNonPos} <=0 excluded for log` : "";
    const rhoStr =
      spearmanRho !== null && spearmanRho !== undefined ? ` · Spearman ρ=${spearmanRho.toFixed(3)}` : "";
    const statsSummary = fitOk
      ? `n=${nPairedDisplay} paired (${nExcludedDisplay} NULL excluded${logNote}) · Pearson r=${pearsonR.toFixed(3)}${rhoStr} · OLS slope=${fmtNum(slope)}`
      : `n=${nPairedDisplay} paired (${nExcludedDisplay} NULL excluded${logNote}) · Linear fit withheld (constant axis or n < 3)`;
    el.assocFigcaption.textContent = statsSummary;

    const tablePairs = [
      ["X Attribute", xAxisTitle],
      ["Y Attribute", yAxisTitle],
      ["Paired Valid Points (n)", String(nPairedDisplay)],
      ["Excluded Missing / NULL", String(nExcludedDisplay)],
      ["Pearson r", fitOk && pearsonR !== null ? pearsonR.toFixed(4) : "Withheld"],
      ["Spearman ρ", fitOk && spearmanRho !== null ? spearmanRho.toFixed(4) : "Withheld"],
      ["OLS Slope", fitOk && slope !== null ? fmtNum(slope) : "Withheld"],
      ["OLS Intercept", fitOk && intercept !== null ? fmtNum(intercept) : "Withheld"],
    ];
    if (excludedNonPos > 0) {
      tablePairs.push(["Excluded <= 0 (Log Scale)", String(excludedNonPos)]);
    }
    renderKeyValueSummaryTable(el.assocSummaryTable, tablePairs);
  }

  function renderGroupedStripSvg(rows, groupAttr, measureAttr) {
    const W = 760;
    const H = 390;
    const m = { top: 28, right: 32, bottom: 68, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const serverMatch = (state.visibility.grouped_associations || []).find(
      (g) => g.group_col === groupAttr.column_name && g.measure_col === measureAttr.column_name
    );

    const sampleBuckets = new Map();
    let sampleExcluded = 0;
    const sampleVals = [];

    for (const row of rows) {
      const gRaw = row[groupAttr.column_name];
      const yRaw = row[measureAttr.column_name];
      if (gRaw === null || gRaw === undefined || typeof yRaw !== "number" || !Number.isFinite(yRaw)) {
        sampleExcluded += 1;
        continue;
      }
      const gKey = String(gRaw);
      if (!sampleBuckets.has(gKey)) sampleBuckets.set(gKey, []);
      sampleBuckets.get(gKey).push({ val: yRaw, sourceRow: row._lb_source_row ?? "?" });
      sampleVals.push(yRaw);
    }

    let summaryRows = [];
    let totalGroups = 0;
    let groupsTruncated = false;
    let nValidTotal = sampleVals.length;
    let nExcludedTotal = sampleExcluded;
    let etaSquared = null;

    if (serverMatch && serverMatch.groups && serverMatch.groups.length > 0) {
      summaryRows = serverMatch.groups.map((g) => ({
        group: g.group,
        n: g.n,
        mean: g.mean,
        sd: g.sd,
        median: g.median,
        min: g.min,
        max: g.max,
      }));
      totalGroups = serverMatch.total_groups || summaryRows.length;
      groupsTruncated = Boolean(serverMatch.groups_truncated);
      nValidTotal = serverMatch.n_valid;
      nExcludedTotal = serverMatch.n_excluded_null;
      etaSquared = serverMatch.eta_squared;
    } else {
      const entries = Array.from(sampleBuckets.entries());
      totalGroups = entries.length;
      groupsTruncated = totalGroups > MAX_GROUPS_SHOWN;
      const ordered = groupsTruncated
        ? entries
            .sort((a, b) => b[1].length - a[1].length || naturalCompare(a[0], b[0]))
            .slice(0, MAX_GROUPS_SHOWN)
        : entries.sort((a, b) => naturalCompare(a[0], b[0]));

      summaryRows = ordered.map(([gName, list]) => {
        const vals = list.map((e) => e.val);
        const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
        const sd =
          vals.length >= 2
            ? Math.sqrt(vals.reduce((acc, v) => acc + (v - mean) ** 2, 0) / (vals.length - 1))
            : 0;
        const sorted = [...vals].sort((a, b) => a - b);
        const mid = Math.floor(sorted.length / 2);
        const median = sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
        return {
          group: gName,
          n: vals.length,
          mean,
          sd,
          median,
          min: sorted[0],
          max: sorted[sorted.length - 1],
        };
      });
    }

    if (summaryRows.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No valid numeric values for ${measureAttr.original_name} grouped by ${groupAttr.original_name}.`;
      el.assocSvgHost.appendChild(p);
      el.assocFigcaption.textContent = "";
      return;
    }

    const minY = Math.min(...summaryRows.map((r) => r.min));
    const maxY = Math.max(...summaryRows.map((r) => r.max));
    const yScale = computeTicks(minY, maxY, 5);
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;
    const laneW = plotW / summaryRows.length;

    const svg = svgEl("svg", {
      viewBox: `0 0 ${W} ${H}`,
      role: "img",
      "aria-labelledby": "assoc-svg-title",
    });
    svg.appendChild(
      svgEl(
        "title",
        { id: "assoc-svg-title" },
        `Grouped distribution of ${formatAttrLabel(measureAttr)} across ${groupAttr.original_name} (${nValidTotal} observations)`
      )
    );

    svg.appendChild(
      svgEl("line", {
        x1: m.left,
        y1: m.top,
        x2: m.left,
        y2: m.top + plotH,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      })
    );
    svg.appendChild(
      svgEl("line", {
        x1: m.left,
        y1: m.top + plotH,
        x2: m.left + plotW,
        y2: m.top + plotH,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      })
    );

    for (const tv of yScale.ticks) {
      const py = sy(tv);
      svg.appendChild(
        svgEl("line", {
          x1: m.left - 6,
          y1: py,
          x2: m.left,
          y2: py,
          stroke: "var(--ink)",
          "stroke-width": "1.5",
        })
      );
      svg.appendChild(
        svgEl(
          "text",
          {
            x: m.left - 11,
            y: py + 4,
            "text-anchor": "end",
            "font-size": "11",
            fill: "var(--ink)",
          },
          fmtNum(tv)
        )
      );
    }

    svg.appendChild(
      svgEl(
        "text",
        {
          x: 18,
          y: m.top + plotH / 2,
          "text-anchor": "middle",
          "font-size": "12",
          "font-weight": "700",
          fill: "var(--ink)",
          transform: `rotate(-90 18 ${m.top + plotH / 2})`,
        },
        formatAttrLabel(measureAttr)
      )
    );
    svg.appendChild(
      svgEl(
        "text",
        {
          x: m.left + plotW / 2,
          y: H - 10,
          "text-anchor": "middle",
          "font-size": "12",
          "font-weight": "700",
          fill: "var(--ink)",
        },
        groupAttr.original_name
      )
    );

    if (groupsTruncated) {
      svg.appendChild(
        svgEl(
          "text",
          {
            x: m.left + plotW,
            y: 16,
            "text-anchor": "end",
            "font-size": "11",
            "font-weight": "700",
            fill: "var(--ink)",
          },
          `Showing top ${summaryRows.length} of ${totalGroups} groups`
        )
      );
    }

    const jitterWidth = Math.min(24, laneW * 0.28);
    const pointCenterShift = state.showOverlay ? -Math.min(12, laneW * 0.14) : 0;
    const summaryCenterShift = Math.min(14, laneW * 0.16);
    const maxLabelLen = summaryRows.length >= 8 ? 9 : 14;

    summaryRows.forEach((rowSummary, gIdx) => {
      const gName = rowSummary.group;
      const laneCenter = m.left + laneW * (gIdx + 0.5);

      svg.appendChild(
        svgEl("line", {
          x1: laneCenter,
          y1: m.top + plotH,
          x2: laneCenter,
          y2: m.top + plotH + 6,
          stroke: "var(--ink)",
          "stroke-width": "1.5",
        })
      );
      const shortName =
        gName.length > maxLabelLen ? `${gName.slice(0, maxLabelLen - 1)}…` : gName;
      svg.appendChild(
        svgEl(
          "text",
          {
            x: laneCenter,
            y: m.top + plotH + 22,
            "text-anchor": "middle",
            "font-size": "10.5",
            "font-weight": "700",
            fill: "var(--ink)",
          },
          shortName
        )
      );
      svg.appendChild(
        svgEl(
          "text",
          {
            x: laneCenter,
            y: m.top + plotH + 36,
            "text-anchor": "middle",
            "font-size": "10",
            fill: "var(--ink-muted)",
          },
          `n=${rowSummary.n}`
        )
      );

      // Deterministic smooth quasirandom spread (golden-ratio sequence) capped per group.
      const entries = sampleBuckets.get(gName) || [];
      const stride = entries.length > MAX_POINTS_PER_GROUP ? entries.length / MAX_POINTS_PER_GROUP : 1;
      let plottedIdx = 0;
      for (let i = 0; i < entries.length; i += stride) {
        const entry = entries[Math.floor(i)];
        const frac = entries.length === 1 ? 0 : (((plottedIdx * 0.6180339887) % 1) - 0.5) * 2;
        plottedIdx += 1;
        const px = laneCenter + pointCenterShift + frac * (jitterWidth / 2);
        const py = sy(entry.val);
        const info = `${groupAttr.original_name}=${gName} · Row ${entry.sourceRow}: ${formatAttrLabel(measureAttr)}=${fmtNum(entry.val)}`;
        appendShapeMarker(svg, "circle-solid", px, py, 3.4, info);
      }

      if (state.showOverlay) {
        const sxPos = laneCenter + summaryCenterShift;
        const yMean = sy(rowSummary.mean);
        const yHi = sy(Math.min(yScale.max, rowSummary.mean + rowSummary.sd));
        const yLo = sy(Math.max(yScale.min, rowSummary.mean - rowSummary.sd));

        if (rowSummary.sd > 0) {
          svg.appendChild(
            svgEl("line", {
              x1: sxPos,
              y1: yHi,
              x2: sxPos,
              y2: yLo,
              stroke: "var(--ink)",
              "stroke-width": "2",
            })
          );
          svg.appendChild(
            svgEl("line", {
              x1: sxPos - 5,
              y1: yHi,
              x2: sxPos + 5,
              y2: yHi,
              stroke: "var(--ink)",
              "stroke-width": "2",
            })
          );
          svg.appendChild(
            svgEl("line", {
              x1: sxPos - 5,
              y1: yLo,
              x2: sxPos + 5,
              y2: yLo,
              stroke: "var(--ink)",
              "stroke-width": "2",
            })
          );
        }
        svg.appendChild(
          svgEl("line", {
            x1: sxPos - 9,
            y1: yMean,
            x2: sxPos + 9,
            y2: yMean,
            stroke: "var(--ink)",
            "stroke-width": "3.2",
          })
        );
      }
    });

    el.assocSvgHost.appendChild(svg);

    const groupScope = groupsTruncated
      ? `Showing top ${summaryRows.length} of ${totalGroups} groups by count`
      : `${summaryRows.length} groups`;
    const etaNote = etaSquared !== null ? ` · η²=${etaSquared.toFixed(3)}` : "";
    el.assocFigcaption.textContent = `${nValidTotal} valid observations (${nExcludedTotal} NULL excluded) · ${groupScope}${etaNote}. Points (●) offset beside Mean ± 1 SD.`;

    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const h of ["Group", "n", "Mean", "Sample SD", "Median", "Min", "Max"]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = h;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const r of summaryRows) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = r.group;
      tr.appendChild(th);
      const cells = [
        ["n", String(r.n)],
        ["Mean", fmtNum(r.mean)],
        ["Sample SD", fmtNum(r.sd)],
        ["Median", fmtNum(r.median)],
        ["Min", fmtNum(r.min)],
        ["Max", fmtNum(r.max)],
      ];
      for (const [label, val] of cells) {
        const td = document.createElement("td");
        td.dataset.label = label;
        td.textContent = val;
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    el.assocSummaryTable.appendChild(thead);
    el.assocSummaryTable.appendChild(tbody);
  }

  // TEMPORAL / TREND SVG MODE
  function parseTemporalKey(raw, logicalType) {
    if (raw === null || raw === undefined) return null;
    if (logicalType === "integer" || logicalType === "float" || typeof raw === "number") {
      const num = Number(raw);
      if (!Number.isFinite(num)) return null;
      return { x: num, label: Number.isInteger(num) ? String(num) : fmtNum(num) };
    }
    const text = String(raw).trim();
    if (!text) return null;
    const ms = Date.parse(text);
    if (Number.isNaN(ms)) return null;
    return { x: ms / 1000, label: text };
  }

  function renderTemporalTrendSvg(rows, timeAttr, measureAttr, attrMap) {
    const W = 760;
    const H = 390;
    const m = { top: 28, right: 32, bottom: 64, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const groupAttr = state.assocShape ? attrMap.get(state.assocShape) : null;
    const serverMatch =
      !groupAttr
        ? (state.visibility.temporal_associations || []).find(
            (t) => t.time_col === timeAttr.column_name && t.measure_col === measureAttr.column_name
          )
        : null;

    // Build series: either 1 overall series (from full-dataset serverMatch) or up to 4 stratified series.
    const seriesList = [];
    let allX = [];
    let allY = [];
    let nValid = 0;
    let nExcluded = 0;
    let trendRho = serverMatch ? serverMatch.trend_rho : null;

    if (serverMatch && serverMatch.points && serverMatch.points.length >= 2) {
      seriesList.push({
        name: "Overall Mean",
        points: serverMatch.points,
      });
      nValid = serverMatch.n_valid;
      nExcluded = serverMatch.n_excluded_null;
      for (const p of serverMatch.points) {
        allX.push(p.x);
        allY.push(p.mean);
      }
    } else {
      const bySeries = new Map();
      const flatX = [];
      const flatY = [];
      for (const row of rows) {
        const pt = parseTemporalKey(row[timeAttr.column_name], timeAttr.logical_type);
        const yRaw = row[measureAttr.column_name];
        if (!pt || typeof yRaw !== "number" || !Number.isFinite(yRaw)) {
          nExcluded += 1;
          continue;
        }
        const sKey =
          groupAttr && row[groupAttr.column_name] !== null && row[groupAttr.column_name] !== undefined
            ? String(row[groupAttr.column_name])
            : "Overall Mean";
        if (!bySeries.has(sKey)) bySeries.set(sKey, new Map());
        const tMap = bySeries.get(sKey);
        if (!tMap.has(pt.x)) tMap.set(pt.x, { label: pt.label, vals: [] });
        tMap.get(pt.x).vals.push(yRaw);
        flatX.push(pt.x);
        flatY.push(yRaw);
        nValid += 1;
      }

      trendRho = computeSpearmanRho(flatX, flatY);
      const sortedSeriesNames = Array.from(bySeries.keys()).sort(naturalCompare).slice(0, 4);
      for (const sName of sortedSeriesNames) {
        const tMap = bySeries.get(sName);
        const pts = Array.from(tMap.entries())
          .sort((a, b) => a[0] - b[0])
          .map(([xNum, info]) => {
            const mean = info.vals.reduce((a, b) => a + b, 0) / info.vals.length;
            const sd =
              info.vals.length >= 2
                ? Math.sqrt(
                    info.vals.reduce((acc, v) => acc + (v - mean) ** 2, 0) / (info.vals.length - 1)
                  )
                : 0;
            return { x: xNum, x_label: info.label, n: info.vals.length, mean, sd };
          });
        if (pts.length >= 2) {
          seriesList.push({ name: sName, points: pts });
          for (const p of pts) {
            allX.push(p.x);
            allY.push(p.mean);
          }
        }
      }
    }

    if (seriesList.length === 0 || allX.length < 2) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `Need at least 2 ordered timepoints for ${timeAttr.original_name} vs ${measureAttr.original_name}.`;
      el.assocSvgHost.appendChild(p);
      el.assocFigcaption.textContent = "";
      return;
    }

    // Collect observation points if overlay checked (for overall mode).
    const obsPoints = [];
    if (state.showOverlay && !groupAttr) {
      for (const row of rows) {
        const pt = parseTemporalKey(row[timeAttr.column_name], timeAttr.logical_type);
        const yRaw = row[measureAttr.column_name];
        if (!pt || typeof yRaw !== "number" || !Number.isFinite(yRaw)) continue;
        obsPoints.push({ x: pt.x, label: pt.label, y: yRaw, sourceRow: row._lb_source_row ?? "?" });
        allY.push(yRaw);
      }
    }

    const minX = Math.min(...allX);
    const maxX = Math.max(...allX);
    const yScale = computeTicks(Math.min(...allY), Math.max(...allY), 5);
    const sx = (v) =>
      maxX === minX ? m.left + plotW / 2 : m.left + ((v - minX) / (maxX - minX)) * plotW;
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;

    const svg = svgEl("svg", {
      viewBox: `0 0 ${W} ${H}`,
      role: "img",
      "aria-labelledby": "assoc-svg-title",
    });
    svg.appendChild(
      svgEl(
        "title",
        { id: "assoc-svg-title" },
        `Temporal trend of ${formatAttrLabel(measureAttr)} over ${timeAttr.original_name}`
      )
    );

    // Axes.
    svg.appendChild(
      svgEl("line", {
        x1: m.left,
        y1: m.top,
        x2: m.left,
        y2: m.top + plotH,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      })
    );
    svg.appendChild(
      svgEl("line", {
        x1: m.left,
        y1: m.top + plotH,
        x2: m.left + plotW,
        y2: m.top + plotH,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      })
    );

    // X ticks sampled cleanly from unique ordered timepoints.
    const uniqueXMap = new Map();
    for (const s of seriesList) {
      for (const p of s.points) {
        if (!uniqueXMap.has(p.x)) uniqueXMap.set(p.x, p.x_label);
      }
    }
    const orderedTicks = Array.from(uniqueXMap.entries()).sort((a, b) => a[0] - b[0]);
    const maxXTicks = 6;
    const tickStride =
      orderedTicks.length > maxXTicks ? (orderedTicks.length - 1) / (maxXTicks - 1) : 1;
    const pickedTickIdx = new Set();
    for (let k = 0; k < Math.min(orderedTicks.length, maxXTicks); k += 1) {
      pickedTickIdx.add(Math.round(k * tickStride));
    }
    for (const idx of pickedTickIdx) {
      const [xv, xl] = orderedTicks[idx];
      const px = sx(xv);
      svg.appendChild(
        svgEl("line", {
          x1: px,
          y1: m.top + plotH,
          x2: px,
          y2: m.top + plotH + 6,
          stroke: "var(--ink)",
          "stroke-width": "1.5",
        })
      );
      const shortLbl = xl.length > 10 ? xl.slice(0, 10) : xl;
      svg.appendChild(
        svgEl(
          "text",
          {
            x: px,
            y: m.top + plotH + 22,
            "text-anchor": "middle",
            "font-size": "10.5",
            fill: "var(--ink)",
          },
          shortLbl
        )
      );
    }

    for (const tv of yScale.ticks) {
      const py = sy(tv);
      svg.appendChild(
        svgEl("line", {
          x1: m.left - 6,
          y1: py,
          x2: m.left,
          y2: py,
          stroke: "var(--ink)",
          "stroke-width": "1.5",
        })
      );
      svg.appendChild(
        svgEl(
          "text",
          {
            x: m.left - 11,
            y: py + 4,
            "text-anchor": "end",
            "font-size": "11",
            fill: "var(--ink)",
          },
          fmtNum(tv)
        )
      );
    }

    svg.appendChild(
      svgEl(
        "text",
        {
          x: m.left + plotW / 2,
          y: H - 12,
          "text-anchor": "middle",
          "font-size": "12",
          "font-weight": "700",
          fill: "var(--ink)",
        },
        timeAttr.original_name
      )
    );
    svg.appendChild(
      svgEl(
        "text",
        {
          x: 18,
          y: m.top + plotH / 2,
          "text-anchor": "middle",
          "font-size": "12",
          "font-weight": "700",
          fill: "var(--ink)",
          transform: `rotate(-90 18 ${m.top + plotH / 2})`,
        },
        formatAttrLabel(measureAttr)
      )
    );

    // Optional individual background observations (small hollow dots).
    if (obsPoints.length > 0) {
      const stride = obsPoints.length > 400 ? obsPoints.length / 400 : 1;
      for (let i = 0; i < obsPoints.length; i += stride) {
        const pt = obsPoints[Math.floor(i)];
        svg.appendChild(
          svgEl("circle", {
            cx: sx(pt.x),
            cy: sy(pt.y),
            r: 2.3,
            fill: "var(--surface)",
            stroke: "var(--border-subtle)",
            "stroke-width": "1",
          })
        );
      }
    }

    // Draw trend lines + mean markers for each series.
    seriesList.forEach((s, sIdx) => {
      const polylinePts = s.points.map((p) => `${sx(p.x)},${sy(p.mean)}`).join(" ");
      const dash = LINE_DASHES[sIdx % LINE_DASHES.length];
      svg.appendChild(
        svgEl("polyline", {
          points: polylinePts,
          fill: "none",
          stroke: "var(--ink)",
          "stroke-width": "2.25",
          "stroke-dasharray": dash || null,
        })
      );
      const shapeKind = SHAPE_KINDS[sIdx % SHAPE_KINDS.length];
      for (const p of s.points) {
        const info = `${s.name} · ${timeAttr.original_name}=${p.x_label}: mean=${fmtNum(p.mean)} ± ${fmtNum(p.sd)} (n=${p.n})`;
        appendShapeMarker(svg, shapeKind, sx(p.x), sy(p.mean), 4.5, info);
      }
    });

    if (seriesList.length > 1) {
      const legendText = seriesList
        .map((s, idx) => `${SHAPE_GLYPHS[idx % SHAPE_GLYPHS.length]} ${s.name}`)
        .join("   ");
      svg.appendChild(
        svgEl(
          "text",
          {
            x: m.left + plotW,
            y: 16,
            "text-anchor": "end",
            "font-size": "11",
            "font-weight": "700",
            fill: "var(--ink)",
          },
          legendText
        )
      );
    }

    el.assocSvgHost.appendChild(svg);

    const rhoNote =
      trendRho !== null && trendRho !== undefined ? ` · Spearman trend ρ=${trendRho.toFixed(3)}` : "";
    el.assocFigcaption.textContent = `${nValid} valid observations across ${orderedTicks.length} ordered timepoints (${nExcluded} NULL excluded)${rhoNote}.`;

    // Accessible timepoint summary table.
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    const headers =
      seriesList.length > 1
        ? ["Series", timeAttr.original_name, "n", "Mean", "Sample SD"]
        : [timeAttr.original_name, "n", "Mean", "Sample SD"];
    for (const h of headers) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = h;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const s of seriesList) {
      for (const p of s.points) {
        const tr = document.createElement("tr");
        const firstLabel = seriesList.length > 1 ? s.name : p.x_label;
        const th = document.createElement("th");
        th.scope = "row";
        th.textContent = firstLabel;
        tr.appendChild(th);
        const cells =
          seriesList.length > 1
            ? [
                [timeAttr.original_name, p.x_label],
                ["n", String(p.n)],
                ["Mean", fmtNum(p.mean)],
                ["Sample SD", fmtNum(p.sd)],
              ]
            : [
                ["n", String(p.n)],
                ["Mean", fmtNum(p.mean)],
                ["Sample SD", fmtNum(p.sd)],
              ];
        for (const [lbl, val] of cells) {
          const td = document.createElement("td");
          td.dataset.label = lbl;
          td.textContent = val;
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
      }
    }
    el.assocSummaryTable.appendChild(thead);
    el.assocSummaryTable.appendChild(tbody);
  }

  // CATEGORICAL x CATEGORICAL BREAKDOWN SVG MODE (Pure Monochrome Hatch Patterns)
  function renderCategoricalBreakdownSvg(rows, rowAttr, colAttr) {
    const serverMatch = (state.visibility.categorical_associations || []).find(
      (c) => c.row_col === rowAttr.column_name && c.col_col === colAttr.column_name
    );

    let colKeys = [];
    let matrix = [];
    let nValid = 0;
    let nExcluded = 0;
    let cramersV = null;
    let rowsTrunc = false;
    let colsTrunc = false;
    let totalRowGroups = 0;
    let totalColGroups = 0;

    if (serverMatch) {
      colKeys = serverMatch.col_keys;
      matrix = serverMatch.matrix;
      nValid = serverMatch.n_valid;
      nExcluded = serverMatch.n_excluded_null;
      cramersV = serverMatch.cramers_v;
      rowsTrunc = serverMatch.rows_truncated;
      colsTrunc = serverMatch.cols_truncated;
      totalRowGroups = serverMatch.total_row_groups;
      totalColGroups = serverMatch.total_col_groups;
    } else {
      const pairCounts = new Map();
      const rowTotals = new Map();
      const colTotals = new Map();
      for (const row of rows) {
        const va = row[rowAttr.column_name];
        const vb = row[colAttr.column_name];
        if (va === null || va === undefined || vb === null || vb === undefined) {
          nExcluded += 1;
          continue;
        }
        const sa = String(va);
        const sb = String(vb);
        nValid += 1;
        const pk = `${sa}\u0000${sb}`;
        pairCounts.set(pk, (pairCounts.get(pk) || 0) + 1);
        rowTotals.set(sa, (rowTotals.get(sa) || 0) + 1);
        colTotals.set(sb, (colTotals.get(sb) || 0) + 1);
      }
      totalRowGroups = rowTotals.size;
      totalColGroups = colTotals.size;
      const topRows = Array.from(rowTotals.entries())
        .sort((a, b) => b[1] - a[1] || naturalCompare(a[0], b[0]))
        .slice(0, 8);
      colKeys = Array.from(colTotals.entries())
        .sort((a, b) => b[1] - a[1] || naturalCompare(a[0], b[0]))
        .slice(0, 6)
        .map(([k]) => k);
      rowsTrunc = totalRowGroups > topRows.length;
      colsTrunc = totalColGroups > colKeys.length;
      matrix = topRows.map(([rk, tot]) => {
        const counts = {};
        for (const ck of colKeys) {
          counts[ck] = pairCounts.get(`${rk}\u0000${ck}`) || 0;
        }
        return { row: rk, total: tot, counts };
      });
    }

    if (matrix.length === 0 || colKeys.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No paired categorical observations for ${rowAttr.original_name} × ${colAttr.original_name}.`;
      el.assocSvgHost.appendChild(p);
      el.assocFigcaption.textContent = "";
      return;
    }

    const W = 760;
    const rowH = 38;
    const topPad = 42;
    const labelW = 150;
    const rightPad = 86;
    const plotW = W - labelW - rightPad;
    const H = Math.max(180, topPad + matrix.length * rowH + 28);

    const svg = svgEl("svg", {
      viewBox: `0 0 ${W} ${H}`,
      role: "img",
      "aria-labelledby": "assoc-svg-title",
    });
    svg.appendChild(
      svgEl(
        "title",
        { id: "assoc-svg-title" },
        `Categorical breakdown of ${rowAttr.original_name} by ${colAttr.original_name}`
      )
    );

    // Pure monochrome SVG fill patterns for stacked segments.
    const defs = svgEl("defs");
    const pDiag = svgEl("pattern", {
      id: "pat-diag",
      width: 8,
      height: 8,
      patternUnits: "userSpaceOnUse",
    });
    pDiag.appendChild(svgEl("rect", { width: 8, height: 8, fill: "var(--surface)" }));
    pDiag.appendChild(
      svgEl("path", { d: "M-2,2 l4,-4 M0,8 l8,-8 M6,10 l4,-4", stroke: "var(--ink)", "stroke-width": 1.6 })
    );
    defs.appendChild(pDiag);

    const pDots = svgEl("pattern", {
      id: "pat-dots",
      width: 6,
      height: 6,
      patternUnits: "userSpaceOnUse",
    });
    pDots.appendChild(svgEl("rect", { width: 6, height: 6, fill: "var(--surface)" }));
    pDots.appendChild(svgEl("circle", { cx: 3, cy: 3, r: 1.4, fill: "var(--ink)" }));
    defs.appendChild(pDots);

    const pCross = svgEl("pattern", {
      id: "pat-cross",
      width: 8,
      height: 8,
      patternUnits: "userSpaceOnUse",
    });
    pCross.appendChild(svgEl("rect", { width: 8, height: 8, fill: "var(--surface)" }));
    pCross.appendChild(
      svgEl("path", { d: "M0,4 L8,4 M4,0 L4,8", stroke: "var(--ink)", "stroke-width": 1.3 })
    );
    defs.appendChild(pCross);

    const pHoriz = svgEl("pattern", {
      id: "pat-horiz",
      width: 6,
      height: 6,
      patternUnits: "userSpaceOnUse",
    });
    pHoriz.appendChild(svgEl("rect", { width: 6, height: 6, fill: "var(--surface)" }));
    pHoriz.appendChild(svgEl("line", { x1: 0, y1: 3, x2: 6, y2: 3, stroke: "var(--ink)", "stroke-width": 1.6 }));
    defs.appendChild(pHoriz);
    svg.appendChild(defs);

    const fills = [
      "var(--ink)",
      "url(#pat-diag)",
      "var(--surface)",
      "url(#pat-dots)",
      "url(#pat-cross)",
      "url(#pat-horiz)",
    ];

    // Legend bar across top.
    let legX = labelW;
    colKeys.forEach((ck, idx) => {
      const fill = fills[idx % fills.length];
      svg.appendChild(
        svgEl("rect", {
          x: legX,
          y: 12,
          width: 12,
          height: 12,
          fill,
          stroke: "var(--ink)",
          "stroke-width": "1.25",
        })
      );
      const shortCk = ck.length > 11 ? `${ck.slice(0, 10)}…` : ck;
      svg.appendChild(
        svgEl(
          "text",
          {
            x: legX + 16,
            y: 22,
            "font-size": "10.5",
            "font-weight": "700",
            fill: "var(--ink)",
          },
          shortCk
        )
      );
      legX += Math.max(82, shortCk.length * 7 + 28);
    });

    const maxRowTotal = Math.max(...matrix.map((r) => r.total), 1);
    matrix.forEach((rowObj, rIdx) => {
      const y = topPad + rIdx * rowH;
      const shortR = rowObj.row.length > 18 ? `${rowObj.row.slice(0, 17)}…` : rowObj.row;
      svg.appendChild(
        svgEl(
          "text",
          {
            x: labelW - 10,
            y: y + 16,
            "text-anchor": "end",
            "font-size": "11",
            "font-weight": "700",
            fill: "var(--ink)",
          },
          shortR
        )
      );

      let cursorX = labelW;
      const totalBarW = (rowObj.total / maxRowTotal) * plotW;
      colKeys.forEach((ck, cIdx) => {
        const cnt = rowObj.counts[ck] || 0;
        if (cnt <= 0) return;
        const segW = Math.max(2, (cnt / rowObj.total) * totalBarW);
        const rect = svgEl("rect", {
          x: cursorX,
          y: y + 2,
          width: segW,
          height: 20,
          fill: fills[cIdx % fills.length],
          stroke: "var(--ink)",
          "stroke-width": "1.25",
        });
        const pct = Math.round((cnt / rowObj.total) * 100);
        const info = `${rowAttr.original_name}=${rowObj.row}, ${colAttr.original_name}=${ck}: ${cnt} (${pct}% of row)`;
        rect.setAttribute("tabindex", "0");
        rect.setAttribute("role", "img");
        rect.setAttribute("aria-label", info);
        svg.appendChild(rect);
        cursorX += segW;
      });

      svg.appendChild(
        svgEl(
          "text",
          {
            x: cursorX + 8,
            y: y + 16,
            "font-size": "10.5",
            "font-weight": "700",
            fill: "var(--ink)",
          },
          `n=${rowObj.total}`
        )
      );
    });

    el.assocSvgHost.appendChild(svg);

    const vNote = cramersV !== null ? ` · Cramér's V=${cramersV.toFixed(3)}` : "";
    const truncNote =
      rowsTrunc || colsTrunc
        ? ` · Showing top ${matrix.length}/${totalRowGroups} rows × ${colKeys.length}/${totalColGroups} cols`
        : "";
    el.assocFigcaption.textContent = `${nValid} paired observations (${nExcluded} NULL excluded)${vNote}${truncNote}.`;

    // Contingency table alternative.
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const h of [rowAttr.original_name, ...colKeys, "Row Total"]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = h;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const rowObj of matrix) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = rowObj.row;
      tr.appendChild(th);
      for (const ck of colKeys) {
        const td = document.createElement("td");
        td.dataset.label = ck;
        td.textContent = String(rowObj.counts[ck] || 0);
        tr.appendChild(td);
      }
      const tdTot = document.createElement("td");
      tdTot.dataset.label = "Row Total";
      tdTot.textContent = String(rowObj.total);
      tr.appendChild(tdTot);
      tbody.appendChild(tr);
    }
    el.assocSummaryTable.appendChild(thead);
    el.assocSummaryTable.appendChild(tbody);
  }

  function renderKeyValueSummaryTable(tableEl, pairs) {
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const label of ["Metric", "Value"]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = label;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const [k, v] of pairs) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = k;
      const td = document.createElement("td");
      td.dataset.label = "Value";
      td.textContent = v;
      tr.appendChild(th);
      tr.appendChild(td);
      tbody.appendChild(tr);
    }
    tableEl.appendChild(thead);
    tableEl.appendChild(tbody);
  }

  // GRAPH B: ATTRIBUTE DISTRIBUTION & ZERO/NULL INTEGRITY
  function renderDistributionCard() {
    clearNode(el.distSvgHost);
    if (!state.visibility) return;

    const desc = state.visibility.descriptor;
    const rows = state.visibility.rows;
    const attrs = allAttributesOf(desc);
    const attr = attrs.find((a) => a.column_name === state.distCol) || attrs[0];
    if (!attr) return;

    el.distRoleBadge.textContent = `[${attr.role.toUpperCase()}] ${attr.sqlite_type} / ${attr.logical_type}`;
    el.kpiTotal.textContent = String(attr.n_total);
    el.kpiValid.textContent = String(attr.n_non_null);
    el.kpiZero.textContent = String(attr.n_zero);
    el.kpiNull.textContent = String(attr.n_null);

    const serverHist = (state.visibility.histograms || {})[attr.column_name];
    const summary = attr.numeric_summary || attr.censored_numeric_summary || null;

    if (serverHist && serverHist.bins && serverHist.bins.length > 0) {
      renderServerHistogramSvg(attr, serverHist, summary);
    } else if (summary) {
      renderNumericHistogramFallbackSvg(attr, rows, summary);
    } else {
      renderCategoryBarsSvg(attr);
    }
  }

  function renderServerHistogramSvg(attr, hist, summaryObj) {
    const W = 540;
    const H = 260;
    const m = { top: 26, right: 20, bottom: 54, left: 48 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const svg = svgEl("svg", {
      viewBox: `0 0 ${W} ${H}`,
      role: "img",
      "aria-labelledby": "dist-svg-title",
    });
    svg.appendChild(
      svgEl("title", { id: "dist-svg-title" }, `Histogram of ${formatAttrLabel(attr)}`)
    );

    const bins = hist.bins;
    const maxCount = Math.max(...bins.map((b) => b.count), 1);

    // Crisp L-axis spines.
    svg.appendChild(
      svgEl("line", {
        x1: m.left,
        y1: m.top,
        x2: m.left,
        y2: m.top + plotH,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      })
    );
    svg.appendChild(
      svgEl("line", {
        x1: m.left,
        y1: m.top + plotH,
        x2: m.left + plotW,
        y2: m.top + plotH,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
      })
    );

    const stepW = plotW / bins.length;
    const gap = Math.min(8, stepW * 0.2);
    const barW = Math.max(8, stepW - gap);

    bins.forEach((bin, i) => {
      const bh = (bin.count / maxCount) * plotH;
      const bx = m.left + i * stepW + gap / 2;
      const by = m.top + plotH - bh;
      svg.appendChild(
        svgEl("rect", {
          x: bx,
          y: by,
          width: barW,
          height: bh,
          fill: "var(--ink)",
          stroke: "var(--ink)",
          "stroke-width": "1",
        })
      );
      if (bin.count > 0) {
        svg.appendChild(
          svgEl(
            "text",
            {
              x: bx + barW / 2,
              y: Math.max(13, by - 5),
              "text-anchor": "middle",
              "font-size": "10",
              "font-weight": "700",
              fill: "var(--ink)",
            },
            String(bin.count)
          )
        );
      }
    });

    const ns = summaryObj || hist;
    const minV = hist.min;
    const maxV = hist.max;
    const medV = ns.median;

    // Honest true-scaled median marker along the X axis (not pinned to visual midpoint).
    const medRatio = maxV > minV ? Math.max(0, Math.min(1, (medV - minV) / (maxV - minV))) : 0.5;
    const medX = m.left + medRatio * plotW;
    svg.appendChild(
      svgEl("line", {
        x1: medX,
        y1: m.top,
        x2: medX,
        y2: m.top + plotH + 6,
        stroke: "var(--ink)",
        "stroke-width": "1.75",
        "stroke-dasharray": "4 3",
      })
    );

    svg.appendChild(
      svgEl(
        "text",
        {
          x: m.left,
          y: m.top + plotH + 20,
          "text-anchor": "start",
          "font-size": "10",
          fill: "var(--ink)",
        },
        `min ${fmtNum(minV)}`
      )
    );
    svg.appendChild(
      svgEl(
        "text",
        {
          x: m.left + plotW,
          y: m.top + plotH + 20,
          "text-anchor": "end",
          "font-size": "10",
          fill: "var(--ink)",
        },
        `max ${fmtNum(maxV)}`
      )
    );

    // Position median label at its true scaled X coordinate (clamped inside bounds).
    const medLabelX = Math.max(m.left + 44, Math.min(m.left + plotW - 44, medX));
    svg.appendChild(
      svgEl(
        "text",
        {
          x: medLabelX,
          y: m.top + plotH + 34,
          "text-anchor": "middle",
          "font-size": "10",
          "font-weight": "700",
          fill: "var(--ink)",
        },
        `med ${fmtNum(medV)}`
      )
    );

    svg.appendChild(
      svgEl(
        "text",
        {
          x: m.left + plotW / 2,
          y: H - 6,
          "text-anchor": "middle",
          "font-size": "11",
          "font-weight": "700",
          fill: "var(--ink)",
        },
        formatAttrLabel(attr)
      )
    );

    el.distSvgHost.appendChild(svg);

    const nCensored = attr.n_censored || hist.n_censored || 0;
    const censoredNote =
      hist.is_censored || nCensored > 0
        ? ` · Censored non-numeric tokens: ${nCensored} (raw TEXT preserved)`
        : "";
    el.distFigcaption.textContent = `Mean=${fmtNum(ns.mean)}, SD=${fmtNum(ns.stddev)}, Median=${fmtNum(medV)}, IQR=[${fmtNum(ns.p25)}, ${fmtNum(ns.p75)}]${censoredNote}`;
  }

  function renderNumericHistogramFallbackSvg(attr, rows, ns) {
    const vals = [];
    for (const r of rows) {
      const v = r[attr.column_name];
      if (typeof v === "number" && Number.isFinite(v)) vals.push(v);
    }
    if (vals.length === 0) {
      renderCategoryBarsSvg(attr);
      return;
    }
    const minV = Math.min(...vals);
    const maxV = Math.max(...vals);
    const nBins = minV === maxV ? 1 : Math.min(10, Math.max(4, Math.ceil(Math.sqrt(vals.length))));
    const counts = new Array(nBins).fill(0);
    const span = maxV - minV || 1;
    for (const v of vals) {
      const idx = minV === maxV ? 0 : Math.min(nBins - 1, Math.floor(((v - minV) / span) * nBins));
      counts[idx] += 1;
    }
    const bins = counts.map((count, i) => ({
      start: minV + (i / nBins) * span,
      end: minV + ((i + 1) / nBins) * span,
      count,
    }));
    renderServerHistogramSvg(
      attr,
      {
        min: minV,
        max: maxV,
        median: ns.median,
        mean: ns.mean,
        stddev: ns.stddev,
        p25: ns.p25,
        p75: ns.p75,
        n_censored: attr.n_censored || 0,
        is_censored: Boolean(attr.censored_numeric_summary && !attr.numeric_summary),
        bins,
      },
      ns
    );
  }

  function renderCategoryBarsSvg(attr) {
    const items = (attr.top_values || []).slice(0, 8);
    const W = 540;
    const rowH = 28;
    const H = Math.max(120, 36 + items.length * rowH);
    const labelW = 140;
    const rightPad = 76;
    const plotW = W - labelW - rightPad;

    const svg = svgEl("svg", {
      viewBox: `0 0 ${W} ${H}`,
      role: "img",
      "aria-labelledby": "dist-svg-title",
    });
    svg.appendChild(
      svgEl("title", { id: "dist-svg-title" }, `Top value frequencies for ${attr.original_name}`)
    );

    if (items.length === 0) {
      el.distSvgHost.appendChild(svg);
      el.distFigcaption.textContent = "All values are NULL.";
      return;
    }

    const maxCnt = Math.max(...items.map((i) => i.count), 1);
    items.forEach((item, idx) => {
      const y = 18 + idx * rowH;
      const bw = Math.max(2, (item.count / maxCnt) * plotW);
      const label = item.value.length > 18 ? `${item.value.slice(0, 17)}…` : item.value;
      svg.appendChild(
        svgEl(
          "text",
          {
            x: labelW - 10,
            y: y + 14,
            "text-anchor": "end",
            "font-size": "11",
            fill: "var(--ink)",
          },
          label
        )
      );
      svg.appendChild(
        svgEl("rect", {
          x: labelW,
          y: y + 2,
          width: bw,
          height: 16,
          fill: "var(--ink)",
        })
      );
      svg.appendChild(
        svgEl(
          "text",
          {
            x: labelW + bw + 8,
            y: y + 14,
            "text-anchor": "start",
            "font-size": "10",
            "font-weight": "700",
            fill: "var(--ink)",
          },
          `${item.count} (${Math.round(item.ratio * 100)}%)`
        )
      );
    });

    el.distSvgHost.appendChild(svg);
    el.distFigcaption.textContent = `Showing top ${items.length} of ${attr.n_distinct} distinct non-null values.`;
  }

  // GRAPH C: COMPLETENESS & CROSS-FILE ASSOCIATIONS
  function renderCompletenessCard() {
    clearNode(el.completenessList);
    if (!state.visibility) return;

    const desc = state.visibility.descriptor;
    const attrs = allAttributesOf(desc);
    el.covSourcesBadge.textContent = `SOURCES: ${desc.source_dataset_ids.join(", ")}`;

    for (const attr of attrs) {
      const row = document.createElement("div");
      row.className = "comp-row";

      const meta = document.createElement("div");
      meta.className = "comp-meta";
      const pct = attr.n_total > 0 ? Math.round((attr.n_non_null / attr.n_total) * 100) : 0;
      const warnFlag = attr.coercion_warnings.length > 0 ? " [!]" : "";
      const leftSpan = document.createElement("span");
      leftSpan.textContent = `[${attr.role.slice(0, 4).toUpperCase()}] ${formatAttrLabel(attr)}${warnFlag}`;
      const rightSpan = document.createElement("span");
      rightSpan.textContent = `${pct}% (${attr.n_non_null}/${attr.n_total})`;
      meta.appendChild(leftSpan);
      meta.appendChild(rightSpan);

      const track = document.createElement("div");
      track.className = "comp-bar-track";
      const fill = document.createElement("div");
      fill.className = "comp-bar-fill";
      fill.style.inlineSize = `${pct}%`;
      track.appendChild(fill);

      row.appendChild(meta);
      row.appendChild(track);

      const covEntry = desc.attribute_coverage && desc.attribute_coverage[attr.column_name];
      if (covEntry && Object.keys(covEntry).length > 1) {
        const sub = document.createElement("div");
        sub.className = "comp-ds-breakdown";
        sub.textContent = Object.entries(covEntry)
          .map(([dsId, ratio]) => `${dsId}: ${Math.round(ratio * 100)}%`)
          .join(" | ");
        row.appendChild(sub);
      }

      el.completenessList.appendChild(row);
    }
  }

  function renderCrossFileAssociations() {
    clearNode(el.crossFileList);
    const ws = state.workspace;
    if (!ws || (ws.alignment_suggestions.length === 0 && ws.link_suggestions.length === 0)) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = "Upload 2+ datasets to detect shared concepts and join keys.";
      el.crossFileList.appendChild(p);
      return;
    }

    for (const s of ws.link_suggestions.slice(0, 4)) {
      const box = document.createElement("div");
      box.className = "cross-item";
      const head = document.createElement("div");
      head.className = "cross-item-head";
      const left = document.createElement("span");
      left.textContent = `[LINK ${s.estimated_cardinality}] ${s.left_id}.${s.left_key} ↔ ${s.right_id}.${s.right_key}`;
      const right = document.createElement("span");
      right.textContent = `overlap ${Math.round(s.normalized_overlap_ratio * 100)}%`;
      head.appendChild(left);
      head.appendChild(right);
      box.appendChild(head);
      el.crossFileList.appendChild(box);
    }

    for (const s of ws.alignment_suggestions.slice(0, 4)) {
      const box = document.createElement("div");
      box.className = "cross-item";
      const head = document.createElement("div");
      head.className = "cross-item-head";
      const left = document.createElement("span");
      left.textContent = `[ALIGN] ${s.left_dataset_id}.${s.left_attribute} + ${s.right_dataset_id}.${s.right_attribute}`;
      const right = document.createElement("span");
      right.textContent = s.unit_compatible
        ? `[UNIT OK · ${Math.round(s.similarity_score * 100)}%]`
        : "[UNIT CONFLICT]";
      head.appendChild(left);
      head.appendChild(right);
      box.appendChild(head);
      el.crossFileList.appendChild(box);
    }
  }

  function renderAllVisibilityViews() {
    renderQuickAssociationChips();
    renderAssociationGraph();
    renderDistributionCard();
    renderCompletenessCard();
  }

  // PANEL 2: ATTRIBUTE SCHEMA TABLE
  function renderSchemaTable(descriptor) {
    clearNode(el.schemaTbody);
    el.schemaTargetMeta.textContent = `${descriptor.title} · ${descriptor.kind} · ${descriptor.row_count} rows`;

    for (const attr of allAttributesOf(descriptor)) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = attr.is_candidate_key ? `${attr.original_name} [KEY]` : attr.original_name;
      tr.appendChild(th);

      let summary = "";
      if (attr.numeric_summary) {
        const ns = attr.numeric_summary;
        summary = `mean ${fmtNum(ns.mean)} ± ${fmtNum(ns.stddev)} | med ${fmtNum(ns.median)} [${fmtNum(ns.min)}..${fmtNum(ns.max)}]`;
      } else if (attr.censored_numeric_summary) {
        const ns = attr.censored_numeric_summary;
        summary = `finite mean ${fmtNum(ns.mean)} | med ${fmtNum(ns.median)} (${attr.n_censored || 0} censored)`;
      } else if (attr.top_values && attr.top_values.length > 0) {
        summary = attr.top_values
          .slice(0, 3)
          .map((tv) => `${tv.value} (${tv.count})`)
          .join(", ");
      } else {
        summary = "all NULL";
      }

      const unitStr = attr.unit_hint.normalized_unit
        ? `${attr.unit_hint.normalized_unit} (${attr.unit_hint.source})`
        : "--";

      const cells = [
        ["Role", attr.role],
        ["Type", `${attr.sqlite_type} / ${attr.logical_type}`],
        ["Unit", unitStr],
        ["Valid", String(attr.n_non_null)],
        ["Zero (=0)", String(attr.n_zero)],
        ["Null", String(attr.n_null)],
        ["Distinct", String(attr.n_distinct)],
        ["Summary", summary],
      ];

      for (const [label, val] of cells) {
        const td = document.createElement("td");
        td.dataset.label = label;
        td.textContent = val;
        tr.appendChild(td);
      }
      el.schemaTbody.appendChild(tr);
    }
  }

  // PANEL 3: STREAMLINED ALIGN & LINK BUILDERS
  function targetAttributesById(targetId) {
    const ws = state.workspace;
    if (!ws) return [];
    const ds = ws.datasets.find((d) => d.dataset_id === targetId);
    if (ds) return ds.attributes;
    const view = ws.views.find((v) => v.target_id === targetId);
    if (view) return allAttributesOf(view);
    return [];
  }

  function selectedAlignDatasetIds() {
    return Array.from(el.alignDatasetsList.querySelectorAll('input[type="checkbox"]:checked')).map(
      (cb) => cb.value
    );
  }

  async function refreshAlignPlan() {
    const dsIds = selectedAlignDatasetIds();
    el.alignMismatchWrap.hidden = true;
    if (dsIds.length < 2) {
      state.alignPlan = null;
      el.alignPlanSummary.textContent = "Select at least 2 datasets to preview auto-matched columns.";
      clearNode(el.alignSuggestionsList);
      return;
    }

    try {
      const plan = await apiJson("/api/views/align/plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          dataset_ids: dsIds,
          allow_unit_mismatch: el.alignAllowMismatch.checked,
          include_unmapped_attributes: true,
        }),
      });
      state.alignPlan = plan;

      const aligned = (plan.spec && plan.spec.aligned_attributes) || [];
      const conflicts = plan.unit_conflicts || [];
      const unmappedCount = Object.values(plan.unmapped_attributes || {}).reduce(
        (acc, cols) => acc + (Array.isArray(cols) ? cols.length : 0),
        0
      );
      const conceptNames = aligned.map((a) => a.concept_name);
      const summaryParts = [];
      if (conceptNames.length > 0) {
        const preview =
          conceptNames.length <= 6
            ? conceptNames.join(", ")
            : `${conceptNames.slice(0, 6).join(", ")} (+${conceptNames.length - 6} more)`;
        summaryParts.push(`Auto-matched ${conceptNames.length} columns: ${preview}`);
      } else {
        summaryParts.push("No shared column concepts auto-matched.");
      }
      if (unmappedCount > 0) {
        summaryParts.push(`${unmappedCount} exclusive cols preserved`);
      }
      if (conflicts.length > 0) {
        const conflictSummary = conflicts
          .map((c) => {
            const unitVals = c.units ? Object.values(c.units).join(" vs ") : "";
            return unitVals ? `${c.concept_name} (${unitVals})` : c.concept_name || "unit conflict";
          })
          .join(", ");
        summaryParts.push(`Unit conflict gated: ${conflictSummary}`);
        el.alignMismatchWrap.hidden = false;
        el.alignMismatchLabel.textContent = `Allow unit mismatch on ${conflictSummary} (raw values, no conversion)`;
        logWarn(
          `Combine preview detected unit conflict(s): ${conflictSummary}`,
          `align-conflict:${dsIds.join(",")}:${conflictSummary}`
        );
      } else {
        el.alignAllowMismatch.checked = false;
      }
      el.alignPlanSummary.textContent = summaryParts.join(" · ");

      // Populate optional column override list inside collapsed <details>.
      clearNode(el.alignSuggestionsList);
      if (aligned.length === 0) {
        const p = document.createElement("p");
        p.className = "empty-inline";
        p.textContent = "No matched columns to customize.";
        el.alignSuggestionsList.appendChild(p);
      } else {
        aligned.forEach((item, idx) => {
          const row = document.createElement("div");
          row.className = "checkbox-row";
          const cb = document.createElement("input");
          cb.type = "checkbox";
          cb.id = `align-concept-${idx}`;
          cb.dataset.index = String(idx);
          cb.checked = true;
          const lbl = document.createElement("label");
          lbl.htmlFor = cb.id;
          const srcTxt = Object.entries(item.sources)
            .map(([ds, col]) => `${ds}.${col}`)
            .join(" + ");
          lbl.textContent = `${item.concept_name}: ${srcTxt}`;
          row.appendChild(cb);
          row.appendChild(lbl);
          el.alignSuggestionsList.appendChild(row);
        });
      }
    } catch (err) {
      state.alignPlan = null;
      el.alignPlanSummary.textContent = `Preview unavailable: ${err.message}`;
    }
  }

  function populateLinkOverrideDropdowns(leftId, rightId, selectedLeftKey = "", selectedRightKey = "") {
    const leftAttrs = targetAttributesById(leftId);
    const rightAttrs = targetAttributesById(rightId);
    populateSelect(
      el.linkLeftKey,
      [
        { value: "", label: "Auto-detect best key" },
        ...leftAttrs.map((a) => ({ value: a.column_name, label: `${a.original_name} (${a.role})` })),
      ],
      selectedLeftKey
    );
    populateSelect(
      el.linkRightKey,
      [
        { value: "", label: "Auto-detect best key" },
        ...rightAttrs.map((a) => ({ value: a.column_name, label: `${a.original_name} (${a.role})` })),
      ],
      selectedRightKey
    );
  }

  async function refreshLinkPlan() {
    const leftId = el.linkLeftId.value;
    const rightId = el.linkRightId.value;
    el.linkMnWrap.hidden = true;

    if (!leftId || !rightId || leftId === rightId) {
      state.linkPlan = null;
      el.linkPlanSummary.textContent = "Choose two different datasets or views to auto-detect join keys.";
      return;
    }

    const payload = {
      left_id: leftId,
      right_id: rightId,
      join_type: el.joinInner.checked ? "inner" : "left",
      allow_many_to_many: el.linkAllowMn.checked,
    };
    if (el.linkLeftKey.value && el.linkRightKey.value) {
      payload.left_keys = [el.linkLeftKey.value];
      payload.right_keys = [el.linkRightKey.value];
    }

    try {
      const plan = await apiJson("/api/views/link/plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      state.linkPlan = plan;
      const spec = plan.spec;
      const diag = plan.diagnostics;
      if (!spec || !diag) {
        el.linkPlanSummary.textContent = "No matching join key auto-detected. Open options below to select keys manually.";
        return;
      }

      const lk = spec.left_keys.length > 1 ? `(${spec.left_keys.join(", ")})` : spec.left_keys[0];
      const rk = spec.right_keys.length > 1 ? `(${spec.right_keys.join(", ")})` : spec.right_keys[0];
      const pct = Math.round(diag.left_coverage_ratio * 100);
      el.linkPlanSummary.textContent =
        plan.summary ||
        `${lk} ↔ ${rk} · ${diag.cardinality} · ${pct}% matched (${diag.left_matched_rows}/${diag.left_rows} rows)`;

      if (diag.fan_out_detected || diag.cardinality === "M:N") {
        el.linkMnWrap.hidden = false;
        el.linkMnLabel.textContent = `Allow ${diag.cardinality} row fan-out (${diag.left_rows} → ${diag.result_rows} rows)`;
        logWarn(
          `Link preview ${leftId} ↔ ${rightId} detected ${diag.cardinality} fan-out (${diag.left_rows} → ${diag.result_rows} rows).`,
          `link-mn:${leftId}:${rightId}:${lk}:${rk}`
        );
      } else {
        el.linkAllowMn.checked = false;
      }

      for (const w of diag.warnings || []) {
        logWarn(`Link ${leftId} ↔ ${rightId}: ${w}`, `link-w:${leftId}:${rightId}:${w}`);
      }
    } catch (err) {
      state.linkPlan = null;
      el.linkPlanSummary.textContent = `No automatic join key detected (${err.message}).`;
    }
  }

  function renderOrganizeBuilders() {
    const ws = state.workspace;
    if (!ws) return;

    // Alignment dataset checkboxes.
    clearNode(el.alignDatasetsList);
    if (ws.datasets.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = "Upload 2+ datasets to combine.";
      el.alignDatasetsList.appendChild(p);
      el.alignPlanSummary.textContent = "Upload 2+ datasets to auto-match shared columns.";
      el.alignMismatchWrap.hidden = true;
    } else {
      ws.datasets.forEach((ds, idx) => {
        const row = document.createElement("div");
        row.className = "checkbox-row";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.id = `align-ds-${ds.dataset_id}`;
        cb.value = ds.dataset_id;
        cb.checked = idx < 2;
        cb.addEventListener("change", () => refreshAlignPlan());
        const lbl = document.createElement("label");
        lbl.htmlFor = cb.id;
        lbl.textContent = `${ds.name} (${ds.row_count}x${ds.attributes.length})`;
        row.appendChild(cb);
        row.appendChild(lbl);
        el.alignDatasetsList.appendChild(row);
      });
    }

    // Entity Link target dropdowns.
    const allTargets = [
      ...ws.datasets.map((d) => ({ value: d.dataset_id, label: `[DS] ${d.name}` })),
      ...ws.views.map((v) => ({ value: v.target_id, label: `[VIEW] ${v.title}` })),
    ];
    const topLink = ws.link_suggestions[0];
    const defaultLeft = topLink ? topLink.left_id : allTargets[0]?.value || "";
    const defaultRight =
      topLink ? topLink.right_id : allTargets[1]?.value || allTargets[0]?.value || "";
    populateSelect(el.linkLeftId, allTargets, defaultLeft);
    populateSelect(el.linkRightId, allTargets, defaultRight);
    populateLinkOverrideDropdowns(defaultLeft, defaultRight);

    if (ws.datasets.length >= 2) {
      refreshAlignPlan();
    }
    if (allTargets.length >= 2) {
      refreshLinkPlan();
    } else {
      el.linkPlanSummary.textContent = "Upload 2+ datasets to auto-detect join keys.";
      el.linkMnWrap.hidden = true;
    }
  }

  el.alignAllowMismatch.addEventListener("change", () => refreshAlignPlan());

  el.linkLeftId.addEventListener("change", () => {
    populateLinkOverrideDropdowns(el.linkLeftId.value, el.linkRightId.value);
    refreshLinkPlan();
  });

  el.linkRightId.addEventListener("change", () => {
    populateLinkOverrideDropdowns(el.linkLeftId.value, el.linkRightId.value);
    refreshLinkPlan();
  });

  el.linkLeftKey.addEventListener("change", () => refreshLinkPlan());
  el.linkRightKey.addEventListener("change", () => refreshLinkPlan());
  el.joinLeft.addEventListener("change", () => refreshLinkPlan());
  el.joinInner.addEventListener("change", () => refreshLinkPlan());
  el.linkAllowMn.addEventListener("change", () => refreshLinkPlan());

  el.alignForm.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    const dsIds = selectedAlignDatasetIds();
    if (dsIds.length < 2) {
      logError("Select at least 2 datasets to create a combined view.");
      return;
    }

    el.btnAlignSubmit.disabled = true;
    try {
      const customTitle = el.alignTitle.value.trim();
      const allowMismatch = el.alignAllowMismatch.checked;
      const allConceptBoxes = Array.from(
        el.alignSuggestionsList.querySelectorAll('input[type="checkbox"]')
      );
      const userCustomizedCols =
        allConceptBoxes.length > 0 && allConceptBoxes.some((cb) => !cb.checked);

      let payload;
      if (userCustomizedCols && state.alignPlan && state.alignPlan.spec) {
        const checkedIdx = new Set(
          allConceptBoxes.filter((cb) => cb.checked).map((cb) => Number(cb.dataset.index))
        );
        const alignedAttrs = (state.alignPlan.spec.aligned_attributes || []).filter((_, i) =>
          checkedIdx.has(i)
        );
        payload = {
          view_id: state.alignPlan.spec.view_id,
          title: customTitle || state.alignPlan.spec.title,
          dataset_ids: dsIds,
          aligned_attributes: alignedAttrs.map((item) => ({
            ...item,
            allow_unit_mismatch: allowMismatch || Boolean(item.allow_unit_mismatch),
          })),
          include_unmapped_attributes: true,
        };
      } else {
        payload = {
          dataset_ids: dsIds,
          allow_unit_mismatch: allowMismatch,
          include_unmapped_attributes: true,
        };
        if (customTitle) payload.title = customTitle;
      }

      const data = await apiJson("/api/views/align", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      logOk(
        `Created combined view '${data.descriptor.title}' (${data.descriptor.row_count} rows).`
      );
      el.alignTitle.value = "";
      await applyWorkspaceUpdate(data.workspace, data.descriptor.target_id);
      selectTab(el.tabs[0]);
    } catch (err) {
      logError(err.message);
    } finally {
      el.btnAlignSubmit.disabled = false;
    }
  });

  el.linkForm.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    const leftId = el.linkLeftId.value;
    const rightId = el.linkRightId.value;
    if (!leftId || !rightId || leftId === rightId) {
      logError("Select two different datasets or views to create a linked view.");
      return;
    }

    el.btnLinkSubmit.disabled = true;
    try {
      const customTitle = el.linkTitle.value.trim();
      const overrideKeys = Boolean(el.linkLeftKey.value && el.linkRightKey.value);
      const payload = {
        left_id: leftId,
        right_id: rightId,
        join_type: el.joinInner.checked ? "inner" : "left",
        allow_many_to_many: el.linkAllowMn.checked,
      };
      if (customTitle) payload.title = customTitle;
      if (overrideKeys) {
        payload.left_keys = [el.linkLeftKey.value];
        payload.right_keys = [el.linkRightKey.value];
      }

      const data = await apiJson("/api/views/link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      logOk(`Created linked view '${data.descriptor.title}' (${data.descriptor.row_count} rows).`);
      el.linkTitle.value = "";
      await applyWorkspaceUpdate(data.workspace, data.descriptor.target_id);
      selectTab(el.tabs[0]);
    } catch (err) {
      logError(err.message);
    } finally {
      el.btnLinkSubmit.disabled = false;
    }
  });

  // PANEL 4: RAW PROVENANCE ROWS
  async function loadRawRows() {
    if (!state.activeTargetId) return;
    clearNode(el.rowsThead);
    clearNode(el.rowsTbody);
    try {
      const data = await apiJson(
        `/api/targets/${encodeURIComponent(state.activeTargetId)}/rows?limit=${state.rowsLimit}&offset=${state.rowsOffset}`
      );
      const start = data.rows.length > 0 ? data.offset + 1 : 0;
      const end = data.offset + data.rows.length;
      el.rowsRangeLabel.textContent = `Rows ${start}–${end} of ${data.total_rows}`;
      el.btnRowsPrev.disabled = data.offset <= 0;
      el.btnRowsNext.disabled = end >= data.total_rows;

      if (data.rows.length === 0) return;
      const cols = Object.keys(data.rows[0]);
      const hr = document.createElement("tr");
      for (const col of cols) {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = col;
        hr.appendChild(th);
      }
      el.rowsThead.appendChild(hr);

      for (const row of data.rows) {
        const tr = document.createElement("tr");
        cols.forEach((col, idx) => {
          const val = row[col];
          const cell = document.createElement(idx === 0 ? "th" : "td");
          if (idx === 0) cell.scope = "row";
          else cell.dataset.label = col;

          if (val === null || val === undefined) {
            cell.className = "null-cell";
            cell.textContent = "[NULL]";
          } else {
            cell.textContent = String(val);
          }
          tr.appendChild(cell);
        });
        el.rowsTbody.appendChild(tr);
      }
    } catch (err) {
      logError(err.message);
    }
  }

  el.btnRowsPrev.addEventListener("click", () => {
    state.rowsOffset = Math.max(0, state.rowsOffset - state.rowsLimit);
    loadRawRows();
  });

  el.btnRowsNext.addEventListener("click", () => {
    state.rowsOffset += state.rowsLimit;
    loadRawRows();
  });

  // INTERACTIVE GRAPH CONTROLS
  function setModeAndRender(mode) {
    state.assocMode = mode;
    state.logX = false;
    state.logY = false;
    syncAssocControls();
    renderAssociationGraph();
    renderQuickAssociationChips();
  }

  el.modeGrouped.addEventListener("change", () => {
    if (el.modeGrouped.checked) setModeAndRender("grouped");
  });
  el.modeScatter.addEventListener("change", () => {
    if (el.modeScatter.checked) setModeAndRender("scatter");
  });
  el.modeTemporal.addEventListener("change", () => {
    if (el.modeTemporal.checked) setModeAndRender("temporal");
  });
  el.modeCategorical.addEventListener("change", () => {
    if (el.modeCategorical.checked) setModeAndRender("categorical");
  });

  el.assocXSelect.addEventListener("change", () => {
    state.assocX = el.assocXSelect.value;
    updateLogScaleControls();
    renderAssociationGraph();
    renderQuickAssociationChips();
  });

  el.assocYSelect.addEventListener("change", () => {
    state.assocY = el.assocYSelect.value;
    updateLogScaleControls();
    renderAssociationGraph();
    renderQuickAssociationChips();
  });

  el.assocShapeSelect.addEventListener("change", () => {
    state.assocShape = el.assocShapeSelect.value;
    renderAssociationGraph();
  });

  el.assocOverlayToggle.addEventListener("change", () => {
    state.showOverlay = el.assocOverlayToggle.checked;
    renderAssociationGraph();
  });

  el.assocLogX.addEventListener("change", () => {
    state.logX = el.assocLogX.checked;
    renderAssociationGraph();
  });

  el.assocLogY.addEventListener("change", () => {
    state.logY = el.assocLogY.checked;
    renderAssociationGraph();
  });

  el.distColSelect.addEventListener("change", () => {
    state.distCol = el.distColSelect.value;
    renderDistributionCard();
  });

  el.btnJumpOrganize.addEventListener("click", () => {
    selectTab(el.tabs[2], { moveFocus: true });
  });

  // INITIAL BOOTSTRAP
  async function boot() {
    renderLogsDrawer();
    try {
      const workspace = await apiJson("/api/workspace");
      await applyWorkspaceUpdate(workspace, null);
    } catch (err) {
      logError(`Unable to connect to local LabBoard middleware: ${err.message}`);
    }
  }

  boot();
})();
