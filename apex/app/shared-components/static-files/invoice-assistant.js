document.addEventListener("DOMContentLoaded", () => {
  const dialog = document.getElementById("inv-query-dialog");
  if (!dialog) return;
  const launcher = document.querySelector(".inv-query-launcher");
  const panel = dialog.querySelector(".inv-query-chat");
  const question = panel.querySelector("textarea");
  const status = panel.querySelector("[role=status]");
  const send = panel.querySelector("[data-query-send]");
  const menu = dialog.querySelector(".inv-query-menu");
  const create = menu.querySelector("[data-query-create]");
  const removeConversation = menu.querySelector("[data-query-delete]");
  const sessionsToggle = dialog.querySelector("[data-query-sessions]");
  const sessions = dialog.querySelector("#inv-query-conversations");
  const sessionList = sessions.querySelector("[data-query-session-list]");
  const noSessions = sessions.querySelector("[data-query-no-sessions]");
  const questionLimit = panel.querySelector("#inv-query-limit");
  const history = panel.querySelector(".inv-query-history");
  const sqlDialog = document.getElementById("inv-query-sql-dialog");
  const saveDialog = document.getElementById("inv-query-save-dialog");
  const createDialog = document.getElementById("inv-query-create-dialog");
  const conversationName = createDialog.querySelector("[data-query-name]");
  const confirmCreate = createDialog.querySelector("[data-query-confirm-create]");
  const deleteDialog = document.getElementById("inv-query-delete-dialog");
  const confirmDelete = deleteDialog.querySelector("[data-query-confirm-delete]");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const nativeFieldSizing = CSS.supports("field-sizing", "content");
  const numbers = new Intl.NumberFormat("en", {maximumFractionDigits: 6});
  const percentages = new Intl.NumberFormat("en", {style: "percent", maximumFractionDigits: 1});
  const metrics = {executions: "Executions", documents: "Documents", templates: "Fields", amounts: "Amount"};
  const dimensions = {none: "Group", source: "Source", state: "Status", template: "Template", month: "UTC month"};
  const states = {QUEUED: "Queued", RUNNING: "Running", DONE: "Complete", REVIEW: "Needs review", ERROR: "Error"};
  const chartColors = ["#00945c", "#db6700", "#e21d53", "#2669f1", "#863ae8", "#008ab8", "#c0439a", "#668b05"];
  let busy = false;
  let conversationId = null;
  let savedConversations = [];
  let savedTranscript = [];
  const previousView = window.history.state?.invoiceAssistantView;
  const draftKey = previousView?.draftKey || window.crypto.randomUUID?.();
  const draftStorageKey = draftKey ? `invoice-assistant-draft:${draftKey}` : null;

  function updateControls() {
    const tooLong = question.value.length > question.maxLength;
    send.disabled = busy || !question.value.trim() || tooLong;
    create.disabled = busy;
    removeConversation.disabled = busy || !conversationId;
    sessionList.querySelectorAll("button").forEach(button => { button.setAttribute("aria-disabled", String(busy)); });
    confirmCreate.disabled = busy || !conversationName.value.trim() || conversationName.value.length > conversationName.maxLength;
    confirmDelete.disabled = busy;
    if (tooLong) {
      question.setAttribute("aria-invalid", "true");
      status.textContent = `Enter a question of up to ${question.maxLength} characters.`;
    } else if (question.hasAttribute("aria-invalid")) {
      question.removeAttribute("aria-invalid");
      status.textContent = "";
    }
    question.readOnly = busy;
    if (!nativeFieldSizing && question.offsetWidth) {
      question.style.blockSize = "auto";
      question.style.blockSize = question.scrollHeight + "px";
    }
  }

  function setQuestionLimit(maximum) {
    if (!Number.isInteger(maximum) || maximum < 1 || maximum > 1000) return;
    question.maxLength = maximum;
    questionLimit.textContent = `Maximum ${maximum} characters.`;
  }

  function request(name, data) {
    return apex.server.process(name, data, {timeout: 45000, dataType: "json", error() {}});
  }

  function appendText(parent, tag, content) {
    const element = document.createElement(tag);
    element.textContent = content;
    parent.append(element);
    return element;
  }

  function scrollConversation() {
    history.scrollTo({top: history.scrollHeight, behavior: reducedMotion.matches ? "instant" : "smooth"});
  }

  function renderTable(container, filters, rows) {
    const templates = filters.metric === "templates";
    const amounts = filters.metric === "amounts";
    const metric = metrics[filters.metric];
    const frame = appendText(container, "div", "");
    frame.className = "inv-query-results inv-scroll-frame";
    frame.tabIndex = 0;
    frame.setAttribute("role", "region");
    frame.setAttribute("aria-label", "Query results");
    const table = appendText(frame, "table", "");
    const head = table.createTHead().insertRow();
    const groupLabel = templates ? "Template" : amounts ? "Currency" : dimensions[filters.dimension];
    const headers = templates ? [groupLabel, "Version", metric] : [groupLabel, metric];
    headers.forEach(label => {
      appendText(head, "th", label).scope = "col";
    });
    const body = table.createTBody();
    rows.slice(0, 50).forEach(item => {
      const row = body.insertRow();
      const group = filters.dimension === "state" ? states[item.group] || item.group : item.group;
      row.insertCell().textContent = group;
      if (templates) row.insertCell().textContent = item.version;
      row.insertCell().textContent = typeof item.value === "string" ? item.value : numbers.format(item.value);
    });
    return frame;
  }

  function chartDescription({group, value}, total) {
    return `${group} · ${numbers.format(value)} (${percentages.format(total ? value / total : 0)})`;
  }

  function createChartTooltip(container, placement) {
    const tooltip = appendText(container, "div", "");
    tooltip.classList.add("inv-query-chart-tooltip", placement);
    tooltip.setAttribute("aria-hidden", "true");
    tooltip.hidden = true;
    return tooltip;
  }

  function renderPie(chart, rows) {
    const ns = "http://www.w3.org/2000/svg";
    const wrap = appendText(chart, "div", "");
    wrap.className = "inv-query-pie-wrap";
    const disk = document.createElementNS(ns, "svg");
    disk.classList.add("inv-query-pie");
    disk.setAttribute("viewBox", "0 0 100 100");
    disk.setAttribute("aria-hidden", "true");
    wrap.append(disk);
    const tooltip = createChartTooltip(wrap, "inv-query-pie-tooltip");
    const legend = appendText(chart, "ul", "");
    legend.className = "inv-query-pie-legend";
    const total = rows.reduce((sum, row) => sum + row.value, 0);
    const sectors = [];
    const descriptions = rows.map(row => chartDescription(row, total));
    let angle = -Math.PI / 2;
    let hovered = null;
    let focused = null;
    const point = at => `${(50 + 48 * Math.cos(at)).toFixed(6)} ${(50 + 48 * Math.sin(at)).toFixed(6)}`;
    const showDetail = () => {
      const index = hovered ?? focused;
      tooltip.hidden = index === null;
      tooltip.textContent = index === null ? "" : descriptions[index];
      sectors.forEach((sector, sectorIndex) => sector.classList.toggle("is-highlighted", index === sectorIndex));
    };
    const onHover = (element, index) => {
      element.addEventListener("pointerenter", () => { hovered = index; showDetail(); });
      element.addEventListener("pointerleave", () => { hovered = null; showDetail(); });
    };
    rows.forEach((row, index) => {
      const portion = row.value / total;
      if (portion > 0) {
        const start = angle;
        angle += portion * 2 * Math.PI;
        const sector = document.createElementNS(ns, "path");
        sector.setAttribute("d", `M50 50 L${point(start)} A48 48 0 ${portion > .5 ? 1 : 0} 1 ${point(angle)} Z`);
        sector.setAttribute("fill", chartColors[index]);
        disk.append(sector);
        sectors[index] = sector;
        onHover(sector, index);
      }
      const item = appendText(legend, "li", "");
      const category = appendText(item, "button", "");
      category.type = "button";
      category.setAttribute("aria-label", descriptions[index]);
      const key = appendText(category, "span", "");
      key.className = "inv-query-key";
      key.style.backgroundColor = chartColors[index];
      key.setAttribute("aria-hidden", "true");
      appendText(category, "span", row.group);
      onHover(category, index);
      category.addEventListener("focus", () => { focused = index; showDetail(); });
      category.addEventListener("blur", () => { focused = null; showDetail(); });
      category.addEventListener("click", () => category.focus());
    });
  }

  function bindBarDetails(chart, rows) {
    const tooltip = createChartTooltip(chart, "inv-query-bar-tooltip");
    const total = rows.reduce((sum, row) => sum + row.value, 0);
    let hovered;
    let focused;
    function updateTooltip() {
      const active = hovered ?? focused;
      tooltip.hidden = !active;
      if (!active) return;
      tooltip.textContent = active.description;
      const plot = chart.getBoundingClientRect();
      const bar = active.bar.getBoundingClientRect();
      const halfWidth = tooltip.getBoundingClientRect().width / 2;
      const center = bar.left + bar.width / 2 - plot.left;
      const visibleWidth = Math.min(chart.clientWidth, plot.width);
      const left = Math.max(halfWidth, Math.min(center, visibleWidth - halfWidth));
      const top = Math.max(0, bar.top - plot.top - tooltip.offsetHeight - 4);
      tooltip.style.left = `${chart.scrollLeft + left}px`;
      tooltip.style.top = `${chart.scrollTop + top}px`;
    }
    return (track, bar, row) => {
      const detail = {bar, description: chartDescription(row, total)};
      track.tabIndex = 0;
      track.setAttribute("role", "img");
      track.setAttribute("aria-label", detail.description);
      track.addEventListener("focus", () => { focused = detail; updateTooltip(); });
      track.addEventListener("blur", () => { focused = null; updateTooltip(); });
      track.addEventListener("click", () => track.focus({preventScroll: true}));
      bar.addEventListener("pointerenter", () => { hovered = detail; updateTooltip(); });
      bar.addEventListener("pointerleave", () => { hovered = null; updateTooltip(); });
    };
  }

  function renderChart(chart, rows, mode) {
    chart.replaceChildren();
    chart.dataset.view = mode;
    const vertical = mode === "bar" && chart.closest(".inv-dashboard-tile");
    chart.setAttribute("aria-label", mode === "pie" ? "Pie chart" : vertical ? "Vertical bar chart" : "Bar chart");
    if (mode === "pie") {
      renderPie(chart, rows);
      return;
    }
    let max = Math.max(1, ...rows.map(row => row.value));
    if (vertical) {
      const step = Math.ceil(max / 4);
      const intervals = Math.ceil(max / step);
      max = intervals * step;
      const axis = appendText(chart, "div", "");
      axis.className = "inv-query-bar-axis";
      axis.setAttribute("aria-hidden", "true");
      for (let tick = intervals; tick >= 0; tick--) {
        appendText(axis, "span", numbers.format(tick * step));
      }
    }
    const list = appendText(chart, "ul", "");
    const attachBarDetails = vertical ? bindBarDetails(chart, rows) : null;
    rows.forEach((row, index) => {
      const item = appendText(list, "li", "");
      appendText(item, "span", row.group);
      if (!vertical) appendText(item, "strong", numbers.format(row.value));
      const track = appendText(item, "div", "");
      track.className = "inv-query-bar";
      const bar = appendText(track, "span", "");
      bar.style[vertical ? "blockSize" : "inlineSize"] = `${row.value / max * 100}%`;
      bar.style.backgroundColor = chartColors[index % chartColors.length];
      if (attachBarDetails) attachBarDetails(track, bar, row);
      else track.setAttribute("aria-hidden", "true");
    });
  }

  function bindResultAnimation(view, output, showView, inChat) {
    let resize;
    view.addEventListener("change", () => {
      const animate = inChat && !reducedMotion.matches;
      const start = animate ? output.getBoundingClientRect().height : 0;
      resize?.cancel();
      showView();
      if (animate) {
        const end = output.getBoundingClientRect().height;
        const motion = getComputedStyle(output);
        resize = output.animate([
          {height: `${start}px`, opacity: .72, overflow: "clip"},
          {height: `${end}px`, opacity: 1, overflow: "clip"}
        ], {
          duration: parseFloat(motion.getPropertyValue("--resize-dur")),
          easing: motion.getPropertyValue("--resize-ease").trim()
        });
      }
    });
  }

  function addResultViewOptions(view, dashboardTile, canPie, preferred) {
    appendText(view, "option", dashboardTile ? "Vertical bars" : "Bar chart").value = "bar";
    if (dashboardTile) appendText(view, "option", "Horizontal bars").value = "horizontal";
    if (canPie) appendText(view, "option", "Pie chart").value = "pie";
    appendText(view, "option", "Table").value = "table";
    view.value = preferred === "table" || (preferred === "pie" && canPie) ? preferred : "bar";
  }

  function renderResultView(container, body, result, fixedView, displayed, counts, dashboardTile, chatAnswer) {
    const {filters, rows, presentation} = result;
    const canChart = counts && filters.dimension !== "none" &&
      displayed.every(row => Number.isFinite(row.value) && row.value >= 0);
    const canPie = canChart && rows.length <= chartColors.length && rows.filter(row => row.value > 0).length > 1;
    const view = canChart ? appendText(container, "select", "") : null;
    const output = view && chatAnswer ? appendText(container, "div", "") : body;
    const chart = view ? appendText(output, "figure", "") : null;
    const frame = renderTable(output, filters, displayed);
    if (view) {
      if (chatAnswer) output.className = "inv-query-chart-output";
      view.className = "inv-query-view";
      view.setAttribute("aria-label", "Result view");
      chart.className = "inv-query-chart";
      addResultViewOptions(view, dashboardTile, canPie, fixedView || presentation);
      const showView = () => {
        chart.hidden = view.value === "table";
        frame.hidden = !chart.hidden;
        if (chart.hidden && frame.isConnected) invoiceTableScroll(frame);
        if (!chart.hidden) renderChart(chart, displayed.map(row => ({
          group: filters.dimension === "state" ? states[row.group] || row.group : row.group,
          value: row.value
        })), view.value);
      };
      bindResultAnimation(view, output, showView, chatAnswer);
      showView();
    }
    return {frame, view};
  }

  function renderAnswerActions(heading, result, resultView, frame, summary) {
    const {sql, rows} = result;
    const hasSql = typeof sql === "string" && sql.trim();
    const canAdd = result.turnId && rows.length;
    if (resultView || hasSql || canAdd) {
      const actions = appendText(heading, "div", "");
      actions.className = "inv-query-result-actions";
      if (resultView) actions.append(resultView);
      if (hasSql) actionButton(actions, "SQL", () => showSql(result));
      if (!canAdd) return;
      const addVisualization = actionButton(actions, "Add visualization", () => {
        const mode = resultView?.value || (frame ? "table" : "total");
        showDashboardDialog({result, mode, title: summary.slice(0, 100)});
      });
      const icon = document.getElementById("inv-query-add-icon");
      addVisualization.setAttribute("aria-label", "Add visualization");
      addVisualization.title = "Add visualization";
      if (icon) addVisualization.replaceChildren(icon.content.cloneNode(true));
    }
  }

  function renderResults(container, result, fixedView) {
    const {filters, rows, presentation} = result;
    const dashboardTile = container.classList.contains("inv-dashboard-tile");
    const counts = filters.metric === "executions" || filters.metric === "documents";
    const summary = [filters.metric === "templates" ? "Template versions" : metrics[filters.metric],
      filters.source, states[filters.state], filters.days ? "Last " + filters.days + " days" : "",
      filters.field].filter(Boolean).join(" · ");
    const chatAnswer = container.classList.contains("inv-query-answer");
    const heading = chatAnswer ? appendText(container, "div", "") : container;
    if (chatAnswer) heading.className = "inv-query-result-heading";
    if (!dashboardTile) appendText(heading, "p", summary).title = summary;
    const body = dashboardTile ? appendText(container, "div", "") : container;
    if (dashboardTile) body.className = "inv-dashboard-tile-body";
    const displayed = rows.slice(0, 50);
    let frame;
    let resultView;
    if (!rows.length) {
      appendText(body, "p", "No matching records.");
    } else if (counts && filters.dimension === "none" && rows.length === 1 && (fixedView || presentation) !== "table") {
      const total = dashboardTile ? appendText(body, "div", "") : body;
      if (dashboardTile) total.className = "inv-dashboard-total";
      appendText(total, "strong", numbers.format(rows[0].value)).className = "inv-query-total";
    } else {
      ({frame, view: resultView} = renderResultView(container, body, result, fixedView, displayed,
        counts, dashboardTile, chatAnswer));
      if (rows.length > 50) appendText(container, "p", "Showing the first 50 groups. Narrow your question to see more.");
    }
    if (chatAnswer) renderAnswerActions(heading, result, resultView, frame, summary);
    return frame;
  }

  function actionButton(parent, label, action) {
    const button = appendText(parent, "button", label);
    button.type = "button";
    button.className = "t-Button";
    button.addEventListener("click", action);
    return button;
  }

  function showSql(result) {
    sqlDialog.querySelector("code").textContent = result.sql;
    openAnimated(sqlDialog);
    sqlDialog.querySelector("pre").scrollTop = 0;
  }

  async function dashboardAction(name, ...values) {
    const data = {x01: name};
    if (name === "save") {
      const [id, operations] = values;
      data.x02 = id;
      data.f01 = operations.map(operation => JSON.stringify(operation));
    } else {
      values.forEach((value, index) => { data["x0" + (index + 2)] = value; });
    }
    const reply = await request("MANAGE_INV_DASHBOARDS", data);
    if (!reply || reply.error) throw new Error(reply?.error || "The dashboard request could not be completed.");
    return reply;
  }

  const dashboardPage = document.querySelector("[data-dashboard-page]");
  const saveTitle = saveDialog.querySelector("[data-dashboard-title]");
  const saveName = saveDialog.querySelector("[data-dashboard-name]");
  const saveTarget = saveDialog.querySelector("[data-dashboard-target]");
  const submit = saveDialog.querySelector("[data-dashboard-submit]");
  const saveStatus = saveDialog.querySelector("[data-dashboard-save-status]");
  let pendingTile;
  let saving = false;
  let saveDialogVersion = 0;

  function toggleDashboardName() {
    saveName.closest("label").hidden = Boolean(pendingTile && saveTarget.value);
  }

  async function showDashboardDialog(tile) {
    const version = ++saveDialogVersion;
    pendingTile = tile;
    saveTitle.value = tile?.title || "";
    saveName.value = "";
    saveTarget.replaceChildren();
    appendText(saveTarget, "option", "New dashboard…").value = "";
    saveTitle.closest("label").hidden = !tile;
    saveTarget.closest("label").hidden = !tile;
    saveDialog.querySelector("h2").textContent = tile ? "Save visualization" : "New dashboard";
    saveStatus.textContent = "";
    toggleDashboardName();
    saveDialog.showModal();
    submit.disabled = Boolean(tile);
    if (!tile) {
      saveName.focus();
      return;
    }
    try {
      const reply = await dashboardAction("list");
      if (version !== saveDialogVersion) return;
      reply.dashboards.forEach(board => { appendText(saveTarget, "option", board.name).value = board.id; });
    } catch (error) {
      if (version === saveDialogVersion) saveStatus.textContent = error.message;
    } finally {
      if (version === saveDialogVersion) {
        submit.disabled = false;
        if (saveDialog.open) saveTitle.focus({preventScroll: true});
      }
    }
  }

  async function saveDashboard() {
    if (submit.disabled || saving) return;
    const title = saveTitle.value.trim();
    const name = saveName.value.trim();
    const target = saveTarget.value;
    if (pendingTile && !title) { saveTitle.focus(); saveStatus.textContent = "Enter a title."; return; }
    if ((!pendingTile || !target) && !name) { saveName.focus(); saveStatus.textContent = "Enter a dashboard name."; return; }
    saving = true;
    submit.disabled = true;
    saveStatus.textContent = "";
    try {
      if (!pendingTile) {
        const board = await dashboardAction("create", name);
        saveDialog.close();
        await loadDashboards(board.id);
        window.apex.message?.showPageSuccess?.("Dashboard created.");
      } else {
        const {result, mode} = pendingTile;
        if (dashboardPage) {
          let id = target;
          if (!id) {
            id = String((await dashboardAction("create", name)).id);
            appendText(saveTarget, "option", name).value = id;
            saveTarget.value = id;
            toggleDashboardName();
          }
          if (id !== boardId && !await loadDashboards(id)) throw new Error("The dashboard could not be loaded.");
          stageDashboardChange(id, {action: "pin", turnId: result.turnId, title,
            presentation: mode, clientId: `draft-${++draftId}`}, result);
          saveDialog.close();
          closeDialog();
        } else {
          const saved = await dashboardAction("stage_pin", target, result.turnId, title, mode, name);
          const url = new URL(saved.dashboardUrl, location.href);
          if (url.origin !== location.origin) throw new Error("The dashboard link is unavailable.");
          url.hash = "dashboard-" + saved.dashboardId;
          saveDialog.close();
          location.assign(url.href);
        }
      }
    } catch (error) {
      saveStatus.textContent = error.message;
    } finally {
      saving = false;
      submit.disabled = false;
    }
  }

  const boardTabs = dashboardPage?.querySelector("[data-board-tabs]");
  const boardTabNav = dashboardPage?.querySelector("[data-board-tab-nav]");
  const previousBoardTabs = boardTabNav?.querySelector("[data-board-tabs-previous]");
  const nextBoardTabs = boardTabNav?.querySelector("[data-board-tabs-next]");
  const boardPanel = dashboardPage?.querySelector(".inv-dashboard-panel");
  const boardStatus = dashboardPage?.querySelector("[data-board-status]");
  const boardAnnouncement = dashboardPage?.querySelector("[data-board-announcement]");
  const boardTiles = dashboardPage?.querySelector("[data-board-tiles]");
  const boardRefresh = dashboardPage?.querySelector("[data-board-refresh]");
  const boardSave = dashboardPage?.querySelector("[data-board-save]");
  const boardCreate = dashboardPage?.querySelector("[data-board-create]");
  const refreshConfirm = dashboardPage?.querySelector("[data-board-refresh-confirm]");
  const refreshProgress = dashboardPage?.querySelector("[data-board-refresh-progress]");
  const layoutDialog = dashboardPage?.querySelector("[data-board-layout-dialog]");
  const menuIcon = dashboardPage?.querySelector("[data-board-menu-icon]");
  const moveIcon = dashboardPage?.querySelector("[data-board-move-icon]");
  const layoutColumns = layoutDialog?.querySelector("[data-board-layout-columns]");
  const layoutRows = layoutDialog?.querySelector("[data-board-layout-rows]");
  const layoutStatus = layoutDialog?.querySelector("[role=status]");
  const removeDialog = dashboardPage?.querySelector("[data-board-remove-dialog]");
  const renameDialog = dashboardPage?.querySelector("[data-board-rename-dialog]");
  const deleteBoardButton = renameDialog?.querySelector("[data-board-delete-open]");
  const deleteBoardDialog = dashboardPage?.querySelector("[data-board-delete-dialog]");
  const confirmBoardDelete = deleteBoardDialog?.querySelector("[data-board-delete-confirm]");
  const cancelBoardDelete = deleteBoardDialog?.querySelector("[data-board-delete-cancel]");
  const savedTime = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"});
  const drafts = new Map();
  let draftId = 0;
  let loadedTiles = [];
  let activeTiles = [];
  let boardColumnCount = 1;
  const boardPositions = new Map();
  const boardCells = new Map();
  const lastBoardRow = 40;
  let refreshing = false;
  let savingDraft = false;
  let loadingBoard = false;
  let cancelTileMove;
  let pendingLayout;
  let pendingRemoval;
  let renameTarget;
  let boardTitleButton;
  let boardId = "";
  let boardVersion = 0;
  let boardTabMotion;

  function hasBoardChanges() {
    return loadedTiles.length !== activeTiles.length || activeTiles.some((tile, index) => {
      const saved = loadedTiles[index];
      return tile.id !== saved.id || tile.title !== saved.title || (tile.columnSpan ?? 1) !== (saved.columnSpan ?? 1) ||
        (tile.rowSpan ?? 1) !== (saved.rowSpan ?? 1) || (tile.gridColumn ?? null) !== (saved.gridColumn ?? null) ||
        (tile.gridRow ?? null) !== (saved.gridRow ?? null);
    });
  }

  function updateBoardControls() {
    const busy = loadingBoard || refreshing || savingDraft;
    boardRefresh.disabled = busy || !loadedTiles.length;
    boardSave.disabled = busy || !hasBoardChanges();
  }

  function stageDashboardChange(id, operation, result) {
    const draft = drafts.get(id) || [];
    if (id !== boardId || savingDraft || loadingBoard) throw new Error("Wait for the dashboard to finish loading or saving.");
    const previous = draft.at(-1)?.operation;
    const replace = ["layout", "rename_tile"].includes(operation.action) &&
      previous?.action === operation.action && previous.tileId === operation.tileId;
    if (!replace && draft.length >= 100) throw new Error("Save the current changes before making more changes.");
    if (operation.action === "pin" && activeTiles.length >= 20) throw new Error("A dashboard can contain up to 20 visualizations.");
    if (replace) draft[draft.length - 1] = {operation, result};
    else draft.push({operation, result});
    drafts.set(id, draft);
    renderBoard();
  }

  function renderBoard() {
    cancelTileMove?.();
    activeTiles = loadedTiles.map(tile => ({...tile}));
    for (const {operation, result} of drafts.get(boardId) || []) {
      const {action, clientId, title, presentation, tileId, beforeTileId, columnSpan, rowSpan, gridColumn, gridRow} = operation;
      if (action === "pin") {
        activeTiles.push({id: clientId, title, presentation, result});
        continue;
      }
      const index = activeTiles.findIndex(tile => tile.id === tileId);
      if (index < 0) continue;
      if (action === "rename_tile") {
        activeTiles[index].title = title;
        continue;
      }
      const [tile] = activeTiles.splice(index, 1);
      if (action === "layout") {
        const before = activeTiles.findIndex(other => String(other.id) === beforeTileId);
        activeTiles.splice(before < 0 ? activeTiles.length : before, 0, {...tile, columnSpan, rowSpan, gridColumn, gridRow});
      }
    }
    const dirty = hasBoardChanges();
    if (!dirty && !drafts.get(boardId)?.some(({operation}) => operation.clientId?.startsWith("draft-apex-"))) {
      drafts.delete(boardId);
    }
    boardStatus.textContent = activeTiles.length ? "" :
      "Add a visualization from AI Assistant to fill this dashboard.";
    boardAnnouncement.textContent = "";
    boardTiles.replaceChildren();
    activeTiles.forEach(renderDashboardTile);
    placeBoardTiles();
    updateBoardControls();
  }

  function boardGridColumns() {
    return Number(getComputedStyle(boardTiles).getPropertyValue("--inv-dashboard-columns")) || 1;
  }

  function boardSlot(tile, column, row) {
    return {column, row, width: Math.min(tile.columnSpan || 1, boardColumnCount), height: tile.rowSpan || 1};
  }

  function cellsInSlot({column, row, width, height}) {
    const cells = [];
    for (let y = row; y < row + height; y++) {
      for (let x = column; x < column + width; x++) cells.push(`${x}:${y}`);
    }
    return cells;
  }

  function slotIsFree(slot, movingTileId) {
    return slot.column >= 1 && slot.column + slot.width - 1 <= boardColumnCount && slot.row >= 1 &&
      cellsInSlot(slot).every(cell => !boardCells.has(cell) || boardCells.get(cell) === movingTileId);
  }

  function placeBoardTiles() {
    boardColumnCount = boardGridColumns();
    boardPositions.clear();
    boardCells.clear();
    // Reserve explicitly positioned cards before filling the remaining grid in reading order.
    const hasPosition = tile => tile.gridColumn != null && tile.gridRow != null;
    const positioned = activeTiles.filter(hasPosition);
    let nextColumn = 1;
    let nextRow = 1;
    for (const tile of [...positioned, ...activeTiles.filter(tile => !hasPosition(tile))]) {
      const anchor = hasPosition(tile);
      const slot = boardSlot(tile, anchor ? tile.gridColumn : nextColumn, anchor ? tile.gridRow : nextRow);
      if (anchor) slot.column = Math.min(slot.column, boardColumnCount - slot.width + 1);
      while (!slotIsFree(slot)) {
        if (++slot.column + slot.width - 1 <= boardColumnCount) continue;
        slot.column = 1;
        slot.row++;
      }
      if (!anchor) {
        nextColumn = slot.column + slot.width;
        nextRow = slot.row;
      }
      boardPositions.set(String(tile.id), slot);
      for (const cell of cellsInSlot(slot)) boardCells.set(cell, tile.id);
    }
    for (const card of boardTiles.querySelectorAll("[data-board-tile-id]")) {
      const {column, row, width, height} = boardPositions.get(card.dataset.boardTileId);
      card.dataset.gridColumn = column;
      card.dataset.gridRow = row;
      card.style.gridColumn = `${column} / span ${width}`;
      card.style.gridRow = `${row} / span ${height}`;
    }
  }

  function makeBoardDropGuides(tile) {
    const bottomRow = Math.max(...Array.from(boardPositions.values(), ({row, height}) => row + height));
    const guides = [];
    const origin = boardPositions.get(String(tile.id));
    for (let row = 1; row <= Math.min(bottomRow, lastBoardRow); row++) {
      for (let column = 1; column <= boardColumnCount; column++) {
        if ((column === origin.column && row === origin.row) || !slotIsFree(boardSlot(tile, column, row), tile.id)) continue;
        const guide = document.createElement("span");
        guide.className = "inv-dashboard-drop-guide";
        guide.setAttribute("aria-hidden", "true");
        guide.dataset.boardDropColumn = column;
        guide.dataset.boardDropRow = row;
        guide.style.gridArea = `${row} / ${column}`;
        guides.push(guide);
      }
    }
    boardTiles.append(...guides);
    return guides;
  }

  function renderDashboardTile(tile) {
    const card = appendText(boardTiles, "article", "");
    card.className = "inv-dashboard-tile";
    card.dataset.boardTileId = tile.id;
    card.dataset.columns = Number(tile.columnSpan) === 2 ? "2" : "1";
    card.dataset.rows = Number(tile.rowSpan) === 2 ? "2" : "1";
    const header = appendText(card, "header", "");
    const title = dashboardPage.querySelector("[data-board-title-template]").content.firstElementChild.cloneNode(true);
    title.querySelector("span").textContent = tile.title;
    title.disabled = false;
    title.title = `Rename visualization: ${tile.title}`;
    title.dataset.boardTileTitle = tile.id;
    appendText(header, "h3", "").append(title);
    title.addEventListener("click", () => showRenameDialog(title, tile));
    const controls = appendText(header, "div", "");
    controls.className = "inv-dashboard-card-controls";
    const move = appendText(controls, "button", "");
    move.type = "button";
    move.className = "t-Button t-Button--icon t-Button--noLabel inv-dashboard-move";
    move.dataset.boardTileMove = tile.id;
    move.title = "Drag to move visualization";
    move.setAttribute("aria-label", "Move " + tile.title);
    move.setAttribute("aria-describedby", "inv-dashboard-move-help");
    move.append(moveIcon.content.cloneNode(true));
    bindTileMove(move, card, tile);
    const actions = appendText(controls, "details", "");
    actions.className = "inv-query-menu inv-dashboard-menu";
    const toggle = appendText(actions, "summary", "");
    toggle.className = "t-Button t-Button--icon t-Button--noLabel";
    toggle.dataset.boardTileMenu = tile.id;
    toggle.title = "Visualization actions";
    toggle.setAttribute("aria-label", "Actions for " + tile.title);
    toggle.append(menuIcon.content.cloneNode(true));
    const options = appendText(actions, "div", "");
    options.className = "inv-query-menu-items";
    const addAction = (label, action) => actionButton(options, label, () => {
      actions.open = false;
      toggle.focus({preventScroll: true});
      action();
    });
    const sql = addAction("View SQL", () => showSql(tile.result));
    sql.disabled = !tile.result?.sql;
    addAction("Resize", () => showLayoutDialog(tile, card));
    addAction("Delete", () => {
      pendingRemoval = {id: boardId, tileId: tile.id};
      removeDialog.querySelector("p").textContent = `Delete “${tile.title}” from this dashboard? Save the dashboard to apply this change.`;
      removeDialog.showModal();
    });
    actions.addEventListener("keydown", event => {
      if (event.key === "Escape" && actions.open) {
        actions.open = false;
        toggle.focus();
      }
    });
    if (tile.result?.status === "ok") {
      const frame = renderResults(card, tile.result, tile.presentation);
      const view = card.querySelector(":scope > .inv-query-view");
      if (view) controls.prepend(view);
      if (frame && !frame.hidden) invoiceTableScroll(frame);
      const timestamp = Date.parse(tile.refreshedAt);
      if (Number.isFinite(timestamp)) {
        const time = appendText(card, "time", `Last updated ${savedTime.format(timestamp)}`);
        time.dateTime = tile.refreshedAt;
      }
    } else {
      appendText(card, "p", "No saved result. Refresh the dashboard to run this visualization.");
    }
  }

  function stageTileMove(tile, before, announcement, slot = null) {
    try {
      stageDashboardChange(boardId, {action: "layout", tileId: tile.id, beforeTileId: before ? String(before.id) : null,
        columnSpan: tile.columnSpan || 1, rowSpan: tile.rowSpan || 1, gridColumn: slot?.column ?? null, gridRow: slot?.row ?? null});
      boardTiles.querySelector(`[data-board-tile-move="${CSS.escape(String(tile.id))}"]`)?.focus();
      boardAnnouncement.textContent = `${tile.title} moved to ${announcement}.`;
    } catch (error) {
      boardStatus.textContent = error.message;
    }
  }

  function moveTile(tile, targetIndex) {
    const origin = activeTiles.indexOf(tile);
    if (origin < 0 || targetIndex < 0 || targetIndex === origin || targetIndex >= activeTiles.length) return;
    const next = activeTiles[targetIndex + (targetIndex > origin ? 1 : 0)];
    stageTileMove(tile, next, `position ${targetIndex + 1}`);
  }

  function moveTileToSlot(tile, column, row) {
    const slot = boardSlot(tile, column, row);
    if (row > lastBoardRow || !slotIsFree(slot, tile.id)) return false;
    const next = activeTiles.find(other => {
      const position = boardPositions.get(String(other.id));
      return other !== tile && (position.row > row || (position.row === row && position.column > column));
    });
    stageTileMove(tile, next, `row ${row}, column ${column}`, slot);
    return true;
  }

  function highlightTileDropTarget(point, card, previous) {
    const hit = document.elementFromPoint(point.clientX, point.clientY)?.closest("[data-board-tile-id], [data-board-drop-row]");
    if (previous) delete previous.dataset.drop;
    if (!hit || hit === card || hit.parentElement !== boardTiles) return null;
    hit.dataset.drop = "";
    return hit;
  }

  function scrollTileDrag({clientX: x, clientY: y}) {
    const bounds = boardPanel.getBoundingClientRect();
    if (x < bounds.left || x >= bounds.right || y < bounds.top || y >= bounds.bottom) return false;
    const delta = y < bounds.top + 32 ? -12 : y > bounds.bottom - 32 ? 12 : 0;
    const previous = boardPanel.scrollTop;
    boardPanel.scrollTop += delta;
    return boardPanel.scrollTop !== previous;
  }

  function canStartTileDrag(event) {
    return !cancelTileMove && event.button === 0 && event.isPrimary && !savingDraft && !loadingBoard && !refreshing;
  }

  function applyTileDrop(tile, card, destination) {
    if (!card.isConnected || !destination) return;
    if (destination.boardDropRow) {
      moveTileToSlot(tile, Number(destination.boardDropColumn), Number(destination.boardDropRow));
    } else {
      moveTile(tile, activeTiles.findIndex(other => String(other.id) === destination.boardTileId));
    }
  }

  function moveTileWithKeyboard(event, tile, dragging) {
    const rtl = getComputedStyle(boardTiles).direction === "rtl";
    const step = {ArrowUp: -1, ArrowDown: 1, ArrowLeft: rtl ? 1 : -1, ArrowRight: rtl ? -1 : 1}[event.key];
    if (!step || dragging || refreshing) return;
    event.preventDefault();
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      const {column, row} = boardPositions.get(String(tile.id));
      if (moveTileToSlot(tile, column, row + step)) return;
    }
    moveTile(tile, activeTiles.indexOf(tile) + step);
  }

  function clearTileDragPreview(card, label, guides, target) {
    label?.remove();
    for (const guide of guides) guide.remove();
    card.classList.remove("is-moving");
    if (target) delete target.dataset.drop;
  }

  function bindTileMove(handle, card, tile) {
    let start;
    let label;
    let target;
    let frame;
    let point;
    let guides = [];

    function updateDropTarget() {
      target = highlightTileDropTarget(point, card, target);
    }

    function scrollWhileDragging() {
      frame = null;
      if (!label || !card.isConnected || !scrollTileDrag(point)) return;
      updateDropTarget();
      frame = requestAnimationFrame(scrollWhileDragging);
    }

    function finishMove() {
      if (!start) return;
      const id = start.pointerId;
      start = null;
      cancelTileMove = null;
      if (handle.hasPointerCapture(id)) handle.releasePointerCapture(id);
      cancelAnimationFrame(frame);
      frame = null;
      clearTileDragPreview(card, label, guides, target);
      label = null;
      guides = [];
      target = null;
    }

    handle.addEventListener("pointerdown", event => {
      if (!canStartTileDrag(event)) return;
      event.preventDefault();
      handle.focus({preventScroll: true});
      boardTiles.querySelector(".inv-dashboard-menu[open]")?.removeAttribute("open");
      start = event;
      handle.setPointerCapture(event.pointerId);
      cancelTileMove = finishMove;
    });
    handle.addEventListener("pointermove", event => {
      if (start?.pointerId !== event.pointerId) return;
      if (!label) {
        if (Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) < 5) return;
        label = appendText(dashboardPage, "div", tile.title);
        label.className = "inv-dashboard-drag-label";
        label.setAttribute("aria-hidden", "true");
        card.classList.add("is-moving");
        guides = makeBoardDropGuides(tile);
      }
      point = event;
      label.style.transform = `translate(${event.clientX + 12}px, ${event.clientY + 12}px)`;
      updateDropTarget();
      if (frame == null) frame = requestAnimationFrame(scrollWhileDragging);
    });
    handle.addEventListener("pointerup", event => {
      if (start?.pointerId !== event.pointerId) return;
      if (label) {
        point = event;
        updateDropTarget();
      }
      const destination = target?.dataset;
      finishMove();
      applyTileDrop(tile, card, destination);
    });
    for (const event of ["pointercancel", "lostpointercapture"]) handle.addEventListener(event, finishMove);
    handle.addEventListener("keydown", event => {
      if (event.key === "Escape") finishMove();
      moveTileWithKeyboard(event, tile, Boolean(start));
    });
  }

  function syncPendingPins(id, pins) {
    const serverIds = new Set(pins.map(pin => pin.id));
    const expired = new Set();
    const draft = drafts.get(id) || [];
    for (const {operation: {clientId}} of draft) {
      if (clientId?.startsWith("draft-apex-") && !serverIds.has(clientId)) expired.add(clientId);
    }
    const current = draft.filter(({operation}) => !expired.has(operation.clientId) && !expired.has(operation.tileId));
    for (const {operation} of current) {
      if (expired.has(operation.beforeTileId)) operation.beforeTileId = null;
    }
    for (const {id: clientId, turnId, title, presentation, result} of pins) {
      if (!current.some(({operation}) => operation.clientId === clientId)) {
        current.push({operation: {action: "pin", clientId, turnId, title, presentation}, result});
      }
    }
    if (current.length) drafts.set(id, current);
    else drafts.delete(id);
  }

  async function loadBoard(switching = false) {
    const id = boardId;
    if (!id) return;
    const version = ++boardVersion;
    loadingBoard = true;
    boardTabMotion?.cancel();
    cancelTileMove?.();
    boardPanel.setAttribute("aria-busy", "true");
    boardStatus.textContent = "";
    boardTiles.replaceChildren();
    if (switching) boardPanel.scrollTop = 0;
    loadedTiles = [];
    activeTiles = [];
    updateBoardControls();
    const placeholder = setTimeout(() => {
      if (version === boardVersion) boardPanel.setAttribute("data-show-skeleton", "");
    }, 120);
    try {
      const board = await dashboardAction("read", id);
      if (version !== boardVersion) return;
      loadedTiles = board.tiles;
      syncPendingPins(id, board.pendingPins || []);
      renderBoard();
      if (!reducedMotion.matches && activeTiles.length && (switching || boardPanel.hasAttribute("data-show-skeleton"))) {
        const easing = getComputedStyle(boardTiles).getPropertyValue("--ease-smooth-out").trim();
        boardTabMotion = boardTiles.animate([{opacity: .2}, {opacity: 1}], {duration: 180, easing});
      }
      return true;
    } catch (error) {
      if (version === boardVersion) boardStatus.textContent = error.message;
    } finally {
      clearTimeout(placeholder);
      if (version === boardVersion) {
        loadingBoard = false;
        boardPanel.setAttribute("aria-busy", "false");
        boardPanel.removeAttribute("data-show-skeleton");
        updateBoardControls();
      }
    }
  }

  async function refreshBoard() {
    if (boardRefresh.disabled) return;
    refreshing = true;
    updateBoardControls();
    refreshConfirm.close();
    const id = boardId;
    const status = refreshProgress.querySelector("[data-board-refresh-status]");
    const percent = refreshProgress.querySelector("[data-board-refresh-percent]");
    const progress = refreshProgress.querySelector("progress");
    const results = refreshProgress.querySelector("[data-board-refresh-items]");
    const close = refreshProgress.querySelector("[data-board-progress-close]");
    const finished = refreshProgress.querySelector("[data-board-refresh-finished]");
    results.replaceChildren();
    const jobs = loadedTiles.map(tile => {
      const row = appendText(results, "tr", "");
      appendText(row, "th", tile.title).scope = "row";
      return {tile, state: appendText(row, "td", "Waiting"), duration: appendText(row, "td", "—")};
    });
    close.disabled = true;
    finished.hidden = true;
    status.textContent = "";
    progress.max = jobs.length;
    progress.value = 0;
    percent.textContent = "0%";
    refreshProgress.showModal();

    let updated = 0;
    for (const [index, {tile, state, duration}] of jobs.entries()) {
      state.textContent = "Updating";
      status.textContent = `${index + 1} of ${jobs.length} · ${tile.title}`;
      const started = performance.now();
      let success;
      try {
        success = (await dashboardAction("refresh", id, tile.id)).refreshed === true;
      } catch {
        success = false;
      }
      state.textContent = success ? "Updated" : "Failed";
      const seconds = Math.round((performance.now() - started) / 1000);
      const elapsed = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
        .map(part => String(part).padStart(2, "0")).join(":");
      duration.textContent = "";
      appendText(duration, "time", elapsed).dateTime = `PT${seconds}S`;
      if (success) updated++;
      progress.value = index + 1;
      percent.textContent = `${Math.round((100 * progress.value) / jobs.length)}%`;
    }

    const reloaded = id !== boardId || await loadBoard();
    const failed = jobs.length - updated;
    finished.hidden = false;
    status.textContent = `${updated} of ${jobs.length} visualizations updated.` +
      (failed ? ` ${failed} failed.` : "") + (reloaded ? "" : " The dashboard could not be reloaded.");
    refreshing = false;
    updateBoardControls();
    close.disabled = false;
    close.focus();
  }

  function showLayoutDialog(tile, card) {
    layoutColumns.value = card.dataset.columns;
    layoutRows.value = card.dataset.rows;
    pendingLayout = {id: boardId, tile, original: [layoutColumns.value, layoutRows.value]};
    layoutStatus.textContent = "";
    openAnimated(layoutDialog);
  }

  function animateBoardResize(before) {
    const cards = Array.from(boardTiles.querySelectorAll("[data-board-tile-id]"), card => [card, card.getBoundingClientRect()]);
    const motion = getComputedStyle(boardTiles);
    const duration = parseFloat(motion.getPropertyValue("--inv-dashboard-resize-duration"));
    const easing = motion.getPropertyValue("--ease-smooth-out").trim();
    // Use the transitions.dev resize timing with transforms so grid tracks can resolve once.
    for (const [card, after] of cards) {
      const previous = before.get(card.dataset.boardTileId);
      if (!previous || !after.width || !after.height) continue;
      const x = previous.left - after.left;
      const y = previous.top - after.top;
      const width = previous.width / after.width;
      const height = previous.height / after.height;
      if (!x && !y && width === 1 && height === 1) continue;
      card.animate([
        {transformOrigin: "top left", transform: `translate(${x}px, ${y}px) scale(${width}, ${height})`},
        {transformOrigin: "top left", transform: "none"}
      ], {duration, easing});
    }
  }

  function saveLayout() {
    if (!layoutDialog.open || layoutDialog.dataset.motion === "closing") return;
    const {id, tile, original} = pendingLayout;
    if (layoutColumns.value === original[0] && layoutRows.value === original[1]) {
      closeAnimated(layoutDialog);
      return;
    }
    const before = reducedMotion.matches ? null : new Map(Array.from(boardTiles.querySelectorAll("[data-board-tile-id]"),
      card => [card.dataset.boardTileId, card.getBoundingClientRect()]));
    try {
      const next = activeTiles[activeTiles.indexOf(tile) + 1];
      stageDashboardChange(id, {action: "layout", tileId: tile.id, beforeTileId: next ? String(next.id) : null,
        columnSpan: Number(layoutColumns.value), rowSpan: Number(layoutRows.value),
        gridColumn: tile.gridColumn ?? null, gridRow: tile.gridRow ?? null});
    } catch (error) {
      layoutStatus.textContent = error.message;
      return;
    }
    try {
      if (before) animateBoardResize(before);
    } finally {
      closeAnimated(layoutDialog, () => {
        if (id !== boardId) return;
        const menu = boardTiles.querySelector(`[data-board-tile-menu="${CSS.escape(String(tile.id))}"]`);
        if (!menu) return;
        menu.focus({preventScroll: true});
        const [animation] = menu.closest("[data-board-tile-id]").getAnimations();
        const reveal = () => {
          if (document.activeElement === menu) menu.scrollIntoView({block: "nearest", inline: "nearest"});
        };
        if (animation) animation.finished.then(reveal, reveal);
        else reveal();
      });
    }
  }

  async function saveDashboardDraft() {
    if (boardSave.disabled) return;
    const id = boardId;
    const operations = drafts.get(id).map(({operation}) => operation);
    savingDraft = true;
    updateBoardControls();
    boardStatus.textContent = "Saving dashboard…";
    try {
      const reply = await dashboardAction("save", id, operations);
      if (!reply.saved) throw new Error("The dashboard changes could not be saved.");
      drafts.delete(id);
      if (id === boardId && await loadBoard()) boardPanel.focus();
      window.apex.message?.showPageSuccess?.("Dashboard saved.");
    } catch (error) {
      if (id === boardId && operations.some(({clientId}) => clientId?.startsWith("draft-apex-"))) await loadBoard();
      if (id === boardId) boardStatus.textContent = error.message;
    } finally {
      savingDraft = false;
      updateBoardControls();
    }
  }

  function boardIdFromHash() {
    return /^#dashboard-(\d+)$/.exec(location.hash)?.[1];
  }

  function focusBoardTab(tab) {
    for (const item of boardTabs.children) item.tabIndex = item === tab ? 0 : -1;
    tab.focus();
  }

  function updateBoardTabScroll() {
    const position = Math.abs(boardTabs.scrollLeft);
    previousBoardTabs.setAttribute("aria-disabled", String(position < 1));
    nextBoardTabs.setAttribute("aria-disabled", String(boardTabs.scrollWidth - boardTabs.clientWidth - position < 1));
  }

  function fitBoardTabs() {
    if (boardTabNav.hidden) return;
    const buttonsWidth = previousBoardTabs.offsetWidth + nextBoardTabs.offsetWidth;
    const overflow = boardTabs.scrollWidth - boardTabs.clientWidth > buttonsWidth + 1;
    const active = boardTabs.querySelector('[aria-selected="true"]');
    if (!overflow && [previousBoardTabs, nextBoardTabs].includes(document.activeElement)) active?.focus({preventScroll: true});
    previousBoardTabs.hidden = nextBoardTabs.hidden = !overflow;
    active?.scrollIntoView({block: "nearest", inline: "nearest"});
    updateBoardTabScroll();
  }

  function scrollBoardTabs(distance, behavior) {
    const direction = getComputedStyle(boardTabs).direction === "rtl" ? -1 : 1;
    const offset = direction * boardTabs.scrollLeft;
    const limit = boardTabs.scrollWidth - boardTabs.clientWidth;
    const target = Math.max(0, Math.min(offset + distance, limit));
    if (target === offset) return false;
    boardTabs.scrollTo({left: direction * target, behavior});
    return true;
  }

  function showRenameDialog(trigger, tile = null) {
    renameTarget = {id: tile ? boardId : trigger.dataset.boardId, tile, name: tile ? tile.title : trigger.textContent};
    renameDialog.querySelector("h2").textContent = tile ? "Rename visualization" : "Rename dashboard";
    renameDialog.querySelector("label span").textContent = tile ? "Visualization title" : "Dashboard name";
    const name = renameDialog.querySelector("input");
    name.value = renameTarget.name;
    deleteBoardButton.hidden = Boolean(tile);
    renameDialog.querySelector("[role=status]").textContent = "";
    renameDialog.showModal();
    name.select();
  }

  function updateBoardTitle(tab) {
    if (!boardTitleButton) return;
    boardTitleButton.querySelector("span").textContent = tab?.textContent || "Dashboards";
    boardTitleButton.disabled = !tab;
    boardTitleButton.title = tab ? `Rename dashboard: ${tab.textContent}` : "";
  }

  async function applyRename() {
    const submitRename = renameDialog.querySelector("[data-board-rename-submit]");
    if (submitRename.disabled) return;
    const cancel = renameDialog.querySelector("[data-board-rename-cancel]");
    const name = renameDialog.querySelector("input").value.trim();
    const status = renameDialog.querySelector("[role=status]");
    const {id, tile} = renameTarget;
    if (!name) {
      status.textContent = tile ? "Enter a visualization title." : "Enter a dashboard name.";
      return;
    }
    if (tile) {
      if (name !== tile.title) {
        try {
          stageDashboardChange(id, {action: "rename_tile", tileId: tile.id, title: name});
        } catch (error) {
          status.textContent = error.message;
          return;
        }
      }
      renameDialog.close();
      boardTiles.querySelector(`[data-board-tile-title="${CSS.escape(String(tile.id))}"]`)?.focus({preventScroll: true});
      return;
    }
    submitRename.disabled = true;
    cancel.disabled = true;
    deleteBoardButton.disabled = true;
    status.textContent = "";
    try {
      const result = await dashboardAction("rename", id, name);
      if (!result.renamed) throw new Error("The dashboard could not be renamed.");
      const tab = Array.from(boardTabs.children).find(item => item.dataset.boardId === id);
      if (tab) {
        tab.querySelector("span").textContent = name;
        tab.title = name;
        if (tab.dataset.boardId === boardId) updateBoardTitle(tab);
        fitBoardTabs();
      }
      renameDialog.close();
      window.apex.message?.showPageSuccess?.("Dashboard updated.");
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submitRename.disabled = false;
      cancel.disabled = false;
      deleteBoardButton.disabled = false;
    }
  }

  async function applyBoardDelete() {
    if (confirmBoardDelete.disabled) return;
    const {id} = renameTarget;
    const status = deleteBoardDialog.querySelector("[role=status]");
    if (refreshing || savingDraft) {
      status.textContent = "Wait for the dashboard to finish updating.";
      return;
    }
    confirmBoardDelete.disabled = cancelBoardDelete.disabled = true;
    status.textContent = "";
    try {
      const result = await dashboardAction("delete", id);
      if (!result.deleted) throw new Error("The dashboard could not be deleted.");
      const tab = Array.from(boardTabs.children).find(item => item.dataset.boardId === id);
      const next = id === boardId ? tab?.nextElementSibling || tab?.previousElementSibling :
        boardTabs.querySelector('[aria-selected="true"]');
      drafts.delete(id);
      tab?.remove();
      deleteBoardDialog.close();
      renameDialog.close();
      if (id === boardId || boardIdFromHash() === id) {
        const url = new URL(location.href);
        url.hash = next ? "dashboard-" + next.dataset.boardId : "";
        window.history.replaceState(null, "", url.href);
      }
      if (next && id === boardId) selectBoard(next, false);
      if (!next) showEmptyBoard();
      fitBoardTabs();
      (next || boardCreate).focus({preventScroll: true});
    } catch (error) {
      status.textContent = error.message;
    } finally {
      confirmBoardDelete.disabled = cancelBoardDelete.disabled = false;
    }
  }

  async function selectBoard(tab, writeHash) {
    const previous = boardTabs.querySelector('[aria-selected="true"]');
    boardId = tab.dataset.boardId;
    updateBoardTitle(tab);
    for (const item of boardTabs.children) {
      item.setAttribute("aria-selected", String(item === tab));
      item.tabIndex = item === tab ? 0 : -1;
    }
    boardPanel.setAttribute("aria-labelledby", tab.id);
    boardPanel.removeAttribute("aria-label");
    if (writeHash && boardIdFromHash() !== boardId) {
      const url = new URL(window.location.href);
      url.hash = "dashboard-" + boardId;
      window.history.pushState(null, "", url.href);
    }
    tab.scrollIntoView({block: "nearest", inline: "nearest"});
    return loadBoard(Boolean(previous && previous !== tab));
  }

  async function loadDashboards(preferred) {
    boardStatus.textContent = "Loading dashboards…";
    try {
      const {dashboards} = await dashboardAction("list");
      boardTabs.replaceChildren();
      for (const board of dashboards) {
        const tab = appendText(boardTabs, "button", "");
        appendText(tab, "span", board.name);
        tab.type = "button";
        tab.id = `inv-dashboard-tab-${board.id}`;
        tab.dataset.boardId = board.id;
        tab.setAttribute("role", "tab");
        tab.setAttribute("aria-controls", boardPanel.id);
        tab.title = board.name;
      }
      boardTabNav.hidden = !dashboards.length;
      if (!boardTabNav.hidden) {
        fitBoardTabs();
        const requested = String(preferred ?? boardIdFromHash() ?? boardId);
        const tab = Array.from(boardTabs.children).find(item => item.dataset.boardId === requested) || boardTabs.firstElementChild;
        return await selectBoard(tab, Boolean(preferred));
      } else {
        showEmptyBoard();
      }
    } catch (error) {
      boardStatus.textContent = error.message;
    }
  }

  function showEmptyBoard() {
    ++boardVersion;
    loadingBoard = false;
    boardTabNav.hidden = true;
    boardId = "";
    updateBoardTitle();
    loadedTiles = [];
    activeTiles = [];
    boardTiles.replaceChildren();
    boardPanel.removeAttribute("aria-labelledby");
    boardPanel.removeAttribute("data-show-skeleton");
    boardPanel.setAttribute("aria-label", "Dashboard");
    boardPanel.setAttribute("aria-busy", "false");
    updateBoardControls();
    boardStatus.textContent = "Create a dashboard or save a visualization from AI Assistant.";
  }

  function createTurn(text) {
    const turn = document.createElement("article");
    turn.className = "inv-query-turn";
    appendText(turn, "p", text).className = "inv-query-bubble inv-query-question";
    return turn;
  }

  function renderReply(answer, result) {
    if (result?.status === "ok") return renderResults(answer, result);
    if (result?.status === "unclear") {
      appendText(answer, "p", "Try asking about execution counts, document counts, template versions or batch amounts by field key.");
    } else if (result?.status === "unavailable") {
      appendText(answer, "p", "The AI Assistant is unavailable. Try again later.");
    } else {
      throw new Error("Invalid query response");
    }
  }

  function applyConversation(reply, preserveDraft = false) {
    setQuestionLimit(reply.maxQuestionChars);
    const nextId = reply.conversationId ?? null;
    const transcript = reply.turns.slice(-20);
    if (nextId !== conversationId || JSON.stringify(transcript) !== JSON.stringify(savedTranscript)) {
      const turns = document.createDocumentFragment();
      transcript.forEach(({question: text, result}) => {
        const turn = createTurn(text);
        turn.dataset.restored = "";
        const answer = appendText(turn, "div", "");
        answer.className = "inv-query-bubble inv-query-answer";
        renderReply(answer, result);
        turns.append(turn);
      });
      if (nextId !== conversationId && !preserveDraft) question.value = "";
      history.replaceChildren(turns);
      history.querySelectorAll(".inv-query-results:not([hidden])").forEach(invoiceTableScroll);
      savedTranscript = transcript;
      scrollConversation();
    }
    conversationId = nextId;
    if (JSON.stringify(reply.conversations) !== JSON.stringify(savedConversations)) {
      savedConversations = reply.conversations;
      sessionList.replaceChildren();
      savedConversations.forEach(({id, title}) => {
        const button = actionButton(appendText(sessionList, "li", ""), title, async () => {
          if (busy || !(await restoreConversation(id))) return;
          if (dialog.dataset.layout !== "expanded") showSessions(false);
          question.focus({preventScroll: true});
        });
        button.dataset.conversationId = id;
      });
      noSessions.hidden = savedConversations.length > 0;
    }
    sessionList.querySelectorAll("button").forEach(button => {
      if (button.dataset.conversationId === conversationId) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
    });
    rememberAssistantView();
  }

  async function restoreConversation(id = conversationId, preserveDraft = false) {
    if (busy) return;
    busy = true;
    updateControls();
    status.textContent = "";
    try {
      applyConversation(await request("RESTORE_QUERY_CONVERSATION", {x01: id || ""}), preserveDraft);
      return true;
    } catch {
      status.textContent = "The conversation could not be loaded.";
    } finally {
      busy = false;
      updateControls();
    }
  }

  function showPendingTurn(text) {
    const turn = createTurn(text);
    const typing = appendText(turn, "div", "");
    typing.className = "inv-query-bubble inv-query-typing";
    appendText(typing, "span", "AI Assistant is preparing a response.").className = "u-VisuallyHidden";
    for (let index = 0; index < 3; index++) appendText(typing, "i", "").setAttribute("aria-hidden", "true");
    history.append(turn);
    while (history.children.length > 20) history.firstElementChild.remove();
    scrollConversation();
    return {turn, typing};
  }

  function acceptAnswer(answer, result, text) {
    const frame = renderReply(answer, result);
    if (result.status === "unavailable") {
      question.value = text;
    } else {
      conversationId = result.conversationId ?? conversationId;
      savedTranscript = [...savedTranscript, {question: text, result}].slice(-20);
      rememberAssistantView();
    }
    return frame;
  }

  async function ask() {
    const draft = question.value;
    const text = draft.trim();
    if (send.disabled || !text || question.value.length > question.maxLength) return;
    busy = true;
    question.value = "";
    updateControls();
    status.textContent = "";
    const {turn, typing} = showPendingTurn(text);

    const answer = document.createElement("div");
    answer.className = "inv-query-bubble inv-query-answer";
    let frame;
    let discarded = false;
    const firstTurn = !savedTranscript.length;
    try {
      const result = await request("ASK_QUERY_AGENT", {x01: text, x02: conversationId || ""});
      if (result?.status === "too_long") {
        discarded = true;
        setQuestionLimit(result.maxQuestionChars);
        question.value = draft;
        return;
      }
      discarded = result?.status === "stale";
      if (!discarded) frame = acceptAnswer(answer, result, text);
    } catch {
      answer.textContent = "The query could not be completed. Try again.";
      question.value = text;
    } finally {
      if (discarded) turn.remove();
      else typing.replaceWith(answer);
      if (frame && !frame.hidden) invoiceTableScroll(frame);
      scrollConversation();
      busy = false;
      updateControls();
    }
    if (discarded || (firstTurn && savedTranscript.length)) restoreConversation();
  }

  async function changeConversation(action) {
    if (busy) return;
    const deleting = action === "delete";
    const actionDialog = deleting ? deleteDialog : createDialog;
    if (!deleting && confirmCreate.disabled) return;
    busy = true;
    status.textContent = "";
    actionDialog.querySelector("[role=status]").textContent = "";
    updateControls();
    try {
      const reply = await request("MANAGE_INV_CONVERSATIONS", {x01: action, x02: deleting ? conversationId : conversationName.value.trim()});
      if (deleting ? reply?.deleted !== true : !reply?.conversationId) throw new Error("Conversation change failed");
      actionDialog.close();
      conversationId = deleting ? null : reply.conversationId;
      history.replaceChildren();
      question.value = "";
      savedTranscript = [];
      applyConversation(await request("RESTORE_QUERY_CONVERSATION", {x01: conversationId || ""}));
    } catch {
      const errorTarget = actionDialog.open ? actionDialog.querySelector("[role=status]") : status;
      errorTarget.textContent = "The conversation could not be updated. Try again.";
    } finally {
      busy = false;
      updateControls();
      if (!actionDialog.open && dialog.dataset.motion === "open") question.focus({preventScroll: true});
    }
  }

  function showSessions(show) {
    if (!show && sessions.contains(document.activeElement)) sessionsToggle.focus({preventScroll: true});
    sessions.inert = !show;
    sessions.hidden = !show;
    sessionsToggle.setAttribute("aria-expanded", String(show));
    if (dialog.dataset.motion === "open") rememberAssistantView();
  }

  function rememberAssistantView(open = dialog.dataset.motion === "open") {
    const state = {...window.history.state};
    if (open) {
      state.invoiceAssistantView = {
        expanded: dialog.dataset.layout === "expanded",
        conversations: !sessions.hidden,
        conversationId,
        draftKey
      };
    } else if (state.invoiceAssistantView) {
      delete state.invoiceAssistantView;
    } else {
      return;
    }
    try {
      window.history.replaceState(state, "");
    } catch {
      // Restoring the view is optional when the browser denies history changes.
    }
  }

  window.addEventListener("pagehide", () => {
    if (dialog.dataset.motion !== "open" || !draftStorageKey || !question.value) return;
    try {
      window.sessionStorage.setItem(draftStorageKey, question.value);
    } catch {
      // Storage may be disabled by the browser.
    }
  });

  function openAnimated(target) {
    target.showModal();
    void target.offsetWidth;
    target.dataset.motion = "open";
  }

  function closeAnimated(target, onClosed) {
    if (!target.open || target.dataset.motion === "closing") return;
    target.dataset.motion = "closing";
    const exit = target.getAnimations().find(animation => animation.transitionProperty === "opacity");
    const finish = () => {
      target.close();
      delete target.dataset.motion;
      onClosed?.();
    };
    if (exit) exit.finished.then(finish, finish);
    else finish();
  }

  question.addEventListener("input", updateControls);
  question.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      ask();
    }
  });
  send.addEventListener("click", () => {
    question.focus({preventScroll: true});
    ask();
  });
  create.addEventListener("click", () => {
    menu.open = false;
    menu.querySelector("summary").focus({preventScroll: true});
    conversationName.value = "";
    createDialog.querySelector("[role=status]").textContent = "";
    updateControls();
    createDialog.showModal();
    conversationName.focus({preventScroll: true});
  });
  conversationName.addEventListener("input", updateControls);
  conversationName.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      changeConversation("create");
    }
  });
  confirmCreate.addEventListener("click", () => changeConversation("create"));
  removeConversation.addEventListener("click", () => {
    menu.open = false;
    menu.querySelector("summary").focus({preventScroll: true});
    deleteDialog.querySelector("[role=status]").textContent = "";
    deleteDialog.showModal();
  });
  confirmDelete.addEventListener("click", () => changeConversation("delete"));
  for (const actionDialog of [createDialog, deleteDialog]) {
    actionDialog.querySelector("[data-aux-close]").addEventListener("click", () => { if (!busy) actionDialog.close(); });
    actionDialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  }
  sessionsToggle.addEventListener("click", () => showSessions(sessions.hidden));
  dialog.addEventListener("focusout", event => {
    if (menu.open && event.relatedTarget && !menu.contains(event.relatedTarget)) menu.open = false;
  });
  dialog.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !menu.open) return;
    event.preventDefault();
    menu.open = false;
    menu.querySelector("summary").focus({preventScroll: true});
  });
  updateControls();
  document.body.append(launcher, dialog, sqlDialog, saveDialog, createDialog, deleteDialog);
  sqlDialog.querySelector("[data-aux-close]").addEventListener("click", () => closeAnimated(sqlDialog));
  sqlDialog.addEventListener("cancel", event => {
    event.preventDefault();
    closeAnimated(sqlDialog);
  });
  saveDialog.querySelector("[data-aux-close]").addEventListener("click", () => { if (!saving) saveDialog.close(); });
  saveDialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });
  saveDialog.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.isComposing && event.target.matches("input")) {
      event.preventDefault();
      saveDashboard();
    }
  });
  saveTarget.addEventListener("change", toggleDashboardName);
  submit.addEventListener("click", saveDashboard);
  if (dashboardPage) {
    const toolbar = dashboardPage.querySelector("[data-board-toolbar]");
    const region = dashboardPage.closest(".t-Region, .demo-region");
    const toolbarHost = region?.querySelector(".t-Region-headerItems--buttons") || region?.querySelector(":scope > .t-Region-header, :scope > header");
    toolbarHost?.append(toolbar);
    const heading = region?.querySelector(".t-Region-title, :scope > header > :is(h1, h2), :scope > .t-Region-header > :is(h1, h2)");
    if (heading) {
      boardTitleButton = dashboardPage.querySelector("[data-board-title-template]").content.firstElementChild.cloneNode(true);
      heading.replaceChildren(boardTitleButton);
      boardTitleButton.addEventListener("click", () => {
        const active = boardTabs.querySelector('[aria-selected="true"]');
        if (active) showRenameDialog(active);
      });
    }
    const dashboardFooter = document.getElementById("t_Footer");
    const fitDashboard = () => {
      const height = window.invoiceScrollSpace(region || dashboardPage, dashboardPage);
      dashboardPage.style.setProperty("--inv-dashboard-height", `${height}px`);
    };
    const dashboardChrome = new ResizeObserver(fitDashboard);
    const boardResize = new ResizeObserver(() => {
      if (boardGridColumns() === boardColumnCount) return;
      cancelTileMove?.();
      placeBoardTiles();
    });
    boardResize.observe(boardTiles);
    const regionHeader = toolbarHost?.closest(".t-Region-header, header") || toolbarHost;
    for (const element of [document.getElementById("t_Header"), regionHeader, dashboardFooter]) {
      if (element) dashboardChrome.observe(element);
    }
    window.addEventListener("resize", fitDashboard);
    fitDashboard();
    new ResizeObserver(fitBoardTabs).observe(boardTabNav);
    boardTabs.addEventListener("scroll", updateBoardTabScroll, {passive: true});
    for (const [button, direction] of [[previousBoardTabs, -1], [nextBoardTabs, 1]]) {
      button.addEventListener("click", () => {
        if (button.getAttribute("aria-disabled") === "true") return;
        scrollBoardTabs(direction * boardTabs.clientWidth * .75, reducedMotion.matches ? "instant" : "smooth");
      });
    }
    boardTabs.addEventListener("wheel", event => {
      if (!event.cancelable || event.ctrlKey || Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return;
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? boardTabs.clientWidth : 1;
      if (scrollBoardTabs(event.deltaY * unit, "instant")) event.preventDefault();
    }, {passive: false});
    boardTabs.addEventListener("click", event => {
      const tab = event.target.closest("[role=tab]");
      if (tab && tab.dataset.boardId !== boardId) selectBoard(tab, true);
    });
    boardTabs.addEventListener("dblclick", event => {
      const tab = event.target.closest("[role=tab]");
      if (tab) showRenameDialog(tab);
    });
    boardTabs.addEventListener("keydown", event => {
      const tabs = Array.from(boardTabs.children);
      const index = tabs.indexOf(event.target);
      if (index < 0) return;
      if (event.key === "F2") {
        event.preventDefault();
        showRenameDialog(tabs[index]);
        return;
      }
      const rtl = getComputedStyle(boardTabs).direction === "rtl";
      const next = {
        ArrowLeft: (index + tabs.length + (rtl ? 1 : -1)) % tabs.length,
        ArrowRight: (index + tabs.length + (rtl ? -1 : 1)) % tabs.length,
        Home: 0,
        End: tabs.length - 1
      }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      focusBoardTab(tabs[next]);
    });
    window.addEventListener("hashchange", () => {
      const requested = boardIdFromHash();
      if (requested === boardId) return;
      const tab = Array.from(boardTabs.children).find(item => item.dataset.boardId === requested) || boardTabs.firstElementChild;
      if (tab && tab.dataset.boardId !== boardId) selectBoard(tab, false);
    });
    boardRefresh.addEventListener("click", () => refreshConfirm.showModal());
    boardSave.addEventListener("click", saveDashboardDraft);
    refreshConfirm.querySelector("[data-board-refresh-start]").addEventListener("click", refreshBoard);
    refreshConfirm.querySelector("[data-board-refresh-cancel]").addEventListener("click", () => refreshConfirm.close());
    refreshProgress.querySelector("[data-board-progress-close]").addEventListener("click", () => {
      refreshProgress.close();
      if (!boardRefresh.disabled) boardRefresh.focus();
    });
    refreshProgress.addEventListener("cancel", event => { if (refreshing) event.preventDefault(); });
    refreshProgress.addEventListener("close", () => { if (!boardRefresh.disabled) boardRefresh.focus(); });
    layoutDialog.querySelector("[data-board-layout-submit]").addEventListener("click", saveLayout);
    layoutDialog.querySelector("[data-board-layout-cancel]").addEventListener("click", () => closeAnimated(layoutDialog));
    layoutDialog.addEventListener("cancel", event => {
      event.preventDefault();
      closeAnimated(layoutDialog);
    });
    removeDialog.querySelector("[data-board-remove-cancel]").addEventListener("click", () => removeDialog.close());
    removeDialog.querySelector("[data-board-remove-confirm]").addEventListener("click", () => {
      const {id, tileId} = pendingRemoval;
      removeDialog.close();
      try {
        stageDashboardChange(id, {action: "remove", tileId});
        boardSave.focus();
      } catch (error) {
        boardStatus.textContent = error.message;
      }
    });
    renameDialog.querySelector("[data-board-rename-submit]").addEventListener("click", applyRename);
    renameDialog.querySelector("input").addEventListener("keydown", event => {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        applyRename();
      }
    });
    renameDialog.querySelector("[data-board-rename-cancel]").addEventListener("click", () => renameDialog.close());
    renameDialog.addEventListener("cancel", event => { if (renameDialog.querySelector("[data-board-rename-submit]").disabled) event.preventDefault(); });
    deleteBoardButton.addEventListener("click", () => {
      deleteBoardDialog.querySelector("[role=status]").textContent = "";
      deleteBoardDialog.querySelector("#inv-dashboard-delete-description").textContent =
        `Permanently delete “${renameTarget.name}” and all its visualizations?`;
      deleteBoardDialog.showModal();
    });
    confirmBoardDelete.addEventListener("click", applyBoardDelete);
    cancelBoardDelete.addEventListener("click", () => deleteBoardDialog.close());
    deleteBoardDialog.addEventListener("cancel", event => { if (confirmBoardDelete.disabled) event.preventDefault(); });
    document.addEventListener("click", event => {
      for (const menu of boardTiles.querySelectorAll(".inv-dashboard-menu[open]")) {
        if (!menu.contains(event.target)) menu.open = false;
      }
    });
    boardCreate.addEventListener("click", () => showDashboardDialog());
    loadDashboards();
  }
  const header = document.getElementById("t_Header");
  const footer = document.getElementById("t_Footer");
  const main = document.querySelector("#t_Body_main, main");
  const expand = dialog.querySelector("[data-query-expand]");
  const position = () => {
    const footerHeight = (footer?.getBoundingClientRect().height || 0) + "px";
    launcher.style.setProperty("--inv-query-footer", footerHeight);
    dialog.style.setProperty("--inv-query-footer", footerHeight);
    dialog.style.setProperty("--inv-query-header", (header?.getBoundingClientRect().bottom || 0) + "px");
    dialog.style.setProperty("--inv-query-main-left", Math.max(0, main?.getBoundingClientRect().left || 0) + "px");
  };
  position();
  const chromeResize = new ResizeObserver(position);
  if (header) chromeResize.observe(header);
  if (footer) chromeResize.observe(footer);
  if (main) chromeResize.observe(main);
  launcher.hidden = false;
  function setAssistantLayout(expanded) {
    if (expanded) dialog.dataset.layout = "expanded";
    else delete dialog.dataset.layout;
    const label = expanded ? "Restore side panel" : "Maximize AI Assistant";
    expand.setAttribute("aria-label", label);
    expand.title = label;
  }

  function openAssistant(preserveDraft = false) {
    openAnimated(dialog);
    rememberAssistantView();
    updateControls();
    scrollConversation();
    question.focus({preventScroll: true});
    restoreConversation(conversationId, preserveDraft);
  }

  expand.addEventListener("click", () => {
    const expanded = dialog.dataset.layout !== "expanded";
    setAssistantLayout(expanded);
    showSessions(expanded);
  });
  launcher.addEventListener("click", () => {
    launcher.focus({preventScroll: true});
    openAssistant();
  });
  window.addEventListener("focus", () => {
    if (dialog.dataset.motion === "open" && !sqlDialog.open && !saveDialog.open && !createDialog.open && !deleteDialog.open) restoreConversation();
  });

  function closeDialog() {
    menu.open = false;
    rememberAssistantView(false);
    closeAnimated(dialog);
  }

  dialog.querySelector("[data-query-close]").addEventListener("click", closeDialog);
  const isBackdrop = event => {
    if (event.target !== dialog) return false;
    const bounds = dialog.getBoundingClientRect();
    return event.clientX < bounds.left || event.clientX >= bounds.right ||
      event.clientY < bounds.top || event.clientY >= bounds.bottom;
  };
  let pressedBackdrop = false;
  dialog.addEventListener("pointerdown", event => { pressedBackdrop = isBackdrop(event); });
  dialog.addEventListener("click", event => {
    if (menu.open && !menu.contains(event.target)) menu.open = false;
    if (!sessions.hidden && !sessions.contains(event.target) &&
        !sessionsToggle.contains(event.target) && !expand.contains(event.target)) {
      if (dialog.dataset.layout !== "expanded") showSessions(false);
    } else if (pressedBackdrop && isBackdrop(event)) {
      closeDialog();
    }
    pressedBackdrop = false;
  });
  dialog.addEventListener("cancel", event => {
    event.preventDefault();
    closeDialog();
  });
  dialog.addEventListener("close", () => {
    if (!dialog.open) launcher.focus({preventScroll: true});
  });
  if (previousView) {
    setAssistantLayout(previousView.expanded === true);
    showSessions(previousView.conversations === true);
    if (typeof previousView.conversationId === "string") conversationId = previousView.conversationId;
    try {
      if (draftStorageKey) {
        question.value = window.sessionStorage.getItem(draftStorageKey) || "";
        window.sessionStorage.removeItem(draftStorageKey);
      }
    } catch {
      // Restore the view even when session storage is unavailable.
    }
    openAssistant(Boolean(question.value));
  }
}, {once: true});
