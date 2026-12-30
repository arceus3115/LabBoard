/* LabBoard Local Visibility Whiteboard Frontend
 * Zero external dependencies, safe DOM APIs only. Monochrome structural chrome plus WCAG AA primary-color
 * visual aids (--accent-*, --series-*) that are always paired with geometric markers or line styles.
 */

(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const THEME_MODES = ["dark", "light"];
  const THEME_LABELS = {
    dark: "Theme: Dark",
    light: "Theme: Whiteboard",
  };
  const SHAPE_KINDS = [
    "circle-solid",
    "square-hollow",
    "triangle-hollow",
    "diamond-hollow",
    "plus-stroke",
    "cross-stroke",
  ];
  const SHAPE_GLYPHS = ["●", "□", "△", "◇", "+", "×"];
  const SERIES_COUNT = 6;
  const LINE_DASHES = ["", "7 4", "2 3", "9 3 2 3"];
  const MAX_GROUPS_SHOWN = 10;
  const MAX_POINTS_PER_GROUP = 60;

  const TREND_MODEL_OPTIONS = [
    { value: "ols_linear", label: "OLS Linear" },
    { value: "theil_sen_robust", label: "Theil–Sen Robust" },
    { value: "polynomial_quadratic", label: "Polynomial (Quadratic)" },
    { value: "polynomial_cubic", label: "Polynomial (Cubic)" },
    { value: "lowess", label: "LOWESS Smoother" },
    { value: "log_linear", label: "Log-Linear" },
    { value: "power_law", label: "Power Law" },
    { value: "exponential", label: "Exponential" },
    { value: "four_param_logistic", label: "4PL Dose-Response" },
    { value: "none", label: "None (Scatter Only)" },
  ];
  const ERROR_MODE_OPTIONS = [
    { value: "ci95", label: "Mean ± 95% CI" },
    { value: "sd", label: "Mean ± 1 SD" },
    { value: "sem", label: "Mean ± 1 SEM" },
    { value: "violin_box", label: "Violin KDE + IQR Box" },
  ];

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
    trendModel: "ols_linear",
    errorMode: "ci95",
    showResiduals: false,
    showDensityGrid: false,
    showDerivative: false,
    showCatHeatmap: false,
    distMode: "hist",
    distCol: "",
    modelReqSeq: 0,
    modelAbortCtl: null,
    activeModelKey: "",
    activeModelData: null,
    distReqSeq: 0,
    distAbortCtl: null,
    distModelKey: "",
    distModelData: null,
    rowsOffset: 0,
    rowsLimit: 50,
    themeIdx: 0,
    isLoading: false,
    queuedFiles: [],
    crossLinkOnly: false,
    upsetSeq: 0,
    relMeasure: "",
    relAssocKey: "",
    logs: [],
    seenWarningKeys: new Set(),
    alignPlan: null,
    linkPlan: null,
    linkKeyOverrideActive: false,
    dashboardModules: [],
    maxDashboardModules: 4,
    addingDashboardModule: false,
    visibilityByTarget: new Map(),
    modelCache: new Map(),
    dashboardHydrateSeq: 0,
    dashboardNoteTimers: new Map(),
  };

  const el = {
    statDatasets: document.getElementById("stat-datasets"),
    statViews: document.getElementById("stat-views"),
    statModules: document.getElementById("stat-modules"),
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
    dashboardSlotBadge: document.getElementById("dashboard-slot-badge"),
    btnDashboardOpenGraphs: document.getElementById("btn-dashboard-open-graphs"),
    btnDashboardClear: document.getElementById("btn-dashboard-clear"),
    dashboardStatusNote: document.getElementById("dashboard-status-note"),
    dashboardEmpty: document.getElementById("dashboard-empty"),
    btnDashboardEmptyGo: document.getElementById("btn-dashboard-empty-go"),
    dashboardGrid: document.getElementById("dashboard-grid"),
    graphsEmpty: document.getElementById("graphs-empty"),
    graphsWorkspace: document.getElementById("graphs-workspace"),
    assocHeading: document.getElementById("assoc-heading"),
    btnAddAssocModule: document.getElementById("btn-add-assoc-module"),
    assocTargetBadge: document.getElementById("assoc-target-badge"),
    assocQuickPicks: document.getElementById("assoc-quick-picks"),
    modeGrouped: document.getElementById("mode-grouped"),
    modeScatter: document.getElementById("mode-scatter"),
    modeTemporalWrap: document.getElementById("mode-temporal-wrap"),
    modeTemporal: document.getElementById("mode-temporal"),
    modeCategoricalWrap: document.getElementById("mode-categorical-wrap"),
    modeCategorical: document.getElementById("mode-categorical"),
    modePcaWrap: document.getElementById("mode-pca-wrap"),
    modePca: document.getElementById("mode-pca"),
    assocXWrap: document.getElementById("assoc-x-wrap"),
    assocXLabel: document.getElementById("assoc-x-label"),
    assocXSelect: document.getElementById("assoc-x-select"),
    assocYWrap: document.getElementById("assoc-y-wrap"),
    assocYLabel: document.getElementById("assoc-y-label"),
    assocYSelect: document.getElementById("assoc-y-select"),
    scatterShapeWrap: document.getElementById("scatter-shape-wrap"),
    assocShapeSelect: document.getElementById("assoc-shape-select"),
    trendModelWrap: document.getElementById("trend-model-wrap"),
    assocTrendModel: document.getElementById("assoc-trend-model"),
    errorModeWrap: document.getElementById("error-mode-wrap"),
    assocErrorMode: document.getElementById("assoc-error-mode"),
    assocOverlayWrap: document.getElementById("assoc-overlay-wrap"),
    assocOverlayToggle: document.getElementById("assoc-overlay-toggle"),
    assocOverlayLabel: document.getElementById("assoc-overlay-label"),
    logControlsWrap: document.getElementById("log-controls-wrap"),
    logXWrap: document.getElementById("log-x-wrap"),
    assocLogX: document.getElementById("assoc-log-x"),
    logYWrap: document.getElementById("log-y-wrap"),
    assocLogY: document.getElementById("assoc-log-y"),
    assocViewSwitches: document.getElementById("assoc-view-switches"),
    btnToggleResiduals: document.getElementById("btn-toggle-residuals"),
    btnToggleDensity: document.getElementById("btn-toggle-density"),
    btnToggleDerivative: document.getElementById("btn-toggle-derivative"),
    btnToggleHeatmap: document.getElementById("btn-toggle-heatmap"),
    assocInferenceStrip: document.getElementById("assoc-inference-strip"),
    assocSvgHost: document.getElementById("assoc-svg-host"),
    assocFigcaption: document.getElementById("assoc-figcaption"),
    assocSummaryTable: document.getElementById("assoc-summary-table"),
    assocPosthocWrap: document.getElementById("assoc-posthoc-wrap"),
    assocPosthocTable: document.getElementById("assoc-posthoc-table"),
    distHeading: document.getElementById("dist-heading"),
    btnAddDistModule: document.getElementById("btn-add-dist-module"),
    distRoleBadge: document.getElementById("dist-role-badge"),
    distColSelect: document.getElementById("dist-col-select"),
    btnDistHist: document.getElementById("btn-dist-hist"),
    btnDistEcdf: document.getElementById("btn-dist-ecdf"),
    kpiTotal: document.getElementById("kpi-total"),
    kpiValid: document.getElementById("kpi-valid"),
    kpiZero: document.getElementById("kpi-zero"),
    kpiNull: document.getElementById("kpi-null"),
    distSvgHost: document.getElementById("dist-svg-host"),
    distFigcaption: document.getElementById("dist-figcaption"),
    distSummaryTable: document.getElementById("dist-summary-table"),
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
    srAnnouncer: document.getElementById("sr-announcer"),
    loadingModal: document.getElementById("loading-modal"),
    loadingTitle: document.getElementById("loading-modal-title"),
    loadingFileCounter: document.getElementById("loading-file-counter"),
    loadingStageLabel: document.getElementById("loading-stage-label"),
    loadingProgress: document.getElementById("loading-progress"),
    loadingPercent: document.getElementById("loading-percent"),
    btnLoadingCancel: document.getElementById("btn-loading-cancel"),
    upsetCard: document.getElementById("upset-card"),
    upsetMeta: document.getElementById("upset-meta"),
    upsetSvgHost: document.getElementById("upset-svg-host"),
    upsetFigcaption: document.getElementById("upset-figcaption"),
    alignPlanPreview: document.getElementById("align-plan-preview"),
    linkPlanPreview: document.getElementById("link-plan-preview"),
    relationalCard: document.getElementById("relational-card"),
    relationalMeta: document.getElementById("relational-meta"),
    relationalBody: document.getElementById("relational-body"),
    crossLinkToggle: document.getElementById("cross-link-toggle"),
    btnCrossAll: document.getElementById("btn-cross-all"),
    btnCrossOnly: document.getElementById("btn-cross-only"),
    assocCrossBadge: document.getElementById("assoc-cross-badge"),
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

  function fmtP(p) {
    if (p === null || p === undefined || Number.isNaN(p)) {
      return "--";
    }
    if (p < 0.0001) return "< 0.0001";
    return Number(p).toFixed(4);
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
    let resp;
    try {
      resp = await fetch(url, options);
    } catch (fetchErr) {
      if (fetchErr && fetchErr.name === "AbortError") {
        const cancelled = new Error("OperationCancelled: request cancelled");
        cancelled.isCancelled = true;
        throw cancelled;
      }
      throw fetchErr;
    }
    const data = await resp.json();
    if (!resp.ok) {
      const err = data && data.error ? data.error : { type: "HTTPError", message: resp.statusText };
      const wrapped = new Error(`${err.type}: ${err.message}`);
      wrapped.apiError = err;
      if (err.type === "OperationCancelled") {
        wrapped.isCancelled = true;
      }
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
    tabEl.scrollIntoView({ block: "nearest", inline: "nearest", container: "nearest" });
    if (targetPanelId === "panel-dashboard") {
      hydrateAllDashboardModules();
    }
    if (targetPanelId === "panel-rows" && state.activeTargetId) {
      loadRawRows();
    }
    if (targetPanelId === "panel-organize") {
      refreshAlignPlan();
      refreshLinkPlan();
    }
  }

  function selectTabByPanel(panelId, opts = {}) {
    const tab = el.tabs.find((t) => t.dataset.panel === panelId);
    if (tab) {
      selectTab(tab, opts);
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
    if (state.isLoading) return;
    // Clear value prior to opening the OS dialog so re-selecting the same file always fires 'change'.
    el.fileInput.value = "";
    el.fileInput.click();
  });

  el.fileInput.addEventListener("change", () => {
    if (state.isLoading) return;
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
    if (state.isLoading) return;
    if (evt.dataTransfer && evt.dataTransfer.files && evt.dataTransfer.files.length > 0) {
      uploadFiles(Array.from(evt.dataTransfer.files));
    }
  });

  // BLOCKING LOADING MODAL (native <dialog> via showModal(): top layer blocks the page, no manual focus trap)
  let activeAbortController = null;

  function announce(message) {
    // The announcer lives outside the dialog; call it after the modal closes so the page is interactive again.
    el.srAnnouncer.textContent = "";
    window.setTimeout(() => {
      el.srAnnouncer.textContent = message;
    }, 60);
  }

  function setLoadingProgress(pct, stage, counterText) {
    if (stage !== undefined && stage !== null) {
      el.loadingStageLabel.textContent = stage;
    }
    if (counterText !== undefined && counterText !== null) {
      el.loadingFileCounter.textContent = counterText;
    }
    if (pct === null || pct === undefined || Number.isNaN(pct)) {
      el.loadingProgress.removeAttribute("value");
      el.loadingPercent.textContent = "--%";
      return;
    }
    const value = Math.max(0, Math.min(100, pct));
    el.loadingProgress.value = value;
    el.loadingPercent.textContent = `${Math.round(value)}%`;
  }

  // Cancel (Escape / back gesture) must never close the modal mid-load, even where closedby="none" is unsupported.
  el.loadingModal.addEventListener("cancel", (evt) => {
    if (state.isLoading) {
      evt.preventDefault();
    }
  });

  // Repeated Escape without user activation can still close a modal in some engines; re-open while loading.
  el.loadingModal.addEventListener("close", () => {
    if (state.isLoading && !el.loadingModal.open) {
      el.loadingModal.showModal();
    }
  });

  if (el.btnLoadingCancel) {
    el.btnLoadingCancel.addEventListener("click", () => {
      if (!state.isLoading) return;
      el.btnLoadingCancel.disabled = true;
      el.btnLoadingCancel.textContent = "Cancelling…";
      setLoadingProgress(null, "Cancelling operation…");
      if (activeAbortController) {
        activeAbortController.abort();
      }
      fetch("/api/operations/cancel", { method: "POST", keepalive: true }).catch(() => {});
    });
  }

  function abortActiveOperationOnUnload() {
    if (!state.isLoading) return;
    if (activeAbortController) {
      activeAbortController.abort();
    }
    if (typeof navigator.sendBeacon === "function") {
      navigator.sendBeacon("/api/operations/cancel", "{}");
    }
  }

  window.addEventListener("pagehide", abortActiveOperationOnUnload);
  window.addEventListener("beforeunload", abortActiveOperationOnUnload);

  async function runBlockingTask({ title, counter, stage }, task) {
    if (state.isLoading) return undefined;
    state.isLoading = true;
    const abortCtl = new AbortController();
    activeAbortController = abortCtl;
    if (el.btnLoadingCancel) {
      el.btnLoadingCancel.disabled = false;
      el.btnLoadingCancel.textContent = "Cancel";
    }
    el.loadingTitle.textContent = title;
    setLoadingProgress(0, stage || "Starting…", counter || "");
    if (!el.loadingModal.open) {
      el.loadingModal.showModal();
    }
    let creepTimer = null;
    const ctl = {
      signal: abortCtl.signal,
      set: setLoadingProgress,
      stopCreep() {
        if (creepTimer !== null) {
          window.clearInterval(creepTimer);
          creepTimer = null;
        }
      },
      // Ease the bar from `from` toward (never reaching) `to` while the server works without byte feedback.
      creep(from, to, stage2) {
        ctl.stopCreep();
        let current = from;
        setLoadingProgress(current, stage2 === undefined ? null : stage2);
        creepTimer = window.setInterval(() => {
          current += (to - current) * 0.07;
          setLoadingProgress(current);
        }, 140);
      },
    };
    try {
      return await task(ctl);
    } finally {
      ctl.stopCreep();
      if (activeAbortController === abortCtl) {
        activeAbortController = null;
      }
      state.isLoading = false;
      if (el.btnLoadingCancel) {
        el.btnLoadingCancel.disabled = false;
        el.btnLoadingCancel.textContent = "Cancel";
      }
      if (el.loadingModal.open) {
        el.loadingModal.close();
      }
    }
  }

  // SEQUENTIAL UPLOAD UNITS (a <stem>.json / <stem>_sidecar.json sidecar always travels with <stem>.<ext>)
  function splitFileStem(name) {
    const base = name.replace(/\.gz$/i, "");
    const dot = base.lastIndexOf(".");
    return {
      stem: dot > 0 ? base.slice(0, dot) : base,
      ext: dot > 0 ? base.slice(dot + 1).toLowerCase() : "",
    };
  }

  function groupUploadUnits(files) {
    const parsed = files.map((file) => ({ file, ...splitFileStem(file.name) }));
    const dataStems = new Set(
      parsed.filter((p) => p.ext !== "json").map((p) => p.stem.toLowerCase())
    );
    const units = [];
    const unitByStem = new Map();
    for (const p of parsed) {
      const stemKey = p.stem.toLowerCase();
      let anchor = null;
      if (p.ext === "json") {
        const baseKey = stemKey.replace(/_sidecar$/, "");
        if (dataStems.has(baseKey)) anchor = baseKey;
      } else {
        anchor = stemKey;
      }
      if (anchor === null) {
        units.push({ files: [p.file] });
        continue;
      }
      let unit = unitByStem.get(anchor);
      if (!unit) {
        unit = { files: [] };
        unitByStem.set(anchor, unit);
        units.push(unit);
      }
      unit.files.push(p.file);
    }
    for (const unit of units) {
      unit.files.sort(
        (a, b) => Number(/\.json$/i.test(a.name)) - Number(/\.json$/i.test(b.name))
      );
      unit.label = unit.files.map((f) => f.name).join(" + ");
      unit.bytes = unit.files.reduce((acc, f) => acc + f.size, 0);
    }
    return units;
  }

  function postUploadUnit(unit, includeSuggestions, onProgress, signal = null) {
    return new Promise((resolve, reject) => {
      if (signal && signal.aborted) {
        const cancelled = new Error("OperationCancelled: upload cancelled");
        cancelled.isCancelled = true;
        reject(cancelled);
        return;
      }
      const formData = new FormData();
      for (const file of unit.files) {
        formData.append("files", file, file.name);
      }
      formData.append("all_sheets", "true");
      const xhr = new XMLHttpRequest();
      const onAbort = () => {
        xhr.abort();
      };
      const cleanupSignal = () => {
        if (signal) signal.removeEventListener("abort", onAbort);
      };
      if (signal) {
        signal.addEventListener("abort", onAbort, { once: true });
      }
      xhr.open(
        "POST",
        `/api/datasets/upload?include_suggestions=${includeSuggestions ? "true" : "false"}`
      );
      xhr.responseType = "text";
      xhr.upload.addEventListener("progress", (evt) => {
        if (evt.lengthComputable && evt.total > 0) {
          onProgress(evt.loaded / evt.total, false);
        }
      });
      xhr.upload.addEventListener("load", () => onProgress(1, true));
      xhr.addEventListener("load", () => {
        cleanupSignal();
        let data = null;
        try {
          data = JSON.parse(xhr.responseText);
        } catch (parseErr) {
          data = null;
        }
        if (xhr.status >= 200 && xhr.status < 300 && data) {
          resolve(data);
          return;
        }
        const apiErr =
          data && data.error
            ? data.error
            : { type: "HTTPError", message: xhr.statusText || `HTTP ${xhr.status}` };
        const wrapped = new Error(`${apiErr.type}: ${apiErr.message}`);
        wrapped.apiError = apiErr;
        if (apiErr.type === "OperationCancelled") {
          wrapped.isCancelled = true;
        }
        reject(wrapped);
      });
      xhr.addEventListener("error", () => {
        cleanupSignal();
        reject(new Error("NetworkError: upload request failed"));
      });
      xhr.addEventListener("abort", () => {
        cleanupSignal();
        const cancelled = new Error("OperationCancelled: upload cancelled");
        cancelled.isCancelled = true;
        reject(cancelled);
      });
      xhr.send(formData);
    });
  }

  async function uploadFiles(files) {
    const fileList = Array.from(files || []);
    if (fileList.length === 0 || state.isLoading) {
      return;
    }
    const units = groupUploadUnits(fileList);
    const totalBytes = Math.max(1, fileList.reduce((acc, f) => acc + f.size, 0));
    const selectionLabel = formatFileSelectionSummary(fileList);
    state.queuedFiles = fileList;
    el.btnChooseFiles.disabled = true;
    el.btnChooseFiles.textContent = "Loading…";
    el.fileInput.disabled = true;
    el.selectedFilesList.textContent = `Loading ${selectionLabel}…`;
    let completion = "";

    try {
      await runBlockingTask(
        {
          title: "Loading data files",
          counter: `File 1 of ${fileList.length}`,
          stage: "Preparing upload…",
        },
        async (ctl) => {
          const ingested = [];
          const metrics = [];
          const sidecars = [];
          const failures = [];
          let finalWorkspace = null;
          let doneBytes = 0;
          let filesDone = 0;

          for (let i = 0; i < units.length; i += 1) {
            const unit = units[i];
            const isFinal = i === units.length - 1;
            const firstNo = filesDone + 1;
            const lastNo = filesDone + unit.files.length;
            const counter = `File ${firstNo === lastNo ? firstNo : `${firstNo}–${lastNo}`} of ${fileList.length} · ${unit.label}`;
            ctl.set((55 * doneBytes) / totalBytes, `Uploading ${unit.label}`, counter);
            try {
              const data = await postUploadUnit(
                unit,
                isFinal,
                (frac, uploaded) => {
                  const pct = Math.min(55, (55 * (doneBytes + unit.bytes * frac)) / totalBytes);
                  if (uploaded && isFinal) {
                    ctl.creep(pct, 78, `Cataloging ${unit.label} and matching columns…`);
                  } else if (uploaded) {
                    ctl.set(pct, `Cataloging ${unit.label}…`);
                  } else {
                    ctl.set(pct, `Uploading ${unit.label}`);
                  }
                },
                ctl.signal
              );
              ingested.push(...(data.ingested || []));
              metrics.push(...(data.metrics || []));
              sidecars.push(...(data.paired_sidecars || []));
              if (isFinal) finalWorkspace = data.workspace;
            } catch (err) {
              ctl.stopCreep();
              if (err && err.isCancelled) {
                throw err;
              }
              failures.push(err);
              logError(`${unit.label}: ${err.message}`);
            }
            doneBytes += unit.bytes;
            filesDone += unit.files.length;
          }

          ctl.stopCreep();
          if (ingested.length === 0) {
            throw failures[0] || new Error("UploadError: no files were ingested");
          }
          if (!finalWorkspace) {
            ctl.creep(78, 80, "Refreshing workspace catalog…");
            finalWorkspace = await apiJson("/api/workspace", { signal: ctl.signal });
            ctl.stopCreep();
          }

          const names = ingested.map((d) => `${d.name} (${d.row_count}x${d.attributes.length})`);
          const totalMs = metrics.reduce((acc, m) => acc + m.total_ms, 0);
          const sidecarNote =
            sidecars.length > 0
              ? ` · Paired sidecars: ${sidecars.map((s) => s.sidecar_file).join(", ")}`
              : "";
          logOk(
            `Ingested ${names.join(", ")} in ${totalMs.toFixed(1)} ms across ${units.length} sequential unit(s)${sidecarNote}`
          );

          ctl.set(80, "Rendering visibility graphs…", `${ingested.length} dataset(s) cataloged`);
          ctl.creep(80, 98);
          await applyWorkspaceUpdate(finalWorkspace, ingested[0].dataset_id, ctl.signal);
          ctl.stopCreep();
          ctl.set(100, "Done");
          el.selectedFilesList.textContent = selectionLabel;
          if (state.dashboardModules.length === 0) {
            selectTabByPanel("panel-graphs");
          }
          completion =
            failures.length > 0
              ? `Loaded ${ingested.length} dataset(s); ${failures.length} file group(s) failed. See Logs & Diagnostics.`
              : `Loaded ${ingested.length} dataset(s) from ${fileList.length} file(s).`;
        }
      );
    } catch (err) {
      if (err && err.isCancelled) {
        el.selectedFilesList.textContent = "Upload cancelled";
        logWarn("Upload cancelled by user.");
        completion = "Upload cancelled.";
      } else {
        const cleanMsg = err && err.apiError ? err.apiError.message : err.message;
        el.selectedFilesList.textContent = `Upload error: ${cleanMsg}`;
        logError(err.message);
        completion = `Upload failed: ${cleanMsg}`;
      }
    } finally {
      state.queuedFiles = [];
      el.fileInput.value = "";
      el.fileInput.disabled = false;
      el.btnChooseFiles.disabled = false;
      el.btnChooseFiles.textContent = "Choose files";
    }
    if (completion) announce(completion);
  }

  el.uploadForm.addEventListener("submit", (evt) => {
    evt.preventDefault();
  });

  el.btnLoadDemo.addEventListener("click", async () => {
    if (state.isLoading) return;
    el.btnLoadDemo.disabled = true;
    let completion = "";
    try {
      await runBlockingTask(
        {
          title: "Loading demo study",
          counter: "Synthetic multi-machine demo datasets",
          stage: "Ingesting demo files…",
        },
        async (ctl) => {
          ctl.creep(0, 55);
          const data = await apiJson("/api/datasets/demo", { method: "POST", signal: ctl.signal });
          ctl.stopCreep();
          const totalMs = data.metrics.reduce((acc, m) => acc + m.total_ms, 0);
          logOk(
            `Loaded demo study (${data.ingested.length} datasets) in ${totalMs.toFixed(1)} ms.`
          );
          ctl.set(80, "Rendering visibility graphs…", `${data.ingested.length} dataset(s) cataloged`);
          ctl.creep(80, 98);
          await applyWorkspaceUpdate(data.workspace, data.ingested[0].dataset_id, ctl.signal);
          ctl.stopCreep();
          ctl.set(100, "Done");
          if (state.dashboardModules.length === 0) {
            selectTabByPanel("panel-graphs");
          }
          completion = `Loaded demo study with ${data.ingested.length} datasets.`;
        }
      );
    } catch (err) {
      if (err && err.isCancelled) {
        logWarn("Demo study load cancelled by user.");
        completion = "Demo study load cancelled.";
      } else {
        logError(err.message);
        completion = `Demo study failed: ${err.message}`;
      }
    } finally {
      el.btnLoadDemo.disabled = false;
    }
    if (completion) announce(completion);
  });

  el.btnResetWs.addEventListener("click", async () => {
    if (state.isLoading) return;
    try {
      const data = await apiJson("/api/workspace/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      });
      state.activeTargetId = null;
      state.visibility = null;
      state.activeModelKey = "";
      state.activeModelData = null;
      state.distModelKey = "";
      state.distModelData = null;
      state.alignPlan = null;
      state.linkPlan = null;
      state.dashboardModules = [];
      state.visibilityByTarget.clear();
      state.modelCache.clear();
      for (const timer of state.dashboardNoteTimers.values()) {
        window.clearTimeout(timer);
      }
      state.dashboardNoteTimers.clear();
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
    if (!ws) return;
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
      btn.addEventListener("click", () => {
        if (state.isLoading) return;
        selectTarget(item.id);
      });
      el.targetRail.appendChild(btn);
    }
  }

  async function applyWorkspaceUpdate(workspace, preferredTargetId, signal = null) {
    state.workspace = workspace;
    state.dashboardModules = Array.isArray(workspace.dashboard_modules)
      ? workspace.dashboard_modules
      : [];
    if (typeof workspace.max_dashboard_modules === "number" && workspace.max_dashboard_modules > 0) {
      state.maxDashboardModules = workspace.max_dashboard_modules;
    }

    const validIds = new Set([
      ...(workspace.datasets || []).map((d) => d.dataset_id),
      ...(workspace.views || []).map((v) => v.target_id),
    ]);
    for (const tid of Array.from(state.visibilityByTarget.keys())) {
      if (!validIds.has(tid) || tid === preferredTargetId) {
        state.visibilityByTarget.delete(tid);
      }
    }
    for (const ck of Array.from(state.modelCache.keys())) {
      let keep = true;
      if (ck.startsWith("dist::")) {
        const tid = ck.slice(6).split("::")[0];
        if (!validIds.has(tid) || tid === preferredTargetId) keep = false;
      } else {
        try {
          const parsed = JSON.parse(ck);
          if (Array.isArray(parsed) && (!validIds.has(parsed[0]) || parsed[0] === preferredTargetId)) {
            keep = false;
          }
        } catch (err) {
          keep = false;
        }
      }
      if (!keep) state.modelCache.delete(ck);
    }

    renderTelemetry();
    renderOrganizeBuilders();
    renderCrossFileAssociations();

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
      await selectTarget(nextTarget, signal);
    } else {
      el.graphsEmpty.hidden = false;
      el.graphsWorkspace.hidden = true;
      clearNode(el.schemaTbody);
      clearNode(el.rowsThead);
      clearNode(el.rowsTbody);
      el.footerTargetInfo.textContent = "LOCALHOST SESSION";
    }
    syncDashboardButtons();
    renderDashboard();
  }

  function invalidateTargetModelCache(targetId) {
    if (!targetId) return;
    for (const ck of Array.from(state.modelCache.keys())) {
      if (ck.startsWith(`dist::${targetId}::`)) {
        state.modelCache.delete(ck);
        continue;
      }
      try {
        const parsed = JSON.parse(ck);
        if (Array.isArray(parsed) && parsed[0] === targetId) {
          state.modelCache.delete(ck);
        }
      } catch (err) {
        // Ignore non-JSON keys.
      }
    }
  }

  async function selectTarget(targetId, signal = null) {
    state.activeTargetId = targetId;
    state.rowsOffset = 0;
    state.activeModelKey = "";
    state.activeModelData = null;
    state.distModelKey = "";
    state.distModelData = null;
    invalidateTargetModelCache(targetId);
    if (state.modelAbortCtl) {
      state.modelAbortCtl.abort();
      state.modelAbortCtl = null;
    }
    if (state.distAbortCtl) {
      state.distAbortCtl.abort();
      state.distAbortCtl = null;
    }
    renderTargetRail();
    try {
      const fetchOpts = signal ? { signal } : {};
      const vis = await apiJson(
        `/api/targets/${encodeURIComponent(targetId)}/visibility?limit=1500`,
        fetchOpts
      );
      normalizeVisibilityPayload(vis);
      state.visibilityByTarget.set(targetId, vis);
      state.crossLinkOnly = false;
      state.visibility = vis;
      el.graphsEmpty.hidden = true;
      el.graphsWorkspace.hidden = false;
      el.footerTargetInfo.textContent = `ACTIVE TARGET: ${vis.descriptor.target_id} (${vis.descriptor.row_count} rows)`;
      logDescriptorDiagnostics(vis.descriptor);
      initializeTargetSelectors(vis);
      renderAllVisibilityViews();
      renderSchemaTable(vis.descriptor);
      syncDashboardButtons();
      const rowsPanel = document.getElementById("panel-rows");
      if (rowsPanel && !rowsPanel.hidden) {
        loadRawRows();
      }
    } catch (err) {
      if (err && err.isCancelled) {
        throw err;
      }
      if (!state.visibility) {
        el.graphsEmpty.hidden = false;
        el.graphsWorkspace.hidden = true;
      }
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
    state.trendModel = "ols_linear";
    state.showResiduals = false;
    state.showDensityGrid = false;
    state.showDerivative = false;
    state.showCatHeatmap = false;
    state.activeModelKey = "";
    state.activeModelData = null;
    state.distModelKey = "";
    state.distModelData = null;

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

  function updateViewSwitchButtons() {
    const mode = state.assocMode;
    const model = getActiveModelIfCurrent();
    const hasDensity = Boolean(
      mode === "scatter" &&
        ((model && model.density_grid) ||
          (state.visibility && state.visibility.descriptor && state.visibility.descriptor.row_count >= 800))
    );
    const showRes = mode === "scatter";
    const showDeriv = mode === "temporal";
    const showHeat = mode === "categorical";
    if (!showRes) state.showResiduals = false;
    if (!hasDensity) state.showDensityGrid = false;
    if (!showDeriv) state.showDerivative = false;
    if (!showHeat) state.showCatHeatmap = false;

    if (el.btnToggleResiduals) {
      el.btnToggleResiduals.hidden = !showRes;
      el.btnToggleResiduals.setAttribute("aria-pressed", state.showResiduals ? "true" : "false");
    }
    if (el.btnToggleDensity) {
      el.btnToggleDensity.hidden = !hasDensity;
      el.btnToggleDensity.setAttribute("aria-pressed", state.showDensityGrid ? "true" : "false");
    }
    if (el.btnToggleDerivative) {
      el.btnToggleDerivative.hidden = !showDeriv;
      el.btnToggleDerivative.setAttribute("aria-pressed", state.showDerivative ? "true" : "false");
    }
    if (el.btnToggleHeatmap) {
      el.btnToggleHeatmap.hidden = !showHeat;
      el.btnToggleHeatmap.setAttribute("aria-pressed", state.showCatHeatmap ? "true" : "false");
    }
    if (el.assocViewSwitches) {
      el.assocViewSwitches.hidden = !(showRes || hasDensity || showDeriv || showHeat);
    }
  }

  function refreshTrendModelOptions(modelData = null) {
    if (!el.assocTrendModel) return;
    const modelsMap = (modelData && modelData.models) || null;
    const opts = TREND_MODEL_OPTIONS.map((opt) => {
      if (opt.value === "none") return opt;
      if (modelsMap) {
        const m = modelsMap[opt.value];
        if (!m || m.available === false) {
          return { value: opt.value, label: `${opt.label} (n/a)` };
        }
        const r2Txt =
          m.r_squared !== null && m.r_squared !== undefined ? ` · R²=${m.r_squared.toFixed(2)}` : "";
        return { value: opt.value, label: `${opt.label}${r2Txt}` };
      }
      return opt;
    });
    if (!opts.some((o) => o.value === state.trendModel)) {
      state.trendModel = "ols_linear";
    }
    populateSelect(el.assocTrendModel, opts, state.trendModel);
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
    const hasPca = measures.length >= 3;
    el.modeTemporalWrap.hidden = !hasTemporal;
    el.modeCategoricalWrap.hidden = !hasCategorical;
    if (el.modePcaWrap) el.modePcaWrap.hidden = !hasPca;

    if (state.assocMode === "temporal" && !hasTemporal) {
      state.assocMode = measures.length > 0 ? "grouped" : "categorical";
    }
    if (state.assocMode === "categorical" && !hasCategorical && measures.length > 0) {
      state.assocMode = "grouped";
    }
    if (state.assocMode === "pca" && !hasPca) {
      state.assocMode = measures.length > 0 ? "grouped" : "categorical";
    }

    el.modeGrouped.checked = state.assocMode === "grouped";
    el.modeScatter.checked = state.assocMode === "scatter";
    el.modeTemporal.checked = state.assocMode === "temporal";
    el.modeCategorical.checked = state.assocMode === "categorical";
    if (el.modePca) el.modePca.checked = state.assocMode === "pca";

    if (el.assocXWrap) el.assocXWrap.hidden = state.assocMode === "pca";
    if (el.assocYWrap) el.assocYWrap.hidden = state.assocMode === "pca";
    if (el.trendModelWrap) el.trendModelWrap.hidden = state.assocMode !== "scatter";
    if (el.errorModeWrap) el.errorModeWrap.hidden = state.assocMode !== "grouped";

    if (state.assocMode === "grouped") {
      el.assocXLabel.textContent = "Group Axis";
      el.assocYLabel.textContent = "Y Axis (Measure)";
      el.scatterShapeWrap.hidden = true;
      el.assocOverlayWrap.hidden = false;
      el.assocOverlayLabel.textContent = "Show Uncertainty / Shape Overlay";
      if (el.assocErrorMode) {
        populateSelect(el.assocErrorMode, ERROR_MODE_OPTIONS, state.errorMode);
      }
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
      el.assocOverlayLabel.textContent = "Show Trend Model & 95% CI";
      refreshTrendModelOptions(getActiveModelIfCurrent());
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
      el.assocOverlayLabel.textContent = "Show Mean ± 95% CI Band";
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
    } else if (state.assocMode === "pca") {
      el.scatterShapeWrap.hidden = false;
      el.assocOverlayWrap.hidden = false;
      el.assocOverlayLabel.textContent = "Show Attribute Loading Vectors";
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
        .filter(
          (a) =>
            a.n_distinct <= 6 &&
            (state.assocMode === "pca" || (a.column_name !== state.assocX && a.column_name !== state.assocY))
        )
        .map((a) => ({ value: a.column_name, label: `${a.original_name} (${a.n_distinct} groups)` })),
    ];
    if (!shapeOpts.some((o) => o.value === state.assocShape)) {
      state.assocShape = "";
    }
    populateSelect(el.assocShapeSelect, shapeOpts, state.assocShape);
    updateLogScaleControls();
    updateViewSwitchButtons();
  }

  function updateCrossLinkToggle() {
    const isLink = Boolean(
      state.visibility && state.visibility.descriptor && state.visibility.descriptor.kind === "entity_link"
    );
    el.crossLinkToggle.hidden = !isLink;
    el.btnCrossAll.setAttribute("aria-pressed", state.crossLinkOnly ? "false" : "true");
    el.btnCrossOnly.setAttribute("aria-pressed", state.crossLinkOnly ? "true" : "false");
  }

  function updateCrossLinkBadge() {
    const vis = state.visibility;
    let isCross = false;
    if (vis) {
      if (state.assocMode === "grouped") {
        isCross = (vis.grouped_associations || []).some(
          (g) => g.group_col === state.assocX && g.measure_col === state.assocY && g.is_cross_link
        );
      } else if (state.assocMode === "scatter") {
        isCross = (vis.numeric_associations || []).some(
          (n) =>
            n.is_cross_link &&
            ((n.x_col === state.assocX && n.y_col === state.assocY) ||
              (n.x_col === state.assocY && n.y_col === state.assocX))
        );
      }
    }
    el.assocCrossBadge.hidden = !isCross;
  }

  function renderQuickAssociationChips() {
    clearNode(el.assocQuickPicks);
    updateCrossLinkToggle();
    if (!state.visibility) return;
    const picks = [];
    const onlyCross = state.crossLinkOnly;
    const limit = onlyCross ? 6 : 3;
    const keep = (item) => !onlyCross || Boolean(item.is_cross_link);

    for (const g of (state.visibility.grouped_associations || []).filter(keep).slice(0, limit)) {
      picks.push({
        mode: "grouped",
        x: g.group_col,
        y: g.measure_col,
        cross: Boolean(g.is_cross_link),
        label: `${g.group_label} → ${g.measure_label} (η²=${g.eta_squared.toFixed(2)})`,
      });
    }
    for (const n of (state.visibility.numeric_associations || []).filter(keep).slice(0, limit)) {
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
        cross: Boolean(n.is_cross_link),
        simpson: Boolean(n.simpson_paradox),
        label: `${n.x_label} ↔ ${n.y_label} (${statTxt})`,
      });
    }
    if (!onlyCross) {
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
    }

    if (picks.length === 0) {
      const span = document.createElement("span");
      span.className = "empty-inline";
      span.textContent = onlyCross
        ? "No cross-link association pairs found. Choose “All Pairs”."
        : "Select any columns below to plot.";
      el.assocQuickPicks.appendChild(span);
      return;
    }

    for (const p of picks) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "assoc-chip";
      const isSelected = state.assocMode === p.mode && state.assocX === p.x && state.assocY === p.y;
      btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
      if (p.cross) btn.appendChild(makePill("◆ [CROSS-LINK]", "blue"));
      if (p.simpson) btn.appendChild(makePill("▲ [SIMPSON]", "red"));
      btn.appendChild(document.createTextNode(p.cross || p.simpson ? ` ${p.label}` : p.label));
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

  el.btnCrossAll.addEventListener("click", () => {
    state.crossLinkOnly = false;
    renderQuickAssociationChips();
  });

  el.btnCrossOnly.addEventListener("click", () => {
    state.crossLinkOnly = true;
    renderQuickAssociationChips();
  });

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

  // Builds one marker node. Color is always paired with a distinct geometric shape.
  function buildMarkerNode(kind, cx, cy, r, color) {
    const sw = "1.75";
    if (kind === "square-hollow") {
      return svgEl("rect", {
        x: cx - r,
        y: cy - r,
        width: r * 2,
        height: r * 2,
        fill: "var(--surface)",
        stroke: color,
        "stroke-width": sw,
      });
    }
    if (kind === "triangle-hollow") {
      const h = r * 1.15;
      return svgEl("polygon", {
        points: `${cx},${cy - h} ${cx - h},${cy + h} ${cx + h},${cy + h}`,
        fill: "var(--surface)",
        stroke: color,
        "stroke-width": sw,
      });
    }
    if (kind === "diamond-hollow") {
      const d = r * 1.25;
      return svgEl("polygon", {
        points: `${cx},${cy - d} ${cx + d},${cy} ${cx},${cy + d} ${cx - d},${cy}`,
        fill: "var(--surface)",
        stroke: color,
        "stroke-width": sw,
      });
    }
    if (kind === "plus-stroke") {
      const a = r * 1.25;
      return svgEl("path", {
        d: `M${cx - a} ${cy}H${cx + a}M${cx} ${cy - a}V${cy + a}`,
        fill: "none",
        stroke: color,
        "stroke-width": "2.4",
      });
    }
    if (kind === "cross-stroke") {
      const a = r * 0.95;
      return svgEl("path", {
        d: `M${cx - a} ${cy - a}L${cx + a} ${cy + a}M${cx - a} ${cy + a}L${cx + a} ${cy - a}`,
        fill: "none",
        stroke: color,
        "stroke-width": "2.4",
      });
    }
    return svgEl("circle", {
      cx,
      cy,
      r,
      fill: color,
      stroke: "var(--surface)",
      "stroke-width": "1.25",
    });
  }

  function appendShapeMarker(svg, kind, cx, cy, r, labelText, onInspect, color = "var(--ink)") {
    const shape = buildMarkerNode(kind, cx, cy, r, color);
    shape.setAttribute("tabindex", "0");
    shape.setAttribute("role", "img");
    shape.setAttribute("aria-label", labelText);
    if (typeof onInspect === "function") {
      shape.addEventListener("mouseenter", onInspect);
      shape.addEventListener("focus", onInspect);
    }
    svg.appendChild(shape);
  }

  let assocRenderTargets = {
    svgHost: el.assocSvgHost,
    figcaption: el.assocFigcaption,
    inferenceStrip: el.assocInferenceStrip,
    summaryTable: el.assocSummaryTable,
    posthocWrap: el.assocPosthocWrap,
    posthocTable: el.assocPosthocTable,
  };
  let assocRenderCtx = state;

  function makeAssocModelCacheKey(targetId, mode, xCol, yCol, groupCol, logX, logY) {
    return JSON.stringify([
      targetId || "",
      mode || "",
      mode === "pca" ? "" : xCol || "",
      mode === "pca" ? "" : yCol || "",
      groupCol || "",
      mode === "scatter" ? Boolean(logX) : false,
      mode === "scatter" ? Boolean(logY) : false,
    ]);
  }

  function buildModelCacheKey() {
    return makeAssocModelCacheKey(
      state.activeTargetId,
      state.assocMode,
      state.assocX,
      state.assocY,
      state.assocShape,
      state.logX,
      state.logY
    );
  }

  function getActiveModelIfCurrent() {
    const key = buildModelCacheKey();
    if (state.activeModelData && state.activeModelKey === key) {
      return state.activeModelData;
    }
    if (state.modelCache.has(key)) {
      const cached = state.modelCache.get(key);
      state.activeModelKey = key;
      state.activeModelData = cached;
      return cached;
    }
    return null;
  }

  function renderInferenceStrip(items) {
    const strip = assocRenderTargets.inferenceStrip;
    if (!strip) return;
    clearNode(strip);
    if (!items || items.length === 0) {
      strip.hidden = true;
      return;
    }
    strip.hidden = false;
    for (const item of items) {
      if (item.pill) {
        strip.appendChild(makePill(item.label, item.tone || "blue", Boolean(item.dashed)));
      } else {
        const span = document.createElement("span");
        span.className = "inference-item";
        const lbl = document.createElement("span");
        lbl.textContent = `${item.label}: `;
        const val = document.createElement("strong");
        val.textContent = item.value;
        span.appendChild(lbl);
        span.appendChild(val);
        strip.appendChild(span);
      }
    }
  }

  function renderPostHocTable(postHoc) {
    const wrap = assocRenderTargets.posthocWrap;
    const table = assocRenderTargets.posthocTable;
    if (!wrap || !table) return;
    clearNode(table);
    if (!Array.isArray(postHoc) || postHoc.length === 0) {
      wrap.hidden = true;
      return;
    }
    wrap.hidden = false;
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const h of [
      "Contrast",
      "Mean Diff",
      "Hedges' g",
      "Welch p",
      "Mann–Whitney p",
      "Holm Adj p",
    ]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = h;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const row of postHoc) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = `${row.group_a} vs ${row.group_b}`;
      tr.appendChild(th);
      const cells = [
        ["Mean Diff", fmtNum(row.mean_diff)],
        ["Hedges' g", row.hedges_g === null || row.hedges_g === undefined ? "--" : row.hedges_g.toFixed(3)],
        ["Welch p", fmtP(row.welch_p)],
        ["Mann–Whitney p", fmtP(row.mann_whitney_p)],
        ["Holm Adj p", fmtP(row.p_holm)],
      ];
      for (const [label, val] of cells) {
        const td = document.createElement("td");
        td.dataset.label = label;
        td.textContent = val;
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    table.appendChild(thead);
    table.appendChild(tbody);
  }

  async function fetchAssocModel() {
    if (!state.activeTargetId || !state.visibility) return;
    const mode = state.assocMode;
    if (mode !== "pca" && (!state.assocX || !state.assocY)) return;
    const cacheKey = buildModelCacheKey();
    if (state.modelCache.has(cacheKey)) {
      const cached = state.modelCache.get(cacheKey);
      state.activeModelKey = cacheKey;
      state.activeModelData = cached;
      if (mode === "scatter") {
        refreshTrendModelOptions(cached);
      }
      updateViewSwitchButtons();
      renderAssociationGraph(true);
      return;
    }

    if (state.modelAbortCtl) {
      state.modelAbortCtl.abort();
    }
    const ctl = new AbortController();
    state.modelAbortCtl = ctl;
    state.modelReqSeq += 1;
    const seq = state.modelReqSeq;

    const params = new URLSearchParams({ mode });
    if (mode !== "pca") {
      params.set("x", state.assocX);
      params.set("y", state.assocY);
    }
    if (state.assocShape && (mode === "scatter" || mode === "temporal" || mode === "pca")) {
      params.set("group", state.assocShape);
    }
    if (mode === "scatter") {
      if (state.logX) params.set("log_x", "true");
      if (state.logY) params.set("log_y", "true");
    }

    try {
      const data = await apiJson(
        `/api/targets/${encodeURIComponent(state.activeTargetId)}/model?${params.toString()}`,
        { signal: ctl.signal }
      );
      state.modelCache.set(cacheKey, data);
      if (seq !== state.modelReqSeq) return;
      state.activeModelKey = cacheKey;
      state.activeModelData = data;
      if (mode === "scatter") {
        refreshTrendModelOptions(data);
      }
      updateViewSwitchButtons();
      renderAssociationGraph(true);
    } catch (err) {
      if (err && err.isCancelled) return;
      if (seq !== state.modelReqSeq) return;
      logWarn(`Model endpoint fallback (${mode}): ${err.message}`, `model-err:${cacheKey}`);
    }
  }

  function renderAssociationViewInto(targets, ctx) {
    const prevTargets = assocRenderTargets;
    const prevCtx = assocRenderCtx;
    assocRenderTargets = targets;
    assocRenderCtx = ctx;
    try {
      clearNode(targets.svgHost);
      clearNode(targets.summaryTable);
      renderInferenceStrip([]);
      renderPostHocTable([]);
      if (!ctx.visibility) return;

      const desc = ctx.visibility.descriptor;
      const rows = ctx.visibility.rows;
      const attrMap = new Map(allAttributesOf(desc).map((a) => [a.column_name, a]));
      const xAttr = attrMap.get(ctx.assocX);
      const yAttr = attrMap.get(ctx.assocY);
      const model = ctx.model || null;

      if (ctx.assocMode === "pca") {
        if (model && model.mode === "pca") {
          renderPcaBiplotSvg(model);
        } else {
          const p = document.createElement("p");
          p.className = "empty-inline";
          p.textContent = "Computing standardized 2D PCA biplot across numeric measures…";
          targets.svgHost.appendChild(p);
          targets.figcaption.textContent = "";
        }
        return;
      }

      if (!xAttr || !yAttr) {
        const p = document.createElement("p");
        p.className = "empty-inline";
        p.textContent = "This target needs at least one plottable attribute pair.";
        targets.svgHost.appendChild(p);
        targets.figcaption.textContent = "";
        return;
      }

      if (ctx.assocMode === "scatter") {
        if (model && model.mode === "scatter") {
          if (ctx.showResiduals) {
            renderResidualsSvg(model, xAttr, yAttr);
          } else {
            renderScatterModelSvg(model, xAttr, yAttr);
          }
        } else {
          renderScatterSvg(rows, xAttr, yAttr, attrMap);
        }
      } else if (ctx.assocMode === "temporal") {
        if (model && model.mode === "temporal") {
          renderTemporalModelSvg(model, xAttr, yAttr);
        } else {
          renderTemporalTrendSvg(rows, xAttr, yAttr, attrMap);
        }
      } else if (ctx.assocMode === "categorical") {
        if (model && model.mode === "categorical") {
          renderCategoricalModelSvg(model, xAttr, yAttr);
        } else {
          renderCategoricalBreakdownSvg(rows, xAttr, yAttr);
        }
      } else if (model && model.mode === "grouped") {
        renderGroupedModelSvg(model, xAttr, yAttr);
      } else {
        renderGroupedStripSvg(rows, xAttr, yAttr);
      }
    } finally {
      assocRenderTargets = prevTargets;
      assocRenderCtx = prevCtx;
    }
  }

  function renderAssociationGraph(skipFetch = false) {
    if (!state.visibility) {
      clearNode(el.assocSvgHost);
      clearNode(el.assocSummaryTable);
      renderInferenceStrip([]);
      renderPostHocTable([]);
      syncDashboardButtons();
      return;
    }

    const desc = state.visibility.descriptor;
    const model = getActiveModelIfCurrent();
    const scopeNote = model
      ? ` · full-dataset model (${desc.row_count} rows)`
      : state.visibility.rows_sampled
        ? ` · ${state.visibility.returned_rows} preview of ${desc.row_count} rows`
        : ` · ${desc.row_count} rows`;
    el.assocTargetBadge.textContent = `${desc.title}${scopeNote}`;
    updateCrossLinkBadge();
    updateViewSwitchButtons();
    syncDashboardButtons();

    if (!skipFetch && !model) {
      fetchAssocModel();
    }

    renderAssociationViewInto(
      {
        svgHost: el.assocSvgHost,
        figcaption: el.assocFigcaption,
        inferenceStrip: el.assocInferenceStrip,
        summaryTable: el.assocSummaryTable,
        posthocWrap: el.assocPosthocWrap,
        posthocTable: el.assocPosthocTable,
      },
      {
        visibility: state.visibility,
        model,
        assocMode: state.assocMode,
        assocX: state.assocX,
        assocY: state.assocY,
        assocShape: state.assocShape,
        trendModel: state.trendModel,
        errorMode: state.errorMode,
        showOverlay: state.showOverlay,
        logX: state.logX,
        logY: state.logY,
        showResiduals: state.showResiduals,
        showDensityGrid: state.showDensityGrid,
        showDerivative: state.showDerivative,
        showCatHeatmap: state.showCatHeatmap,
      }
    );
  }

  function appendHatchBandPattern(defs, id, strokeColor = "var(--accent-blue)") {
    const pat = svgEl("pattern", {
      id,
      width: 7,
      height: 7,
      patternUnits: "userSpaceOnUse",
    });
    pat.appendChild(
      svgEl("path", {
        d: "M-1,1 l2,-2 M0,7 l7,-7 M6,8 l2,-2",
        stroke: strokeColor,
        "stroke-width": "1.1",
        "stroke-opacity": "0.45",
      })
    );
    defs.appendChild(pat);
  }

  function resolveSelectedScatterModel(model) {
    if (!model || !model.models) return null;
    if (assocRenderCtx.trendModel === "none") return null;
    const chosen = model.models[assocRenderCtx.trendModel || "ols_linear"];
    if (chosen && chosen.available !== false) return chosen;
    return null;
  }

  function renderScatterModelSvg(model, xAttr, yAttr) {
    const W = 760;
    const H = 398;
    const m = { top: 30, right: 32, bottom: 58, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const pts = model.points || [];
    if (pts.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No paired finite observations for ${xAttr.original_name} vs ${yAttr.original_name}.`;
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const useLogX = Boolean(model.log_x);
    const useLogY = Boolean(model.log_y);
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    const minX = model.x_min !== null && model.x_min !== undefined ? model.x_min : Math.min(...xs);
    const maxX = model.x_max !== null && model.x_max !== undefined ? model.x_max : Math.max(...xs);
    const minY = model.y_min !== null && model.y_min !== undefined ? model.y_min : Math.min(...ys);
    const maxY = model.y_max !== null && model.y_max !== undefined ? model.y_max : Math.max(...ys);

    const xScale = computeTicks(minX, maxX, 5);
    const yScale = computeTicks(minY, maxY, 5);
    const sx = (v) => m.left + ((v - xScale.min) / (xScale.max - xScale.min)) * plotW;
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;

    const svg = makeChartSvg(
      W,
      H,
      "assoc-model-scatter",
      `Full-dataset scatter plot of ${formatAttrLabel(yAttr)} versus ${formatAttrLabel(xAttr)} (${model.n_paired} paired observations)`
    );
    const clipId = nextSvgId("scatter-clip");
    const hatchId = nextSvgId("ci-hatch");
    const defs = svgEl("defs");
    const clip = svgEl("clipPath", { id: clipId });
    clip.appendChild(svgEl("rect", { x: m.left, y: m.top, width: plotW, height: plotH }));
    defs.appendChild(clip);
    appendHatchBandPattern(defs, hatchId, "var(--accent-blue)");
    svg.appendChild(defs);

    // Optional 2D Density Grid behind points (when dense N >= 800).
    const plotLayer = svgEl("g", { "clip-path": `url(#${clipId})` });
    if (assocRenderCtx.showDensityGrid && model.density_grid) {
      const dg = model.density_grid;
      const maxC = Math.max(1, dg.max_count);
      for (const [ix, iy, cnt] of dg.cells || []) {
        const x0 = sx(dg.x_edges[ix]);
        const x1 = sx(dg.x_edges[ix + 1]);
        const y0 = sy(dg.y_edges[iy + 1]);
        const y1 = sy(dg.y_edges[iy]);
        const opacity = (0.08 + 0.45 * (cnt / maxC)).toFixed(2);
        plotLayer.appendChild(
          svgEl("rect", {
            x: Math.min(x0, x1),
            y: Math.min(y0, y1),
            width: Math.max(1, Math.abs(x1 - x0)),
            height: Math.max(1, Math.abs(y1 - y0)),
            fill: "var(--ink)",
            "fill-opacity": opacity,
            stroke: "var(--surface)",
            "stroke-width": "0.5",
          })
        );
      }
    }

    // Axes.
    sLine(svg, m.left, m.top, m.left, m.top + plotH, { sw: 1.75 });
    sLine(svg, m.left, m.top + plotH, m.left + plotW, m.top + plotH, { sw: 1.75 });
    for (const tv of xScale.ticks) {
      const px = sx(tv);
      sLine(svg, px, m.top + plotH, px, m.top + plotH + 6, { sw: 1.5 });
      sText(svg, px, m.top + plotH + 22, useLogX ? fmtNum(10 ** tv) : fmtNum(tv), {
        anchor: "middle",
        size: 11,
      });
    }
    for (const tv of yScale.ticks) {
      const py = sy(tv);
      sLine(svg, m.left - 6, py, m.left, py, { sw: 1.5 });
      sText(svg, m.left - 11, py + 4, useLogY ? fmtNum(10 ** tv) : fmtNum(tv), {
        anchor: "end",
        size: 11,
      });
    }

    const xAxisTitle = useLogX ? `log10(${formatAttrLabel(xAttr)})` : formatAttrLabel(xAttr);
    const yAxisTitle = useLogY ? `log10(${formatAttrLabel(yAttr)})` : formatAttrLabel(yAttr);
    sText(svg, m.left + plotW / 2, H - 12, xAxisTitle, { anchor: "middle", size: 12, bold: true });
    const yTitleEl = sText(svg, 18, m.top + plotH / 2, yAxisTitle, {
      anchor: "middle",
      size: 12,
      bold: true,
    });
    yTitleEl.setAttribute("transform", `rotate(-90 18 ${m.top + plotH / 2})`);

    // Plot points (stratified across cohorts/sources).
    const strataLabels = model.strata_labels || [];
    const hasStrata = strataLabels.length > 0;
    const markerRadius = pts.length > 250 ? 3.1 : 4.2;
    for (const p of pts) {
      const [tx, ty, sIdx, srcRow, rawX, rawY] = p;
      const validStratum = hasStrata && sIdx >= 0;
      const kind = validStratum ? seriesKind(sIdx) : "circle-solid";
      const color = validStratum ? seriesColor(sIdx) : "var(--ink)";
      const sLabel = validStratum && strataLabels[sIdx] ? ` (${strataLabels[sIdx]})` : "";
      const info = `Row ${srcRow}: ${xAttr.original_name}=${fmtNum(rawX)}, ${yAttr.original_name}=${fmtNum(rawY)}${sLabel}`;
      appendShapeMarker(plotLayer, kind, sx(tx), sy(ty), markerRadius, info, null, color);
    }

    // Selected trend model curve + hatched 95% CI / IQR band + 4PL EC50 marker.
    const selected = resolveSelectedScatterModel(model);
    let ec50Pill = null;
    if (assocRenderCtx.showOverlay && selected && selected.curve && Array.isArray(selected.curve.x)) {
      const cx = selected.curve.x;
      const cy = selected.curve.y_hat || [];
      const bandLo = selected.curve.ci95_low || selected.curve.q25_low || null;
      const bandHi = selected.curve.ci95_high || selected.curve.q75_high || null;

      if (bandLo && bandHi && bandLo.length === cx.length && bandHi.length === cx.length) {
        const topPts = [];
        const botPts = [];
        for (let i = 0; i < cx.length; i += 1) {
          if (cx[i] === null || bandHi[i] === null || bandLo[i] === null) continue;
          topPts.push(`${sx(cx[i]).toFixed(1)},${sy(bandHi[i]).toFixed(1)}`);
          botPts.push(`${sx(cx[i]).toFixed(1)},${sy(bandLo[i]).toFixed(1)}`);
        }
        if (topPts.length >= 2) {
          const polyD = `M ${topPts[0]} L ${topPts.slice(1).join(" L ")} L ${botPts.reverse().join(" L ")} Z`;
          plotLayer.appendChild(
            svgEl("path", {
              d: polyD,
              fill: `url(#${hatchId})`,
              stroke: "none",
            })
          );
          plotLayer.appendChild(
            svgEl("polyline", {
              points: topPts.join(" "),
              fill: "none",
              stroke: "var(--accent-blue)",
              "stroke-width": "1.2",
              "stroke-dasharray": "4 3",
            })
          );
          plotLayer.appendChild(
            svgEl("polyline", {
              points: botPts.reverse().join(" "),
              fill: "none",
              stroke: "var(--accent-blue)",
              "stroke-width": "1.2",
              "stroke-dasharray": "4 3",
            })
          );
        }
      }

      const linePts = [];
      for (let i = 0; i < cx.length; i += 1) {
        if (cx[i] === null || cy[i] === null) continue;
        linePts.push(`${sx(cx[i]).toFixed(1)},${sy(cy[i]).toFixed(1)}`);
      }
      if (linePts.length >= 2) {
        plotLayer.appendChild(
          svgEl("polyline", {
            points: linePts.join(" "),
            fill: "none",
            stroke: "var(--accent-blue)",
            "stroke-width": "2.6",
          })
        );
      }

      // 4PL EC50 visual target marker (pill painted after plotLayer so points never obscure it).
      if (
        selected.name === "four_param_logistic" &&
        selected.converged &&
        selected.ec50 !== null &&
        selected.ec50 !== undefined
      ) {
        const ecX = selected.ec50;
        const midY = 0.5 * (numOr(selected.bottom) + numOr(selected.top));
        if (Number.isFinite(ecX) && Number.isFinite(midY)) {
          const px = sx(ecX);
          const py = sy(midY);
          const inPlotX = ecX >= xScale.min && ecX <= xScale.max;
          const inPlotY = midY >= yScale.min && midY <= yScale.max;
          const inPlot = inPlotX && inPlotY;
          if (inPlotX) {
            sLine(plotLayer, px, m.top, px, m.top + plotH, {
              stroke: "var(--accent-red)",
              sw: 1.5,
              dash: "4 3",
            });
          }
          if (inPlotY) {
            sLine(plotLayer, m.left, py, m.left + plotW, py, {
              stroke: "var(--accent-red)",
              sw: 1.5,
              dash: "4 3",
            });
          }
          if (inPlot) {
            sMarker(plotLayer, "diamond-hollow", px, py, 6, "var(--accent-red)");
          }
          const pillLabel = `[EC50 = ${fmtNum(selected.ec50)}]`;
          const pillSize = 10;
          const pillW = Math.ceil(pillLabel.length * pillSize * 0.62) + 10;
          const pad = 6;
          const minPillX = m.left + pad;
          const maxPillX = Math.max(minPillX, m.left + plotW - pad - pillW);
          const rawPillX = px + 10 + pillW <= m.left + plotW - pad ? px + 10 : px - 10 - pillW;
          const pillX = Math.max(minPillX, Math.min(maxPillX, rawPillX));

          // sPill draws rect from (y - 11) to (y + 4) (15px tall).
          const minPillY = m.top + pad + 11;
          const maxPillY = Math.max(minPillY, m.top + plotH - pad - 4);
          const rawPillY = inPlotY && py - 10 < minPillY ? py + 21 : py - 10;
          const pillY = Math.max(minPillY, Math.min(maxPillY, rawPillY));
          ec50Pill = {
            x: pillX,
            y: pillY,
            label: pillLabel,
            size: pillSize,
            dash: inPlot ? null : "3 2",
          };
        }
      }
    }

    svg.appendChild(plotLayer);

    if (ec50Pill) {
      sPill(svg, ec50Pill.x, ec50Pill.y, ec50Pill.label, "var(--accent-red)", {
        size: ec50Pill.size,
        dash: ec50Pill.dash,
      });
    }

    if (hasStrata) {
      drawColoredLegend(
        svg,
        strataLabels.slice(0, SERIES_COUNT).map((lbl, idx) => ({
          kind: seriesKind(idx),
          color: seriesColor(idx),
          label: truncateLabel(lbl, 14),
        })),
        m.left + plotW,
        16
      );
    }

    assocRenderTargets.svgHost.appendChild(svg);

    // Inference strip badges.
    const badges = [];
    const ols = model.models && model.models.ols_linear;
    if (selected) {
      badges.push({ label: "Model", value: selected.label });
      if (selected.r_squared !== null && selected.r_squared !== undefined) {
        badges.push({ label: "R²", value: selected.r_squared.toFixed(4) });
      }
      if (selected.adj_r_squared !== null && selected.adj_r_squared !== undefined) {
        badges.push({ label: "Adj R²", value: selected.adj_r_squared.toFixed(4) });
      }
      if (selected.p_value !== null && selected.p_value !== undefined) {
        badges.push({ label: "p", value: fmtP(selected.p_value) });
      }
      if (selected.aic !== null && selected.aic !== undefined) {
        badges.push({ label: "AIC", value: selected.aic.toFixed(1) });
      }
      if (selected.ec50 !== null && selected.ec50 !== undefined) {
        badges.push({ pill: true, label: `[EC50 = ${fmtNum(selected.ec50)}]`, tone: "red" });
      }
    } else if (ols) {
      badges.push({ label: "OLS r", value: ols.r !== undefined && ols.r !== null ? ols.r.toFixed(4) : "--" });
    }
    if (model.spearman_rho !== null && model.spearman_rho !== undefined) {
      badges.push({ label: "Spearman ρ", value: model.spearman_rho.toFixed(3) });
    }
    if (model.source_adjusted && model.source_adjusted.partial_r !== null) {
      badges.push({
        label: "Source-Adj partial r",
        value: model.source_adjusted.partial_r.toFixed(3),
      });
    }
    if (model.nonlinearity_detected) {
      badges.push({ pill: true, label: "◆ [NON-LINEAR ΔAIC]", tone: "blue" });
    }
    const resDiag =
      (model.residual_diagnostics && selected && model.residual_diagnostics[selected.name]) ||
      (model.residual_diagnostics && model.residual_diagnostics.ols_linear) ||
      null;
    if (resDiag && resDiag.heteroscedastic_warning) {
      badges.push({
        pill: true,
        label: `▲ [HETEROSCEDASTIC BP p=${fmtP(resDiag.breusch_pagan_p)}]`,
        tone: "yellow",
        dashed: true,
      });
    }
    if (model.pseudoreplication_warning) {
      badges.push({ pill: true, label: "▲ [PSEUDOREPLICATION 1:N]", tone: "red" });
    }
    if (model.censored_warning) {
      badges.push({
        pill: true,
        label: `◇ [<LOD ${model.n_censored_excluded} CENSORED]`,
        tone: "yellow",
        dashed: true,
      });
    }
    renderInferenceStrip(badges);

    const sampleTxt = model.points_sampled
      ? ` (plotting ${pts.length} stratified of ${model.n_paired} pairs; models fit on 100% of data)`
      : "";
    const eqTxt = selected && selected.equation ? ` · ${selected.equation}` : "";
    const nonPosTxt =
      model.n_excluded_nonpositive > 0 ? ` · ${model.n_excluded_nonpositive} <=0 excluded for log` : "";
    assocRenderTargets.figcaption.textContent = `n=${model.n_paired} paired (${model.n_excluded_null} NULL excluded${nonPosTxt})${sampleTxt}${eqTxt}`;

    // Multi-model comparison summary table ranked by AIC.
    const modelRows = Object.values(model.models || {}).sort((a, b) => {
      const aa = a.aic !== null && a.aic !== undefined ? a.aic : Infinity;
      const ba = b.aic !== null && b.aic !== undefined ? b.aic : Infinity;
      return aa - ba;
    });
    if (modelRows.length > 0) {
      const thead = document.createElement("thead");
      const hr = document.createElement("tr");
      for (const h of ["Model", "Status", "R²", "Adj R²", "RMSE", "AIC", "Equation / Notes"]) {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = h;
        hr.appendChild(th);
      }
      thead.appendChild(hr);
      const tbody = document.createElement("tbody");
      for (const row of modelRows) {
        const tr = document.createElement("tr");
        const th = document.createElement("th");
        th.scope = "row";
        const recMark = row.name === model.recommended_model ? " ★" : "";
        th.textContent = `${row.label || row.name}${recMark}`;
        tr.appendChild(th);
        const cells = [
          ["Status", row.available === false ? "Withheld" : "Fit"],
          ["R²", row.r_squared !== null && row.r_squared !== undefined ? row.r_squared.toFixed(4) : "--"],
          ["Adj R²", row.adj_r_squared !== null && row.adj_r_squared !== undefined ? row.adj_r_squared.toFixed(4) : "--"],
          ["RMSE", row.rmse !== null && row.rmse !== undefined ? fmtNum(row.rmse) : "--"],
          ["AIC", row.aic !== null && row.aic !== undefined ? row.aic.toFixed(2) : "--"],
          ["Equation / Notes", row.equation || row.reason || "--"],
        ];
        for (const [label, val] of cells) {
          const td = document.createElement("td");
          td.dataset.label = label;
          td.textContent = val;
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
      }
      assocRenderTargets.summaryTable.appendChild(thead);
      assocRenderTargets.summaryTable.appendChild(tbody);
    }
  }

  function renderResidualsSvg(model, xAttr, yAttr) {
    const selected = resolveSelectedScatterModel(model);
    const diag =
      (model.residual_diagnostics && selected && model.residual_diagnostics[selected.name]) ||
      (model.residual_diagnostics && model.residual_diagnostics.ols_linear) ||
      null;
    const pts = (diag && diag.points) || [];
    if (pts.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = "Residual diagnostics are unavailable for this attribute pair.";
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const W = 760;
    const H = 390;
    const m = { top: 28, right: 32, bottom: 58, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const fits = pts.map((p) => p[0]);
    const resids = pts.map((p) => p[1]);
    const sd = numOr(diag.residual_sd, 0);
    const maxAbsR = Math.max(Math.abs(Math.min(...resids)), Math.abs(Math.max(...resids)), 2.2 * sd, 1e-6);

    const xScale = computeTicks(Math.min(...fits), Math.max(...fits), 5);
    const yScale = computeTicks(-maxAbsR, maxAbsR, 5);
    const sx = (v) => m.left + ((v - xScale.min) / (xScale.max - xScale.min)) * plotW;
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;

    const svg = makeChartSvg(
      W,
      H,
      "assoc-residuals",
      `Residuals versus fitted values for ${formatAttrLabel(yAttr)} on ${formatAttrLabel(xAttr)}`
    );

    sLine(svg, m.left, m.top, m.left, m.top + plotH, { sw: 1.75 });
    sLine(svg, m.left, m.top + plotH, m.left + plotW, m.top + plotH, { sw: 1.75 });
    for (const tv of xScale.ticks) {
      sLine(svg, sx(tv), m.top + plotH, sx(tv), m.top + plotH + 6, { sw: 1.5 });
      sText(svg, sx(tv), m.top + plotH + 22, fmtNum(tv), { anchor: "middle", size: 11 });
    }
    for (const tv of yScale.ticks) {
      sLine(svg, m.left - 6, sy(tv), m.left, sy(tv), { sw: 1.5 });
      sText(svg, m.left - 11, sy(tv) + 4, fmtNum(tv), { anchor: "end", size: 11 });
    }
    sText(svg, m.left + plotW / 2, H - 12, `Fitted ${formatAttrLabel(yAttr)}`, {
      anchor: "middle",
      size: 12,
      bold: true,
    });
    const yLbl = sText(svg, 18, m.top + plotH / 2, "Residual (y − ŷ)", {
      anchor: "middle",
      size: 12,
      bold: true,
    });
    yLbl.setAttribute("transform", `rotate(-90 18 ${m.top + plotH / 2})`);

    // Zero baseline & ±2 SD dashed guide rails.
    sLine(svg, m.left, sy(0), m.left + plotW, sy(0), { stroke: "var(--accent-blue)", sw: 2 });
    if (sd > 0) {
      for (const mult of [2, -2]) {
        const yRail = sy(mult * sd);
        if (yRail >= m.top && yRail <= m.top + plotH) {
          sLine(svg, m.left, yRail, m.left + plotW, yRail, {
            stroke: "var(--ink-muted)",
            sw: 1.25,
            dash: "5 4",
          });
          sText(svg, m.left + plotW - 4, yRail - 4, `${mult > 0 ? "+" : "−"}2 SD`, {
            anchor: "end",
            size: 10,
            fill: "var(--ink-muted)",
          });
        }
      }
    }

    for (const [yhat, resid, stdR] of pts) {
      const isOutlier = Math.abs(stdR) > 3.0;
      const kind = isOutlier ? "triangle-hollow" : "circle-solid";
      const color = isOutlier ? "var(--accent-red)" : "var(--ink)";
      appendShapeMarker(
        svg,
        kind,
        sx(yhat),
        sy(resid),
        isOutlier ? 4.8 : 3.4,
        `Fitted=${fmtNum(yhat)}, Residual=${fmtNum(resid)} (z=${stdR.toFixed(2)})`,
        null,
        color
      );
    }
    assocRenderTargets.svgHost.appendChild(svg);

    const badges = [
      { label: "Residual SD", value: fmtNum(diag.residual_sd) },
      { label: "Breusch–Pagan p", value: fmtP(diag.breusch_pagan_p) },
      { label: "|z| > 3 Outliers", value: String(diag.outlier_count) },
    ];
    if (diag.heteroscedastic_warning) {
      badges.push({ pill: true, label: "▲ [HETEROSCEDASTIC]", tone: "yellow", dashed: true });
    }
    renderInferenceStrip(badges);
    assocRenderTargets.figcaption.textContent = `Residuals vs. Fitted (${pts.length} plotted points). Solid blue spine = 0; dashed rails = ±2 SD; red triangles = |std residual| > 3.`;
    renderKeyValueSummaryTable(assocRenderTargets.summaryTable, [
      ["Residual SD", fmtNum(diag.residual_sd)],
      ["Breusch–Pagan p", fmtP(diag.breusch_pagan_p)],
      ["Heteroscedasticity Flag (p < 0.01)", diag.heteroscedastic_warning ? "YES" : "No"],
      ["Extreme Outliers (|z| > 3)", String(diag.outlier_count)],
    ]);
  }

  function renderGroupedModelSvg(model, groupAttr, measureAttr) {
    const groups = model.groups || [];
    if (groups.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No valid numeric values for ${measureAttr.original_name} grouped by ${groupAttr.original_name}.`;
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const W = 760;
    const H = 398;
    const m = { top: 28, right: 32, bottom: 68, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const minY = Math.min(...groups.map((r) => numOr(r.min)));
    const maxY = Math.max(...groups.map((r) => numOr(r.max)));
    const yScale = computeTicks(minY, maxY, 5);
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;
    const laneW = plotW / groups.length;

    const svg = makeChartSvg(
      W,
      H,
      "assoc-grouped-model",
      `Grouped distribution of ${formatAttrLabel(measureAttr)} across ${groupAttr.original_name} (${model.n_valid} observations)`
    );

    sLine(svg, m.left, m.top, m.left, m.top + plotH, { sw: 1.75 });
    sLine(svg, m.left, m.top + plotH, m.left + plotW, m.top + plotH, { sw: 1.75 });
    for (const tv of yScale.ticks) {
      const py = sy(tv);
      sLine(svg, m.left - 6, py, m.left, py, { sw: 1.5 });
      sText(svg, m.left - 11, py + 4, fmtNum(tv), { anchor: "end", size: 11 });
    }
    const yAxisLbl = sText(svg, 18, m.top + plotH / 2, formatAttrLabel(measureAttr), {
      anchor: "middle",
      size: 12,
      bold: true,
    });
    yAxisLbl.setAttribute("transform", `rotate(-90 18 ${m.top + plotH / 2})`);
    sText(svg, m.left + plotW / 2, H - 10, groupAttr.original_name, {
      anchor: "middle",
      size: 12,
      bold: true,
    });

    if (model.groups_truncated) {
      sText(
        svg,
        m.left + plotW,
        16,
        `Showing top ${groups.length} of ${model.total_groups} groups`,
        { anchor: "end", size: 11, bold: true }
      );
    }

    const jitterWidth = Math.min(22, laneW * 0.24);
    const pointShift = assocRenderCtx.showOverlay ? -Math.min(13, laneW * 0.14) : 0;
    const overlayShift = Math.min(14, laneW * 0.16);
    const maxLabelLen = groups.length >= 8 ? 9 : 14;
    const stripMap = model.strip_points || {};
    const errMode = assocRenderCtx.errorMode || "ci95";

    groups.forEach((grp, gIdx) => {
      const gName = grp.group;
      const laneCenter = m.left + laneW * (gIdx + 0.5);
      const color = seriesColor(gIdx);

      sLine(svg, laneCenter, m.top + plotH, laneCenter, m.top + plotH + 6, { sw: 1.5 });
      const shortName = truncateLabel(gName, maxLabelLen);
      sText(svg, laneCenter, m.top + plotH + 22, shortName, {
        anchor: "middle",
        size: 10.5,
        bold: true,
      });
      sText(svg, laneCenter, m.top + plotH + 36, `n=${grp.n}`, {
        anchor: "middle",
        size: 10,
        fill: "var(--ink-muted)",
      });
      sMarker(
        svg,
        seriesKind(gIdx),
        laneCenter - (shortName.length * 10.5 * 0.62) / 2 - 9,
        m.top + plotH + 18,
        4.2,
        color
      );

      // Jittered observation markers.
      const pts = stripMap[gName] || [];
      pts.forEach((pair, pIdx) => {
        const [val, srcRow] = pair;
        const frac = pts.length === 1 ? 0 : (((pIdx * 0.6180339887) % 1) - 0.5) * 2;
        const px = laneCenter + pointShift + frac * (jitterWidth / 2);
        appendShapeMarker(
          svg,
          seriesKind(gIdx),
          px,
          sy(val),
          3.3,
          `${groupAttr.original_name}=${gName} · Row ${srcRow}: ${formatAttrLabel(measureAttr)}=${fmtNum(val)}`,
          null,
          color
        );
      });

      if (!assocRenderCtx.showOverlay) return;
      const sxPos = laneCenter + overlayShift;

      if (errMode === "violin_box") {
        // Mirrored KDE violin profile (omitted cleanly when violin_profile === null).
        if (grp.violin_profile && Array.isArray(grp.violin_profile.values)) {
          const vVals = grp.violin_profile.values;
          const vDens = grp.violin_profile.density;
          const halfMax = Math.min(18, laneW * 0.2);
          const rightSide = [];
          const leftSide = [];
          for (let k = 0; k < vVals.length; k += 1) {
            const py = sy(vVals[k]);
            const dx = vDens[k] * halfMax;
            rightSide.push(`${(sxPos + dx).toFixed(1)},${py.toFixed(1)}`);
            leftSide.push(`${(sxPos - dx).toFixed(1)},${py.toFixed(1)}`);
          }
          if (rightSide.length >= 2) {
            const dPath = `M ${rightSide[0]} L ${rightSide.slice(1).join(" L ")} L ${leftSide.reverse().join(" L ")} Z`;
            svg.appendChild(
              svgEl("path", {
                d: dPath,
                fill: "var(--surface-alt)",
                "fill-opacity": "0.7",
                stroke: color,
                "stroke-width": "1.5",
              })
            );
          }
        }
        // Whiskers + IQR box + Median tick.
        sLine(svg, sxPos, sy(grp.min), sxPos, sy(grp.max), { stroke: "var(--ink)", sw: 1.5 });
        const yQ75 = sy(grp.q75);
        const yQ25 = sy(grp.q25);
        sRect(svg, sxPos - 6, Math.min(yQ75, yQ25), 12, Math.max(2, Math.abs(yQ25 - yQ75)), {
          fill: "var(--surface)",
          stroke: "var(--ink)",
          sw: 1.75,
        });
        sLine(svg, sxPos - 7, sy(grp.median), sxPos + 7, sy(grp.median), {
          stroke: "var(--accent-blue)",
          sw: 3,
        });
      } else {
        let lo = grp.mean;
        let hi = grp.mean;
        if (errMode === "sd") {
          lo = grp.mean - numOr(grp.sd);
          hi = grp.mean + numOr(grp.sd);
        } else if (errMode === "sem") {
          lo = grp.mean - numOr(grp.sem);
          hi = grp.mean + numOr(grp.sem);
        } else {
          lo = grp.ci95_low !== null && grp.ci95_low !== undefined ? grp.ci95_low : grp.mean;
          hi = grp.ci95_high !== null && grp.ci95_high !== undefined ? grp.ci95_high : grp.mean;
        }
        const yHi = sy(Math.min(yScale.max, hi));
        const yLo = sy(Math.max(yScale.min, lo));
        if (hi > lo) {
          sLine(svg, sxPos, yHi, sxPos, yLo, { stroke: "var(--accent-blue)", sw: 2 });
          sLine(svg, sxPos - 5, yHi, sxPos + 5, yHi, { stroke: "var(--accent-blue)", sw: 2 });
          sLine(svg, sxPos - 5, yLo, sxPos + 5, yLo, { stroke: "var(--accent-blue)", sw: 2 });
        }
        sLine(svg, sxPos - 9, sy(grp.mean), sxPos + 9, sy(grp.mean), {
          stroke: "var(--accent-blue)",
          sw: 3.2,
        });
      }
    });

    assocRenderTargets.svgHost.appendChild(svg);

    // Inference strip from hypothesis tests & assumptions.
    const tests = model.tests || {};
    const assum = model.assumptions || {};
    const badges = [];
    if (tests.welch_t) {
      badges.push({
        label: "Welch t",
        value: `t=${tests.welch_t.t_stat}, p=${fmtP(tests.welch_t.p_value)}, g=${tests.welch_t.hedges_g ?? "--"}`,
      });
    }
    if (tests.mann_whitney_u) {
      badges.push({
        label: "Mann–Whitney",
        value: `U=${tests.mann_whitney_u.u_stat}, p=${fmtP(tests.mann_whitney_u.p_value)}`,
      });
    }
    if (tests.anova_one_way) {
      const a = tests.anova_one_way;
      badges.push({
        label: "ANOVA",
        value: `F(${a.df_between},${a.df_within})=${a.f_stat}, p=${fmtP(a.p_value)}, ω²=${a.omega_squared}`,
      });
    }
    if (tests.welch_anova) {
      const wa = tests.welch_anova;
      badges.push({
        label: "Welch ANOVA",
        value: `F=${wa.f_stat}, p=${fmtP(wa.p_value)}`,
      });
    }
    if (tests.kruskal_wallis) {
      const kw = tests.kruskal_wallis;
      badges.push({
        label: "Kruskal–Wallis",
        value: `H=${kw.h_stat}, p=${fmtP(kw.p_value)}, ε²=${kw.epsilon_squared}`,
      });
    }
    if (assum.heteroscedastic_flag) {
      badges.push({
        pill: true,
        label: `▲ [UNEQUAL VAR ${assum.variance_ratio}×]`,
        tone: "yellow",
        dashed: true,
      });
    }
    if (assum.small_sample_flag) {
      badges.push({
        pill: true,
        label: `◇ [SMALL n=${assum.min_group_n}]`,
        tone: "yellow",
        dashed: true,
      });
    }
    if (model.pseudoreplication_warning) {
      badges.push({ pill: true, label: "▲ [PSEUDOREPLICATION 1:N]", tone: "red" });
    }
    if (model.censored_warning) {
      badges.push({
        pill: true,
        label: `◇ [<LOD ${model.n_censored_excluded} CENSORED]`,
        tone: "yellow",
        dashed: true,
      });
    }
    renderInferenceStrip(badges);

    const errDesc =
      ERROR_MODE_OPTIONS.find((o) => o.value === errMode)?.label || "Mean ± 95% CI";
    assocRenderTargets.figcaption.textContent = `${model.n_valid} valid observations (${model.n_excluded_null} NULL excluded) · ${groups.length} groups · Overlay: ${errDesc}. ${assum.design_note || ""}`;

    // Summary table.
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const h of ["Group", "n", "Mean", "Sample SD", "SEM", "95% CI", "Median", "IQR", "Min–Max"]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = h;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const r of groups) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = r.group;
      tr.appendChild(th);
      const cells = [
        ["n", String(r.n)],
        ["Mean", fmtNum(r.mean)],
        ["Sample SD", fmtNum(r.sd)],
        ["SEM", fmtNum(r.sem)],
        ["95% CI", `[${fmtNum(r.ci95_low)}, ${fmtNum(r.ci95_high)}]`],
        ["Median", fmtNum(r.median)],
        ["IQR", `[${fmtNum(r.q25)}, ${fmtNum(r.q75)}]`],
        ["Min–Max", `${fmtNum(r.min)} .. ${fmtNum(r.max)}`],
      ];
      for (const [label, val] of cells) {
        const td = document.createElement("td");
        td.dataset.label = label;
        td.textContent = val;
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    assocRenderTargets.summaryTable.appendChild(thead);
    assocRenderTargets.summaryTable.appendChild(tbody);
    renderPostHocTable(model.post_hoc || []);
  }

  function renderTemporalModelSvg(model, timeAttr, measureAttr) {
    const seriesList = model.series || [];
    const derivMode = Boolean(assocRenderCtx.showDerivative);

    const allX = [];
    const allY = [];
    for (const s of seriesList) {
      for (const p of s.points || []) {
        if (derivMode) {
          if (p.rate_of_change !== null && p.rate_of_change !== undefined) {
            allX.push(p.x);
            allY.push(p.rate_of_change);
          }
        } else {
          allX.push(p.x);
          allY.push(p.mean);
          if (assocRenderCtx.showOverlay && p.ci95_low !== null && p.ci95_high !== null) {
            allY.push(p.ci95_low, p.ci95_high);
          }
        }
      }
    }

    if (seriesList.length === 0 || allX.length < 2) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `Need at least 2 ordered timepoints for ${timeAttr.original_name} vs ${measureAttr.original_name}.`;
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const W = 760;
    const H = 396;
    const m = { top: 28, right: 32, bottom: 64, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const minX = Math.min(...allX);
    const maxX = Math.max(...allX);
    if (derivMode) allY.push(0);
    const yScale = computeTicks(Math.min(...allY), Math.max(...allY), 5);
    const sx = (v) =>
      maxX === minX ? m.left + plotW / 2 : m.left + ((v - minX) / (maxX - minX)) * plotW;
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;

    const svg = makeChartSvg(
      W,
      H,
      "assoc-temporal-model",
      `${derivMode ? "Rate of change" : "Temporal trend"} of ${formatAttrLabel(measureAttr)} over ${timeAttr.original_name}`
    );
    const defs = svgEl("defs");
    const hatchId = nextSvgId("temp-ci-hatch");
    appendHatchBandPattern(defs, hatchId, "var(--accent-blue)");
    svg.appendChild(defs);

    sLine(svg, m.left, m.top, m.left, m.top + plotH, { sw: 1.75 });
    sLine(svg, m.left, m.top + plotH, m.left + plotW, m.top + plotH, { sw: 1.75 });

    const uniqueXMap = new Map();
    for (const s of seriesList) {
      for (const p of s.points || []) {
        if (!uniqueXMap.has(p.x)) uniqueXMap.set(p.x, p.x_label);
      }
    }
    const orderedTicks = Array.from(uniqueXMap.entries()).sort((a, b) => a[0] - b[0]);
    const maxXTicks = 6;
    const tickStride =
      orderedTicks.length > maxXTicks ? (orderedTicks.length - 1) / (maxXTicks - 1) : 1;
    const picked = new Set();
    for (let k = 0; k < Math.min(orderedTicks.length, maxXTicks); k += 1) {
      picked.add(Math.round(k * tickStride));
    }
    for (const idx of picked) {
      const [xv, xl] = orderedTicks[idx];
      const px = sx(xv);
      sLine(svg, px, m.top + plotH, px, m.top + plotH + 6, { sw: 1.5 });
      sText(svg, px, m.top + plotH + 22, truncateLabel(xl, 10), { anchor: "middle", size: 10.5 });
    }
    for (const tv of yScale.ticks) {
      const py = sy(tv);
      sLine(svg, m.left - 6, py, m.left, py, { sw: 1.5 });
      sText(svg, m.left - 11, py + 4, fmtNum(tv), { anchor: "end", size: 11 });
    }
    sText(svg, m.left + plotW / 2, H - 12, timeAttr.original_name, {
      anchor: "middle",
      size: 12,
      bold: true,
    });
    const yAxisTitle = derivMode
      ? `Δ(${formatAttrLabel(measureAttr)}) / Δt`
      : formatAttrLabel(measureAttr);
    const yTitleEl = sText(svg, 18, m.top + plotH / 2, yAxisTitle, {
      anchor: "middle",
      size: 12,
      bold: true,
    });
    yTitleEl.setAttribute("transform", `rotate(-90 18 ${m.top + plotH / 2})`);

    if (derivMode) {
      sLine(svg, m.left, sy(0), m.left + plotW, sy(0), {
        stroke: "var(--ink-muted)",
        sw: 1.5,
        dash: "5 4",
      });
    }

    seriesList.forEach((s, sIdx) => {
      const color = seriesColor(sIdx);
      const kind = seriesKind(sIdx);
      const dash = LINE_DASHES[sIdx % LINE_DASHES.length];

      if (!derivMode && assocRenderCtx.showOverlay) {
        const topPts = [];
        const botPts = [];
        for (const p of s.points || []) {
          if (p.ci95_high !== null && p.ci95_low !== null) {
            topPts.push(`${sx(p.x).toFixed(1)},${sy(p.ci95_high).toFixed(1)}`);
            botPts.push(`${sx(p.x).toFixed(1)},${sy(p.ci95_low).toFixed(1)}`);
          }
        }
        if (topPts.length >= 2) {
          svg.appendChild(
            svgEl("path", {
              d: `M ${topPts[0]} L ${topPts.slice(1).join(" L ")} L ${botPts.reverse().join(" L ")} Z`,
              fill: `url(#${hatchId})`,
              stroke: "none",
            })
          );
          svg.appendChild(
            svgEl("polyline", {
              points: topPts.join(" "),
              fill: "none",
              stroke: color,
              "stroke-width": "1",
              "stroke-dasharray": "3 3",
            })
          );
          svg.appendChild(
            svgEl("polyline", {
              points: botPts.reverse().join(" "),
              fill: "none",
              stroke: color,
              "stroke-width": "1",
              "stroke-dasharray": "3 3",
            })
          );
        }
      }

      const activePts = (s.points || []).filter((p) =>
        derivMode ? p.rate_of_change !== null && p.rate_of_change !== undefined : true
      );
      if (activePts.length >= 2) {
        svg.appendChild(
          svgEl("polyline", {
            points: activePts
              .map((p) => `${sx(p.x).toFixed(1)},${sy(derivMode ? p.rate_of_change : p.mean).toFixed(1)}`)
              .join(" "),
            fill: "none",
            stroke: color,
            "stroke-width": "2.5",
            "stroke-dasharray": dash || null,
          })
        );
      }
      for (const p of activePts) {
        const yv = derivMode ? p.rate_of_change : p.mean;
        const info = derivMode
          ? `${s.name} · ${timeAttr.original_name}=${p.x_label}: Δy/Δt=${fmtNum(yv)}`
          : `${s.name} · ${timeAttr.original_name}=${p.x_label}: mean=${fmtNum(p.mean)} (95% CI [${fmtNum(p.ci95_low)}, ${fmtNum(p.ci95_high)}], n=${p.n})`;
        appendShapeMarker(svg, kind, sx(p.x), sy(yv), 4.4, info, null, color);
      }
    });

    if (seriesList.length > 1) {
      drawColoredLegend(
        svg,
        seriesList.slice(0, SERIES_COUNT).map((ser, idx) => ({
          kind: seriesKind(idx),
          color: seriesColor(idx),
          label: truncateLabel(ser.name, 14),
        })),
        m.left + plotW,
        16
      );
    }

    assocRenderTargets.svgHost.appendChild(svg);

    const badges = seriesList.slice(0, 4).map((s) => ({
      label: seriesList.length > 1 ? `${s.name} ρ` : "Spearman Trend ρ",
      value:
        s.trend_rho !== null && s.trend_rho !== undefined
          ? `${s.trend_rho.toFixed(3)} (p=${fmtP(s.trend_p_value)})`
          : "--",
    }));
    renderInferenceStrip(badges);
    assocRenderTargets.figcaption.textContent = `${model.n_valid} observations across ${orderedTicks.length} ordered timepoints (${model.n_excluded_null} NULL excluded)${derivMode ? " · First-difference velocity Δy/Δt" : " · Hatched bands show 95% CI of mean"}.`;

    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    const headers =
      seriesList.length > 1
        ? ["Series", timeAttr.original_name, "n", "Mean", "95% CI", "Δy/Δt"]
        : [timeAttr.original_name, "n", "Mean", "95% CI", "Sample SD", "Δy/Δt"];
    for (const h of headers) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = h;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const s of seriesList) {
      for (const p of s.points || []) {
        const tr = document.createElement("tr");
        const th = document.createElement("th");
        th.scope = "row";
        th.textContent = seriesList.length > 1 ? s.name : p.x_label;
        tr.appendChild(th);
        const cells =
          seriesList.length > 1
            ? [
                [timeAttr.original_name, p.x_label],
                ["n", String(p.n)],
                ["Mean", fmtNum(p.mean)],
                ["95% CI", `[${fmtNum(p.ci95_low)}, ${fmtNum(p.ci95_high)}]`],
                ["Δy/Δt", fmtNum(p.rate_of_change)],
              ]
            : [
                ["n", String(p.n)],
                ["Mean", fmtNum(p.mean)],
                ["95% CI", `[${fmtNum(p.ci95_low)}, ${fmtNum(p.ci95_high)}]`],
                ["Sample SD", fmtNum(p.sd)],
                ["Δy/Δt", fmtNum(p.rate_of_change)],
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
    assocRenderTargets.summaryTable.appendChild(thead);
    assocRenderTargets.summaryTable.appendChild(tbody);
  }

  function renderCategoricalModelSvg(model, rowAttr, colAttr) {
    const badges = [];
    if (model.chi2 !== undefined && model.chi2 !== null) {
      badges.push({
        label: "Chi-Square",
        value: `χ²(${model.dof})=${model.chi2.toFixed(2)}, p=${fmtP(model.p_value)}`,
      });
    }
    if (model.cramers_v !== undefined && model.cramers_v !== null) {
      badges.push({ label: "Cramér's V", value: model.cramers_v.toFixed(3) });
    }
    if (model.low_expected_warning) {
      badges.push({ pill: true, label: "◇ [SPARSE CELLS E<5]", tone: "yellow", dashed: true });
    }
    renderInferenceStrip(badges);

    if (!assocRenderCtx.showCatHeatmap) {
      renderCategoricalBreakdownSvg(assocRenderCtx.visibility.rows, rowAttr, colAttr);
      return;
    }

    const matrix = model.matrix || [];
    const colKeys = model.col_keys || [];
    if (matrix.length === 0 || colKeys.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No paired categorical observations for ${rowAttr.original_name} × ${colAttr.original_name}.`;
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const W = 760;
    const labelW = 148;
    const topPad = 48;
    const cellH = 38;
    const plotW = W - labelW - 18;
    const cellW = Math.max(48, plotW / colKeys.length);
    const H = Math.max(190, topPad + matrix.length * cellH + 26);

    const svg = makeChartSvg(
      W,
      H,
      "assoc-cat-heatmap",
      `Standardized Pearson residual heatmap of ${rowAttr.original_name} by ${colAttr.original_name}`
    );

    // Legend row.
    sRect(svg, labelW, 6, 12, 12, { fill: "var(--surface)", stroke: "var(--accent-blue)", sw: 2.2 });
    sText(svg, labelW + 17, 16, "z ≥ +2.0 (enriched)", {
      size: 10,
      bold: true,
      fill: "var(--accent-blue)",
    });
    sRect(svg, labelW + 150, 6, 12, 12, {
      fill: "var(--surface)",
      stroke: "var(--accent-red)",
      sw: 2.2,
      dash: "4 2",
    });
    sText(svg, labelW + 167, 16, "z ≤ −2.0 (depleted)", {
      size: 10,
      bold: true,
      fill: "var(--accent-red)",
    });

    colKeys.forEach((ck, ci) => {
      const cx = labelW + ci * cellW + cellW / 2;
      sText(svg, cx, topPad - 10, truncateLabel(ck, 11), {
        anchor: "middle",
        size: 10.5,
        bold: true,
      });
    });

    matrix.forEach((rowObj, ri) => {
      const y = topPad + ri * cellH;
      sText(svg, labelW - 10, y + 22, truncateLabel(rowObj.row, 18), {
        anchor: "end",
        size: 10.5,
        bold: true,
      });
      colKeys.forEach((ck, ci) => {
        const x = labelW + ci * cellW;
        const cnt = (rowObj.counts && rowObj.counts[ck]) || 0;
        const z = (rowObj.std_residuals && rowObj.std_residuals[ck]) || 0;
        const enriched = z >= 2.0;
        const depleted = z <= -2.0;
        const stroke = enriched
          ? "var(--accent-blue)"
          : depleted
            ? "var(--accent-red)"
            : "var(--border-subtle)";
        const sw = enriched || depleted ? 2.4 : 1;
        const dash = depleted ? "4 2" : null;
        const cellRect = sRect(svg, x + 2, y + 2, cellW - 4, cellH - 4, {
          fill: "var(--surface-alt)",
          stroke,
          sw,
          dash,
        });
        cellRect.setAttribute("tabindex", "0");
        cellRect.setAttribute("role", "img");
        cellRect.setAttribute(
          "aria-label",
          `${rowAttr.original_name}=${rowObj.row}, ${colAttr.original_name}=${ck}: count=${cnt}, z=${z.toFixed(2)}`
        );
        sText(svg, x + cellW / 2, y + 16, String(cnt), {
          anchor: "middle",
          size: 11,
          bold: true,
          fill: enriched ? "var(--accent-blue)" : depleted ? "var(--accent-red)" : "var(--ink)",
        });
        sText(svg, x + cellW / 2, y + 30, `z=${z >= 0 ? "+" : ""}${z.toFixed(1)}`, {
          anchor: "middle",
          size: 9.5,
          fill: enriched ? "var(--accent-blue)" : depleted ? "var(--accent-red)" : "var(--ink-muted)",
        });
      });
    });

    assocRenderTargets.svgHost.appendChild(svg);
    assocRenderTargets.figcaption.textContent = `${model.n_valid} paired observations (${model.n_excluded_null} NULL excluded) · Standardized Pearson residuals: solid blue border z ≥ +2.0, dashed red border z ≤ −2.0.`;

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
        const cnt = (rowObj.counts && rowObj.counts[ck]) || 0;
        const z = (rowObj.std_residuals && rowObj.std_residuals[ck]) || 0;
        td.textContent = `${cnt} (z=${z >= 0 ? "+" : ""}${z.toFixed(1)})`;
        tr.appendChild(td);
      }
      const tdTot = document.createElement("td");
      tdTot.dataset.label = "Row Total";
      tdTot.textContent = String(rowObj.total);
      tr.appendChild(tdTot);
      tbody.appendChild(tr);
    }
    assocRenderTargets.summaryTable.appendChild(thead);
    assocRenderTargets.summaryTable.appendChild(tbody);
  }

  function renderPcaBiplotSvg(model) {
    if (!model.available) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = model.reason || "PCA biplot requires at least 3 numeric measures and 4 complete rows.";
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const pts = model.points || [];
    const loadings = model.loadings || [];
    const varRatios = model.explained_variance_ratio || [0, 0];
    const pc1Pct = (numOr(varRatios[0]) * 100).toFixed(1);
    const pc2Pct = (numOr(varRatios[1]) * 100).toFixed(1);
    const cumPct = (numOr(model.cumulative_variance_2d) * 100).toFixed(1);

    const W = 760;
    const H = 410;
    const m = { top: 32, right: 36, bottom: 56, left: 74 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    const maxAbsX = Math.max(Math.abs(Math.min(...xs)), Math.abs(Math.max(...xs)), 1e-6);
    const maxAbsY = Math.max(Math.abs(Math.min(...ys)), Math.abs(Math.max(...ys)), 1e-6);
    const xScale = computeTicks(-maxAbsX, maxAbsX, 5);
    const yScale = computeTicks(-maxAbsY, maxAbsY, 5);
    const sx = (v) => m.left + ((v - xScale.min) / (xScale.max - xScale.min)) * plotW;
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;

    const svg = makeChartSvg(
      W,
      H,
      "assoc-pca-biplot",
      `Standardized 2D PCA biplot explaining ${cumPct}% variance across ${model.n_features} numeric measures`
    );

    sLine(svg, m.left, m.top, m.left, m.top + plotH, { sw: 1.75 });
    sLine(svg, m.left, m.top + plotH, m.left + plotW, m.top + plotH, { sw: 1.75 });
    for (const tv of xScale.ticks) {
      sLine(svg, sx(tv), m.top + plotH, sx(tv), m.top + plotH + 6, { sw: 1.5 });
      sText(svg, sx(tv), m.top + plotH + 20, fmtNum(tv), { anchor: "middle", size: 10.5 });
    }
    for (const tv of yScale.ticks) {
      sLine(svg, m.left - 6, sy(tv), m.left, sy(tv), { sw: 1.5 });
      sText(svg, m.left - 10, sy(tv) + 4, fmtNum(tv), { anchor: "end", size: 10.5 });
    }
    sText(svg, m.left + plotW / 2, H - 12, `PC1 (${pc1Pct}% variance)`, {
      anchor: "middle",
      size: 12,
      bold: true,
    });
    const yLbl = sText(svg, 18, m.top + plotH / 2, `PC2 (${pc2Pct}% variance)`, {
      anchor: "middle",
      size: 12,
      bold: true,
    });
    yLbl.setAttribute("transform", `rotate(-90 18 ${m.top + plotH / 2})`);

    // Origin crosshairs.
    const ox = sx(0);
    const oy = sy(0);
    sLine(svg, m.left, oy, m.left + plotW, oy, { stroke: "var(--border-subtle)", sw: 1, dash: "4 3" });
    sLine(svg, ox, m.top, ox, m.top + plotH, { stroke: "var(--border-subtle)", sw: 1, dash: "4 3" });

    const groupLabels = model.group_labels || [];
    const hasGroups = groupLabels.length > 0;
    for (const [p1, p2, gIdx, srcRow] of pts) {
      const useG = hasGroups && gIdx >= 0;
      const color = useG ? seriesColor(gIdx) : "var(--ink)";
      const kind = useG ? seriesKind(gIdx) : "circle-solid";
      const gTxt = useG && groupLabels[gIdx] ? ` (${groupLabels[gIdx]})` : "";
      appendShapeMarker(
        svg,
        kind,
        sx(p1),
        sy(p2),
        3.5,
        `Row ${srcRow}: PC1=${p1.toFixed(2)}, PC2=${p2.toFixed(2)}${gTxt}`,
        null,
        color
      );
    }

    // Scaled loading vectors (top 8 attributes by magnitude).
    if (assocRenderCtx.showOverlay && loadings.length > 0) {
      const maxMag = Math.max(...loadings.map((l) => numOr(l.magnitude, 0)), 1e-6);
      const scaleX = (maxAbsX * 0.78) / maxMag;
      const scaleY = (maxAbsY * 0.78) / maxMag;
      for (const l of loadings.slice(0, 8)) {
        const vx = sx(numOr(l.pc1) * scaleX);
        const vy = sy(numOr(l.pc2) * scaleY);
        sLine(svg, ox, oy, vx, vy, { stroke: "var(--accent-blue)", sw: 2 });
        sMarker(svg, "diamond-hollow", vx, vy, 3.6, "var(--accent-blue)");
        const dx = vx >= ox ? 6 : -6;
        const dy = vy >= oy ? 11 : -5;
        sText(svg, vx + dx, vy + dy, truncateLabel(l.label, 14), {
          anchor: vx >= ox ? "start" : "end",
          size: 10,
          bold: true,
          fill: "var(--accent-blue)",
        });
      }
    }

    if (hasGroups) {
      drawColoredLegend(
        svg,
        groupLabels.slice(0, SERIES_COUNT).map((lbl, idx) => ({
          kind: seriesKind(idx),
          color: seriesColor(idx),
          label: truncateLabel(lbl, 14),
        })),
        m.left + plotW,
        16
      );
    }

    assocRenderTargets.svgHost.appendChild(svg);

    renderInferenceStrip([
      { label: "Complete Cases", value: `${model.n_complete} / ${model.total_rows}` },
      { label: "Features", value: String(model.n_features) },
      { label: "PC1", value: `${pc1Pct}%` },
      { label: "PC2", value: `${pc2Pct}%` },
      { label: "2D Cumulative", value: `${cumPct}%` },
    ]);
    assocRenderTargets.figcaption.textContent = `Standardized SVD PCA biplot on ${model.n_complete} complete-case rows (${model.n_excluded} rows with missing values excluded). Blue vectors show top attribute loadings.`;

    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const h of ["Attribute", "PC1 Loading", "PC2 Loading", "2D Magnitude"]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = h;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const l of loadings) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = l.label;
      tr.appendChild(th);
      for (const [lbl, val] of [
        ["PC1 Loading", l.pc1.toFixed(4)],
        ["PC2 Loading", l.pc2.toFixed(4)],
        ["2D Magnitude", l.magnitude.toFixed(4)],
      ]) {
        const td = document.createElement("td");
        td.dataset.label = lbl;
        td.textContent = val;
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    assocRenderTargets.summaryTable.appendChild(thead);
    assocRenderTargets.summaryTable.appendChild(tbody);
  }

  function renderScatterSvg(rows, xAttr, yAttr, attrMap) {
    const W = 760;
    const H = 390;
    const m = { top: 28, right: 32, bottom: 58, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const useLogX = Boolean(assocRenderCtx.logX);
    const useLogY = Boolean(assocRenderCtx.logY);
    const shapeAttr = assocRenderCtx.assocShape ? attrMap.get(assocRenderCtx.assocShape) : null;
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
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const xs = points.map((pt) => pt.x);
    const ys = points.map((pt) => pt.y);
    const xScale = computeTicks(Math.min(...xs), Math.max(...xs), 5);
    const yScale = computeTicks(Math.min(...ys), Math.max(...ys), 5);
    const sx = (v) => m.left + ((v - xScale.min) / (xScale.max - xScale.min)) * plotW;
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;

    const svg = makeChartSvg(
      W,
      H,
      "assoc-svg-title",
      `Scatter plot of ${formatAttrLabel(yAttr)} versus ${formatAttrLabel(xAttr)} (${points.length} plotted points)`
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
        ? (assocRenderCtx.visibility.numeric_associations || []).find(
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

    if (fitOk && assocRenderCtx.showOverlay && slope !== null && intercept !== null) {
      const x1 = Math.min(...xs);
      const x2 = Math.max(...xs);
      svg.appendChild(
        svgEl("line", {
          x1: sx(x1),
          y1: sy(slope * x1 + intercept),
          x2: sx(x2),
          y2: sy(slope * x2 + intercept),
          stroke: "var(--accent-blue)",
          "stroke-width": "2.5",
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
      appendShapeMarker(
        svg,
        shapeKind,
        sx(pt.x),
        sy(pt.y),
        markerRadius,
        info,
        null,
        shapeAttr ? seriesColor(shapeIdx) : "var(--ink)"
      );
    }

    if (shapeAttr && shapeOrder.length > 0) {
      drawColoredLegend(
        svg,
        shapeOrder.slice(0, SERIES_COUNT).map((k, idx) => ({
          kind: seriesKind(idx),
          color: seriesColor(idx),
          label: truncateLabel(k, 14),
        })),
        m.left + plotW,
        16
      );
    }

    assocRenderTargets.svgHost.appendChild(svg);

    const logNote = excludedNonPos > 0 ? ` · ${excludedNonPos} <=0 excluded for log` : "";
    const rhoStr =
      spearmanRho !== null && spearmanRho !== undefined ? ` · Spearman ρ=${spearmanRho.toFixed(3)}` : "";
    const statsSummary = fitOk
      ? `n=${nPairedDisplay} paired (${nExcludedDisplay} NULL excluded${logNote}) · Pearson r=${pearsonR.toFixed(3)}${rhoStr} · OLS slope=${fmtNum(slope)}`
      : `n=${nPairedDisplay} paired (${nExcludedDisplay} NULL excluded${logNote}) · Linear fit withheld (constant axis or n < 3)`;
    assocRenderTargets.figcaption.textContent = statsSummary;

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
    renderKeyValueSummaryTable(assocRenderTargets.summaryTable, tablePairs);
  }

  function renderGroupedStripSvg(rows, groupAttr, measureAttr) {
    const W = 760;
    const H = 390;
    const m = { top: 28, right: 32, bottom: 68, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const serverMatch = (assocRenderCtx.visibility.grouped_associations || []).find(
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
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const minY = Math.min(...summaryRows.map((r) => r.min));
    const maxY = Math.max(...summaryRows.map((r) => r.max));
    const yScale = computeTicks(minY, maxY, 5);
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;
    const laneW = plotW / summaryRows.length;

    const svg = makeChartSvg(
      W,
      H,
      "assoc-svg-title",
      `Grouped distribution of ${formatAttrLabel(measureAttr)} across ${groupAttr.original_name} (${nValidTotal} observations)`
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
    const pointCenterShift = assocRenderCtx.showOverlay ? -Math.min(12, laneW * 0.14) : 0;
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
      sMarker(
        svg,
        seriesKind(gIdx),
        laneCenter - (shortName.length * 10.5 * 0.62) / 2 - 9,
        m.top + plotH + 18,
        4.2,
        seriesColor(gIdx)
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
        appendShapeMarker(svg, seriesKind(gIdx), px, py, 3.4, info, null, seriesColor(gIdx));
      }

      if (assocRenderCtx.showOverlay) {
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
              stroke: "var(--accent-blue)",
              "stroke-width": "2",
            })
          );
          svg.appendChild(
            svgEl("line", {
              x1: sxPos - 5,
              y1: yHi,
              x2: sxPos + 5,
              y2: yHi,
              stroke: "var(--accent-blue)",
              "stroke-width": "2",
            })
          );
          svg.appendChild(
            svgEl("line", {
              x1: sxPos - 5,
              y1: yLo,
              x2: sxPos + 5,
              y2: yLo,
              stroke: "var(--accent-blue)",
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
            stroke: "var(--accent-blue)",
            "stroke-width": "3.2",
          })
        );
      }
    });

    assocRenderTargets.svgHost.appendChild(svg);

    const groupScope = groupsTruncated
      ? `Showing top ${summaryRows.length} of ${totalGroups} groups by count`
      : `${summaryRows.length} groups`;
    const etaNote = etaSquared !== null ? ` · η²=${etaSquared.toFixed(3)}` : "";
    assocRenderTargets.figcaption.textContent = `${nValidTotal} valid observations (${nExcludedTotal} NULL excluded) · ${groupScope}${etaNote}. Group markers pair color with shape (● □ △ ◇ + ×); Mean ± 1 SD is drawn in blue beside the points.`;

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
    assocRenderTargets.summaryTable.appendChild(thead);
    assocRenderTargets.summaryTable.appendChild(tbody);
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

    const groupAttr = assocRenderCtx.assocShape ? attrMap.get(assocRenderCtx.assocShape) : null;
    const serverMatch =
      !groupAttr
        ? (assocRenderCtx.visibility.temporal_associations || []).find(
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
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    // Collect observation points if overlay checked (for overall mode).
    const obsPoints = [];
    if (assocRenderCtx.showOverlay && !groupAttr) {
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

    const svg = makeChartSvg(
      W,
      H,
      "assoc-svg-title",
      `Temporal trend of ${formatAttrLabel(measureAttr)} over ${timeAttr.original_name}`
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
          stroke: seriesColor(sIdx),
          "stroke-width": "2.5",
          "stroke-dasharray": dash || null,
        })
      );
      const shapeKind = SHAPE_KINDS[sIdx % SHAPE_KINDS.length];
      for (const p of s.points) {
        const info = `${s.name} · ${timeAttr.original_name}=${p.x_label}: mean=${fmtNum(p.mean)} ± ${fmtNum(p.sd)} (n=${p.n})`;
        appendShapeMarker(svg, shapeKind, sx(p.x), sy(p.mean), 4.5, info, null, seriesColor(sIdx));
      }
    });

    if (seriesList.length > 1) {
      drawColoredLegend(
        svg,
        seriesList.slice(0, SERIES_COUNT).map((ser, idx) => ({
          kind: seriesKind(idx),
          color: seriesColor(idx),
          label: truncateLabel(ser.name, 14),
        })),
        m.left + plotW,
        16
      );
    }

    assocRenderTargets.svgHost.appendChild(svg);

    const rhoNote =
      trendRho !== null && trendRho !== undefined ? ` · Spearman trend ρ=${trendRho.toFixed(3)}` : "";
    assocRenderTargets.figcaption.textContent = `${nValid} valid observations across ${orderedTicks.length} ordered timepoints (${nExcluded} NULL excluded)${rhoNote}.`;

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
    assocRenderTargets.summaryTable.appendChild(thead);
    assocRenderTargets.summaryTable.appendChild(tbody);
  }

  // CATEGORICAL x CATEGORICAL BREAKDOWN SVG MODE (Pure Monochrome Hatch Patterns)
  function renderCategoricalBreakdownSvg(rows, rowAttr, colAttr) {
    const serverMatch = (assocRenderCtx.visibility.categorical_associations || []).find(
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
      assocRenderTargets.svgHost.appendChild(p);
      assocRenderTargets.figcaption.textContent = "";
      return;
    }

    const W = 760;
    const rowH = 38;
    const topPad = 42;
    const labelW = 150;
    const rightPad = 86;
    const plotW = W - labelW - rightPad;
    const H = Math.max(180, topPad + matrix.length * rowH + 28);

    const svg = makeChartSvg(
      W,
      H,
      "assoc-svg-title",
      `Categorical breakdown of ${rowAttr.original_name} by ${colAttr.original_name}`
    );

    // Pure monochrome SVG fill patterns for stacked segments (unique IDs per chart instance).
    const patDiagId = nextSvgId("pat-diag");
    const patDotsId = nextSvgId("pat-dots");
    const patCrossId = nextSvgId("pat-cross");
    const patHorizId = nextSvgId("pat-horiz");
    const defs = svgEl("defs");
    const pDiag = svgEl("pattern", {
      id: patDiagId,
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
      id: patDotsId,
      width: 6,
      height: 6,
      patternUnits: "userSpaceOnUse",
    });
    pDots.appendChild(svgEl("rect", { width: 6, height: 6, fill: "var(--surface)" }));
    pDots.appendChild(svgEl("circle", { cx: 3, cy: 3, r: 1.4, fill: "var(--ink)" }));
    defs.appendChild(pDots);

    const pCross = svgEl("pattern", {
      id: patCrossId,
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
      id: patHorizId,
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
      `url(#${patDiagId})`,
      "var(--surface)",
      `url(#${patDotsId})`,
      `url(#${patCrossId})`,
      `url(#${patHorizId})`,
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

    assocRenderTargets.svgHost.appendChild(svg);

    const vNote = cramersV !== null ? ` · Cramér's V=${cramersV.toFixed(3)}` : "";
    const truncNote =
      rowsTrunc || colsTrunc
        ? ` · Showing top ${matrix.length}/${totalRowGroups} rows × ${colKeys.length}/${totalColGroups} cols`
        : "";
    assocRenderTargets.figcaption.textContent = `${nValid} paired observations (${nExcluded} NULL excluded)${vNote}${truncNote}.`;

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
    assocRenderTargets.summaryTable.appendChild(thead);
    assocRenderTargets.summaryTable.appendChild(tbody);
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
  let distRenderTargets = {
    roleBadge: el.distRoleBadge,
    kpiTotal: el.kpiTotal,
    kpiValid: el.kpiValid,
    kpiZero: el.kpiZero,
    kpiNull: el.kpiNull,
    svgHost: el.distSvgHost,
    figcaption: el.distFigcaption,
    summaryTable: el.distSummaryTable,
  };

  function makeDistModelCacheKey(targetId, colName) {
    return `dist::${targetId || ""}::${colName || ""}`;
  }

  function buildDistCacheKey(colName) {
    return makeDistModelCacheKey(state.activeTargetId, colName);
  }

  function getDistModelIfCurrent(colName) {
    const key = buildDistCacheKey(colName);
    if (state.distModelData && state.distModelKey === key) return state.distModelData;
    if (state.modelCache.has(key)) {
      const cached = state.modelCache.get(key);
      state.distModelKey = key;
      state.distModelData = cached;
      return cached;
    }
    return null;
  }

  async function fetchDistModel(colName) {
    if (!state.activeTargetId || !colName) return;
    const key = buildDistCacheKey(colName);
    if (state.modelCache.has(key)) {
      state.distModelKey = key;
      state.distModelData = state.modelCache.get(key);
      renderDistributionCard(true);
      return;
    }

    if (state.distAbortCtl) {
      state.distAbortCtl.abort();
    }
    const ctl = new AbortController();
    state.distAbortCtl = ctl;
    state.distReqSeq += 1;
    const seq = state.distReqSeq;
    try {
      const data = await apiJson(
        `/api/targets/${encodeURIComponent(state.activeTargetId)}/model?mode=distribution&x=${encodeURIComponent(colName)}`,
        { signal: ctl.signal }
      );
      state.modelCache.set(key, data);
      if (seq !== state.distReqSeq) return;
      state.distModelKey = key;
      state.distModelData = data;
      renderDistributionCard(true);
    } catch (err) {
      if (err && err.isCancelled) return;
    }
  }

  function formatDistMomentSuffix(distModel) {
    if (!distModel) return "";
    const parts = [];
    if (distModel.skewness !== null && distModel.skewness !== undefined) {
      parts.push(`Skew=${distModel.skewness.toFixed(2)}`);
    }
    if (distModel.excess_kurtosis !== null && distModel.excess_kurtosis !== undefined) {
      parts.push(`Kurt=${distModel.excess_kurtosis.toFixed(2)}`);
    }
    if (distModel.normality_p !== null && distModel.normality_p !== undefined) {
      parts.push(`JB p=${fmtP(distModel.normality_p)}`);
    }
    if (distModel.iqr_outlier_count > 0) {
      parts.push(`IQR outliers=${distModel.iqr_outlier_count}`);
    }
    return parts.length > 0 ? ` · ${parts.join(", ")}` : "";
  }

  function renderDistributionSummaryTable(tableEl, attr, serverHist, summary, distModel, distMode) {
    if (!tableEl || !attr) return;
    clearNode(tableEl);
    const pairs = [
      ["Attribute", formatAttrLabel(attr)],
      ["Role / Type", `[${attr.role.toUpperCase()}] ${attr.sqlite_type} / ${attr.logical_type}`],
      ["Total Rows", String(attr.n_total)],
      ["Valid Non-Null", String(attr.n_non_null)],
      ["Explicit Zero (=0)", String(attr.n_zero)],
      ["Missing (NULL)", String(attr.n_null)],
      ["Distinct Non-Null", String(attr.n_distinct)],
    ];
    const nCensored = attr.n_censored || (serverHist && serverHist.n_censored) || 0;
    if (nCensored > 0) {
      pairs.push(["Censored Non-Numeric Tokens", `${nCensored} (raw TEXT preserved)`]);
    }
    if (summary) {
      pairs.push(["Mean", fmtNum(summary.mean)]);
      pairs.push(["Sample SD", fmtNum(summary.stddev)]);
      pairs.push(["Median", fmtNum(summary.median)]);
      pairs.push(["IQR [Q25, Q75]", `[${fmtNum(summary.p25)}, ${fmtNum(summary.p75)}]`]);
      pairs.push(["Min .. Max", `${fmtNum(summary.min)} .. ${fmtNum(summary.max)}`]);
    }
    if (distModel) {
      if (distModel.skewness !== null && distModel.skewness !== undefined) {
        pairs.push(["Skewness", distModel.skewness.toFixed(3)]);
      }
      if (distModel.excess_kurtosis !== null && distModel.excess_kurtosis !== undefined) {
        pairs.push(["Excess Kurtosis", distModel.excess_kurtosis.toFixed(3)]);
      }
      if (distModel.normality_p !== null && distModel.normality_p !== undefined) {
        pairs.push(["Jarque–Bera Normality p", fmtP(distModel.normality_p)]);
      }
      if (distModel.iqr_outlier_count !== null && distModel.iqr_outlier_count !== undefined) {
        pairs.push(["IQR Outliers", String(distModel.iqr_outlier_count)]);
      }
      if (distMode === "ecdf" && distModel.km_curve) {
        const km = distModel.km_curve;
        pairs.push([
          "Curve Mode",
          distModel.has_right_censoring ? "Kaplan–Meier S(t)" : "Empirical CDF F(x)",
        ]);
        pairs.push(["Observed / Events", `${km.n_obs} (${km.n_events} events, ${km.n_right_censored} right-censored)`]);
        if (km.median_survival !== null && km.median_survival !== undefined) {
          pairs.push(["Median Survival S(t)=0.5", fmtNum(km.median_survival)]);
        }
      }
    }
    if (distMode !== "ecdf" && serverHist && Array.isArray(serverHist.bins) && serverHist.bins.length > 0) {
      serverHist.bins.forEach((b, idx) => {
        pairs.push([
          `Bin ${idx + 1} [${fmtNum(b.start)} .. ${fmtNum(b.end)}]`,
          String(b.count),
        ]);
      });
    } else if (!summary && Array.isArray(attr.top_values) && attr.top_values.length > 0) {
      for (const tv of attr.top_values.slice(0, 8)) {
        pairs.push([`Value "${tv.value}"`, `${tv.count} (${Math.round(tv.ratio * 100)}%)`]);
      }
    }
    renderKeyValueSummaryTable(tableEl, pairs);
  }

  function renderDistributionViewInto(targets, ctx) {
    const prevTargets = distRenderTargets;
    distRenderTargets = targets;
    try {
      clearNode(targets.svgHost);
      if (targets.summaryTable) clearNode(targets.summaryTable);
      if (!ctx.visibility) return;

      const desc = ctx.visibility.descriptor;
      const rows = ctx.visibility.rows;
      const attrs = allAttributesOf(desc);
      const attr = attrs.find((a) => a.column_name === ctx.distCol) || attrs[0];
      if (!attr) {
        const p = document.createElement("p");
        p.className = "empty-inline";
        p.textContent = "Attribute is unavailable for this target.";
        targets.svgHost.appendChild(p);
        targets.figcaption.textContent = "";
        return;
      }

      if (targets.roleBadge) {
        targets.roleBadge.textContent = `[${attr.role.toUpperCase()}] ${attr.sqlite_type} / ${attr.logical_type}`;
      }
      if (targets.kpiTotal) targets.kpiTotal.textContent = String(attr.n_total);
      if (targets.kpiValid) targets.kpiValid.textContent = String(attr.n_non_null);
      if (targets.kpiZero) targets.kpiZero.textContent = String(attr.n_zero);
      if (targets.kpiNull) targets.kpiNull.textContent = String(attr.n_null);

      const serverHist = (ctx.visibility.histograms || {})[attr.column_name];
      const summary = attr.numeric_summary || attr.censored_numeric_summary || null;
      const isNumericLike = Boolean(summary || serverHist);
      const distModel = ctx.distModel || null;
      const distMode = ctx.distMode || "hist";

      renderDistributionSummaryTable(
        targets.summaryTable,
        attr,
        serverHist,
        summary,
        distModel,
        distMode
      );

      if (distMode === "ecdf" && isNumericLike) {
        if (distModel && distModel.km_curve) {
          renderDistributionEcdfSvg(attr, distModel);
        } else {
          const p = document.createElement("p");
          p.className = "empty-inline";
          p.textContent = "Computing exact ECDF / Kaplan–Meier step curve…";
          targets.svgHost.appendChild(p);
          targets.figcaption.textContent = "";
        }
        return;
      }

      if (serverHist && serverHist.bins && serverHist.bins.length > 0) {
        renderServerHistogramSvg(attr, serverHist, summary);
        if (distModel) {
          targets.figcaption.textContent += formatDistMomentSuffix(distModel);
        }
      } else if (summary) {
        renderNumericHistogramFallbackSvg(attr, rows, summary);
        if (distModel) {
          targets.figcaption.textContent += formatDistMomentSuffix(distModel);
        }
      } else {
        renderCategoryBarsSvg(attr);
      }
    } finally {
      distRenderTargets = prevTargets;
    }
  }

  function renderDistributionCard(skipFetch = false) {
    if (!state.visibility) {
      clearNode(el.distSvgHost);
      if (el.distSummaryTable) clearNode(el.distSummaryTable);
      syncDashboardButtons();
      return;
    }

    const desc = state.visibility.descriptor;
    const attrs = allAttributesOf(desc);
    const attr = attrs.find((a) => a.column_name === state.distCol) || attrs[0];
    if (!attr) return;

    if (el.btnDistHist) {
      el.btnDistHist.setAttribute("aria-pressed", state.distMode === "hist" ? "true" : "false");
    }
    if (el.btnDistEcdf) {
      el.btnDistEcdf.setAttribute("aria-pressed", state.distMode === "ecdf" ? "true" : "false");
    }

    const serverHist = (state.visibility.histograms || {})[attr.column_name];
    const summary = attr.numeric_summary || attr.censored_numeric_summary || null;
    const isNumericLike = Boolean(summary || serverHist);
    const distModel = getDistModelIfCurrent(attr.column_name);
    if (!skipFetch && isNumericLike && !distModel) {
      fetchDistModel(attr.column_name);
    }

    syncDashboardButtons();

    renderDistributionViewInto(
      {
        roleBadge: el.distRoleBadge,
        kpiTotal: el.kpiTotal,
        kpiValid: el.kpiValid,
        kpiZero: el.kpiZero,
        kpiNull: el.kpiNull,
        svgHost: el.distSvgHost,
        figcaption: el.distFigcaption,
        summaryTable: el.distSummaryTable,
      },
      {
        visibility: state.visibility,
        distModel,
        distCol: attr.column_name,
        distMode: state.distMode,
      }
    );
  }

  function renderDistributionEcdfSvg(attr, distModel) {
    const km = distModel.km_curve || {};
    const pts = km.points || [];
    if (pts.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No numeric or censored observations for ECDF / Kaplan–Meier on ${attr.original_name}.`;
      distRenderTargets.svgHost.appendChild(p);
      distRenderTargets.figcaption.textContent = "";
      return;
    }

    const survivalMode = Boolean(distModel.has_right_censoring);
    const W = 540;
    const H = 266;
    const m = { top: 26, right: 24, bottom: 50, left: 54 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const ts = pts.map((p) => p.t);
    const xScale = computeTicks(Math.min(...ts), Math.max(...ts), 5);
    const sx = (v) => m.left + ((v - xScale.min) / (xScale.max - xScale.min)) * plotW;
    const sy = (p) => m.top + plotH - Math.max(0, Math.min(1, p)) * plotH;

    const svg = makeChartSvg(
      W,
      H,
      "dist-ecdf-title",
      `${survivalMode ? "Kaplan–Meier survival curve" : "Empirical CDF"} for ${formatAttrLabel(attr)}`
    );

    sLine(svg, m.left, m.top, m.left, m.top + plotH, { sw: 1.75 });
    sLine(svg, m.left, m.top + plotH, m.left + plotW, m.top + plotH, { sw: 1.75 });

    for (const pTick of [0, 0.25, 0.5, 0.75, 1]) {
      const py = sy(pTick);
      sLine(svg, m.left - 5, py, m.left, py, { sw: 1.3 });
      sText(svg, m.left - 9, py + 4, `${Math.round(pTick * 100)}%`, { anchor: "end", size: 9.5 });
    }
    for (const tv of xScale.ticks) {
      const px = sx(tv);
      sLine(svg, px, m.top + plotH, px, m.top + plotH + 5, { sw: 1.3 });
      sText(svg, px, m.top + plotH + 19, fmtNum(tv), { anchor: "middle", size: 9.5 });
    }
    sText(svg, m.left + plotW / 2, H - 8, formatAttrLabel(attr), {
      anchor: "middle",
      size: 11,
      bold: true,
    });
    const yLbl = sText(
      svg,
      14,
      m.top + plotH / 2,
      survivalMode ? "Survival S(t)" : "Cumulative F(x)",
      { anchor: "middle", size: 10.5, bold: true }
    );
    yLbl.setAttribute("transform", `rotate(-90 14 ${m.top + plotH / 2})`);

    const buildStepCoords = (getY, startY) => {
      const coords = [];
      let prevY = startY;
      const firstX = sx(pts[0].t);
      coords.push(`${sx(xScale.min).toFixed(1)},${sy(prevY).toFixed(1)}`);
      coords.push(`${firstX.toFixed(1)},${sy(prevY).toFixed(1)}`);
      for (const pt of pts) {
        const px = sx(pt.t);
        const ny = getY(pt);
        coords.push(`${px.toFixed(1)},${sy(prevY).toFixed(1)}`);
        coords.push(`${px.toFixed(1)},${sy(ny).toFixed(1)}`);
        prevY = ny;
      }
      return coords.join(" ");
    };

    const startVal = survivalMode ? 1.0 : 0.0;
    const getMain = (pt) => (survivalMode ? pt.survival : pt.cdf);
    const getLo = (pt) => (survivalMode ? pt.surv_ci95_low : 1.0 - pt.surv_ci95_high);
    const getHi = (pt) => (survivalMode ? pt.surv_ci95_high : 1.0 - pt.surv_ci95_low);

    svg.appendChild(
      svgEl("polyline", {
        points: buildStepCoords(getHi, startVal),
        fill: "none",
        stroke: "var(--accent-blue)",
        "stroke-width": "1.2",
        "stroke-dasharray": "4 3",
      })
    );
    svg.appendChild(
      svgEl("polyline", {
        points: buildStepCoords(getLo, startVal),
        fill: "none",
        stroke: "var(--accent-blue)",
        "stroke-width": "1.2",
        "stroke-dasharray": "4 3",
      })
    );
    svg.appendChild(
      svgEl("polyline", {
        points: buildStepCoords(getMain, startVal),
        fill: "none",
        stroke: "var(--accent-blue)",
        "stroke-width": "2.4",
      })
    );

    // Tick marks for right-censored observations.
    for (const pt of pts) {
      if (pt.censored > 0) {
        sMarker(svg, "plus-stroke", sx(pt.t), sy(getMain(pt)), 4, "var(--accent-red)");
      }
    }

    if (survivalMode && km.median_survival !== null && km.median_survival !== undefined) {
      const mx = sx(km.median_survival);
      sLine(svg, m.left, sy(0.5), mx, sy(0.5), { stroke: "var(--accent-red)", sw: 1.3, dash: "4 3" });
      sLine(svg, mx, sy(0.5), mx, m.top + plotH, { stroke: "var(--accent-red)", sw: 1.3, dash: "4 3" });
      sPill(svg, m.left + plotW - 4, 16, `[MEDIAN S(t)=${fmtNum(km.median_survival)}]`, "var(--accent-red)", {
        anchor: "end",
        size: 9.5,
      });
    } else if (distModel.n_left_censored > 0) {
      sPill(svg, m.left + plotW - 4, 16, `[<LOD ${distModel.n_left_censored}]`, "var(--accent-yellow)", {
        anchor: "end",
        size: 9.5,
        dash: "3 2",
      });
    }

    distRenderTargets.svgHost.appendChild(svg);
    const kindTxt = survivalMode
      ? `Kaplan–Meier S(t) · n=${km.n_obs} (${km.n_events} events, ${km.n_right_censored} right-censored [+]) · Dashed = Greenwood 95% CI`
      : `Exact ECDF F(x) · n=${km.n_obs} · Dashed = Greenwood 95% CI`;
    distRenderTargets.figcaption.textContent = `${kindTxt}${formatDistMomentSuffix(distModel)}`;
  }

  function renderServerHistogramSvg(attr, hist, summaryObj) {
    const W = 540;
    const H = 260;
    const m = { top: 26, right: 20, bottom: 54, left: 48 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const svg = makeChartSvg(W, H, "dist-svg-title", `Histogram of ${formatAttrLabel(attr)}`);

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
        stroke: "var(--accent-blue)",
        "stroke-width": "2.5",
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
          fill: "var(--accent-blue)",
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

    distRenderTargets.svgHost.appendChild(svg);

    const nCensored = attr.n_censored || hist.n_censored || 0;
    const censoredNote =
      hist.is_censored || nCensored > 0
        ? ` · Censored non-numeric tokens: ${nCensored} (raw TEXT preserved)`
        : "";
    if (hist.is_censored || nCensored > 0) {
      sPill(svg, W - 10, 18, `[<LOD] ${nCensored} censored`, "var(--accent-yellow)", {
        anchor: "end",
        size: 10,
        dash: "3 2",
      });
    }
    distRenderTargets.figcaption.textContent = `Mean=${fmtNum(ns.mean)}, SD=${fmtNum(ns.stddev)}, Median=${fmtNum(medV)}, IQR=[${fmtNum(ns.p25)}, ${fmtNum(ns.p75)}]${censoredNote}`;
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

    const svg = makeChartSvg(
      W,
      H,
      "dist-svg-title",
      `Top value frequencies for ${attr.original_name}`
    );

    if (items.length === 0) {
      distRenderTargets.svgHost.appendChild(svg);
      distRenderTargets.figcaption.textContent = "All values are NULL.";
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

    distRenderTargets.svgHost.appendChild(svg);
    distRenderTargets.figcaption.textContent = `Showing top ${items.length} of ${attr.n_distinct} distinct non-null values.`;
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
    renderRelationalPanel();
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
      clearNode(el.alignPlanPreview);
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
      renderAlignPlanPreview(plan, dsIds);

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
      clearNode(el.alignPlanPreview);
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
      clearNode(el.linkPlanPreview);
      el.btnLinkSubmit.disabled = false;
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
      renderLinkPlanPreview(spec && diag ? plan : null);
      if (!spec || !diag) {
        el.btnLinkSubmit.disabled = false;
        el.linkPlanSummary.textContent = "No matching join key auto-detected. Open options below to select keys manually.";
        return;
      }

      const lk = spec.left_keys.length > 1 ? `(${spec.left_keys.join(", ")})` : spec.left_keys[0];
      const rk = spec.right_keys.length > 1 ? `(${spec.right_keys.join(", ")})` : spec.right_keys[0];
      const pct = Math.round(diag.left_coverage_ratio * 100);
      const maxMnRows = plan.max_mn_result_rows || 250000;
      const capExceeded =
        Boolean(plan.mn_cap_exceeded) ||
        (diag.cardinality === "M:N" && diag.result_rows > maxMnRows);

      if (capExceeded) {
        el.linkMnWrap.hidden = true;
        el.linkAllowMn.checked = false;
        el.btnLinkSubmit.disabled = true;
        el.linkPlanSummary.textContent = `${lk} ↔ ${rk} · M:N Cartesian fan-out (${diag.left_rows.toLocaleString()} → ${diag.result_rows.toLocaleString()} rows) exceeds the ${maxMnRows.toLocaleString()}-row safety cap. Override join keys below with a specific entity key.`;
        logWarn(
          `Link preview ${leftId} ↔ ${rightId} blocked by M:N safety cap (${diag.left_rows} → ${diag.result_rows} rows > ${maxMnRows}).`,
          `link-cap:${leftId}:${rightId}:${lk}:${rk}`
        );
      } else {
        el.btnLinkSubmit.disabled = false;
        el.linkPlanSummary.textContent =
          plan.summary ||
          `${lk} ↔ ${rk} · ${diag.cardinality} · ${pct}% matched (${diag.left_matched_rows}/${diag.left_rows} rows)`;

        if (diag.fan_out_detected || diag.cardinality === "M:N") {
          el.linkMnWrap.hidden = false;
          el.linkMnLabel.textContent = `Allow ${diag.cardinality} row fan-out (${diag.left_rows.toLocaleString()} → ${diag.result_rows.toLocaleString()} rows)`;
          logWarn(
            `Link preview ${leftId} ↔ ${rightId} detected ${diag.cardinality} fan-out (${diag.left_rows} → ${diag.result_rows} rows).`,
            `link-mn:${leftId}:${rightId}:${lk}:${rk}`
          );
        } else {
          el.linkAllowMn.checked = false;
        }
      }

      for (const w of diag.warnings || []) {
        logWarn(`Link ${leftId} ↔ ${rightId}: ${w}`, `link-w:${leftId}:${rightId}:${w}`);
      }
    } catch (err) {
      state.linkPlan = null;
      clearNode(el.linkPlanPreview);
      el.btnLinkSubmit.disabled = false;
      el.linkPlanSummary.textContent = `No automatic join key detected (${err.message}).`;
    }
  }

  function renderOrganizeBuilders() {
    const ws = state.workspace;
    if (!ws) return;
    refreshUpset();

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
    if (state.isLoading) return;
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

      let createdTitle = "";
      await runBlockingTask(
        {
          title: "Materializing combined view",
          counter: `${dsIds.length} datasets · aligned union`,
          stage: "Building aligned union view…",
        },
        async (ctl) => {
          ctl.creep(0, 70);
          const data = await apiJson("/api/views/align", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
            signal: ctl.signal,
          });
          ctl.stopCreep();
          logOk(
            `Created combined view '${data.descriptor.title}' (${data.descriptor.row_count} rows).`
          );
          createdTitle = data.descriptor.title;
          el.alignTitle.value = "";
          ctl.set(80, "Rendering visibility graphs…", `${data.descriptor.row_count} rows materialized`);
          ctl.creep(80, 98);
          await applyWorkspaceUpdate(data.workspace, data.descriptor.target_id, ctl.signal);
          ctl.stopCreep();
          ctl.set(100, "Done");
        }
      );
      selectTabByPanel("panel-graphs");
      if (createdTitle) announce(`Created combined view ${createdTitle}.`);
    } catch (err) {
      if (err && err.isCancelled) {
        logWarn("Combined view creation cancelled by user.");
      } else {
        logError(err.message);
      }
    } finally {
      el.btnAlignSubmit.disabled = false;
    }
  });

  el.linkForm.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    if (state.isLoading) return;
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

      let createdTitle = "";
      await runBlockingTask(
        {
          title: "Materializing linked view",
          counter: `${leftId} ↔ ${rightId} · entity link`,
          stage: "Joining on matched keys…",
        },
        async (ctl) => {
          ctl.creep(0, 70);
          const data = await apiJson("/api/views/link", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
            signal: ctl.signal,
          });
          ctl.stopCreep();
          logOk(`Created linked view '${data.descriptor.title}' (${data.descriptor.row_count} rows).`);
          createdTitle = data.descriptor.title;
          el.linkTitle.value = "";
          ctl.set(80, "Rendering visibility graphs…", `${data.descriptor.row_count} rows materialized`);
          ctl.creep(80, 98);
          await applyWorkspaceUpdate(data.workspace, data.descriptor.target_id, ctl.signal);
          ctl.stopCreep();
          ctl.set(100, "Done");
        }
      );
      selectTabByPanel("panel-graphs");
      if (createdTitle) announce(`Created linked view ${createdTitle}.`);
    } catch (err) {
      if (err && err.isCancelled) {
        logWarn("Linked view creation cancelled by user.");
      } else {
        logError(err.message);
      }
    } finally {
      const capExceeded = Boolean(state.linkPlan && state.linkPlan.mn_cap_exceeded);
      el.btnLinkSubmit.disabled = capExceeded;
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
    state.showResiduals = false;
    state.showDensityGrid = false;
    state.showDerivative = false;
    state.showCatHeatmap = false;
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
  if (el.modePca) {
    el.modePca.addEventListener("change", () => {
      if (el.modePca.checked) setModeAndRender("pca");
    });
  }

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

  if (el.assocTrendModel) {
    el.assocTrendModel.addEventListener("change", () => {
      state.trendModel = el.assocTrendModel.value;
      renderAssociationGraph(true);
    });
  }

  if (el.assocErrorMode) {
    el.assocErrorMode.addEventListener("change", () => {
      state.errorMode = el.assocErrorMode.value;
      renderAssociationGraph(true);
    });
  }

  if (el.btnToggleResiduals) {
    el.btnToggleResiduals.addEventListener("click", () => {
      state.showResiduals = !state.showResiduals;
      updateViewSwitchButtons();
      renderAssociationGraph(true);
    });
  }

  if (el.btnToggleDensity) {
    el.btnToggleDensity.addEventListener("click", () => {
      state.showDensityGrid = !state.showDensityGrid;
      updateViewSwitchButtons();
      renderAssociationGraph(true);
    });
  }

  if (el.btnToggleDerivative) {
    el.btnToggleDerivative.addEventListener("click", () => {
      state.showDerivative = !state.showDerivative;
      updateViewSwitchButtons();
      renderAssociationGraph(true);
    });
  }

  if (el.btnToggleHeatmap) {
    el.btnToggleHeatmap.addEventListener("click", () => {
      state.showCatHeatmap = !state.showCatHeatmap;
      updateViewSwitchButtons();
      renderAssociationGraph(true);
    });
  }

  el.assocOverlayToggle.addEventListener("change", () => {
    state.showOverlay = el.assocOverlayToggle.checked;
    renderAssociationGraph(true);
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

  if (el.btnDistHist) {
    el.btnDistHist.addEventListener("click", () => {
      state.distMode = "hist";
      renderDistributionCard();
    });
  }

  if (el.btnDistEcdf) {
    el.btnDistEcdf.addEventListener("click", () => {
      state.distMode = "ecdf";
      renderDistributionCard();
    });
  }

  el.btnJumpOrganize.addEventListener("click", () => {
    selectTabByPanel("panel-organize", { moveFocus: true });
  });

  // ---------------------------------------------------------------------------------------------
  // PRIMARY-COLOR VISUAL AID PRIMITIVES (color is always paired with a marker shape or line style)
  // ---------------------------------------------------------------------------------------------
  let svgUidCounter = 0;

  function nextSvgId(prefix) {
    svgUidCounter += 1;
    return `${prefix}-${svgUidCounter}`;
  }

  function seriesIndex(i) {
    return ((Math.trunc(i) % SERIES_COUNT) + SERIES_COUNT) % SERIES_COUNT;
  }

  function seriesColor(i) {
    return `var(--series-${seriesIndex(i) + 1})`;
  }

  function seriesKind(i) {
    return SHAPE_KINDS[seriesIndex(i)];
  }

  function seriesGlyph(i) {
    return SHAPE_GLYPHS[seriesIndex(i)];
  }

  function truncateLabel(text, maxLen) {
    const str = String(text);
    return str.length > maxLen ? `${str.slice(0, Math.max(1, maxLen - 1))}…` : str;
  }

  function sText(parent, x, y, text, opts = {}) {
    return parent.appendChild(
      svgEl(
        "text",
        {
          x,
          y,
          "text-anchor": opts.anchor || "start",
          "font-size": opts.size || 10.5,
          "font-weight": opts.bold ? "700" : null,
          "font-style": opts.italic ? "italic" : null,
          fill: opts.fill || "var(--ink)",
        },
        text
      )
    );
  }

  function sRect(parent, x, y, w, h, opts = {}) {
    return parent.appendChild(
      svgEl("rect", {
        x,
        y,
        width: Math.max(0, w),
        height: Math.max(0, h),
        fill: opts.fill || "none",
        stroke: opts.stroke || "none",
        "stroke-width": opts.sw || 1.5,
        "stroke-dasharray": opts.dash || null,
      })
    );
  }

  function sLine(parent, x1, y1, x2, y2, opts = {}) {
    return parent.appendChild(
      svgEl("line", {
        x1,
        y1,
        x2,
        y2,
        stroke: opts.stroke || "var(--ink)",
        "stroke-width": opts.sw || 1.5,
        "stroke-dasharray": opts.dash || null,
      })
    );
  }

  // Outlined badge (color on text + border, plus a literal bracket label). Returns rendered width.
  function sPill(parent, x, y, label, color, opts = {}) {
    const size = opts.size || 9.5;
    const w = Math.ceil(label.length * size * 0.62) + 10;
    const px = opts.anchor === "end" ? x - w : x;
    sRect(parent, px, y - 11, w, 15, { fill: "var(--surface)", stroke: color, sw: 1.5, dash: opts.dash });
    sText(parent, px + w / 2, y, label, { anchor: "middle", size, bold: true, fill: color });
    return w;
  }

  function sMarker(parent, kind, cx, cy, r, color) {
    return parent.appendChild(buildMarkerNode(kind, cx, cy, r, color));
  }

  // Legend row of marker + label items. Right-aligns at xRight; wraps nothing (callers keep items few).
  function drawColoredLegend(svg, items, xRight, y) {
    const widths = items.map((it) => 16 + String(it.label).length * 6.4 + 12);
    let x = xRight - widths.reduce((a, b) => a + b, 0);
    items.forEach((it, idx) => {
      sMarker(svg, it.kind, x + 6, y - 4, 4, it.color);
      sText(svg, x + 16, y, it.label, { size: 10.5, bold: true, fill: it.color });
      x += widths[idx];
    });
  }

  function makeChartSvg(W, H, idPrefix, titleText) {
    const id = nextSvgId(idPrefix);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-labelledby": id });
    svg.appendChild(svgEl("title", { id }, titleText));
    return svg;
  }

  function buildDataTableDetails(summaryText, headers, rows) {
    const details = document.createElement("details");
    details.className = "data-alt-details";
    const summary = document.createElement("summary");
    summary.textContent = summaryText;
    details.appendChild(summary);
    const wrap = document.createElement("div");
    wrap.className = "table-wrapper";
    wrap.tabIndex = 0;
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", summaryText);
    const table = document.createElement("table");
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const h of headers) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = h;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const tbody = document.createElement("tbody");
    for (const row of rows) {
      const tr = document.createElement("tr");
      row.forEach((val, idx) => {
        const cell = document.createElement(idx === 0 ? "th" : "td");
        if (idx === 0) cell.scope = "row";
        else cell.dataset.label = headers[idx];
        cell.textContent = val === null || val === undefined ? "--" : String(val);
        tr.appendChild(cell);
      });
      tbody.appendChild(tr);
    }
    table.appendChild(thead);
    table.appendChild(tbody);
    wrap.appendChild(table);
    details.appendChild(wrap);
    return details;
  }

  function makePill(label, tone, dashed = false) {
    const span = document.createElement("span");
    span.className = `pill pill-${tone}${dashed ? " pill-dashed" : ""}`;
    span.textContent = label;
    return span;
  }

  function numOr(value, fallback = 0) {
    return typeof value === "number" && Number.isFinite(value) ? value : fallback;
  }

  // ---------------------------------------------------------------------------------------------
  // [03] ENTITY OVERLAP UPSET MATRIX
  // ---------------------------------------------------------------------------------------------
  async function refreshUpset() {
    const ws = state.workspace;
    state.upsetSeq += 1;
    const seq = state.upsetSeq;
    if (!ws || ws.datasets.length < 2) {
      el.upsetCard.hidden = true;
      clearNode(el.upsetSvgHost);
      return;
    }
    try {
      const data = await apiJson("/api/views/upset");
      if (seq !== state.upsetSeq) return;
      renderUpsetSvg(data);
    } catch (err) {
      if (seq !== state.upsetSeq) return;
      el.upsetCard.hidden = true;
      clearNode(el.upsetSvgHost);
    }
  }

  function renderUpsetSvg(data) {
    clearNode(el.upsetSvgHost);
    el.upsetFigcaption.textContent = "";
    const dsets = data && Array.isArray(data.datasets) ? data.datasets : [];
    const inters = ((data && data.intersections) || []).slice(0, 16);
    if (dsets.length < 2 || inters.length === 0) {
      el.upsetCard.hidden = true;
      return;
    }
    el.upsetCard.hidden = false;
    const idxOf = new Map(dsets.map((d, i) => [d.dataset_id, i]));
    const W = 760;
    const leftW = 270;
    const legendH = 26;
    const barH = 132;
    const rowH = 28;
    const matrixTop = legendH + barH + 18;
    const H = matrixTop + dsets.length * rowH + 14;
    const colW = Math.min(46, (W - leftW - 20) / inters.length);
    const maxCount = Math.max(1, ...inters.map((it) => numOr(it.count)));
    const maxSet = Math.max(1, ...dsets.map((d) => numOr(d.distinct_entities)));

    const svg = makeChartSvg(
      W,
      H,
      "upset-title",
      `Entity overlap UpSet matrix across ${dsets.length} datasets with ${inters.length} intersections`
    );

    // Legend.
    sRect(svg, 8, 6, 12, 12, { fill: "var(--accent-blue)", stroke: "var(--accent-blue)" });
    sText(svg, 26, 16, "shared by 2+ datasets", { size: 10.5, bold: true, fill: "var(--accent-blue)" });
    sRect(svg, 196, 6, 12, 12, {
      fill: "var(--accent-yellow-fill)",
      stroke: "var(--accent-yellow)",
      dash: "3 2",
    });
    sText(svg, 214, 16, "◇ single-dataset orphan cohort", {
      size: 10.5,
      bold: true,
      fill: "var(--accent-yellow)",
    });

    // Row stripes + dataset names + set-size bars.
    dsets.forEach((d, j) => {
      const yTop = matrixTop + j * rowH;
      const yMid = yTop + rowH / 2;
      if (j % 2 === 0) sRect(svg, 0, yTop, W, rowH, { fill: "var(--surface-alt)" });
      sMarker(svg, seriesKind(j), 14, yMid, 4.5, seriesColor(j));
      sText(svg, 26, yMid + 4, truncateLabel(d.name, 15), { size: 10.5, bold: true });
      const barW = (numOr(d.distinct_entities) / maxSet) * 90;
      sRect(svg, 134, yMid - 6, barW, 12, { fill: seriesColor(j), stroke: seriesColor(j) });
      sText(svg, 134 + barW + 5, yMid + 4, String(numOr(d.distinct_entities)), {
        size: 10,
        fill: "var(--ink)",
      });
    });
    sLine(svg, leftW - 6, legendH, leftW - 6, matrixTop + dsets.length * rowH, {
      stroke: "var(--border-subtle)",
      sw: 1,
    });

    // Intersection bars, count labels, membership dots.
    inters.forEach((it, i) => {
      const cx = leftW + i * colW + colW / 2;
      const orphan = numOr(it.degree, (it.dataset_ids || []).length) === 1;
      const bw = Math.max(8, colW * 0.6);
      const bh = (numOr(it.count) / maxCount) * (barH - 20);
      const by = legendH + barH - bh;
      sRect(svg, cx - bw / 2, by, bw, bh, {
        fill: orphan ? "var(--accent-yellow-fill)" : "var(--accent-blue)",
        stroke: orphan ? "var(--accent-yellow)" : "var(--accent-blue)",
        sw: 1.75,
        dash: orphan ? "3 2" : null,
      });
      sText(svg, cx, Math.max(legendH + 10, by - 4), String(numOr(it.count)), {
        anchor: "middle",
        size: 10,
        bold: true,
        fill: orphan ? "var(--accent-yellow)" : "var(--accent-blue)",
      });

      const members = (it.dataset_ids || []).map((id) => idxOf.get(id)).filter((v) => v !== undefined);
      const memberSet = new Set(members);
      if (members.length >= 2) {
        const yMin = matrixTop + Math.min(...members) * rowH + rowH / 2;
        const yMax = matrixTop + Math.max(...members) * rowH + rowH / 2;
        sLine(svg, cx, yMin, cx, yMax, { stroke: "var(--accent-blue)", sw: 3 });
      }
      dsets.forEach((_, j) => {
        const cy = matrixTop + j * rowH + rowH / 2;
        if (!memberSet.has(j)) {
          svg.appendChild(
            svgEl("circle", {
              cx,
              cy,
              r: 4,
              fill: "var(--surface)",
              stroke: "var(--border-subtle)",
              "stroke-width": 1.25,
            })
          );
        } else if (orphan) {
          const d = 7;
          svg.appendChild(
            svgEl("polygon", {
              points: `${cx},${cy - d} ${cx + d},${cy} ${cx},${cy + d} ${cx - d},${cy}`,
              fill: "var(--accent-yellow-fill)",
              stroke: "var(--accent-yellow)",
              "stroke-width": 1.75,
            })
          );
        } else {
          svg.appendChild(
            svgEl("circle", {
              cx,
              cy,
              r: 6,
              fill: "var(--accent-blue)",
              stroke: "var(--surface)",
              "stroke-width": 1.25,
            })
          );
        }
      });
    });

    el.upsetSvgHost.appendChild(svg);

    const nameOf = (id) => {
      const d = dsets[idxOf.get(id)];
      return d ? d.name : id;
    };
    el.upsetSvgHost.appendChild(
      buildDataTableDetails(
        "View UpSet intersection table",
        ["Intersection", "Degree", "Entities", "Sample entities"],
        inters.map((it) => [
          (it.dataset_ids || []).map(nameOf).join(" ∩ "),
          numOr(it.degree, (it.dataset_ids || []).length),
          numOr(it.count),
          (it.sample_entities || []).slice(0, 5).join(", ") || "--",
        ])
      )
    );

    const keyCols = dsets.map((d) => `${d.name}.${d.key_column}`).join(", ");
    el.upsetMeta.textContent = `${numOr(data.total_union_entities)} distinct entities · ${data.match_mode || "exact"} match`;
    el.upsetFigcaption.textContent = `Entity keys compared (${data.match_mode || "exact"} matching): ${keyCols}. Bars count entities in exactly that dataset combination; yellow dashed bars are entities seen in a single dataset only.`;
  }

  // ---------------------------------------------------------------------------------------------
  // SCHEMA & UNIT COVERAGE MATRIX (used by [03] Combine preview and the [01] aligned-view strip)
  // ---------------------------------------------------------------------------------------------
  function buildClientSchemaMatrix(plan, dsIds) {
    const ws = state.workspace;
    if (!ws || !plan) return null;
    const dsList = dsIds.map((id) => ws.datasets.find((d) => d.dataset_id === id)).filter(Boolean);
    if (dsList.length === 0) return null;
    const findAttr = (ds, col) =>
      col ? ds.attributes.find((a) => a.column_name === col || a.original_name === col) || null : null;
    const makeCell = (ds, col) => {
      const a = findAttr(ds, col);
      if (!a) {
        return {
          source_column: col || null,
          present: false,
          coverage_ratio: 0,
          sqlite_type: null,
          unit: null,
          n_censored: 0,
        };
      }
      return {
        source_column: a.original_name,
        present: true,
        coverage_ratio: a.n_total > 0 ? a.n_non_null / a.n_total : 0,
        sqlite_type: a.sqlite_type,
        unit: (a.unit_hint && a.unit_hint.normalized_unit) || null,
        n_censored: a.n_censored || 0,
      };
    };
    const conflicts = new Set((plan.unit_conflicts || []).map((c) => c.concept_name));
    const rows = [];
    for (const item of (plan.spec && plan.spec.aligned_attributes) || []) {
      const cells = {};
      const types = new Set();
      let hasCensored = false;
      let unit = null;
      for (const ds of dsList) {
        const cell = makeCell(ds, (item.sources || {})[ds.dataset_id]);
        cells[ds.dataset_id] = cell;
        if (cell.sqlite_type) types.add(cell.sqlite_type);
        if (cell.n_censored > 0) hasCensored = true;
        if (cell.unit && !unit) unit = cell.unit;
      }
      rows.push({
        concept_name: item.concept_name,
        is_aligned: true,
        is_exclusive: false,
        unit_conflict: conflicts.has(item.concept_name),
        type_promoted: types.size > 1,
        has_censored: hasCensored,
        resolved_type: Array.from(types).join("/"),
        resolved_unit: unit,
        cells,
      });
    }
    for (const ds of dsList) {
      for (const col of (plan.unmapped_attributes || {})[ds.dataset_id] || []) {
        const cells = {};
        for (const other of dsList) {
          cells[other.dataset_id] = other === ds ? makeCell(ds, col) : makeCell(other, null);
        }
        const own = cells[ds.dataset_id];
        rows.push({
          concept_name: own.source_column || col,
          is_aligned: false,
          is_exclusive: true,
          unit_conflict: false,
          type_promoted: false,
          has_censored: own.n_censored > 0,
          resolved_type: own.sqlite_type || "",
          resolved_unit: own.unit,
          cells,
        });
      }
    }
    return {
      datasets: dsList.map((d) => ({ dataset_id: d.dataset_id, name: d.name, row_count: d.row_count })),
      rows,
    };
  }

  function renderSchemaMatrixSvg(host, matrix, opts = {}) {
    const dsets = (matrix && matrix.datasets) || [];
    const allRows = (matrix && matrix.rows) || [];
    if (dsets.length === 0 || allRows.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = "No schema coverage to display for this selection.";
      host.appendChild(p);
      return;
    }
    const compact = Boolean(opts.compact);
    const maxRows = opts.maxRows || 18;
    const rows = allRows.slice(0, maxRows);
    const hiddenRows = allRows.length - rows.length;
    const W = 760;
    const labelW = compact ? 160 : 190;
    const K = dsets.length;
    const flagsW = 150;
    const cellW = Math.max(46, (W - labelW - flagsW - 8) / K);
    const rowH = compact ? 21 : 26;
    const headerH = 46;
    const bandH = 18;

    const layout = [];
    let y = headerH;
    let lastGroup = null;
    for (const row of rows) {
      const group = row.is_exclusive ? "exclusive" : "aligned";
      if (group !== lastGroup && (group === "exclusive" || layout.length === 0)) {
        layout.push({ type: "band", y, group });
        y += bandH;
      }
      lastGroup = group;
      layout.push({ type: "row", y, row });
      y += rowH;
    }
    const legendY = y + (hiddenRows > 0 ? 16 : 0) + 20;
    const H = legendY + 8;

    const svg = makeChartSvg(
      W,
      H,
      "schema-matrix-title",
      `Schema and unit coverage matrix: ${allRows.length} concepts across ${K} datasets`
    );

    dsets.forEach((d, j) => {
      const x0 = labelW + j * cellW;
      sMarker(svg, seriesKind(j), x0 + 8, 14, 4.5, seriesColor(j));
      sText(svg, x0 + 17, 18, truncateLabel(d.name, Math.max(5, Math.floor((cellW - 18) / 6.2))), {
        size: 10,
        bold: true,
        fill: seriesColor(j),
      });
      sText(svg, x0 + 4, 34, `${numOr(d.row_count)} rows`, { size: 9.5, fill: "var(--ink-muted)" });
    });
    sText(svg, 6, 18, "CONCEPT / COLUMN", { size: 10, bold: true });
    sText(svg, labelW + K * cellW + 8, 18, "FLAGS", { size: 10, bold: true });
    sLine(svg, 0, headerH - 6, W, headerH - 6, { stroke: "var(--border)", sw: 1.5 });

    for (const item of layout) {
      if (item.type === "band") {
        const txt =
          item.group === "exclusive"
            ? "MACHINE-EXCLUSIVE COLUMNS (preserved, never merged)"
            : "ALIGNED CONCEPTS";
        sText(svg, 6, item.y + 12, txt, { size: 9.5, bold: true, fill: "var(--ink-muted)" });
        continue;
      }
      const row = item.row;
      const conceptLabel = row.concept_name || row.original_name || row.column_name || "";
      const yTop = item.y;
      const yMid = yTop + rowH / 2;
      sText(svg, 6, yMid + 4, truncateLabel(conceptLabel, compact ? 22 : 26), {
        size: 10.5,
        bold: !row.is_exclusive,
        italic: row.is_exclusive,
      });
      dsets.forEach((d, j) => {
        const cell = (row.cells || {})[d.dataset_id] || { present: false, coverage_ratio: 0 };
        const x0 = labelW + j * cellW + 3;
        const trackW = cellW - 8;
        const g = svgEl("g");
        const pct = Math.round(numOr(cell.coverage_ratio) * 100);
        const tip = cell.present
          ? `${conceptLabel} · ${d.name}: ${cell.source_column || "?"} (${cell.sqlite_type || "?"}${cell.unit ? `, ${cell.unit}` : ""}) ${pct}% non-NULL`
          : `${conceptLabel} · ${d.name}: not present (0%)`;
        g.appendChild(svgEl("title", {}, tip));
        if (cell.present && pct > 0) {
          sRect(g, x0, yTop + 4, trackW, rowH - 8, { fill: "var(--surface)", stroke: "var(--border-subtle)", sw: 1 });
          sRect(g, x0, yTop + 4, (trackW * pct) / 100, rowH - 8, { fill: "var(--accent-blue)" });
          const label = compact ? `${pct}%` : `${pct}%`;
          const t = sText(g, x0 + trackW / 2, yMid + 3.5, label, {
            anchor: "middle",
            size: 9.5,
            bold: true,
          });
          t.setAttribute("stroke", "var(--surface)");
          t.setAttribute("stroke-width", "3");
          t.setAttribute("paint-order", "stroke");
        } else {
          sRect(g, x0, yTop + 4, trackW, rowH - 8, {
            fill: "none",
            stroke: "var(--ink-muted)",
            sw: 1.25,
            dash: "4 3",
          });
          sText(g, x0 + trackW / 2, yMid + 3.5, cell.present ? "0% (all NULL)" : "— 0%", {
            anchor: "middle",
            size: 9,
            fill: "var(--ink-muted)",
          });
        }
        svg.appendChild(g);
      });

      let fx = labelW + K * cellW + 8;
      if (row.unit_conflict) fx += sPill(svg, fx, yMid + 4, "[UNIT !]", "var(--accent-red)") + 4;
      if (row.type_promoted) fx += sPill(svg, fx, yMid + 4, "[TYPE ↑]", "var(--accent-yellow)") + 4;
      if (row.has_censored) fx += sPill(svg, fx, yMid + 4, "[<LOD]", "var(--accent-yellow)") + 4;
      if (row.is_exclusive) {
        sPill(svg, fx, yMid + 4, "[EXCL]", "var(--ink-muted)", { dash: "3 2" });
      }
      sLine(svg, 0, yTop + rowH, W, yTop + rowH, { stroke: "var(--border-subtle)", sw: 0.5 });
    }

    if (hiddenRows > 0) {
      sText(svg, 6, legendY - 16, `+ ${hiddenRows} more concepts (see the table below)`, {
        size: 10,
        italic: true,
        fill: "var(--ink-muted)",
      });
    }
    let lx = 6;
    sRect(svg, lx, legendY - 9, 14, 9, { fill: "var(--accent-blue)" });
    sText(svg, lx + 19, legendY, "non-NULL coverage", { size: 9.5, fill: "var(--ink)" });
    lx += 130;
    sRect(svg, lx, legendY - 9, 14, 9, { stroke: "var(--ink-muted)", sw: 1.25, dash: "4 3" });
    sText(svg, lx + 19, legendY, "0% = not present", { size: 9.5, fill: "var(--ink)" });
    lx += 130;
    lx += sPill(svg, lx, legendY, "[UNIT !]", "var(--accent-red)", { size: 9 }) + 6;
    lx += sPill(svg, lx, legendY, "[TYPE ↑]", "var(--accent-yellow)", { size: 9 }) + 6;
    sPill(svg, lx, legendY, "[<LOD]", "var(--accent-yellow)", { size: 9 });

    host.appendChild(svg);
    host.appendChild(
      buildDataTableDetails(
        "View schema coverage table",
        ["Concept / column", "Kind", ...dsets.map((d) => d.name), "Flags"],
        allRows.map((row) => [
          row.concept_name || row.original_name || row.column_name || "",
          row.is_exclusive ? "machine-exclusive" : "aligned",
          ...dsets.map((d) => {
            const cell = (row.cells || {})[d.dataset_id];
            if (!cell || !cell.present) return "absent (0%)";
            return `${cell.source_column || "?"} · ${Math.round(numOr(cell.coverage_ratio) * 100)}%${cell.unit ? ` · ${cell.unit}` : ""}`;
          }),
          [
            row.unit_conflict ? "UNIT !" : "",
            row.type_promoted ? "TYPE ↑" : "",
            row.has_censored ? "<LOD" : "",
          ]
            .filter(Boolean)
            .join(" ") || "none",
        ])
      )
    );
  }

  function renderAlignPlanPreview(plan, dsIds) {
    clearNode(el.alignPlanPreview);
    if (!plan) return;
    const matrix = plan.schema_matrix || buildClientSchemaMatrix(plan, dsIds);
    if (!matrix || !matrix.rows || matrix.rows.length === 0) return;
    const host = document.createElement("div");
    host.className = "svg-host";
    renderSchemaMatrixSvg(host, matrix, { compact: false, maxRows: 16 });
    el.alignPlanPreview.appendChild(host);
  }

  // ---------------------------------------------------------------------------------------------
  // BIPARTITE KEY-MATCH & FAN-OUT ACCOUNTING
  // ---------------------------------------------------------------------------------------------
  function normalizeLinkDiagnostics(diag) {
    const leftRows = numOr(diag.left_rows);
    const matched = numOr(diag.left_matched_rows);
    const nullKeys = numOr(diag.left_null_key_rows);
    const nonNullUnmatched =
      diag.left_non_null_unmatched_rows === undefined || diag.left_non_null_unmatched_rows === null
        ? Math.max(0, numOr(diag.left_unmatched_rows) - nullKeys)
        : numOr(diag.left_non_null_unmatched_rows);
    return {
      leftRows,
      matched,
      nullKeys,
      nonNullUnmatched,
      rightMatchedKeys: numOr(diag.right_matched_keys),
      rightOrphanKeys: numOr(diag.right_unmatched_keys),
      rightNullKeyRows: numOr(diag.right_null_key_rows),
      rightDistinct: numOr(diag.right_distinct_keys),
      resultRows: numOr(diag.result_rows),
      cardinality: diag.cardinality || "1:1",
      multiplier:
        typeof diag.row_multiplier === "number" && Number.isFinite(diag.row_multiplier)
          ? diag.row_multiplier
          : leftRows > 0
            ? numOr(diag.result_rows) / leftRows
            : 1,
      buckets: diag.multiplicity_buckets || null,
      breakdown: diag.key_match_breakdown || null,
      sampleLeft: diag.sample_unmatched_left_keys || [],
      sampleRight: diag.sample_unmatched_right_keys || [],
    };
  }

  function drawSegmentedBar(svg, x, y, w, h, segments, total) {
    let cx = x;
    const safeTotal = Math.max(1, total);
    const placed = [];
    for (const seg of segments) {
      const sw = (seg.value / safeTotal) * w;
      if (sw <= 0) continue;
      sRect(svg, cx, y, sw, h, {
        fill: seg.fill,
        stroke: seg.stroke,
        sw: 1.5,
        dash: seg.dash || null,
      });
      placed.push({ x0: cx, x1: cx + sw, seg });
      cx += sw;
    }
    sRect(svg, x, y, w, h, { stroke: "var(--ink)", sw: 1.5 });
    return placed;
  }

  function renderLinkAccountingSvg(host, rawDiag, opts = {}) {
    const compact = Boolean(opts.compact);
    const d = normalizeLinkDiagnostics(rawDiag);
    const W = 760;
    const barX = 150;
    const barW = W - barX - 16;
    const barH = 22;
    const leftY = 34;
    const rightY = compact ? 84 : 98;
    const gaugeY = rightY + (compact ? 60 : 76);
    const bucketsPresent = !compact && d.buckets && Object.keys(d.buckets).length > 0;
    const breakdownPresent = !compact && d.breakdown && Object.keys(d.breakdown).length > 0;
    const H = compact ? gaugeY + 72 : gaugeY + (breakdownPresent ? 176 : 90);

    const svg = makeChartSvg(
      W,
      H,
      "link-account-title",
      `Key match accounting: ${d.matched} of ${d.leftRows} left rows matched, row multiplier ${d.multiplier.toFixed(2)}x, cardinality ${d.cardinality}`
    );

    const pctOf = (v, tot) => (tot > 0 ? `${Math.round((v / tot) * 100)}%` : "0%");
    sText(svg, 6, leftY + 15, "LEFT ROWS", { size: 10.5, bold: true });
    sText(svg, 6, leftY + 28, `n=${d.leftRows}`, { size: 9.5, fill: "var(--ink-muted)" });
    const leftSegs = drawSegmentedBar(
      svg,
      barX,
      leftY,
      barW,
      barH,
      [
        { value: d.matched, fill: "var(--accent-blue)", stroke: "var(--accent-blue)" },
        { value: d.nonNullUnmatched, fill: "var(--accent-red)", stroke: "var(--accent-red)" },
        {
          value: d.nullKeys,
          fill: "var(--accent-yellow-fill)",
          stroke: "var(--accent-yellow)",
          dash: "3 2",
        },
      ],
      Math.max(d.leftRows, d.matched + d.nonNullUnmatched + d.nullKeys)
    );

    const rightTotal = d.rightMatchedKeys + d.rightOrphanKeys + d.rightNullKeyRows;
    sText(svg, 6, rightY + 15, "RIGHT KEYS", { size: 10.5, bold: true });
    sText(svg, 6, rightY + 28, `${d.rightDistinct} distinct`, { size: 9.5, fill: "var(--ink-muted)" });
    const rightSegs = drawSegmentedBar(
      svg,
      barX,
      rightY,
      barW,
      barH,
      [
        { value: d.rightMatchedKeys, fill: "var(--accent-blue)", stroke: "var(--accent-blue)" },
        { value: d.rightOrphanKeys, fill: "var(--accent-red)", stroke: "var(--accent-red)" },
        {
          value: d.rightNullKeyRows,
          fill: "var(--accent-yellow-fill)",
          stroke: "var(--accent-yellow)",
          dash: "3 2",
        },
      ],
      rightTotal
    );

    // Hollow ribbon connecting the matched left span to the matched right span (bipartite links).
    const lm = leftSegs.find((s) => s.seg.fill === "var(--accent-blue)");
    const rm = rightSegs.find((s) => s.seg.fill === "var(--accent-blue)");
    if (lm && rm) {
      const y1 = leftY + barH;
      const y2 = rightY;
      const mid = (y1 + y2) / 2;
      for (const [xa, xb] of [
        [lm.x0, rm.x0],
        [lm.x1, rm.x1],
      ]) {
        svg.appendChild(
          svgEl("path", {
            d: `M${xa} ${y1} C${xa} ${mid} ${xb} ${mid} ${xb} ${y2}`,
            fill: "none",
            stroke: "var(--accent-blue)",
            "stroke-width": 2,
            "stroke-dasharray": "5 3",
          })
        );
      }
    }

    // Legends (marker + label + count so color is never the only cue).
    const leftLegendY = leftY - 8;
    drawColoredLegend(
      svg,
      [
        { kind: "circle-solid", color: "var(--accent-blue)", label: `Matched ${d.matched} (${pctOf(d.matched, d.leftRows)})` },
        { kind: "triangle-hollow", color: "var(--accent-red)", label: `Non-Null Orphans ${d.nonNullUnmatched}` },
        { kind: "square-hollow", color: "var(--accent-yellow)", label: `NULL Keys ${d.nullKeys}` },
      ],
      W - 8,
      leftLegendY
    );
    drawColoredLegend(
      svg,
      [
        { kind: "circle-solid", color: "var(--accent-blue)", label: `Matched Keys ${d.rightMatchedKeys}` },
        { kind: "triangle-hollow", color: "var(--accent-red)", label: `Orphan Keys ${d.rightOrphanKeys}` },
        { kind: "square-hollow", color: "var(--accent-yellow)", label: `NULL-Key Rows ${d.rightNullKeyRows}` },
      ],
      W - 8,
      rightY + barH + 16
    );

    // Cardinality & row-multiplier gauge (stacked cleanly in left column so long tags never overlap the track).
    const capExceeded = Boolean(opts.mnCapExceeded);
    const blocked = !compact && d.cardinality === "M:N" && !(el.linkAllowMn && el.linkAllowMn.checked);
    const fan = d.cardinality === "1:N" || d.multiplier > 1.0005;
    let tone = "var(--accent-blue)";
    let tag = `[${d.cardinality}]`;
    if (d.cardinality === "M:N") {
      tone = "var(--accent-red)";
      tag = capExceeded ? "[M:N CAP EXCEEDED]" : blocked ? "[M:N BLOCKED]" : "[M:N ALLOWED]";
    } else if (fan) {
      tone = "var(--accent-yellow)";
      tag = `[${d.cardinality === "N:1" ? "N:1" : "1:N"} FAN-OUT]`;
    }
    const gaugeX = 6;
    const gaugeW = compact ? W - 22 : 396;
    const maxScale = Math.max(2, Math.ceil(d.multiplier * 1.15));
    const multStr = d.multiplier >= 1000 ? `${d.multiplier.toFixed(1)}x` : `${d.multiplier.toFixed(2)}x`;
    sText(svg, gaugeX, gaugeY, "ROW MULTIPLIER", { size: 10.5, bold: true });
    sText(
      svg,
      gaugeX + gaugeW,
      gaugeY,
      `${d.leftRows.toLocaleString()} → ${d.resultRows.toLocaleString()} rows`,
      { anchor: "end", size: 9.5, fill: "var(--ink-muted)" }
    );
    sText(svg, gaugeX, gaugeY + 21, multStr, { size: 13, bold: true, fill: tone });
    const pillX = gaugeX + Math.ceil(multStr.length * 8.6) + 8;
    sPill(svg, pillX, gaugeY + 20, tag, tone, { size: 9.5 });

    sRect(svg, gaugeX, gaugeY + 32, gaugeW, 12, { fill: "var(--surface)", stroke: "var(--ink)", sw: 1.5 });
    const fillW = Math.min(gaugeW, (d.multiplier / maxScale) * gaugeW);
    sRect(svg, gaugeX, gaugeY + 32, fillW, 12, { fill: tone, stroke: tone });
    const oneX = gaugeX + (1 / maxScale) * gaugeW;
    sLine(svg, oneX, gaugeY + 28, oneX, gaugeY + 48, { stroke: "var(--ink)", sw: 2, dash: "3 2" });
    const oneLabelX = Math.max(gaugeX + 18, Math.min(gaugeX + gaugeW - 52, oneX));
    if (oneLabelX - gaugeX >= 36) {
      sText(svg, gaugeX, gaugeY + 60, "0x", { anchor: "start", size: 9, fill: "var(--ink-muted)" });
    }
    sText(svg, oneLabelX, gaugeY + 60, "1.00x", { anchor: "middle", size: 9, fill: "var(--ink)" });
    sText(svg, gaugeX + gaugeW, gaugeY + 60, `${maxScale}x`, { anchor: "end", size: 9, fill: "var(--ink-muted)" });

    if (bucketsPresent) {
      const defs = [
        ["0", "0x", "none"],
        ["1", "1x", "blue"],
        ["2", "2x", "yellow"],
        ["3_5", "3-5x", "yellow"],
        ["6_plus", "6+x", "yellow"],
      ];
      const bx0 = 446;
      const bw = 40;
      const chartH = 42;
      const maxB = Math.max(1, ...defs.map(([k]) => numOr(d.buckets[k])));
      sText(svg, bx0, gaugeY, "LEFT ROWS BY MATCH COUNT", { size: 9.5, bold: true });
      defs.forEach(([key, label, tone2], i) => {
        const val = numOr(d.buckets[key]);
        const h = (val / maxB) * chartH;
        const x = bx0 + i * (bw + 10);
        const base = gaugeY + 22 + chartH;
        const color = tone2 === "blue" ? "var(--accent-blue)" : "var(--accent-yellow)";
        sRect(svg, x, base - h, bw, h, {
          fill: tone2 === "none" ? "var(--surface)" : tone2 === "blue" ? color : "var(--accent-yellow-fill)",
          stroke: tone2 === "none" ? "var(--ink-muted)" : color,
          sw: 1.75,
          dash: tone2 === "none" ? "4 3" : tone2 === "yellow" ? "3 2" : null,
        });
        sText(svg, x + bw / 2, base - h - 4, String(val), { anchor: "middle", size: 9.5, bold: true });
        sText(svg, x + bw / 2, base + 13, label, { anchor: "middle", size: 9.5, bold: true });
      });
    }

    if (breakdownPresent) {
      const by = gaugeY + 98;
      sText(svg, 6, by, "KEY MATCH MODE (matched left rows)", { size: 10.5, bold: true });
      const modes = [
        ["exact", "Exact", "circle-solid"],
        ["normalized", "Trim/Case", "square-hollow"],
        ["canonical", "Canonical", "triangle-hollow"],
      ];
      const maxM = Math.max(1, ...modes.map(([k]) => numOr(d.breakdown[k])));
      modes.forEach(([key, label, kind], i) => {
        const yy = by + 14 + i * 20;
        const val = numOr(d.breakdown[key]);
        sMarker(svg, kind, 14, yy + 6, 4.5, "var(--accent-blue)");
        sText(svg, 26, yy + 10, label, { size: 10, bold: true });
        sRect(svg, barX, yy, (val / maxM) * (barW - 90), 12, {
          fill: "var(--accent-blue)",
          stroke: "var(--accent-blue)",
          dash: i === 0 ? null : i === 1 ? "6 2" : "2 2",
        });
        sText(svg, barX + (val / maxM) * (barW - 90) + 6, yy + 10, String(val), { size: 10, bold: true });
      });
    }

    host.appendChild(svg);

    const notes = [];
    if (d.sampleLeft.length > 0) notes.push(`Sample unmatched left keys: ${d.sampleLeft.slice(0, 8).join(", ")}`);
    if (d.sampleRight.length > 0) notes.push(`Sample orphan right keys: ${d.sampleRight.slice(0, 8).join(", ")}`);
    for (const note of notes) {
      const p = document.createElement("p");
      p.className = "diag-note";
      p.appendChild(makePill(note.startsWith("Sample unmatched left") ? "[ORPHAN L]" : "[ORPHAN R]", "red"));
      p.appendChild(document.createTextNode(note.replace(/^[^:]+: /, "")));
      host.appendChild(p);
    }
  }

  function renderLinkPlanPreview(plan) {
    clearNode(el.linkPlanPreview);
    if (!plan || !plan.diagnostics) return;
    const maxMnRows = plan.max_mn_result_rows || 250000;
    const mnCapExceeded =
      Boolean(plan.mn_cap_exceeded) ||
      (plan.diagnostics.cardinality === "M:N" && plan.diagnostics.result_rows > maxMnRows);
    const host = document.createElement("div");
    host.className = "svg-host";
    renderLinkAccountingSvg(host, plan.diagnostics, { compact: false, mnCapExceeded });
    el.linkPlanPreview.appendChild(host);
  }

  // ---------------------------------------------------------------------------------------------
  // [01] RELATIONAL DIAGNOSTICS & PROVENANCE PANEL (aligned_union / entity_link views)
  // ---------------------------------------------------------------------------------------------
  function normalizeVisibilityPayload(vis) {
    const crossFirst = (list) =>
      (list || [])
        .map((item, idx) => ({ item, idx }))
        .sort((a, b) => Number(Boolean(b.item.is_cross_link)) - Number(Boolean(a.item.is_cross_link)) || a.idx - b.idx)
        .map((entry) => entry.item);
    if (vis.descriptor && vis.descriptor.kind === "entity_link") {
      vis.grouped_associations = crossFirst(vis.grouped_associations);
      vis.numeric_associations = crossFirst(vis.numeric_associations);
    }
  }

  function makeSection(titleText) {
    const section = document.createElement("section");
    section.className = "diag-section";
    const h3 = document.createElement("h3");
    h3.className = "sub-heading";
    h3.textContent = titleText;
    section.appendChild(h3);
    return section;
  }

  function makeSvgHost() {
    const host = document.createElement("div");
    host.className = "svg-host";
    return host;
  }

  function makeCaption(text) {
    const p = document.createElement("p");
    p.className = "figure-caption";
    p.textContent = text;
    return p;
  }

  function makeLabeledSelect(idBase, labelText, options, selected, onChange) {
    const wrap = document.createElement("div");
    wrap.className = "field-stack";
    const id = nextSvgId(idBase);
    const label = document.createElement("label");
    label.htmlFor = id;
    label.textContent = labelText;
    const select = document.createElement("select");
    select.id = id;
    populateSelect(select, options, selected);
    select.addEventListener("change", () => onChange(select.value));
    wrap.appendChild(label);
    wrap.appendChild(select);
    return wrap;
  }

  function renderRelationalPanel() {
    clearNode(el.relationalBody);
    const vis = state.visibility;
    const kind = vis && vis.descriptor ? vis.descriptor.kind : null;
    const ad = vis ? vis.alignment_diagnostics : null;
    const ld = vis ? vis.linkage_diagnostics : null;

    if (kind === "aligned_union" && ad) {
      el.relationalCard.hidden = false;
      el.relationalMeta.textContent = `ALIGNED UNION · ${(ad.sources || []).length} sources`;
      renderAlignedDiagnostics(vis, ad);
    } else if (kind === "entity_link" && ld) {
      el.relationalCard.hidden = false;
      el.relationalMeta.textContent = `ENTITY LINK · ${ld.diagnostics ? ld.diagnostics.cardinality : "--"}`;
      renderLinkedDiagnostics(vis, ld);
    } else {
      el.relationalCard.hidden = true;
    }
  }

  function renderAlignedDiagnostics(vis, ad) {
    const sources = ad.sources || [];

    // 1. Compact schema coverage strip.
    const s1 = makeSection("Schema Coverage by Source");
    const h1 = makeSvgHost();
    if (ad.schema_matrix) {
      renderSchemaMatrixSvg(h1, ad.schema_matrix, { compact: true, maxRows: 10 });
    } else {
      h1.appendChild(makeCaption("Schema matrix unavailable for this view."));
    }
    s1.appendChild(h1);
    el.relationalBody.appendChild(s1);

    // 2. SuperPlot source-stratified distribution lanes.
    const s2 = makeSection("SuperPlot · Source-Stratified Distribution Lanes");
    const measures = Object.entries(ad.per_measure_sources || {})
      .filter(([, entry]) => entry && Array.isArray(entry.sources) && entry.sources.length > 0)
      .sort((a, b) => numOr(b[1].max_standardized_shift) - numOr(a[1].max_standardized_shift));
    if (measures.length === 0) {
      s2.appendChild(makeCaption("No numeric measure is shared across sources."));
    } else {
      if (!measures.some(([name]) => name === state.relMeasure)) state.relMeasure = measures[0][0];
      const attrByCol = new Map(allAttributesOf(vis.descriptor).map((a) => [a.column_name, a]));
      const labelOf = (col) => (attrByCol.has(col) ? formatAttrLabel(attrByCol.get(col)) : col);
      const laneHost = makeSvgHost();
      const laneNote = document.createElement("div");
      const draw = () => {
        clearNode(laneHost);
        clearNode(laneNote);
        const entry = (ad.per_measure_sources || {})[state.relMeasure];
        if (entry) renderSuperPlotSvg(laneHost, laneNote, labelOf(state.relMeasure), entry);
      };
      const controls = document.createElement("div");
      controls.className = "diag-controls";
      controls.appendChild(
        makeLabeledSelect(
          "rel-measure",
          "Measure (sorted by largest source shift)",
          measures.map(([name, entry]) => ({
            value: name,
            label: `${labelOf(name)}${entry.scale_shift_warning ? " [SCALE SHIFT]" : ""}`,
          })),
          state.relMeasure,
          (value) => {
            state.relMeasure = value;
            draw();
          }
        )
      );
      s2.appendChild(controls);
      s2.appendChild(laneNote);
      s2.appendChild(laneHost);
      draw();
    }
    el.relationalBody.appendChild(s2);

    // 3. Per-source scatter & Simpson's paradox overlay.
    const s3 = makeSection("Per-Source Scatter & Simpson's Paradox Overlay");
    const assocs = (vis.numeric_associations || [])
      .filter((a) => Array.isArray(a.source_trends) && a.source_trends.length > 0)
      .sort((a, b) => Number(Boolean(b.simpson_paradox)) - Number(Boolean(a.simpson_paradox)));
    if (assocs.length === 0) {
      s3.appendChild(makeCaption("No numeric pair has per-source trends (needs 2+ sources with paired values)."));
    } else {
      const keyOf = (a) => `${a.x_col}|${a.y_col}`;
      if (!assocs.some((a) => keyOf(a) === state.relAssocKey)) state.relAssocKey = keyOf(assocs[0]);
      const scatterHost = makeSvgHost();
      const scatterNote = document.createElement("div");
      const draw = () => {
        clearNode(scatterHost);
        clearNode(scatterNote);
        const assoc = assocs.find((a) => keyOf(a) === state.relAssocKey);
        if (assoc) renderSimpsonScatterSvg(scatterHost, scatterNote, assoc, sources, vis.rows || []);
      };
      const controls = document.createElement("div");
      controls.className = "diag-controls";
      controls.appendChild(
        makeLabeledSelect(
          "rel-assoc",
          "Numeric pair (Simpson reversals first)",
          assocs.map((a) => ({
            value: keyOf(a),
            label: `${a.simpson_paradox ? "[SIMPSON] " : ""}${a.x_label} ↔ ${a.y_label}`,
          })),
          state.relAssocKey,
          (value) => {
            state.relAssocKey = value;
            draw();
          }
        )
      );
      s3.appendChild(controls);
      s3.appendChild(scatterNote);
      s3.appendChild(scatterHost);
      draw();
    }
    el.relationalBody.appendChild(s3);
  }

  function renderSuperPlotSvg(host, noteHost, measureLabel, entry) {
    const srcs = entry.sources || [];
    const K = srcs.length;
    const W = 760;
    const labelW = 200;
    const rightW = 150;
    const x0 = labelW;
    const x1 = W - rightW;
    const laneH = 34;
    const top = 40;
    const H = top + K * laneH + 78;

    const gMin = Math.min(...srcs.map((s) => numOr(s.min)));
    const gMax = Math.max(...srcs.map((s) => numOr(s.max)));
    const scale = computeTicks(gMin, gMax, 5);
    const sx = (v) => x0 + ((v - scale.min) / (scale.max - scale.min)) * (x1 - x0);

    const totalN = srcs.reduce((a, s) => a + numOr(s.n), 0);
    const pooledMean = totalN > 0 ? srcs.reduce((a, s) => a + numOr(s.n) * numOr(s.mean), 0) / totalN : 0;
    const pooledVar =
      totalN > 0
        ? srcs.reduce(
            (a, s) => a + numOr(s.n) * (numOr(s.sd) ** 2 + (numOr(s.mean) - pooledMean) ** 2),
            0
          ) / totalN
        : 0;
    const pooledSd = Math.sqrt(pooledVar);

    const svg = makeChartSvg(
      W,
      H,
      "superplot-title",
      `SuperPlot of ${measureLabel} stratified by ${K} sources with pooled reference`
    );

    if (entry.scale_shift_warning) {
      sPill(svg, 6, 16, "[SCALE SHIFT]", "var(--accent-red)", { size: 10 });
      const ratio = entry.median_ratio !== null && entry.median_ratio !== undefined ? ` · median ratio ${fmtNum(entry.median_ratio)}x` : "";
      sText(svg, 100, 16, `max shift ${numOr(entry.max_standardized_shift).toFixed(2)}σ${ratio}`, {
        size: 10.5,
        bold: true,
        fill: "var(--accent-red)",
      });
    } else {
      sText(svg, 6, 16, `max standardized shift ${numOr(entry.max_standardized_shift).toFixed(2)}σ`, {
        size: 10.5,
        fill: "var(--ink-muted)",
      });
    }
    sText(svg, x1 + 8, 34, "Δ vs pooled mean", { size: 9.5, bold: true, fill: "var(--ink-muted)" });

    srcs.forEach((s, i) => {
      const yTop = top + i * laneH;
      const yMid = yTop + laneH / 2;
      const color = seriesColor(i);
      sMarker(svg, seriesKind(i), 14, yMid, 4.5, color);
      sText(svg, 26, yMid - 1, truncateLabel(s.name, 22), { size: 10.5, bold: true, fill: color });
      sText(svg, 26, yMid + 11, `n=${numOr(s.n)}`, { size: 9.5, fill: "var(--ink-muted)" });
      sLine(svg, sx(numOr(s.min)), yMid, sx(numOr(s.max)), yMid, { stroke: color, sw: 1.5 });
      sLine(svg, sx(numOr(s.min)), yMid - 5, sx(numOr(s.min)), yMid + 5, { stroke: color, sw: 1.5 });
      sLine(svg, sx(numOr(s.max)), yMid - 5, sx(numOr(s.max)), yMid + 5, { stroke: color, sw: 1.5 });
      const qx0 = sx(numOr(s.q25));
      const qx1 = sx(numOr(s.q75));
      sRect(svg, qx0, yMid - 8, Math.max(2, qx1 - qx0), 16, { fill: "var(--surface)", stroke: color, sw: 2 });
      sLine(svg, sx(numOr(s.median)), yMid - 8, sx(numOr(s.median)), yMid + 8, { stroke: color, sw: 3.5 });

      const shift = pooledSd > 0 ? (numOr(s.mean) - pooledMean) / pooledSd : 0;
      const tone =
        Math.abs(shift) >= 2.5
          ? "var(--accent-red)"
          : Math.abs(shift) >= 1.5
            ? "var(--accent-yellow)"
            : "var(--ink-muted)";
      sPill(svg, x1 + 8, yMid + 4, `Δ ${shift >= 0 ? "+" : "−"}${Math.abs(shift).toFixed(2)}σ`, tone, {
        size: 10,
        dash: Math.abs(shift) >= 1.5 && Math.abs(shift) < 2.5 ? "3 2" : null,
      });
    });

    // Dashed monochrome pooled reference bar.
    const py = top + K * laneH + 8;
    sText(svg, 26, py + 12, "POOLED (derived)", { size: 10.5, bold: true });
    sText(svg, 26, py + 24, `n=${totalN}`, { size: 9.5, fill: "var(--ink-muted)" });
    sRect(svg, sx(pooledMean - pooledSd), py + 2, Math.max(2, sx(pooledMean + pooledSd) - sx(pooledMean - pooledSd)), 18, {
      stroke: "var(--ink)",
      sw: 1.75,
      dash: "5 3",
    });
    sLine(svg, sx(pooledMean), py, sx(pooledMean), py + 22, { stroke: "var(--ink)", sw: 2.5, dash: "5 3" });

    // Shared X axis.
    const ay = py + 34;
    sLine(svg, x0, ay, x1, ay, { sw: 1.75 });
    for (const tv of scale.ticks) {
      sLine(svg, sx(tv), ay, sx(tv), ay + 5, { sw: 1.5 });
      sText(svg, sx(tv), ay + 17, fmtNum(tv), { anchor: "middle", size: 10 });
    }
    sText(svg, (x0 + x1) / 2, ay + 31, measureLabel, { anchor: "middle", size: 11, bold: true });

    host.appendChild(svg);

    if (entry.scale_shift_warning) {
      const alert = document.createElement("p");
      alert.className = "diag-alert";
      alert.textContent = `[SCALE SHIFT] Sources disagree on ${measureLabel} by ${numOr(entry.max_standardized_shift).toFixed(2)}σ${entry.median_ratio ? ` (median ratio ${fmtNum(entry.median_ratio)}x)` : ""}. Check units or instrument calibration before pooling.`;
      noteHost.appendChild(alert);
    }
    host.appendChild(makeCaption("Lane: whisker = min–max, box = IQR, thick tick = median. Δ = (source mean − pooled mean) / pooled SD (pooled reference is dashed and derived from per-source summaries)."));
    host.appendChild(
      buildDataTableDetails(
        `View ${measureLabel} per-source summary table`,
        ["Source", "n", "Mean", "SD", "Min", "Q25", "Median", "Q75", "Max"],
        srcs.map((s) => [s.name, s.n, fmtNum(s.mean), fmtNum(s.sd), fmtNum(s.min), fmtNum(s.q25), fmtNum(s.median), fmtNum(s.q75), fmtNum(s.max)])
      )
    );
  }

  function renderSimpsonScatterSvg(host, noteHost, assoc, sources, rows) {
    const K = Math.max(1, sources.length);
    const W = 760;
    const H = 430;
    const m = { top: 66, right: 28, bottom: 52, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    let pts = [];
    const raw = Array.isArray(assoc.points) ? assoc.points : Array.isArray(assoc.scatter_points) ? assoc.scatter_points : null;
    if (raw) {
      for (const p of raw) {
        if (Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1])) {
          pts.push({ x: p[0], y: p[1], s: Number.isInteger(p[2]) ? p[2] : 0 });
        }
      }
    } else {
      const idxById = new Map(sources.map((s, i) => [s.dataset_id, i]));
      for (const row of rows) {
        const vx = row[assoc.x_col];
        const vy = row[assoc.y_col];
        if (typeof vx === "number" && typeof vy === "number" && Number.isFinite(vx) && Number.isFinite(vy)) {
          pts.push({ x: vx, y: vy, s: idxById.has(row._lb_dataset_id) ? idxById.get(row._lb_dataset_id) : 0 });
        }
      }
    }
    if (pts.length === 0) {
      host.appendChild(makeCaption(`No paired points available for ${assoc.x_label} vs ${assoc.y_label}.`));
      return;
    }

    const xMin = Math.min(...pts.map((p) => p.x));
    const xMax = Math.max(...pts.map((p) => p.x));
    const yMin = Math.min(...pts.map((p) => p.y));
    const yMax = Math.max(...pts.map((p) => p.y));
    const xs = computeTicks(xMin, xMax, 5);
    const ys = computeTicks(yMin, yMax, 5);
    const sx = (v) => m.left + ((v - xs.min) / (xs.max - xs.min)) * plotW;
    const sy = (v) => m.top + plotH - ((v - ys.min) / (ys.max - ys.min)) * plotH;

    const svg = makeChartSvg(
      W,
      H,
      "simpson-title",
      `Per-source scatter of ${assoc.y_label} versus ${assoc.x_label} with per-source and pooled trend lines${assoc.simpson_paradox ? "; Simpson sign reversal detected" : ""}`
    );
    const clipId = nextSvgId("plot-clip");
    const defs = svgEl("defs");
    const clip = svgEl("clipPath", { id: clipId });
    clip.appendChild(svgEl("rect", { x: m.left, y: m.top, width: plotW, height: plotH }));
    defs.appendChild(clip);
    svg.appendChild(defs);

    const trends = assoc.source_trends || [];
    const trendByIdx = new Map();
    trends.forEach((t, k) => {
      let idx = sources.findIndex((s) => s.dataset_id === t.dataset_id);
      if (idx < 0) idx = k;
      trendByIdx.set(idx, t);
    });

    // Alert banner.
    if (assoc.simpson_paradox) {
      sRect(svg, 4, 4, W - 8, 26, { fill: "var(--surface)", stroke: "var(--accent-red)", sw: 2.5 });
      sText(
        svg,
        14,
        22,
        `▲ [SIMPSON SIGN REVERSAL] pooled r=${assoc.r === null || assoc.r === undefined ? "n/a" : assoc.r.toFixed(2)} vs per-source ${trends
          .slice(0, 4)
          .map((t) => `r=${t.r === null || t.r === undefined ? "n/a" : t.r.toFixed(2)}`)
          .join(", ")}`,
        { size: 11.5, bold: true, fill: "var(--accent-red)" }
      );
    }

    // Axes.
    sLine(svg, m.left, m.top, m.left, m.top + plotH, { sw: 1.75 });
    sLine(svg, m.left, m.top + plotH, m.left + plotW, m.top + plotH, { sw: 1.75 });
    for (const tv of xs.ticks) {
      sLine(svg, sx(tv), m.top + plotH, sx(tv), m.top + plotH + 6, {});
      sText(svg, sx(tv), m.top + plotH + 20, fmtNum(tv), { anchor: "middle", size: 10.5 });
    }
    for (const tv of ys.ticks) {
      sLine(svg, m.left - 6, sy(tv), m.left, sy(tv), {});
      sText(svg, m.left - 10, sy(tv) + 4, fmtNum(tv), { anchor: "end", size: 10.5 });
    }
    sText(svg, m.left + plotW / 2, H - 10, assoc.x_label, { anchor: "middle", size: 12, bold: true });
    const yTitle = sText(svg, 18, m.top + plotH / 2, assoc.y_label, { anchor: "middle", size: 12, bold: true });
    yTitle.setAttribute("transform", `rotate(-90 18 ${m.top + plotH / 2})`);

    // Legend (marker + color + per-source r).
    const legendItems = sources.map((s, i) => {
      const t = trendByIdx.get(i);
      const rTxt = t && t.r !== null && t.r !== undefined ? ` r=${t.r.toFixed(2)}` : "";
      return { kind: seriesKind(i), color: seriesColor(i), label: `${truncateLabel(s.name, 16)}${rTxt}` };
    });
    drawColoredLegend(svg, legendItems.slice(0, 5), W - 8, 50);

    // Trend lines (clipped to the plot area).
    const gLines = svgEl("g", { "clip-path": `url(#${clipId})` });
    if (assoc.slope !== null && assoc.slope !== undefined && assoc.intercept !== null && assoc.intercept !== undefined) {
      sLine(gLines, sx(xs.min), sy(assoc.slope * xs.min + assoc.intercept), sx(xs.max), sy(assoc.slope * xs.max + assoc.intercept), {
        stroke: "var(--ink)",
        sw: 2.25,
        dash: "7 4",
      });
    }
    for (let i = 0; i < K; i += 1) {
      const t = trendByIdx.get(i);
      if (!t || t.slope === null || t.slope === undefined || t.intercept === null || t.intercept === undefined) continue;
      const own = pts.filter((p) => p.s === i).map((p) => p.x);
      const a = own.length > 0 ? Math.min(...own) : xMin;
      const b = own.length > 0 ? Math.max(...own) : xMax;
      sLine(gLines, sx(a), sy(t.slope * a + t.intercept), sx(b), sy(t.slope * b + t.intercept), {
        stroke: seriesColor(i),
        sw: 2.75,
      });
    }
    svg.appendChild(gLines);

    const maxMarkers = 400;
    const stride = pts.length > maxMarkers ? pts.length / maxMarkers : 1;
    for (let i = 0; i < pts.length; i += stride) {
      const p = pts[Math.floor(i)];
      const src = sources[p.s];
      appendShapeMarker(
        svg,
        seriesKind(p.s),
        sx(p.x),
        sy(p.y),
        3.6,
        `${src ? src.name : `source ${p.s}`}: ${assoc.x_label}=${fmtNum(p.x)}, ${assoc.y_label}=${fmtNum(p.y)}`,
        null,
        seriesColor(p.s)
      );
    }

    host.appendChild(svg);

    if (assoc.simpson_paradox) {
      const alert = document.createElement("p");
      alert.className = "diag-alert";
      alert.textContent = `[SIMPSON SIGN REVERSAL] The pooled trend for ${assoc.x_label} vs ${assoc.y_label} disagrees with the per-source trends. Do not interpret the pooled line without stratifying by source.`;
      noteHost.appendChild(alert);
    }
    host.appendChild(
      makeCaption(
        `Solid colored lines: per-source OLS trends. Dashed black line: pooled OLS (n=${numOr(assoc.n_paired)}${assoc.r !== null && assoc.r !== undefined ? `, r=${assoc.r.toFixed(3)}` : ""}).`
      )
    );
    host.appendChild(
      buildDataTableDetails(
        "View per-source trend table",
        ["Source", "n paired", "r", "Slope", "Intercept"],
        trends.map((t) => [t.name, t.n_paired, t.r === null || t.r === undefined ? "--" : t.r.toFixed(3), fmtNum(t.slope), fmtNum(t.intercept)])
      )
    );
  }

  function renderLinkedDiagnostics(vis, ld) {
    // 1. Compact bipartite match & row-multiplier accounting strip.
    const s1 = makeSection("Bipartite Match & Row-Multiplier Accounting");
    const h1 = makeSvgHost();
    if (ld.diagnostics) {
      renderLinkAccountingSvg(h1, ld.diagnostics, { compact: true });
    } else {
      h1.appendChild(makeCaption("Link diagnostics unavailable for this view."));
    }
    s1.appendChild(h1);
    const crossCount = numOr(ld.cross_link_association_count);
    const note = document.createElement("p");
    note.className = "diag-note";
    note.appendChild(makePill("◆ [CROSS-LINK]", "blue"));
    note.appendChild(
      document.createTextNode(
        `${crossCount} association pair(s) span both linked tables. They rank first in [A]; use “Cross-Link Only” to isolate them.`
      )
    );
    s1.appendChild(note);
    el.relationalBody.appendChild(s1);

    // 2. Join attrition bias inspector.
    const s2 = makeSection("Join Attrition Bias Inspector");
    const checks = ld.attrition_checks || [];
    const unmatched = ld.diagnostics ? numOr(ld.diagnostics.left_unmatched_rows) : 0;
    if (checks.length === 0) {
      s2.appendChild(
        makeCaption(
          unmatched === 0
            ? "Every left row found a match, so there is no join attrition to compare."
            : "No left-origin numeric measure has enough rows to compare matched vs unmatched left rows."
        )
      );
    } else {
      const h2 = makeSvgHost();
      renderAttritionSvg(h2, checks);
      s2.appendChild(h2);
    }
    el.relationalBody.appendChild(s2);
  }

  function renderAttritionSvg(host, checks) {
    const items = [...checks]
      .sort(
        (a, b) =>
          Number(Boolean(b.bias_flagged)) - Number(Boolean(a.bias_flagged)) ||
          Math.abs(numOr(b.standardized_shift)) - Math.abs(numOr(a.standardized_shift))
      )
      .slice(0, 8);
    const W = 760;
    const labelW = 210;
    const rightW = 170;
    const x0 = labelW;
    const x1 = W - rightW;
    const blockH = 74;
    const H = 30 + items.length * blockH + 8;
    const svg = makeChartSvg(
      W,
      H,
      "attrition-title",
      `Join attrition bias: matched versus unmatched left rows for ${items.length} left-origin measures`
    );
    drawColoredLegend(
      svg,
      [
        { kind: "circle-solid", color: "var(--accent-blue)", label: "Matched left rows" },
        { kind: "triangle-hollow", color: "var(--accent-yellow)", label: "Unmatched (no bias flag)" },
        { kind: "square-hollow", color: "var(--accent-red)", label: "Unmatched (bias flagged)" },
      ],
      W - 8,
      16
    );

    const drawLane = (stats, yMid, sx, color, kind, label) => {
      sMarker(svg, kind, 16, yMid, 4.5, color);
      sText(svg, 28, yMid + 4, `${label} n=${stats ? numOr(stats.n) : 0}`, { size: 10, bold: true, fill: color });
      if (!stats || numOr(stats.n) === 0) {
        sText(svg, x0 + 6, yMid + 4, "no finite values", { size: 10, italic: true, fill: "var(--ink-muted)" });
        return;
      }
      sLine(svg, sx(stats.min), yMid, sx(stats.max), yMid, { stroke: color, sw: 1.5 });
      sLine(svg, sx(stats.min), yMid - 5, sx(stats.min), yMid + 5, { stroke: color, sw: 1.5 });
      sLine(svg, sx(stats.max), yMid - 5, sx(stats.max), yMid + 5, { stroke: color, sw: 1.5 });
      sRect(svg, sx(stats.q25), yMid - 8, Math.max(2, sx(stats.q75) - sx(stats.q25)), 16, {
        fill: "var(--surface)",
        stroke: color,
        sw: 2,
        dash: kind === "circle-solid" ? null : "4 2",
      });
      sLine(svg, sx(stats.median), yMid - 8, sx(stats.median), yMid + 8, { stroke: color, sw: 3.5 });
    };

    items.forEach((c, i) => {
      const yTop = 28 + i * blockH;
      const mt = c.matched;
      const um = c.unmatched;
      const vals = [mt, um]
        .filter((s) => s && numOr(s.n) > 0)
        .flatMap((s) => [numOr(s.min), numOr(s.max)]);
      const lo = vals.length > 0 ? Math.min(...vals) : 0;
      const hi = vals.length > 0 ? Math.max(...vals) : 1;
      const scale = computeTicks(lo, hi, 3);
      const sx = (v) => x0 + ((v - scale.min) / (scale.max - scale.min)) * (x1 - x0);
      const flagged = Boolean(c.bias_flagged);

      sText(svg, 6, yTop + 8, truncateLabel(c.original_name || c.column_name, 30), { size: 11, bold: true });
      drawLane(mt, yTop + 24, sx, "var(--accent-blue)", "circle-solid", "Matched");
      drawLane(
        um,
        yTop + 48,
        sx,
        flagged ? "var(--accent-red)" : "var(--accent-yellow)",
        flagged ? "square-hollow" : "triangle-hollow",
        "Unmatched"
      );
      sText(svg, x0, yTop + 68, fmtNum(scale.min), { size: 9, fill: "var(--ink-muted)" });
      sText(svg, x1, yTop + 68, fmtNum(scale.max), { anchor: "end", size: 9, fill: "var(--ink-muted)" });

      const shift = numOr(c.standardized_shift);
      sPill(
        svg,
        x1 + 12,
        yTop + 28,
        `Δ ${shift >= 0 ? "+" : "−"}${Math.abs(shift).toFixed(2)}σ`,
        flagged ? "var(--accent-red)" : "var(--ink-muted)",
        { size: 10 }
      );
      if (flagged) {
        sPill(svg, x1 + 12, yTop + 50, "[BIAS FLAGGED]", "var(--accent-red)", { size: 10 });
      } else {
        sText(svg, x1 + 12, yTop + 50, "no bias flag", { size: 10, fill: "var(--ink-muted)" });
      }
      sLine(svg, 0, yTop + blockH - 2, W, yTop + blockH - 2, { stroke: "var(--border-subtle)", sw: 0.5 });
    });

    host.appendChild(svg);
    host.appendChild(
      buildDataTableDetails(
        "View attrition bias table",
        ["Measure", "Matched n", "Matched median", "Unmatched n", "Unmatched median", "Shift σ", "Bias flagged"],
        items.map((c) => [
          c.original_name || c.column_name,
          c.matched ? c.matched.n : 0,
          c.matched ? fmtNum(c.matched.median) : "--",
          c.unmatched ? c.unmatched.n : 0,
          c.unmatched ? fmtNum(c.unmatched.median) : "--",
          fmtNum(c.standardized_shift),
          c.bias_flagged ? "YES" : "no",
        ])
      )
    );
  }

  // ---------------------------------------------------------------------------------------------
  // [00] USER-DRIVEN MAIN DASHBOARD (MAX 4 MODULES PACKAGED FROM [A] AND [B])
  // ---------------------------------------------------------------------------------------------
  const ASSOC_MODE_LABELS = {
    grouped: "Group × Measure",
    scatter: "Measure × Measure",
    temporal: "Temporal / Trend",
    categorical: "Category × Category",
    pca: "Multivariate PCA",
  };
  const dashboardHostBundles = new Map();

  function syncDashboardButtons() {
    const count = state.dashboardModules.length;
    const max = state.maxDashboardModules || 4;
    const isFull = count >= max;
    const hasVis = Boolean(state.activeTargetId && state.visibility);

    if (el.statModules) {
      el.statModules.textContent = `DASHBOARD: ${count} / ${max}`;
    }
    if (el.dashboardSlotBadge) {
      el.dashboardSlotBadge.textContent = `${count} / ${max} MODULES`;
    }
    if (el.btnDashboardClear) {
      el.btnDashboardClear.hidden = count === 0;
    }
    if (el.dashboardStatusNote) {
      el.dashboardStatusNote.textContent = isFull
        ? `Main dashboard is at capacity (${count} / ${max} modules). Remove a module below to add another from [A] or [B].`
        : `Package up to ${max} modules from [A] Pairwise Association Graph or [B] Attribute Distribution & 0 / NULL Integrity in [01] Visibility Graphs (${count} / ${max} used).`;
    }

    const labelText = isFull
      ? `Dashboard Full (${count}/${max})`
      : `+ Add to Dashboard (${count}/${max})`;

    if (el.btnAddAssocModule) {
      let assocReady = hasVis;
      if (hasVis) {
        const desc = state.visibility.descriptor;
        if (state.assocMode === "pca") {
          assocReady = (desc.measures || []).length >= 3;
        } else {
          assocReady = Boolean(state.assocX && state.assocY);
        }
      }
      el.btnAddAssocModule.textContent = labelText;
      el.btnAddAssocModule.setAttribute(
        "aria-label",
        `${labelText} — [A] Pairwise Association`
      );
      el.btnAddAssocModule.disabled = isFull || !assocReady || state.addingDashboardModule;
    }

    if (el.btnAddDistModule) {
      const distReady = hasVis && Boolean(state.distCol);
      el.btnAddDistModule.textContent = labelText;
      el.btnAddDistModule.setAttribute(
        "aria-label",
        `${labelText} — [B] Attribute Distribution`
      );
      el.btnAddDistModule.disabled = isFull || !distReady || state.addingDashboardModule;
    }
  }

  function isModuleCrossLink(mod, vis) {
    if (!vis || !mod || mod.kind !== "pairwise_association") return false;
    if (mod.assoc_mode === "grouped") {
      return (vis.grouped_associations || []).some(
        (g) => g.group_col === mod.x_col && g.measure_col === mod.y_col && g.is_cross_link
      );
    }
    if (mod.assoc_mode === "scatter") {
      return (vis.numeric_associations || []).some(
        (n) =>
          n.is_cross_link &&
          ((n.x_col === mod.x_col && n.y_col === mod.y_col) ||
            (n.x_col === mod.y_col && n.y_col === mod.x_col))
      );
    }
    return false;
  }

  function getModuleModelCacheKey(mod) {
    if (mod.kind === "attribute_distribution") {
      return makeDistModelCacheKey(mod.target_id, mod.attribute_col);
    }
    return makeAssocModelCacheKey(
      mod.target_id,
      mod.assoc_mode,
      mod.x_col,
      mod.y_col,
      mod.group_col,
      mod.log_x,
      mod.log_y
    );
  }

  async function ensureTargetVisibility(targetId) {
    if (!targetId) return null;
    if (state.visibilityByTarget.has(targetId)) {
      return state.visibilityByTarget.get(targetId);
    }
    const vis = await apiJson(
      `/api/targets/${encodeURIComponent(targetId)}/visibility?limit=1500`
    );
    normalizeVisibilityPayload(vis);
    state.visibilityByTarget.set(targetId, vis);
    return vis;
  }

  async function ensureModuleModel(mod, vis) {
    if (!mod || !vis) return null;
    const key = getModuleModelCacheKey(mod);
    if (state.modelCache.has(key)) {
      return state.modelCache.get(key);
    }
    if (mod.kind === "attribute_distribution") {
      const attrs = allAttributesOf(vis.descriptor);
      const attr = attrs.find((a) => a.column_name === mod.attribute_col);
      if (!attr) return null;
      const serverHist = (vis.histograms || {})[attr.column_name];
      const summary = attr.numeric_summary || attr.censored_numeric_summary || null;
      if (!summary && !serverHist) return null;
      const data = await apiJson(
        `/api/targets/${encodeURIComponent(mod.target_id)}/model?mode=distribution&x=${encodeURIComponent(mod.attribute_col)}`
      );
      state.modelCache.set(key, data);
      return data;
    }

    const mode = mod.assoc_mode || "grouped";
    if (mode !== "pca" && (!mod.x_col || !mod.y_col)) return null;
    const params = new URLSearchParams({ mode });
    if (mode !== "pca") {
      params.set("x", mod.x_col);
      params.set("y", mod.y_col);
    }
    if (mod.group_col && (mode === "scatter" || mode === "temporal" || mode === "pca")) {
      params.set("group", mod.group_col);
    }
    if (mode === "scatter") {
      if (mod.log_x) params.set("log_x", "true");
      if (mod.log_y) params.set("log_y", "true");
    }
    const data = await apiJson(
      `/api/targets/${encodeURIComponent(mod.target_id)}/model?${params.toString()}`
    );
    state.modelCache.set(key, data);
    return data;
  }

  function renderDashboardModuleContent(mod, bundle, vis, modelData) {
    if (!bundle) return;
    if (!vis) {
      clearNode(bundle.svgHost);
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `Loading data for ${mod.target_id}…`;
      bundle.svgHost.appendChild(p);
      bundle.figcaption.textContent = "";
      return;
    }

    const desc = vis.descriptor;
    if (mod.kind === "pairwise_association") {
      const modeLabel = ASSOC_MODE_LABELS[mod.assoc_mode] || mod.assoc_mode;
      bundle.metaBadge.textContent = `[A] ${modeLabel} · ${desc.title} (${desc.row_count} rows)`;
      if (bundle.crossBadge) {
        bundle.crossBadge.hidden = !isModuleCrossLink(mod, vis);
      }
      renderAssociationViewInto(
        {
          svgHost: bundle.svgHost,
          figcaption: bundle.figcaption,
          inferenceStrip: bundle.inferenceStrip,
          summaryTable: bundle.summaryTable,
          posthocWrap: bundle.posthocWrap,
          posthocTable: bundle.posthocTable,
        },
        {
          visibility: vis,
          model: modelData || null,
          assocMode: mod.assoc_mode,
          assocX: mod.x_col,
          assocY: mod.y_col,
          assocShape: mod.group_col || "",
          trendModel: mod.trend_model || "ols_linear",
          errorMode: mod.error_mode || "ci95",
          showOverlay: mod.show_overlay !== false,
          logX: Boolean(mod.log_x),
          logY: Boolean(mod.log_y),
          showResiduals: Boolean(mod.show_residuals),
          showDensityGrid: Boolean(mod.show_density_grid),
          showDerivative: Boolean(mod.show_derivative),
          showCatHeatmap: Boolean(mod.show_cat_heatmap),
        }
      );
    } else {
      const distLabel = mod.dist_mode === "ecdf" ? "ECDF / Kaplan–Meier" : "Histogram";
      bundle.metaBadge.textContent = `[B] ${distLabel} · ${desc.title}`;
      renderDistributionViewInto(
        {
          roleBadge: bundle.roleBadge,
          kpiTotal: bundle.kpiTotal,
          kpiValid: bundle.kpiValid,
          kpiZero: bundle.kpiZero,
          kpiNull: bundle.kpiNull,
          svgHost: bundle.svgHost,
          figcaption: bundle.figcaption,
          summaryTable: bundle.summaryTable,
        },
        {
          visibility: vis,
          distModel: modelData || null,
          distCol: mod.attribute_col,
          distMode: mod.dist_mode || "hist",
        }
      );
    }
  }

  async function hydrateDashboardModule(mod, bundle, seq) {
    try {
      const vis = await ensureTargetVisibility(mod.target_id);
      if (seq !== state.dashboardHydrateSeq) return;
      const cachedModel = state.modelCache.get(getModuleModelCacheKey(mod)) || null;
      renderDashboardModuleContent(mod, bundle, vis, cachedModel);
      if (!cachedModel) {
        try {
          const fetchedModel = await ensureModuleModel(mod, vis);
          if (seq !== state.dashboardHydrateSeq) return;
          if (fetchedModel) {
            renderDashboardModuleContent(mod, bundle, vis, fetchedModel);
          }
        } catch (modelErr) {
          logWarn(
            `Dashboard module '${mod.title}' model fallback: ${modelErr.message}`,
            `dash-mod-err:${mod.module_id}`
          );
        }
      }
    } catch (err) {
      if (seq !== state.dashboardHydrateSeq) return;
      clearNode(bundle.svgHost);
      const p = document.createElement("p");
      p.className = "diag-alert";
      p.textContent = `Target '${mod.target_id}' is unavailable (${err.message}). Remove this module to free the slot.`;
      bundle.svgHost.appendChild(p);
      bundle.figcaption.textContent = "";
    }
  }

  function hydrateAllDashboardModules() {
    state.dashboardHydrateSeq += 1;
    const seq = state.dashboardHydrateSeq;
    for (const mod of state.dashboardModules) {
      const bundle = dashboardHostBundles.get(mod.module_id);
      if (bundle) {
        hydrateDashboardModule(mod, bundle, seq);
      }
    }
  }

  async function saveModuleNotes(moduleId, notesText, statusEl) {
    if (statusEl) statusEl.textContent = "Saving…";
    try {
      const data = await apiJson(`/api/dashboard/modules/${encodeURIComponent(moduleId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notes: notesText }),
      });
      state.dashboardModules = data.modules || state.dashboardModules;
      if (statusEl) statusEl.textContent = "Saved";
    } catch (err) {
      if (statusEl) statusEl.textContent = "Save failed";
      logError(`Unable to save module notes: ${err.message}`);
    }
  }

  async function moveDashboardModule(moduleId, newPosition) {
    try {
      const data = await apiJson(`/api/dashboard/modules/${encodeURIComponent(moduleId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ position: newPosition }),
      });
      state.dashboardModules = data.modules || [];
      syncDashboardButtons();
      renderDashboard();
      announce(`Moved dashboard module to slot ${newPosition + 1}.`);
    } catch (err) {
      logError(`Unable to reorder dashboard module: ${err.message}`);
    }
  }

  async function removeDashboardModule(moduleId, removedIdx, title) {
    const pendingTimer = state.dashboardNoteTimers.get(moduleId);
    if (pendingTimer) {
      window.clearTimeout(pendingTimer);
      state.dashboardNoteTimers.delete(moduleId);
    }
    try {
      const data = await apiJson(`/api/dashboard/modules/${encodeURIComponent(moduleId)}`, {
        method: "DELETE",
      });
      state.dashboardModules = data.modules || [];
      syncDashboardButtons();
      renderDashboard();
      logOk(`Removed '${title}' from [00] Dashboard (${state.dashboardModules.length}/${state.maxDashboardModules}).`);
      announce(`Removed ${title} from Dashboard (${state.dashboardModules.length} of ${state.maxDashboardModules} modules).`);
      if (state.dashboardModules.length === 0) {
        if (el.btnDashboardEmptyGo) el.btnDashboardEmptyGo.focus();
      } else {
        const focusIdx = Math.min(removedIdx, state.dashboardModules.length - 1);
        const focusMod = state.dashboardModules[focusIdx];
        const focusBundle = focusMod ? dashboardHostBundles.get(focusMod.module_id) : null;
        if (focusBundle && focusBundle.removeBtn) {
          focusBundle.removeBtn.focus();
        }
      }
    } catch (err) {
      logError(`Unable to remove dashboard module: ${err.message}`);
    }
  }

  async function inspectModuleInGraphs(mod) {
    if (!mod || !mod.target_id) return;
    if (state.activeTargetId !== mod.target_id || !state.visibility) {
      await selectTarget(mod.target_id);
    }
    if (!state.visibility) return;

    if (mod.kind === "pairwise_association") {
      state.assocMode = mod.assoc_mode || "grouped";
      state.assocX = mod.x_col || "";
      state.assocY = mod.y_col || "";
      state.assocShape = mod.group_col || "";
      state.trendModel = mod.trend_model || "ols_linear";
      state.errorMode = mod.error_mode || "ci95";
      state.showOverlay = mod.show_overlay !== false;
      state.logX = Boolean(mod.log_x);
      state.logY = Boolean(mod.log_y);
      state.showResiduals = Boolean(mod.show_residuals);
      state.showDensityGrid = Boolean(mod.show_density_grid);
      state.showDerivative = Boolean(mod.show_derivative);
      state.showCatHeatmap = Boolean(mod.show_cat_heatmap);

      el.assocOverlayToggle.checked = state.showOverlay;
      syncAssocControls();
      el.assocLogX.checked = state.logX;
      el.assocLogY.checked = state.logY;
      renderAssociationGraph();
      renderQuickAssociationChips();
      selectTabByPanel("panel-graphs");
      if (el.assocHeading) el.assocHeading.scrollIntoView({ block: "nearest", inline: "nearest" });
    } else {
      state.distCol = mod.attribute_col || state.distCol;
      state.distMode = mod.dist_mode || "hist";
      el.distColSelect.value = state.distCol;
      renderDistributionCard();
      selectTabByPanel("panel-graphs");
      if (el.distHeading) el.distHeading.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  function renderDashboard() {
    if (!el.dashboardGrid || !el.dashboardEmpty) return;
    clearNode(el.dashboardGrid);
    dashboardHostBundles.clear();
    syncDashboardButtons();

    const modules = state.dashboardModules || [];
    if (modules.length === 0) {
      el.dashboardEmpty.hidden = false;
      el.dashboardGrid.hidden = true;
      return;
    }

    el.dashboardEmpty.hidden = true;
    el.dashboardGrid.hidden = false;
    state.dashboardHydrateSeq += 1;
    const seq = state.dashboardHydrateSeq;

    modules.forEach((mod, idx) => {
      const slotTag = `[M${idx + 1}]`;
      const headingId = `dash-mod-heading-${mod.module_id}`;
      const article = document.createElement("article");
      article.className = "silo-card graph-card dashboard-module-card";
      article.dataset.moduleId = mod.module_id;
      article.dataset.moduleKind = mod.kind;
      article.setAttribute("aria-labelledby", headingId);

      // Header with title, badges, and disambiguated actions.
      const head = document.createElement("div");
      head.className = "card-head dashboard-module-head";

      const titleBlock = document.createElement("div");
      titleBlock.className = "module-title-block";
      const h2 = document.createElement("h2");
      h2.id = headingId;
      h2.textContent = `${slotTag} ${mod.title}`;
      titleBlock.appendChild(h2);

      const metaRow = document.createElement("div");
      metaRow.className = "module-meta-row";
      let crossBadge = null;
      if (mod.kind === "pairwise_association") {
        crossBadge = makePill("◆ [CROSS-LINK]", "blue");
        crossBadge.hidden = true;
        metaRow.appendChild(crossBadge);
      }
      const metaBadge = document.createElement("span");
      metaBadge.className = "head-meta";
      metaBadge.textContent = `${mod.kind === "pairwise_association" ? "[A]" : "[B]"} ${mod.target_id}`;
      metaRow.appendChild(metaBadge);

      let roleBadge = null;
      if (mod.kind === "attribute_distribution") {
        roleBadge = document.createElement("span");
        roleBadge.className = "head-meta";
        roleBadge.textContent = "--";
        metaRow.appendChild(roleBadge);
      }
      titleBlock.appendChild(metaRow);
      head.appendChild(titleBlock);

      const actionsRow = document.createElement("div");
      actionsRow.className = "module-actions-row";

      const inspectBtn = document.createElement("button");
      inspectBtn.type = "button";
      inspectBtn.className = "btn-secondary btn-small";
      inspectBtn.textContent = "Inspect in [01]";
      inspectBtn.setAttribute("aria-label", `Inspect in [01] — ${slotTag} ${mod.title}`);
      inspectBtn.addEventListener("click", () => inspectModuleInGraphs(mod));
      actionsRow.appendChild(inspectBtn);

      if (modules.length > 1) {
        const upBtn = document.createElement("button");
        upBtn.type = "button";
        upBtn.className = "btn-secondary btn-small";
        upBtn.textContent = "Move Up";
        upBtn.setAttribute("aria-label", `Move Up — ${slotTag} ${mod.title}`);
        upBtn.disabled = idx === 0;
        upBtn.addEventListener("click", () => moveDashboardModule(mod.module_id, idx - 1));
        actionsRow.appendChild(upBtn);

        const downBtn = document.createElement("button");
        downBtn.type = "button";
        downBtn.className = "btn-secondary btn-small";
        downBtn.textContent = "Move Down";
        downBtn.setAttribute("aria-label", `Move Down — ${slotTag} ${mod.title}`);
        downBtn.disabled = idx === modules.length - 1;
        downBtn.addEventListener("click", () => moveDashboardModule(mod.module_id, idx + 1));
        actionsRow.appendChild(downBtn);
      }

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "btn-secondary btn-small";
      removeBtn.textContent = "Remove";
      removeBtn.setAttribute("aria-label", `Remove — ${slotTag} ${mod.title}`);
      removeBtn.addEventListener("click", () => removeDashboardModule(mod.module_id, idx, mod.title));
      actionsRow.appendChild(removeBtn);

      head.appendChild(actionsRow);
      article.appendChild(head);

      // Packaged statistical/diagnostic notes strip ([A]) or 4-counter KPI grid ([B]).
      let inferenceStrip = null;
      let kpiTotal = null;
      let kpiValid = null;
      let kpiZero = null;
      let kpiNull = null;
      if (mod.kind === "pairwise_association") {
        inferenceStrip = document.createElement("div");
        inferenceStrip.className = "inference-strip";
        inferenceStrip.hidden = true;
        article.appendChild(inferenceStrip);
      } else {
        const kpiGrid = document.createElement("div");
        kpiGrid.className = "kpi-grid";
        kpiGrid.setAttribute("aria-label", `Cell semantic integrity counters for ${mod.title}`);
        const makeKpi = (label) => {
          const box = document.createElement("div");
          box.className = "kpi-box";
          const lbl = document.createElement("span");
          lbl.className = "kpi-label";
          lbl.textContent = label;
          const val = document.createElement("strong");
          val.className = "kpi-val";
          val.textContent = "0";
          box.appendChild(lbl);
          box.appendChild(val);
          kpiGrid.appendChild(box);
          return val;
        };
        kpiTotal = makeKpi("TOTAL ROWS");
        kpiValid = makeKpi("VALID NON-NULL");
        kpiZero = makeKpi("EXPLICIT ZERO (=0)");
        kpiNull = makeKpi("MISSING (NULL)");
        article.appendChild(kpiGrid);
      }

      // Packaged SVG Figure.
      const figure = document.createElement("figure");
      figure.className = "svg-figure";
      const svgHost = document.createElement("div");
      svgHost.className = "svg-host";
      const figcaption = document.createElement("figcaption");
      figcaption.className = "figure-caption";
      figure.appendChild(svgHost);
      figure.appendChild(figcaption);
      article.appendChild(figure);

      // Packaged Accessible Association & Model (or Distribution) Summary Table.
      const details = document.createElement("details");
      details.className = "data-alt-details";
      const summary = document.createElement("summary");
      summary.textContent =
        mod.kind === "pairwise_association"
          ? "View Accessible Association & Model Summary Table"
          : "View Accessible Distribution & Integrity Summary Table";
      details.appendChild(summary);

      const tableWrap = document.createElement("div");
      tableWrap.className = "table-wrapper";
      tableWrap.tabIndex = 0;
      tableWrap.setAttribute("role", "region");
      tableWrap.setAttribute(
        "aria-label",
        `${mod.kind === "pairwise_association" ? "Association summary table" : "Attribute distribution summary table"} for ${mod.title}`
      );
      const summaryTable = document.createElement("table");
      tableWrap.appendChild(summaryTable);
      details.appendChild(tableWrap);

      let posthocWrap = null;
      let posthocTable = null;
      if (mod.kind === "pairwise_association") {
        posthocWrap = document.createElement("div");
        posthocWrap.className = "posthoc-wrap";
        posthocWrap.hidden = true;
        const phHeading = document.createElement("h3");
        phHeading.className = "sub-heading posthoc-heading";
        phHeading.textContent = "Holm–Bonferroni Pairwise Post-Hoc Contrasts";
        const phWrap = document.createElement("div");
        phWrap.className = "table-wrapper";
        phWrap.tabIndex = 0;
        phWrap.setAttribute("role", "region");
        phWrap.setAttribute("aria-label", `Pairwise post-hoc contrasts for ${mod.title}`);
        posthocTable = document.createElement("table");
        phWrap.appendChild(posthocTable);
        posthocWrap.appendChild(phHeading);
        posthocWrap.appendChild(phWrap);
        details.appendChild(posthocWrap);
      }
      article.appendChild(details);

      // Editable user notes for this dashboard module.
      const notesWrap = document.createElement("div");
      notesWrap.className = "module-notes-wrap";
      const notesHead = document.createElement("div");
      notesHead.className = "module-notes-head";
      const notesId = `module-notes-${mod.module_id}`;
      const notesLbl = document.createElement("label");
      notesLbl.htmlFor = notesId;
      notesLbl.textContent = "Notes";
      const notesStatus = document.createElement("span");
      notesStatus.className = "module-notes-status";
      notesStatus.textContent = mod.notes ? "Saved" : "";
      notesHead.appendChild(notesLbl);
      notesHead.appendChild(notesStatus);

      const notesInput = document.createElement("textarea");
      notesInput.id = notesId;
      notesInput.className = "module-notes-input";
      notesInput.setAttribute("rows", "2");
      notesInput.setAttribute("placeholder", "Add observation notes for this module…");
      notesInput.value = mod.notes || "";

      notesInput.addEventListener("input", () => {
        notesStatus.textContent = "Unsaved…";
        const prev = state.dashboardNoteTimers.get(mod.module_id);
        if (prev) window.clearTimeout(prev);
        const timer = window.setTimeout(() => {
          state.dashboardNoteTimers.delete(mod.module_id);
          saveModuleNotes(mod.module_id, notesInput.value, notesStatus);
        }, 350);
        state.dashboardNoteTimers.set(mod.module_id, timer);
      });
      notesInput.addEventListener("change", () => {
        const prev = state.dashboardNoteTimers.get(mod.module_id);
        if (prev) {
          window.clearTimeout(prev);
          state.dashboardNoteTimers.delete(mod.module_id);
        }
        saveModuleNotes(mod.module_id, notesInput.value, notesStatus);
      });

      notesWrap.appendChild(notesHead);
      notesWrap.appendChild(notesInput);
      article.appendChild(notesWrap);

      el.dashboardGrid.appendChild(article);

      const bundle = {
        article,
        metaBadge,
        crossBadge,
        roleBadge,
        removeBtn,
        inferenceStrip,
        kpiTotal,
        kpiValid,
        kpiZero,
        kpiNull,
        svgHost,
        figcaption,
        summaryTable,
        posthocWrap,
        posthocTable,
      };
      dashboardHostBundles.set(mod.module_id, bundle);

      const cachedVis = state.visibilityByTarget.get(mod.target_id) || null;
      const cachedModel = state.modelCache.get(getModuleModelCacheKey(mod)) || null;
      renderDashboardModuleContent(mod, bundle, cachedVis, cachedModel);
      if (!cachedVis || !cachedModel) {
        hydrateDashboardModule(mod, bundle, seq);
      }
    });
  }

  async function addDashboardModule(spec) {
    if (state.addingDashboardModule || state.isLoading) return;
    if (state.dashboardModules.length >= state.maxDashboardModules) {
      const msg = `Main dashboard is limited to ${state.maxDashboardModules} modules. Remove a module in [00] Dashboard first.`;
      logWarn(msg);
      announce(msg);
      syncDashboardButtons();
      return;
    }
    state.addingDashboardModule = true;
    syncDashboardButtons();
    try {
      const data = await apiJson("/api/dashboard/modules", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(spec),
      });
      state.dashboardModules = data.modules || [];
      if (typeof data.max_modules === "number" && data.max_modules > 0) {
        state.maxDashboardModules = data.max_modules;
      }
      renderDashboard();
      const added = data.module;
      const title = added ? added.title : "module";
      logOk(
        `Added '${title}' to [00] Dashboard (${state.dashboardModules.length}/${state.maxDashboardModules}).`
      );
      announce(
        `Added ${title} to Dashboard (${state.dashboardModules.length} of ${state.maxDashboardModules} modules).`
      );
    } catch (err) {
      logError(`Unable to add dashboard module: ${err.message}`);
      announce(`Could not add module: ${err.message}`);
    } finally {
      state.addingDashboardModule = false;
      syncDashboardButtons();
    }
  }

  if (el.btnAddAssocModule) {
    el.btnAddAssocModule.addEventListener("click", () => {
      if (!state.activeTargetId || !state.visibility) return;
      addDashboardModule({
        kind: "pairwise_association",
        target_id: state.activeTargetId,
        assoc_mode: state.assocMode,
        x_col: state.assocMode === "pca" ? "" : state.assocX,
        y_col: state.assocMode === "pca" ? "" : state.assocY,
        group_col: state.assocShape || "",
        trend_model: state.trendModel || "ols_linear",
        error_mode: state.errorMode || "ci95",
        show_overlay: Boolean(state.showOverlay),
        log_x: Boolean(state.logX),
        log_y: Boolean(state.logY),
        show_residuals: Boolean(state.showResiduals),
        show_density_grid: Boolean(state.showDensityGrid),
        show_derivative: Boolean(state.showDerivative),
        show_cat_heatmap: Boolean(state.showCatHeatmap),
      });
    });
  }

  if (el.btnAddDistModule) {
    el.btnAddDistModule.addEventListener("click", () => {
      if (!state.activeTargetId || !state.visibility || !state.distCol) return;
      addDashboardModule({
        kind: "attribute_distribution",
        target_id: state.activeTargetId,
        attribute_col: state.distCol,
        dist_mode: state.distMode || "hist",
      });
    });
  }

  if (el.btnDashboardOpenGraphs) {
    el.btnDashboardOpenGraphs.addEventListener("click", () => {
      selectTabByPanel("panel-graphs", { moveFocus: true });
    });
  }

  if (el.btnDashboardEmptyGo) {
    el.btnDashboardEmptyGo.addEventListener("click", () => {
      selectTabByPanel("panel-graphs", { moveFocus: true });
    });
  }

  if (el.btnDashboardClear) {
    el.btnDashboardClear.addEventListener("click", async () => {
      if (state.isLoading || state.dashboardModules.length === 0) return;
      for (const timer of state.dashboardNoteTimers.values()) {
        window.clearTimeout(timer);
      }
      state.dashboardNoteTimers.clear();
      try {
        const data = await apiJson("/api/dashboard/clear", { method: "POST" });
        state.dashboardModules = data.modules || [];
        syncDashboardButtons();
        renderDashboard();
        logOk("Cleared all modules from [00] Dashboard.");
        announce("Cleared all dashboard modules.");
        if (el.btnDashboardEmptyGo) el.btnDashboardEmptyGo.focus();
      } catch (err) {
        logError(`Unable to clear dashboard: ${err.message}`);
      }
    });
  }

  // INITIAL BOOTSTRAP
  async function boot() {
    renderLogsDrawer();
    try {
      await runBlockingTask(
        {
          title: "Loading workspace",
          counter: "Local SQLite catalog",
          stage: "Syncing datasets and views…",
        },
        async (ctl) => {
          ctl.creep(0, 75);
          const workspace = await apiJson("/api/workspace", { signal: ctl.signal });
          ctl.stopCreep();
          ctl.set(
            80,
            "Rendering visibility graphs…",
            `${(workspace.datasets || []).length} dataset(s)`
          );
          ctl.creep(80, 98);
          await applyWorkspaceUpdate(workspace, null, ctl.signal);
          ctl.stopCreep();
          ctl.set(100, "Done");
        }
      );
    } catch (err) {
      if (err && err.isCancelled) {
        logWarn("Workspace load cancelled. Click Reset Session or reload to reconnect.");
      } else {
        logError(`Unable to connect to local LabBoard middleware: ${err.message}`);
      }
      if (!state.workspace) {
        await applyWorkspaceUpdate(
          {
            datasets: [],
            views: [],
            alignment_suggestions: [],
            link_suggestions: [],
            ingestion_metrics: [],
          },
          null
        );
      }
    }
  }

  boot();
})();
