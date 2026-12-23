/* LabBoard Local Visibility Whiteboard Frontend
 * Zero external dependencies, safe DOM APIs only, pure monochrome SVG visualizations.
 */

(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const THEME_MODES = ["auto", "light", "dark"];
  const THEME_LABELS = {
    auto: "Theme: Auto",
    light: "Theme: Whiteboard",
    dark: "Theme: Terminal",
  };
  const SHAPE_KINDS = ["circle-solid", "square-hollow", "triangle-hollow", "diamond-hollow"];
  const SHAPE_GLYPHS = ["●", "□", "△", "◇"];

  const state = {
    workspace: null,
    activeTargetId: null,
    visibility: null,
    assocMode: "grouped",
    assocX: "",
    assocY: "",
    assocShape: "",
    showOverlay: true,
    distCol: "",
    rowsOffset: 0,
    rowsLimit: 50,
    themeIdx: 0,
    queuedFiles: [],
  };

  const el = {
    statDatasets: document.getElementById("stat-datasets"),
    statViews: document.getElementById("stat-views"),
    statLatency: document.getElementById("stat-latency"),
    btnLoadDemo: document.getElementById("btn-load-demo"),
    btnResetWs: document.getElementById("btn-reset-ws"),
    btnThemeToggle: document.getElementById("btn-theme-toggle"),
    uploadForm: document.getElementById("upload-form"),
    dropZone: document.getElementById("drop-zone"),
    fileInput: document.getElementById("file-input"),
    selectedFilesList: document.getElementById("selected-files-list"),
    allSheets: document.getElementById("all-sheets"),
    formatOverride: document.getElementById("format-override"),
    btnUploadSubmit: document.getElementById("btn-upload-submit"),
    statusBanner: document.getElementById("status-banner"),
    errorBanner: document.getElementById("error-banner"),
    targetRail: document.getElementById("target-rail"),
    tabs: Array.from(document.querySelectorAll('[role="tab"]')),
    panels: Array.from(document.querySelectorAll('[role="tabpanel"]')),
    graphsEmpty: document.getElementById("graphs-empty"),
    graphsWorkspace: document.getElementById("graphs-workspace"),
    assocTargetBadge: document.getElementById("assoc-target-badge"),
    assocQuickPicks: document.getElementById("assoc-quick-picks"),
    modeGrouped: document.getElementById("mode-grouped"),
    modeScatter: document.getElementById("mode-scatter"),
    assocXLabel: document.getElementById("assoc-x-label"),
    assocXSelect: document.getElementById("assoc-x-select"),
    assocYSelect: document.getElementById("assoc-y-select"),
    scatterShapeWrap: document.getElementById("scatter-shape-wrap"),
    assocShapeSelect: document.getElementById("assoc-shape-select"),
    assocOverlayToggle: document.getElementById("assoc-overlay-toggle"),
    assocOverlayLabel: document.getElementById("assoc-overlay-label"),
    assocSvgHost: document.getElementById("assoc-svg-host"),
    assocFigcaption: document.getElementById("assoc-figcaption"),
    assocReadout: document.getElementById("assoc-readout"),
    assocSummaryTable: document.getElementById("assoc-summary-table"),
    distRoleBadge: document.getElementById("dist-role-badge"),
    distColSelect: document.getElementById("dist-col-select"),
    kpiTotal: document.getElementById("kpi-total"),
    kpiValid: document.getElementById("kpi-valid"),
    kpiZero: document.getElementById("kpi-zero"),
    kpiNull: document.getElementById("kpi-null"),
    distSvgHost: document.getElementById("dist-svg-host"),
    distFigcaption: document.getElementById("dist-figcaption"),
    distWarnings: document.getElementById("dist-warnings"),
    covSourcesBadge: document.getElementById("cov-sources-badge"),
    completenessList: document.getElementById("completeness-list"),
    crossFileList: document.getElementById("cross-file-list"),
    btnJumpOrganize: document.getElementById("btn-jump-organize"),
    schemaTargetMeta: document.getElementById("schema-target-meta"),
    schemaWarningsHost: document.getElementById("schema-warnings-host"),
    schemaTbody: document.getElementById("schema-tbody"),
    alignForm: document.getElementById("align-form"),
    alignViewId: document.getElementById("align-view-id"),
    alignTitle: document.getElementById("align-title"),
    alignDatasetsList: document.getElementById("align-datasets-list"),
    alignSuggestionsList: document.getElementById("align-suggestions-list"),
    alignIncludeUnmapped: document.getElementById("align-include-unmapped"),
    alignAllowMismatch: document.getElementById("align-allow-mismatch"),
    linkForm: document.getElementById("link-form"),
    linkViewId: document.getElementById("link-view-id"),
    linkTitle: document.getElementById("link-title"),
    linkLeftId: document.getElementById("link-left-id"),
    linkLeftKey: document.getElementById("link-left-key"),
    linkRightId: document.getElementById("link-right-id"),
    linkRightKey: document.getElementById("link-right-key"),
    joinLeft: document.getElementById("join-left"),
    joinInner: document.getElementById("join-inner"),
    linkNormalize: document.getElementById("link-normalize"),
    linkAllowMn: document.getElementById("link-allow-mn"),
    btnLinkPreview: document.getElementById("btn-link-preview"),
    linkPreviewBox: document.getElementById("link-preview-box"),
    rowsRangeLabel: document.getElementById("rows-range-label"),
    btnRowsPrev: document.getElementById("btn-rows-prev"),
    btnRowsNext: document.getElementById("btn-rows-next"),
    rowsThead: document.getElementById("rows-thead"),
    rowsTbody: document.getElementById("rows-tbody"),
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

  function setStatus(message) {
    el.errorBanner.hidden = true;
    el.statusBanner.textContent = `[OK] ${message}`;
    el.statusBanner.hidden = false;
  }

  function setError(message) {
    el.errorBanner.textContent = `[BLOCKED] ${message}`;
    el.errorBanner.hidden = false;
  }

  function clearBanners() {
    el.statusBanner.hidden = true;
    el.errorBanner.hidden = true;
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

  // THEME TOGGLE (Auto / Whiteboard Light / Terminal Dark)
  function applyTheme(mode) {
    if (mode === "auto") {
      delete document.documentElement.dataset.theme;
    } else {
      document.documentElement.dataset.theme = mode;
    }
    el.btnThemeToggle.textContent = THEME_LABELS[mode];
    el.btnThemeToggle.setAttribute("aria-pressed", mode === "dark" ? "true" : "false");
  }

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

  // FILE QUEUE & DRAG-AND-DROP
  function updateQueuedFilesDisplay(files) {
    state.queuedFiles = Array.from(files || []);
    if (state.queuedFiles.length === 0) {
      el.selectedFilesList.textContent = "No files queued.";
      return;
    }
    const summary = state.queuedFiles
      .map((f) => `${f.name} (${(f.size / 1024).toFixed(1)} KiB)`)
      .join(" | ");
    el.selectedFilesList.textContent = `Queued (${state.queuedFiles.length}): ${summary}`;
  }

  el.fileInput.addEventListener("change", () => {
    updateQueuedFilesDisplay(el.fileInput.files);
  });

  ["dragenter", "dragover"].forEach((evtName) => {
    el.dropZone.addEventListener(evtName, (evt) => {
      evt.preventDefault();
      el.dropZone.classList.add("is-dragover");
    });
  });

  ["dragleave", "drop"].forEach((evtName) => {
    el.dropZone.addEventListener(evtName, (evt) => {
      evt.preventDefault();
      el.dropZone.classList.remove("is-dragover");
    });
  });

  el.dropZone.addEventListener("drop", (evt) => {
    if (evt.dataTransfer && evt.dataTransfer.files && evt.dataTransfer.files.length > 0) {
      updateQueuedFilesDisplay(evt.dataTransfer.files);
      uploadFiles(state.queuedFiles);
    }
  });

  async function uploadFiles(files) {
    if (!files || files.length === 0) {
      setError("Select or drop at least one data file before uploading.");
      return;
    }
    clearBanners();
    el.btnUploadSubmit.disabled = true;
    try {
      const formData = new FormData();
      for (const file of files) {
        formData.append("files", file, file.name);
      }
      if (el.allSheets.checked) {
        formData.append("all_sheets", "true");
      }
      if (el.formatOverride.value) {
        formData.append("format_override", el.formatOverride.value);
      }

      const data = await apiJson("/api/datasets/upload", {
        method: "POST",
        body: formData,
      });

      const names = data.ingested.map((d) => `${d.name} (${d.row_count}x${d.attributes.length})`);
      const totalMs = data.metrics.reduce((acc, m) => acc + m.total_ms, 0);
      const sidecarNote =
        data.paired_sidecars && data.paired_sidecars.length > 0
          ? ` | Paired sidecars: ${data.paired_sidecars.map((s) => s.sidecar_file).join(", ")}`
          : "";
      setStatus(`Ingested ${names.join(", ")} in ${totalMs.toFixed(1)} ms${sidecarNote}`);

      el.fileInput.value = "";
      updateQueuedFilesDisplay([]);
      const preferredTarget = data.ingested.length > 0 ? data.ingested[0].dataset_id : null;
      applyWorkspaceUpdate(data.workspace, preferredTarget);
    } catch (err) {
      setError(err.message);
    } finally {
      el.btnUploadSubmit.disabled = false;
    }
  }

  el.uploadForm.addEventListener("submit", (evt) => {
    evt.preventDefault();
    const filesToSend =
      state.queuedFiles.length > 0 ? state.queuedFiles : Array.from(el.fileInput.files || []);
    uploadFiles(filesToSend);
  });

  el.btnLoadDemo.addEventListener("click", async () => {
    clearBanners();
    el.btnLoadDemo.disabled = true;
    try {
      const data = await apiJson("/api/datasets/demo", { method: "POST" });
      const totalMs = data.metrics.reduce((acc, m) => acc + m.total_ms, 0);
      setStatus(
        `Loaded synthetic multi-site demo (${data.ingested.length} datasets) in ${totalMs.toFixed(1)} ms.`
      );
      applyWorkspaceUpdate(data.workspace, data.ingested[0].dataset_id);
    } catch (err) {
      setError(err.message);
    } finally {
      el.btnLoadDemo.disabled = false;
    }
  });

  el.btnResetWs.addEventListener("click", async () => {
    clearBanners();
    try {
      const data = await apiJson("/api/workspace/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      });
      state.activeTargetId = null;
      state.visibility = null;
      setStatus("Session cleared. Ready for new data uploads.");
      applyWorkspaceUpdate(data.workspace, null);
    } catch (err) {
      setError(err.message);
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

  function applyWorkspaceUpdate(workspace, preferredTargetId) {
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
      selectTarget(nextTarget);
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
      initializeTargetSelectors(vis);
      renderAllVisibilityViews();
      renderSchemaTable(vis.descriptor);
      const rowsPanel = document.getElementById("panel-rows");
      if (rowsPanel && !rowsPanel.hidden) {
        loadRawRows();
      }
    } catch (err) {
      setError(err.message);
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
    const dims = [
      ...desc.dimensions,
      ...desc.identifiers.filter((a) => a.n_distinct >= 2 && a.n_distinct <= 12),
    ];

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
    } else if (dims.length > 0 && measures.length > 0) {
      state.assocMode = "grouped";
      state.assocX = dims[0].column_name;
      state.assocY = measures[0].column_name;
    } else if (measures.length >= 2) {
      state.assocMode = "scatter";
      state.assocX = measures[0].column_name;
      state.assocY = measures[1].column_name;
    } else if (measures.length === 1) {
      state.assocMode = "grouped";
      state.assocX = attrs[0] ? attrs[0].column_name : "";
      state.assocY = measures[0].column_name;
    } else {
      state.assocMode = "grouped";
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

  function syncAssocControls() {
    if (!state.visibility) return;
    const desc = state.visibility.descriptor;
    const attrs = allAttributesOf(desc);
    const measures = desc.measures;
    const groupables = [
      ...desc.dimensions,
      ...desc.identifiers.filter((a) => a.n_distinct >= 2 && a.n_distinct <= 12),
      ...desc.metadata_attributes.filter((a) => a.n_distinct >= 2 && a.n_distinct <= 12),
    ];

    el.modeGrouped.checked = state.assocMode === "grouped";
    el.modeScatter.checked = state.assocMode === "scatter";

    if (state.assocMode === "grouped") {
      el.assocXLabel.textContent = "Group / Site Axis";
      el.scatterShapeWrap.hidden = true;
      el.assocOverlayLabel.textContent = "Show Mean ± SD Bar & Whisker";
      const xOpts = (groupables.length > 0 ? groupables : attrs).map((a) => ({
        value: a.column_name,
        label: `${a.original_name} (${a.n_distinct} groups)`,
      }));
      if (!xOpts.some((o) => o.value === state.assocX) && xOpts.length > 0) {
        state.assocX = xOpts[0].value;
      }
      populateSelect(el.assocXSelect, xOpts, state.assocX);
    } else {
      el.assocXLabel.textContent = "X Axis (Measure)";
      el.scatterShapeWrap.hidden = false;
      el.assocOverlayLabel.textContent = "Show OLS Linear Trend";
      const mOpts = (measures.length > 0 ? measures : attrs).map((a) => ({
        value: a.column_name,
        label: formatAttrLabel(a),
      }));
      if (!mOpts.some((o) => o.value === state.assocX) && mOpts.length > 0) {
        state.assocX = mOpts[0].value;
      }
      populateSelect(el.assocXSelect, mOpts, state.assocX);
    }

    const yOpts = (measures.length > 0 ? measures : attrs).map((a) => ({
      value: a.column_name,
      label: formatAttrLabel(a),
    }));
    if (!yOpts.some((o) => o.value === state.assocY) && yOpts.length > 0) {
      state.assocY =
        state.assocMode === "scatter" && yOpts.length > 1 && yOpts[0].value === state.assocX
          ? yOpts[1].value
          : yOpts[0].value;
    }
    populateSelect(el.assocYSelect, yOpts, state.assocY);

    const shapeOpts = [
      { value: "", label: "None (Single solid marker ●)" },
      ...groupables
        .filter((a) => a.n_distinct <= 4)
        .map((a) => ({ value: a.column_name, label: `${a.original_name} (${a.n_distinct} shapes)` })),
    ];
    if (!shapeOpts.some((o) => o.value === state.assocShape)) {
      state.assocShape = "";
    }
    populateSelect(el.assocShapeSelect, shapeOpts, state.assocShape);
  }

  function renderQuickAssociationChips() {
    clearNode(el.assocQuickPicks);
    if (!state.visibility) return;
    const picks = [];
    for (const g of state.visibility.grouped_associations.slice(0, 4)) {
      picks.push({
        mode: "grouped",
        x: g.group_col,
        y: g.measure_col,
        label: `${g.group_label} → ${g.measure_label} (η²=${g.eta_squared.toFixed(2)})`,
      });
    }
    for (const n of state.visibility.numeric_associations.slice(0, 4)) {
      const rTxt = n.fit_available && n.r !== null ? `r=${n.r.toFixed(2)}` : `n=${n.n_paired}`;
      picks.push({
        mode: "scatter",
        x: n.x_col,
        y: n.y_col,
        label: `${n.x_label} ↔ ${n.y_label} (${rTxt})`,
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
      return { min: minVal - delta, max: maxVal + delta, ticks: [minVal - delta, minVal, maxVal + delta] };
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
    shape.addEventListener("mouseenter", onInspect);
    shape.addEventListener("focus", onInspect);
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
    el.assocTargetBadge.textContent = `${desc.title} · ${desc.row_count} rows`;

    if (!xAttr || !yAttr) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = "This target needs at least one plottable attribute pair.";
      el.assocSvgHost.appendChild(p);
      return;
    }

    if (state.assocMode === "scatter") {
      renderScatterSvg(rows, xAttr, yAttr, attrMap);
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

    const shapeAttr = state.assocShape ? attrMap.get(state.assocShape) : null;
    const shapeOrder = [];
    const points = [];
    let excluded = 0;

    for (const row of rows) {
      const vx = row[xAttr.column_name];
      const vy = row[yAttr.column_name];
      if (typeof vx !== "number" || typeof vy !== "number" || !Number.isFinite(vx) || !Number.isFinite(vy)) {
        excluded += 1;
        continue;
      }
      let shapeKey = "all";
      if (shapeAttr && row[shapeAttr.column_name] !== null && row[shapeAttr.column_name] !== undefined) {
        shapeKey = String(row[shapeAttr.column_name]);
        if (!shapeOrder.includes(shapeKey)) shapeOrder.push(shapeKey);
      }
      points.push({ x: vx, y: vy, shapeKey, sourceRow: row._lb_source_row ?? "?" });
    }

    if (points.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No paired finite numeric observations for ${xAttr.original_name} vs ${yAttr.original_name}.`;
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
        `Scatter plot of ${formatAttrLabel(yAttr)} versus ${formatAttrLabel(xAttr)} (n=${points.length})`
      )
    );

    // Crisp L-shaped axes ONLY (zero interior gridlines for maximum clarity).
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

    // Outward ticks on X and Y axes.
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
          fmtNum(tv)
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

    // Axis titles with units.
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
        formatAttrLabel(xAttr)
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
        formatAttrLabel(yAttr)
      )
    );

    // Compute OLS linear fit when predictor & response vary.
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
    const fitOk = points.length >= 3 && varX > 0 && varY > 0;
    const slope = fitOk ? covXY / varX : null;
    const intercept = fitOk ? meanY - slope * meanX : null;
    const pearsonR = fitOk ? covXY / Math.sqrt(varX * varY) : null;

    if (fitOk && state.showOverlay) {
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

    // Plot high-contrast geometric markers.
    for (const pt of points) {
      const shapeIdx = shapeAttr ? Math.max(0, shapeOrder.indexOf(pt.shapeKey)) % SHAPE_KINDS.length : 0;
      const shapeKind = SHAPE_KINDS[shapeIdx];
      const info = `Row ${pt.sourceRow}: ${xAttr.original_name}=${fmtNum(pt.x)}, ${yAttr.original_name}=${fmtNum(pt.y)}${shapeAttr ? ` (${shapeAttr.original_name}=${pt.shapeKey})` : ""}`;
      appendShapeMarker(svg, shapeKind, sx(pt.x), sy(pt.y), 4.5, info, () => {
        el.assocReadout.textContent = info;
      });
    }

    // Legend strip in top-right when stratified by marker shape.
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

    const statsSummary = fitOk
      ? `n=${points.length} paired (${excluded} NULL excluded) · Pearson r=${pearsonR.toFixed(3)} · OLS slope=${fmtNum(slope)}, intercept=${fmtNum(intercept)}`
      : `n=${points.length} paired (${excluded} NULL excluded) · Linear fit withheld (constant axis or n < 3)`;
    el.assocFigcaption.textContent = statsSummary;
    el.assocReadout.textContent = statsSummary;

    // Semantic summary table alternative.
    renderKeyValueSummaryTable(el.assocSummaryTable, [
      ["X Attribute", formatAttrLabel(xAttr)],
      ["Y Attribute", formatAttrLabel(yAttr)],
      ["Paired Valid Points (n)", String(points.length)],
      ["Excluded Missing / NULL", String(excluded)],
      ["Pearson r", fitOk ? pearsonR.toFixed(4) : "Withheld"],
      ["OLS Slope", fitOk ? fmtNum(slope) : "Withheld"],
      ["OLS Intercept", fitOk ? fmtNum(intercept) : "Withheld"],
    ]);
  }

  function renderGroupedStripSvg(rows, groupAttr, measureAttr) {
    const W = 760;
    const H = 390;
    const m = { top: 28, right: 32, bottom: 64, left: 78 };
    const plotW = W - m.left - m.right;
    const plotH = H - m.top - m.bottom;

    const groupsMap = new Map();
    let excluded = 0;
    const allVals = [];

    for (const row of rows) {
      const gRaw = row[groupAttr.column_name];
      const yRaw = row[measureAttr.column_name];
      if (gRaw === null || gRaw === undefined || typeof yRaw !== "number" || !Number.isFinite(yRaw)) {
        excluded += 1;
        continue;
      }
      const gKey = String(gRaw);
      if (!groupsMap.has(gKey)) groupsMap.set(gKey, []);
      groupsMap.get(gKey).push({ val: yRaw, sourceRow: row._lb_source_row ?? "?" });
      allVals.push(yRaw);
    }

    const groupNames = Array.from(groupsMap.keys()).sort().slice(0, 12);
    if (groupNames.length === 0 || allVals.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = `No valid numeric values for ${measureAttr.original_name} grouped by ${groupAttr.original_name}.`;
      el.assocSvgHost.appendChild(p);
      el.assocFigcaption.textContent = "";
      return;
    }

    const yScale = computeTicks(Math.min(...allVals), Math.max(...allVals), 5);
    const sy = (v) => m.top + plotH - ((v - yScale.min) / (yScale.max - yScale.min)) * plotH;
    const laneW = plotW / groupNames.length;

    const svg = svgEl("svg", {
      viewBox: `0 0 ${W} ${H}`,
      role: "img",
      "aria-labelledby": "assoc-svg-title",
    });
    svg.appendChild(
      svgEl(
        "title",
        { id: "assoc-svg-title" },
        `Grouped distribution of ${formatAttrLabel(measureAttr)} across ${groupAttr.original_name} (${allVals.length} observations)`
      )
    );

    // Clean L-axis spines ONLY.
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

    const summaryRows = [];
    const jitterWidth = Math.min(26, laneW * 0.24);
    const pointCenterShift = state.showOverlay ? -Math.min(14, laneW * 0.14) : 0;
    const summaryCenterShift = Math.min(16, laneW * 0.16);

    groupNames.forEach((gName, gIdx) => {
      const entries = groupsMap.get(gName);
      const vals = entries.map((e) => e.val);
      const laneCenter = m.left + laneW * (gIdx + 0.5);

      const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
      const sd =
        vals.length >= 2
          ? Math.sqrt(vals.reduce((acc, v) => acc + (v - mean) ** 2, 0) / (vals.length - 1))
          : 0;
      const sorted = [...vals].sort((a, b) => a - b);
      const mid = Math.floor(sorted.length / 2);
      const median =
        sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;

      summaryRows.push({
        group: gName,
        n: vals.length,
        mean,
        sd,
        median,
        min: sorted[0],
        max: sorted[sorted.length - 1],
      });

      // X tick & group label with sample count.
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
      const shortName = gName.length > 15 ? `${gName.slice(0, 14)}…` : gName;
      svg.appendChild(
        svgEl(
          "text",
          {
            x: laneCenter,
            y: m.top + plotH + 22,
            "text-anchor": "middle",
            "font-size": "11",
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
          `n=${vals.length}`
        )
      );

      // Deterministic horizontal spread for individual observations (no random overlap).
      entries.forEach((entry, idx) => {
        const frac = entries.length === 1 ? 0 : ((idx % 5) - 2) / 2;
        const px = laneCenter + pointCenterShift + frac * (jitterWidth / 2);
        const py = sy(entry.val);
        const info = `${groupAttr.original_name}=${gName} · Row ${entry.sourceRow}: ${formatAttrLabel(measureAttr)}=${fmtNum(entry.val)}`;
        appendShapeMarker(svg, "circle-solid", px, py, 3.8, info, () => {
          el.assocReadout.textContent = info;
        });
      });

      // Offset Mean horizontal bar + ±1 SD whisker (clearly separated from points).
      if (state.showOverlay) {
        const sxPos = laneCenter + summaryCenterShift;
        const yMean = sy(mean);
        const yHi = sy(Math.min(yScale.max, mean + sd));
        const yLo = sy(Math.max(yScale.min, mean - sd));

        if (sd > 0) {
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
              x1: sxPos - 6,
              y1: yHi,
              x2: sxPos + 6,
              y2: yHi,
              stroke: "var(--ink)",
              "stroke-width": "2",
            })
          );
          svg.appendChild(
            svgEl("line", {
              x1: sxPos - 6,
              y1: yLo,
              x2: sxPos + 6,
              y2: yLo,
              stroke: "var(--ink)",
              "stroke-width": "2",
            })
          );
        }
        svg.appendChild(
          svgEl("line", {
            x1: sxPos - 10,
            y1: yMean,
            x2: sxPos + 10,
            y2: yMean,
            stroke: "var(--ink)",
            "stroke-width": "3.2",
          })
        );
      }
    });

    el.assocSvgHost.appendChild(svg);

    const caption = `${allVals.length} valid points across ${groupNames.length} groups (${excluded} NULL excluded). Individual points (●) offset beside Mean bar ± 1 SD whisker.`;
    el.assocFigcaption.textContent = caption;
    el.assocReadout.textContent = summaryRows
      .map((r) => `${r.group}: ${fmtNum(r.mean)} ± ${fmtNum(r.sd)} (n=${r.n})`)
      .join(" | ");

    // Accessible semantic table alternative for grouped summary.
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
    clearNode(el.distWarnings);
    el.distWarnings.hidden = true;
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

    if (attr.coercion_warnings && attr.coercion_warnings.length > 0) {
      el.distWarnings.hidden = false;
      const title = document.createElement("strong");
      title.textContent = "[!] INTEGRITY NOTE (PRESERVED WITHOUT SILENT MUTATION):";
      el.distWarnings.appendChild(title);
      for (const w of attr.coercion_warnings) {
        const p = document.createElement("span");
        p.textContent = `• ${w}`;
        el.distWarnings.appendChild(p);
      }
    }

    if (attr.numeric_summary && (attr.logical_type === "integer" || attr.logical_type === "float")) {
      renderNumericHistogramSvg(attr, rows);
    } else {
      renderCategoryBarsSvg(attr);
    }
  }

  function renderNumericHistogramSvg(attr, rows) {
    const vals = [];
    for (const r of rows) {
      const v = r[attr.column_name];
      if (typeof v === "number" && Number.isFinite(v)) vals.push(v);
    }
    const W = 540;
    const H = 250;
    const m = { top: 24, right: 20, bottom: 48, left: 48 };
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

    if (vals.length === 0) {
      el.distSvgHost.appendChild(svg);
      el.distFigcaption.textContent = "No non-null numeric observations.";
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
    const maxCount = Math.max(...counts, 1);

    // Clean L-axis spines.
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

    const stepW = plotW / nBins;
    const gap = Math.min(8, stepW * 0.2);
    const barW = Math.max(8, stepW - gap);

    counts.forEach((cnt, i) => {
      const bh = (cnt / maxCount) * plotH;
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
      if (cnt > 0) {
        svg.appendChild(
          svgEl(
            "text",
            {
              x: bx + barW / 2,
              y: Math.max(12, by - 5),
              "text-anchor": "middle",
              "font-size": "10",
              "font-weight": "700",
              fill: "var(--ink)",
            },
            String(cnt)
          )
        );
      }
    });

    // X min, median, max labels.
    const ns = attr.numeric_summary;
    const xTicks = [
      [m.left, `min ${fmtNum(ns.min)}`],
      [m.left + plotW / 2, `med ${fmtNum(ns.median)}`],
      [m.left + plotW, `max ${fmtNum(ns.max)}`],
    ];
    for (const [tx, label] of xTicks) {
      svg.appendChild(
        svgEl(
          "text",
          {
            x: tx,
            y: m.top + plotH + 20,
            "text-anchor": tx === m.left ? "start" : tx === m.left + plotW ? "end" : "middle",
            "font-size": "10",
            fill: "var(--ink)",
          },
          label
        )
      );
    }
    svg.appendChild(
      svgEl(
        "text",
        {
          x: m.left + plotW / 2,
          y: H - 8,
          "text-anchor": "middle",
          "font-size": "11",
          "font-weight": "700",
          fill: "var(--ink)",
        },
        formatAttrLabel(attr)
      )
    );

    el.distSvgHost.appendChild(svg);
    el.distFigcaption.textContent = `Mean=${fmtNum(ns.mean)}, SD=${fmtNum(ns.stddev)}, IQR=[${fmtNum(ns.p25)}, ${fmtNum(ns.p75)}]`;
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

      // On multi-dataset views, surface exact per-source-dataset coverage ratios.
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
    clearNode(el.schemaWarningsHost);
    el.schemaWarningsHost.hidden = true;
    el.schemaTargetMeta.textContent = `${descriptor.title} · ${descriptor.kind} · ${descriptor.row_count} rows`;

    if (descriptor.warnings && descriptor.warnings.length > 0) {
      el.schemaWarningsHost.hidden = false;
      const strong = document.createElement("strong");
      strong.textContent = "[!] VIEW / DATASET WARNINGS:";
      el.schemaWarningsHost.appendChild(strong);
      for (const w of descriptor.warnings) {
        const span = document.createElement("span");
        span.textContent = `• ${w}`;
        el.schemaWarningsHost.appendChild(span);
      }
    }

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

  // PANEL 3: ALIGN & LINK BUILDERS
  function targetAttributesById(targetId) {
    const ws = state.workspace;
    if (!ws) return [];
    const ds = ws.datasets.find((d) => d.dataset_id === targetId);
    if (ds) return ds.attributes;
    const view = ws.views.find((v) => v.target_id === targetId);
    if (view) return allAttributesOf(view);
    return [];
  }

  function refreshLinkKeyDropdowns() {
    const leftAttrs = targetAttributesById(el.linkLeftId.value);
    const rightAttrs = targetAttributesById(el.linkRightId.value);

    const bestSug = (state.workspace?.link_suggestions || []).find(
      (s) => s.left_id === el.linkLeftId.value && s.right_id === el.linkRightId.value
    );

    populateSelect(
      el.linkLeftKey,
      leftAttrs.map((a) => ({ value: a.column_name, label: `${a.original_name} (${a.role})` })),
      bestSug ? bestSug.left_key : leftAttrs[0]?.column_name || ""
    );
    populateSelect(
      el.linkRightKey,
      rightAttrs.map((a) => ({ value: a.column_name, label: `${a.original_name} (${a.role})` })),
      bestSug ? bestSug.right_key : rightAttrs[0]?.column_name || ""
    );
  }

  function renderOrganizeBuilders() {
    const ws = state.workspace;
    if (!ws) return;

    // Alignment dataset checkboxes.
    clearNode(el.alignDatasetsList);
    if (ws.datasets.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = "Upload 2+ datasets to stack vertically.";
      el.alignDatasetsList.appendChild(p);
    } else {
      ws.datasets.forEach((ds, idx) => {
        const row = document.createElement("div");
        row.className = "checkbox-row";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.id = `align-ds-${ds.dataset_id}`;
        cb.value = ds.dataset_id;
        cb.checked = idx < 2;
        const lbl = document.createElement("label");
        lbl.htmlFor = cb.id;
        lbl.textContent = `${ds.name} (${ds.row_count}x${ds.attributes.length})`;
        row.appendChild(cb);
        row.appendChild(lbl);
        el.alignDatasetsList.appendChild(row);
      });
    }

    // Alignment candidate checkboxes.
    clearNode(el.alignSuggestionsList);
    if (ws.alignment_suggestions.length === 0) {
      const p = document.createElement("p");
      p.className = "empty-inline";
      p.textContent = "Upload 2+ datasets to review alignment candidates.";
      el.alignSuggestionsList.appendChild(p);
    } else {
      const seenConcepts = new Set();
      ws.alignment_suggestions.forEach((s, idx) => {
        if (seenConcepts.has(s.suggested_concept_name)) return;
        seenConcepts.add(s.suggested_concept_name);
        const row = document.createElement("div");
        row.className = "checkbox-row";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.id = `align-sug-${idx}`;
        cb.dataset.index = String(idx);
        cb.checked = s.unit_compatible && s.similarity_score >= 0.5;
        const lbl = document.createElement("label");
        lbl.htmlFor = cb.id;
        const badge = s.unit_compatible ? "[UNIT OK]" : "[UNIT CONFLICT]";
        lbl.textContent = `${badge} ${s.suggested_concept_name}: ${s.left_dataset_id}.${s.left_attribute} + ${s.right_dataset_id}.${s.right_attribute}`;
        row.appendChild(cb);
        row.appendChild(lbl);
        el.alignSuggestionsList.appendChild(row);
      });
    }

    // Entity Link target dropdowns.
    const allTargets = [
      ...ws.datasets.map((d) => ({ value: d.dataset_id, label: `[DS] ${d.name}` })),
      ...ws.views.map((v) => ({ value: v.target_id, label: `[VIEW] ${v.title}` })),
    ];
    const topLink = ws.link_suggestions[0];
    const defaultLeft = topLink ? topLink.left_id : allTargets[0]?.value || "";
    const defaultRight = topLink ? topLink.right_id : allTargets[1]?.value || allTargets[0]?.value || "";
    populateSelect(el.linkLeftId, allTargets, defaultLeft);
    populateSelect(el.linkRightId, allTargets, defaultRight);
    refreshLinkKeyDropdowns();
  }

  el.linkLeftId.addEventListener("change", refreshLinkKeyDropdowns);
  el.linkRightId.addEventListener("change", refreshLinkKeyDropdowns);

  el.alignForm.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    clearBanners();
    const ws = state.workspace;
    if (!ws) return;

    const selectedDsIds = Array.from(
      el.alignDatasetsList.querySelectorAll('input[type="checkbox"]:checked')
    ).map((cb) => cb.value);

    if (selectedDsIds.length < 2) {
      setError("Select at least 2 datasets for a vertical alignment view.");
      return;
    }

    const dsSet = new Set(selectedDsIds);
    const alignedItems = [];
    const allowMismatch = el.alignAllowMismatch.checked;
    const checkedSugs = el.alignSuggestionsList.querySelectorAll('input[type="checkbox"]:checked');
    for (const cb of checkedSugs) {
      const s = ws.alignment_suggestions[Number(cb.dataset.index)];
      if (!s || !dsSet.has(s.left_dataset_id) || !dsSet.has(s.right_dataset_id)) continue;
      alignedItems.push({
        concept_name: s.suggested_concept_name,
        sources: {
          [s.left_dataset_id]: s.left_attribute,
          [s.right_dataset_id]: s.right_attribute,
        },
        allow_unit_mismatch: allowMismatch,
      });
    }

    try {
      const data = await apiJson("/api/views/align", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          view_id: el.alignViewId.value.trim(),
          title: el.alignTitle.value.trim(),
          dataset_ids: selectedDsIds,
          aligned_attributes: alignedItems,
          include_unmapped_attributes: el.alignIncludeUnmapped.checked,
        }),
      });
      setStatus(`Created aligned view '${data.descriptor.target_id}' (${data.descriptor.row_count} rows).`);
      applyWorkspaceUpdate(data.workspace, data.descriptor.target_id);
      selectTab(el.tabs[0]);
    } catch (err) {
      setError(err.message);
    }
  });

  function buildLinkSpecPayload() {
    return {
      view_id: el.linkViewId.value.trim(),
      title: el.linkTitle.value.trim(),
      left_id: el.linkLeftId.value,
      right_id: el.linkRightId.value,
      left_keys: [el.linkLeftKey.value],
      right_keys: [el.linkRightKey.value],
      join_type: el.joinInner.checked ? "inner" : "left",
      normalize_keys: el.linkNormalize.checked,
      allow_many_to_many: el.linkAllowMn.checked,
    };
  }

  el.btnLinkPreview.addEventListener("click", async () => {
    clearBanners();
    clearNode(el.linkPreviewBox);
    try {
      const data = await apiJson("/api/views/link/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildLinkSpecPayload()),
      });
      const d = data.diagnostics;
      el.linkPreviewBox.hidden = false;
      const lines = [
        `CARDINALITY: ${d.cardinality} | FAN-OUT: ${d.fan_out_detected ? "YES [!]" : "NO"}`,
        `ROWS: left=${d.left_rows}, right=${d.right_rows} → result=${d.result_rows}`,
        `COVERAGE: ${d.left_matched_rows}/${d.left_rows} left rows matched (${Math.round(d.left_coverage_ratio * 100)}%)`,
      ];
      if (d.sample_unmatched_left_keys.length > 0) {
        lines.push(`UNMATCHED LEFT SAMPLES: ${d.sample_unmatched_left_keys.join(", ")}`);
      }
      for (const w of d.warnings) {
        lines.push(`[!] ${w}`);
      }
      for (const line of lines) {
        const span = document.createElement("span");
        span.textContent = line;
        el.linkPreviewBox.appendChild(span);
      }
    } catch (err) {
      setError(err.message);
    }
  });

  el.linkForm.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    clearBanners();
    try {
      const data = await apiJson("/api/views/link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildLinkSpecPayload()),
      });
      setStatus(`Created linked view '${data.descriptor.target_id}' (${data.descriptor.row_count} rows).`);
      applyWorkspaceUpdate(data.workspace, data.descriptor.target_id);
      selectTab(el.tabs[0]);
    } catch (err) {
      setError(err.message);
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
      setError(err.message);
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
  el.modeGrouped.addEventListener("change", () => {
    if (el.modeGrouped.checked) {
      state.assocMode = "grouped";
      syncAssocControls();
      renderAssociationGraph();
      renderQuickAssociationChips();
    }
  });

  el.modeScatter.addEventListener("change", () => {
    if (el.modeScatter.checked) {
      state.assocMode = "scatter";
      syncAssocControls();
      renderAssociationGraph();
      renderQuickAssociationChips();
    }
  });

  el.assocXSelect.addEventListener("change", () => {
    state.assocX = el.assocXSelect.value;
    renderAssociationGraph();
    renderQuickAssociationChips();
  });

  el.assocYSelect.addEventListener("change", () => {
    state.assocY = el.assocYSelect.value;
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

  el.distColSelect.addEventListener("change", () => {
    state.distCol = el.distColSelect.value;
    renderDistributionCard();
  });

  el.btnJumpOrganize.addEventListener("click", () => {
    selectTab(el.tabs[2], { moveFocus: true });
  });

  // INITIAL BOOTSTRAP
  async function boot() {
    try {
      const workspace = await apiJson("/api/workspace");
      applyWorkspaceUpdate(workspace, null);
    } catch (err) {
      setError(`Unable to connect to local LabBoard middleware: ${err.message}`);
    }
  }

  boot();
})();
