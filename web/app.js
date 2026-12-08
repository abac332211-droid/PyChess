"use strict";

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const PIECES = {
  K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘", P: "♙",
  k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟"
};
const state = {
  fen: START_FEN, mode: "teach", selected: null, moves: [], legalMoves: [],
  selectedMove: null, arrowsVisible: true, requestId: 0, busy: false,
  lastMove: null, analysisController: null,
  clientSessionId: (window.crypto && window.crypto.randomUUID)
    ? window.crypto.randomUUID()
    : "pychess-" + Date.now().toString(36) + "-" + Math.trunc(performance.now()).toString(36),
  apiRequestId: 0, activeAnalysisRequestId: null, pendingPromotionMoves: []
};

const $ = (id) => document.getElementById(id);
const boardEl = $("board");
const arrowsEl = $("arrows");
const arrowLayer = $("arrow-layer");

function fenPieces(fen) {
  const rows = fen.split(" ")[0].split("/");
  const pieces = Array(64).fill(".");
  rows.forEach((row, r) => {
    let file = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) file += Number(ch);
      else { pieces[r * 8 + file] = ch; file += 1; }
    }
  });
  return pieces;
}
function sideToMove() { return (state.fen.split(" ")[1] || "w") === "w" ? "الأبيض" : "الأسود"; }
function squareIndex(square) { return (8 - Number(square[1])) * 8 + square.charCodeAt(0) - 97; }
function squareName(index) { return String.fromCharCode(97 + index % 8) + String(8 - Math.floor(index / 8)); }
function currentTurnIsWhite() { return state.fen.split(" ")[1] === "w"; }
function isOwnPiece(piece) { return piece !== "." && (piece === piece.toUpperCase()) === currentTurnIsWhite(); }
function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[ch]);
}

function renderBoard() {
  const pieces = fenPieces(state.fen);
  const legalTargets = new Set(state.mode === "play" ? state.legalMoves.map(m => m.to) : []);
  boardEl.innerHTML = "";
  pieces.forEach((piece, index) => {
    const row = Math.floor(index / 8);
    const file = index % 8;
    const square = squareName(index);
    const cell = document.createElement("button");
    cell.type = "button";
    cell.className = "square " + ((row + file) % 2 === 1 ? "dark" : "light");
    cell.dataset.square = square;
    cell.id = "sq-" + square;
    cell.setAttribute("role", "gridcell");
    cell.setAttribute("aria-label", square + (piece === "." ? " empty" : " " + piece));
    if (state.selected === square) cell.classList.add("selected");
    if (state.lastMove && state.lastMove.from === square) cell.classList.add("last-from");
    if (state.lastMove && state.lastMove.to === square) cell.classList.add("last-to");
    if (piece !== ".") {
      const span = document.createElement("span");
      span.className = "piece " + (piece === piece.toUpperCase() ? "white" : "black");
      span.textContent = PIECES[piece] || piece;
      cell.appendChild(span);
    }
    if (legalTargets.has(square)) {
      const dot = document.createElement("span");
      dot.className = "legal-dot";
      cell.appendChild(dot);
    }
    if (row === 7) {
      const coord = document.createElement("span");
      coord.className = "coord file";
      coord.textContent = String.fromCharCode(97 + file);
      cell.appendChild(coord);
    }
    if (file === 0) {
      const coord = document.createElement("span");
      coord.className = "coord rank";
      coord.textContent = String(8 - row);
      cell.appendChild(coord);
    }
    cell.addEventListener("click", () => onSquareClick(square));
    boardEl.appendChild(cell);
  });
  $("position-label").textContent = "الدور: " + sideToMove();
  drawArrows();
}

function coord(square) {
  const file = square.charCodeAt(0) - 97;
  const row = 8 - Number(square[1]);
  return { x: file * 100 + 50, y: row * 100 + 50 };
}
function drawArrows() {
  arrowsEl.replaceChildren();
  arrowLayer.style.display = state.arrowsVisible && state.mode === "teach" ? "block" : "none";
  if (!state.arrowsVisible || state.mode !== "teach" || !state.moves.length || !state.selected) return;

  const ns = "http://www.w3.org/2000/svg";
  const groups = new Map();
  for (const move of state.moves) {
    const dx = move.to.charCodeAt(0) - move.from.charCodeAt(0);
    const dy = Number(move.to[1]) - Number(move.from[1]);
    const divisor = Math.max(1, Math.abs(dx), Math.abs(dy));
    const key = (dx / divisor) + ":" + (dy / divisor);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(move);
  }

  const geometry = new Map();
  for (const group of groups.values()) {
    group.sort((a, b) => {
      const da = Math.hypot(
        a.to.charCodeAt(0) - a.from.charCodeAt(0),
        Number(a.to[1]) - Number(a.from[1])
      );
      const db = Math.hypot(
        b.to.charCodeAt(0) - b.from.charCodeAt(0),
        Number(b.to[1]) - b.from[1]
      );
      return da - db || String(a.promotion || "").localeCompare(String(b.promotion || ""));
    });
    const laneSpacing = group.length > 4 ? 14 : group.length > 2 ? 18 : 26;
    group.forEach((move, index) => {
      const lane = (index - (group.length - 1) / 2) * laneSpacing;
      geometry.set(move.uci, lane);
    });
  }

  const ordered = [...state.moves].sort((a, b) => {
    if (a.uci === state.selectedMove) return 1;
    if (b.uci === state.selectedMove) return -1;
    return 0;
  });

  for (const move of ordered) {
    const a = coord(move.from);
    const b = coord(move.to);
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const length = Math.max(1, Math.hypot(dx, dy));
    const ux = dx / length;
    const uy = dy / length;
    const px = -uy;
    const py = ux;
    const lane = geometry.get(move.uci) || 0;

    const sx = a.x + ux * 18 + px * lane;
    const sy = a.y + uy * 18 + py * lane;
    const ex = b.x - ux * 8 + px * lane;
    const ey = b.y - uy * 8 + py * lane;
    // A small baseline bend gives perfectly horizontal/vertical SVG paths
    // a non-zero hit-test box in Chromium; ray lanes add further separation.
    const bend = (lane === 0 ? 6 : lane * 0.9 + Math.sign(lane) * 4);
    const cx = (sx + ex) / 2 + px * bend;
    const cy = (sy + ey) / 2 + py * bend;
    const d = "M " + sx.toFixed(1) + " " + sy.toFixed(1) +
      " Q " + cx.toFixed(1) + " " + cy.toFixed(1) +
      " " + ex.toFixed(1) + " " + ey.toFixed(1);
    const active = state.selectedMove === move.uci;

    const hit = document.createElementNS(ns, "path");
    hit.setAttribute("d", d);
    hit.setAttribute("class", "arrow-hit");
    hit.setAttribute("tabindex", "0");
    hit.setAttribute("role", "button");
    hit.setAttribute("aria-label", "اختيار النقلة " + move.uci);
    hit.dataset.uci = move.uci;
    hit.addEventListener("click", (event) => {
      event.stopPropagation();
      showMove(move.uci);
    });
    hit.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        showMove(move.uci);
      }
    });
    arrowsEl.appendChild(hit);

    const visual = document.createElementNS(ns, "path");
    visual.setAttribute("d", d);
    visual.setAttribute("class", "arrow-path " + move.color + (active ? " active" : ""));
    visual.setAttribute("marker-end", "url(#head-" + move.color + ")");
    visual.setAttribute("aria-hidden", "true");
    visual.style.pointerEvents = "none";
    arrowsEl.appendChild(visual);

    const label = document.createElementNS(ns, "text");
    const lx = sx * 0.22 + cx * 0.18 + ex * 0.6 + px * 12;
    const ly = sy * 0.22 + cy * 0.18 + ey * 0.6 + py * 12;
    label.setAttribute("x", lx.toFixed(1));
    label.setAttribute("y", ly.toFixed(1));
    label.setAttribute("class", "arrow-label");
    label.setAttribute("direction", "ltr");
    label.textContent = move.scoreShort || move.scoreText || "";
    label.style.pointerEvents = "none";
    arrowsEl.appendChild(label);

    if (move.promotion) {
      const promo = document.createElementNS(ns, "text");
      promo.setAttribute("x", (ex + px * 20).toFixed(1));
      promo.setAttribute("y", (ey + py * 20).toFixed(1));
      promo.setAttribute("class", "promotion-label");
      promo.setAttribute("direction", "ltr");
      promo.textContent = String(move.promotion).toUpperCase();
      promo.style.pointerEvents = "none";
      arrowsEl.appendChild(promo);
    }
  }
}

function setBusy(value) {
  state.busy = value;
  $("busy").hidden = !value;
  $("toggle-arrows").disabled = value && !state.moves.length;
}
function clearAnalysis(message) {
  state.moves = [];
  state.selectedMove = null;
  state.legalMoves = [];
  $("move-count").textContent = "0";
  $("move-list").className = "move-list empty";
  $("move-list").textContent = message || "اختر قطعة من الرقعة لبدء التحليل";
  $("analysis-depth").textContent = "لم يبدأ التحليل";
  $("analysis-warning").hidden = true;
  $("move-detail").innerHTML = '<div class="panel-title"><h2>تفاصيل النقلة</h2></div><p class="empty-detail">اضغط على سهم أو نقلة في القائمة لعرض التقييم والخط الرئيسي والبديل الأفضل</p>';
  $("toggle-arrows").disabled = true;
  drawArrows();
}

async function postJson(url, payload, signal, requestId = null) {
  const id = requestId === null ? ++state.apiRequestId : requestId;
  state.apiRequestId = Math.max(state.apiRequestId, id);
  const requestBody = {
    ...payload,
    clientSessionId: state.clientSessionId,
    requestId: id
  };
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(requestBody),
    signal
  });
  const data = await response.json();
  if (!response.ok && !data.stale) {
    const error = new Error(data.error || "تعذر إكمال الطلب");
    error.status = response.status;
    error.stale = Boolean(data.stale);
    throw error;
  }
  return data;
}

function cancelActiveAnalysis() {
  if (state.analysisController) state.analysisController.abort();
  const targetRequestId = state.activeAnalysisRequestId;
  state.activeAnalysisRequestId = null;
  if (targetRequestId === null) return;
  const cancelRequestId = ++state.apiRequestId;
  postJson("/api/cancel", { targetRequestId }, undefined, cancelRequestId).catch(() => {});
}

async function analyzeSelected() {
  if (!state.selected || state.mode !== "teach") return;
  const request = ++state.requestId;
  const fenAtStart = state.fen;
  const squareAtStart = state.selected;
  state.moves = [];
  state.selectedMove = null;
  $("move-list").className = "move-list empty";
  $("move-list").textContent = "يحلل المحرك النقلات القانونية...";
  $("move-count").textContent = "…";
  $("analysis-warning").hidden = true;
  $("analysis-depth").textContent = "قيد التحليل";
  setBusy(true);
  drawArrows();
  const controller = new AbortController();
  state.analysisController = controller;
  const apiRequestId = ++state.apiRequestId;
  state.activeAnalysisRequestId = apiRequestId;
  try {
    const result = await postJson("/api/analyze", {
      fen: fenAtStart, from: squareAtStart, depth: Number($("depth").value)
    }, controller.signal, apiRequestId);
    if (request !== state.requestId || fenAtStart !== state.fen || squareAtStart !== state.selected) return;
    if (result.stale) return;
    state.moves = result.moves || [];
    $("move-count").textContent = String(state.moves.length);
    $("analysis-depth").textContent = "عمق " + result.depth;
    $("toggle-arrows").disabled = state.moves.length === 0;
    if (result.warning) {
      $("analysis-warning").textContent = result.warning;
      $("analysis-warning").hidden = false;
    }
    if (state.moves.length) {
      // The server orders typed CP/mate scores without mixing their units.
      renderMoveList();
      showMove(state.moves[0].uci);
      $("status").textContent = result.complete
        ? legalMoveCountText(result.legalMoveCount)
        : "لم يكتمل تحليل جميع النقلات القانونية لهذه القطعة عند عمق واحد؛ لم تُعرض أسهم جزئية.";
    } else {
      $("move-list").className = "move-list empty";
      $("move-list").textContent = result.warning || "لا توجد نقلات قانونية لهذه القطعة في هذا الوضع";
      $("move-detail").innerHTML = '<div class="panel-title"><h2>تفاصيل النقلة</h2></div><p class="empty-detail">' +
        escapeHtml(result.warning || "لا توجد نقلة قانونية لعرضها") + '</p>';
      drawArrows();
    }
  } catch (error) {
    if (error.name === "AbortError" || error.stale) return;
    if (request !== state.requestId) return;
    $("move-list").className = "move-list empty";
    $("move-list").textContent = error.message;
    $("analysis-depth").textContent = "تعذر التحليل";
    $("status").textContent = error.message;
  } finally {
    if (state.activeAnalysisRequestId === apiRequestId) state.activeAnalysisRequestId = null;
    if (request === state.requestId) setBusy(false);
  }
}

function legalMoveCountText(count) {
  if (count === 0) return "لا توجد نقلات قانونية لهذه القطعة";
  if (count === 1) return "نقلة قانونية واحدة لهذه القطعة";
  if (count === 2) return "نقلتان قانونيتان لهذه القطعة";
  if (count >= 3 && count <= 10) return count + " نقلات قانونية لهذه القطعة";
  return count + " نقلة قانونية لهذه القطعة";
}

function colorDot(color) { return '<i class="swatch ' + escapeHtml(color) + '"></i>'; }

function renderMoveList() {
  const list = $("move-list");
  list.className = "move-list";
  list.innerHTML = "";
  state.moves.forEach((move, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "move-option" + (state.selectedMove === move.uci ? " active" : "");
    button.dataset.uci = move.uci;
    const difference = index === 0 ? "الأفضل لهذه القطعة" : (move.relativeLabel || "نتيجة مختلفة");
    button.innerHTML = colorDot(move.color) + "<strong>" + escapeHtml(move.uci) +
      "</strong><span class=\"move-score\">" + escapeHtml(move.scoreText) +
      "</span><small>" + escapeHtml(difference) + "</small>";
    button.addEventListener("click", () => showMove(move.uci));
    list.appendChild(button);
  });
}

function showMove(uci) {
  const move = state.moves.find(item => item.uci === uci);
  if (!move) return;
  state.selectedMove = uci;
  renderMoveList();
  drawArrows();
  const alternative = state.moves.find(item => item.uci !== uci);
  const moveIndex = state.moves.findIndex(item => item.uci === uci);
  const rankText = moveIndex === 0
    ? "أفضل نقلة لهذه القطعة ضمن التحليل الحالي."
    : "هذه مقارنة نسبية بين النقلات القانونية للقطعة المحددة فقط.";
  const diffText = move.relativeText || "لا تتوفر مقارنة رقمية موثوقة لهذه النتيجة.";
  const pv = (move.pv || []).join("  →  ");
  let altHtml;
  if (alternative) {
    altHtml = '<div class="alternative"><strong>أفضل بديل للمقارنة</strong><span dir="ltr">' +
      escapeHtml(alternative.uci) + " · " + escapeHtml(alternative.scoreText) +
      " · عمق " + escapeHtml(alternative.depth) +
      '</span><p class="detail-copy">' + escapeHtml(alternative.relativeText || alternative.reason) + "</p></div>";
  } else {
    altHtml = '<div class="alternative"><strong>المقارنة</strong><span>لا يوجد بديل قانوني آخر لهذه القطعة.</span></div>';
  }
  $("move-detail").innerHTML =
    '<div class="panel-title"><h2>' + escapeHtml(move.uci) +
    '</h2><span class="depth-pill">عمق ' + escapeHtml(move.depth) + '</span></div>' +
    '<p class="rank-statement">' + escapeHtml(rankText) + '</p>' +
    '<div class="score-caption">التقييم المطلق للموقف بحسب المحرك، من جهة اللاعب صاحب الدور</div>' +
    '<div class="detail-score">' + escapeHtml(move.scoreText) + '</div>' +
    '<p class="detail-copy"><strong>الأفضلية النسبية داخل نقلات هذه القطعة:</strong> ' + escapeHtml(diffText) + '</p>' +
    '<div class="detail-line">' + escapeHtml(pv || "لم يُرجع المحرك خطًا رئيسيًا") + '</div>' +
    '<p class="detail-copy"><strong>وقائع النقلة:</strong> ' + escapeHtml(move.reason) + '</p>' + altHtml;
}

async function selectEducationalPiece(square) {
  const piece = fenPieces(state.fen)[squareIndex(square)];
  if (!isOwnPiece(piece)) {
    state.requestId += 1;
    if (state.analysisController) state.analysisController.abort();
    cancelActiveAnalysis();
    setBusy(false);
    state.selected = null;
    clearAnalysis("اختر قطعة من صاحب الدور لبدء التحليل");
    $("status").textContent = "اختر قطعة من صاحب الدور الحالي";
    renderBoard();
    return;
  }
  state.requestId += 1;
  if (state.analysisController) state.analysisController.abort();
  state.selected = square;
  clearAnalysis("يستعد المحرك لتحليل هذه القطعة...");
  $("status").textContent = "تم تحديد " + square + "؛ يجري استخراج النقلات القانونية وتحليلها";
  renderBoard();
  await analyzeSelected();
}

function openPromotionChoice(moves) {
  state.pendingPromotionMoves = moves.slice();
  const dialog = $("promotion-dialog");
  if (!dialog || typeof dialog.showModal !== "function") {
    throw new Error("متصفحك لا يدعم نافذة اختيار الترقية");
  }
  dialog.showModal();
  const first = dialog.querySelector("[data-promotion]");
  if (first) first.focus();
}

function closePromotionChoice() {
  state.pendingPromotionMoves = [];
  const dialog = $("promotion-dialog");
  if (dialog && dialog.open) dialog.close();
}

$("promotion-dialog").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-promotion]");
  if (!button) return;
  const promotion = button.dataset.promotion;
  const candidate = state.pendingPromotionMoves.find(move => move.uci.endsWith(promotion));
  closePromotionChoice();
  if (candidate) await playMove(candidate.uci);
});
$("promotion-cancel").addEventListener("click", closePromotionChoice);
$("promotion-dialog").addEventListener("cancel", () => {
  state.pendingPromotionMoves = [];
});

async function selectPlayPiece(square) {
  const piece = fenPieces(state.fen)[squareIndex(square)];
  if (state.selected) {
    const matching = state.legalMoves.filter(move => move.to === square);
    if (matching.length > 1 && matching.every(move => move.uci.length === 5)) {
      openPromotionChoice(matching);
      return;
    }
    if (matching.length === 1) { await playMove(matching[0].uci); return; }
  }
  if (!isOwnPiece(piece)) {
    state.selected = null;
    state.legalMoves = [];
    renderBoard();
    return;
  }
  state.requestId += 1;
  state.selected = square;
  clearAnalysis("اختر مربعًا مضاءً لإتمام النقلة");
  try {
    const request = state.requestId;
    const fenAtStart = state.fen;
    const modeAtStart = state.mode;
    const data = await postJson("/api/legal", { fen: fenAtStart, from: square });
    if (data.stale || request !== state.requestId || fenAtStart !== state.fen ||
        modeAtStart !== state.mode || square !== state.selected) return;
    state.legalMoves = data.moves || [];
    $("move-count").textContent = String(state.legalMoves.length);
    $("move-list").className = "move-list empty";
    $("move-list").textContent = state.legalMoves.length ? "اختر أحد المربعات المعلّمة على الرقعة" : "لا توجد نقلات قانونية";
    $("analysis-depth").textContent = "قانونية فقط";
    renderBoard();
  } catch (error) {
    $("status").textContent = error.message;
  }
}

async function onSquareClick(square) {
  if (state.mode === "teach") await selectEducationalPiece(square);
  else await selectPlayPiece(square);
}

async function playMove(uci) {
  const request = ++state.requestId;
  const oldFen = state.fen;
  state.selected = null;
  state.legalMoves = [];
  state.moves = [];
  state.selectedMove = null;
  setBusy(true);
  clearAnalysis("تم إرسال النقلة إلى المحرك...");
  $("status").textContent = "ينفّذ المحرك النقلة ويرد بالأسود...";
  renderBoard();
  try {
    const result = await postJson("/api/play", {
      fen: oldFen, move: uci, depth: Math.max(3, Number($("depth").value))
    });
    if (result.stale || request !== state.requestId || oldFen !== state.fen) return;
    state.fen = result.fen;
    state.lastMove = { from: uci.slice(0, 2), to: uci.slice(2, 4) };
    if (result.engineMove) {
      $("status").textContent = "نقلتك " + uci + "؛ رد المحرك " + result.engineMove +
        (result.message ? "؛ " + result.message : "");
      state.lastMove = { from: result.engineMove.slice(0, 2), to: result.engineMove.slice(2, 4) };
    } else {
      $("status").textContent = result.message || "لا توجد نقلة رد قانونية";
    }
    renderBoard();
  } catch (error) {
    if (request === state.requestId && !error.stale) $("status").textContent = error.message;
  } finally {
    if (request === state.requestId) setBusy(false);
  }
}

function setMode(mode) {
  state.requestId += 1;
  if (state.analysisController) state.analysisController.abort();
  cancelActiveAnalysis();
  closePromotionChoice();
  setBusy(false);
  state.mode = mode;
  state.selected = null;
  state.moves = [];
  state.legalMoves = [];
  state.selectedMove = null;
  state.arrowsVisible = true;
  clearAnalysis(mode === "teach" ? "اختر قطعة من الرقعة لبدء التحليل" : "اختر قطعة بيضاء ثم مربعًا قانونيًا");
  $("mode-teach").classList.toggle("active", mode === "teach");
  $("mode-play").classList.toggle("active", mode === "play");
  $("mode-teach").setAttribute("aria-pressed", String(mode === "teach"));
  $("mode-play").setAttribute("aria-pressed", String(mode === "play"));
  $("board-title").textContent = mode === "teach" ? "الوضع التعليمي" : "اللعب ضد المحرك";
  $("play-help").hidden = mode !== "play";
  $("toggle-arrows").hidden = mode === "play";
  $("status").textContent = mode === "teach" ? "اختر قطعة بيضاء لعرض نقلاتها القانونية وتحليلها" : "أنت تلعب بالأبيض؛ اختر قطعة ثم مربعًا قانونيًا";
  renderBoard();
}

$("mode-teach").addEventListener("click", () => setMode("teach"));
$("mode-play").addEventListener("click", () => setMode("play"));
$("toggle-arrows").addEventListener("click", () => {
  state.arrowsVisible = !state.arrowsVisible;
  $("toggle-arrows").textContent = state.arrowsVisible ? "إخفاء الأسهم" : "إظهار الأسهم";
  drawArrows();
});
$("reset-board").addEventListener("click", () => {
  state.requestId += 1;
  if (state.analysisController) state.analysisController.abort();
  cancelActiveAnalysis();
  closePromotionChoice();
  setBusy(false);
  state.fen = START_FEN;
  state.lastMove = null;
  state.selected = null;
  state.moves = [];
  state.legalMoves = [];
  state.selectedMove = null;
  clearAnalysis("اختر قطعة من الرقعة لبدء التحليل");
  $("status").textContent = state.mode === "teach" ? "اختر قطعة بيضاء لعرض نقلاتها القانونية وتحليلها" : "مباراة جديدة؛ أنت تلعب بالأبيض";
  renderBoard();
});
$("depth").addEventListener("change", () => {
  if (state.mode === "teach" && state.selected) {
    if (state.analysisController) state.analysisController.abort();
    analyzeSelected();
  }
});

renderBoard();
fetch("/api/health").then(r => r.json()).then(data => {
  if (!data.ok) $("status").textContent = "تعذر الوصول إلى محرك PyChess";
  if (data.testMode === true) {
    window.__pychessTestSetPosition = (fen) => {
      state.requestId += 1;
      cancelActiveAnalysis();
      closePromotionChoice();
      state.fen = String(fen);
      state.lastMove = null;
      state.selected = null;
      state.moves = [];
      state.legalMoves = [];
      state.selectedMove = null;
      clearAnalysis("وضعية اختبار مخصصة");
      $("status").textContent = "وضعية اختبار";
      renderBoard();
    };
  }
}).catch(() => {
  $("status").textContent = "تعذر الوصول إلى خادم PyChess المحلي";
});
