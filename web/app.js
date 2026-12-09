"use strict";

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const GAME_STORAGE_KEY = "pychess.game.v1";
const PIECES = {
  K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘", P: "♙",
  k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟"
};
const PROMOTIONS = [
  {value: "q", label: "وزير", glyph: "♕"},
  {value: "r", label: "قلعة", glyph: "♖"},
  {value: "b", label: "فيل", glyph: "♗"},
  {value: "n", label: "حصان", glyph: "♘"}
];
const CLIENT_ID = (typeof crypto !== "undefined" && crypto.randomUUID)
  ? crypto.randomUUID()
  : "browser-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);

const state = {
  fen: START_FEN,
  mode: "teach",
  selected: null,
  moves: [],
  legalMoves: [],
  selectedMove: null,
  arrowsVisible: true,
  requestId: 0,
  activeRequestId: null,
  requestController: null,
  busy: false,
  lastMove: null,
  gameStartFen: START_FEN,
  gameMoves: [],
  gameStatus: null,
  claimable: null,
  claimMoves: null,
  gameClaim: null,
  gameHistoryNotice: null
};

const $ = (id) => document.getElementById(id);
const boardEl = $("board");
const arrowsEl = $("arrows");
const arrowLayer = $("arrow-layer");
const promotionDialog = $("promotion-picker");
function restoreSavedGame() {
  try {
    const raw = localStorage.getItem(GAME_STORAGE_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw);
    if (!saved || typeof saved.fen !== "string" || saved.fen.length > 160) {
      throw new Error("Saved game is invalid");
    }
    if (
      saved.startFen !== undefined &&
      (typeof saved.startFen !== "string" || saved.startFen.length > 160)
    ) throw new Error("Saved game start FEN is invalid");

    // Older Android/web builds stored only {fen, mode, lastMove}. Preserve
    // that position, but make the saved position the new replay origin because
    // the old schema never recorded the earlier moves needed for repetition.
    const hasFullHistory = Array.isArray(saved.moves);
    if (!hasFullHistory && saved.moves !== undefined) throw new Error("Saved move history is invalid");
    if (hasFullHistory && (
      saved.moves.length > 2048 ||
      !saved.moves.every(move => typeof move === "string" && /^[a-h][1-8][a-h][1-8][qrbn]?$/.test(move))
    )) throw new Error("Saved move history is invalid");

    state.fen = saved.fen;
    state.mode = saved.mode === "play" ? "play" : "teach";
    state.gameStartFen = hasFullHistory ? (saved.startFen || START_FEN) : saved.fen;
    state.gameMoves = hasFullHistory ? saved.moves.slice() : [];
    state.gameHistoryNotice = hasFullHistory
      ? null
      : "استُعيدت وضعية محفوظة من إصدار أقدم؛ سجل النقلات السابق غير متوفر، وسيبدأ احتساب التكرار من هذه الوضعية";
    state.gameClaim = saved.claim && ["threefold", "fiftyMove"].includes(saved.claim.kind)
      ? {kind: saved.claim.kind, intendedMove: saved.claim.intendedMove || null}
      : null;
    const last = hasFullHistory
      ? state.gameMoves[state.gameMoves.length - 1]
      : (saved.lastMove && /^[a-h][1-8]$/.test(saved.lastMove.from) && /^[a-h][1-8]$/.test(saved.lastMove.to)
        ? saved.lastMove.from + saved.lastMove.to
        : null);
    state.lastMove = last ? {from: last.slice(0, 2), to: last.slice(2, 4)} : null;
    $("mode-teach").classList.toggle("active", state.mode === "teach");
    $("mode-play").classList.toggle("active", state.mode === "play");
    $("mode-teach").setAttribute("aria-pressed", String(state.mode === "teach"));
    $("mode-play").setAttribute("aria-pressed", String(state.mode === "play"));
    $("board-title").textContent = state.mode === "teach" ? "الوضع التعليمي" : "اللعب ضد المحرك";
    $("play-help").hidden = state.mode !== "play";
  } catch (_error) {
    state.fen = START_FEN;
    state.gameStartFen = START_FEN;
    state.gameMoves = [];
    state.gameClaim = null;
    state.gameHistoryNotice = null;
    state.lastMove = null;
    try { localStorage.removeItem(GAME_STORAGE_KEY); } catch (_storageError) { /* ignore unavailable storage */ }
  }
}

function persistGameState() {
  try {
    localStorage.setItem(GAME_STORAGE_KEY, JSON.stringify({
      fen: state.fen,
      mode: state.mode,
      startFen: state.gameStartFen,
      moves: state.gameMoves,
      claim: state.gameClaim
    }));
  } catch (_error) {
    // The live game remains usable when browser storage is unavailable.
  }
}

function renderGameHistory() {
  const list = $("game-moves");
  if (!list) return;
  list.replaceChildren();
  if (!state.gameMoves.length) {
    const empty = document.createElement("li");
    empty.className = "muted";
    empty.textContent = "لم تبدأ المباراة بعد";
    list.appendChild(empty);
    return;
  }
  for (let i = 0; i < state.gameMoves.length; i += 2) {
    const item = document.createElement("li");
    const number = Math.floor(i / 2) + 1;
    item.textContent = String(number) + ". " + state.gameMoves[i] +
      (state.gameMoves[i + 1] ? "   " + state.gameMoves[i + 1] : "   …");
    list.appendChild(item);
  }
  list.scrollTop = list.scrollHeight;
}

function renderDrawClaims() {
  const panel = $("draw-claims");
  const buttons = $("draw-claim-buttons");
  if (!panel || !buttons) return;
  buttons.replaceChildren();
  if (state.gameStatus || !state.claimable || !state.claimMoves) {
    panel.hidden = true;
    return;
  }

  const add = (kind, intendedMove, label) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "draw-claim-button";
    button.textContent = label;
    button.addEventListener("click", () => claimDraw(kind, intendedMove));
    buttons.appendChild(button);
  };
  if (state.claimable.threefold) {
    add("threefold", null, "المطالبة الآن: تكرار الوضعية ثلاث مرات");
  }
  if (state.claimable.fiftyMove) {
    add("fiftyMove", null, "المطالبة الآن: قاعدة الخمسين نقلة");
  }
  for (const move of state.claimMoves.threefold || []) {
    add("threefold", move, "المطالبة إذا لعبت " + move + " (التكرار الثالث)");
  }
  for (const move of state.claimMoves.fiftyMove || []) {
    add("fiftyMove", move, "المطالبة إذا لعبت " + move + " (قاعدة الخمسين)");
  }
  panel.hidden = buttons.childElementCount === 0;
}

function applyGameState(result) {
  state.fen = result.fen;
  state.gameStartFen = result.startFen || state.gameStartFen;
  state.gameMoves = Array.isArray(result.moves) ? result.moves.slice() : [];
  state.gameStatus = result.status || null;
  state.gameClaim = result.claim || null;
  state.claimable = result.claimable || null;
  state.claimMoves = result.claimMoves || null;
  const last = state.gameMoves[state.gameMoves.length - 1];
  state.lastMove = last ? {from: last.slice(0, 2), to: last.slice(2, 4)} : null;
  persistGameState();
  renderGameHistory();
  renderDrawClaims();
  const resultPanel = $("game-result");
  if (resultPanel) {
    resultPanel.hidden = !state.gameStatus;
    resultPanel.textContent = result.message || "";
  }
}

async function refreshGameState() {
  const request = ++state.requestId;
  const fenAtStart = state.fen;
  const movesAtStart = state.gameMoves.slice();
  const controller = new AbortController();
  state.requestController = controller;
  state.activeRequestId = request;
  setBusy(true);
  try {
    const result = await postJson("/api/game-state", {
      fen: fenAtStart,
      startFen: state.gameStartFen,
      moves: movesAtStart,
      claim: state.gameClaim
    }, controller.signal);
    if (request !== state.requestId || state.mode !== "play" || state.fen !== fenAtStart) return;
    applyGameState(result);
    $("status").textContent = result.message || state.gameHistoryNotice ||
      "أنت تلعب بالأبيض؛ اختر قطعة ثم مربعًا قانونيًا";
    state.gameHistoryNotice = null;
    renderBoard();
  } catch (error) {
    if (request === state.requestId && error.name !== "AbortError") {
      state.fen = START_FEN;
      state.gameStartFen = START_FEN;
      state.gameMoves = [];
      state.gameStatus = null;
      state.gameClaim = null;
      state.gameHistoryNotice = null;
      state.claimable = null;
      state.claimMoves = null;
      state.lastMove = null;
      persistGameState();
      renderGameHistory();
      renderDrawClaims();
      $("status").textContent = "تعذر استعادة سجل المباراة: " + error.message;
      renderBoard();
    }
  } finally {
    if (request === state.requestId) {
      if (state.activeRequestId === request) state.activeRequestId = null;
      if (state.requestController === controller) state.requestController = null;
      setBusy(false);
    }
  }
}


function fenPieces(fen) {
  const rows = fen.split(" ")[0].split("/");
  const pieces = Array(64).fill(".");
  rows.forEach((row, r) => {
    let file = 0;
    for (const ch of row) {
      if (/[1-8]/.test(ch)) file += Number(ch);
      else { pieces[r * 8 + file] = ch; file += 1; }
    }
  });
  return pieces;
}
function sideToMove() {
  return (state.fen.split(" ")[1] || "w") === "w" ? "الأبيض" : "الأسود";
}
function squareIndex(square) {
  return (8 - Number(square[1])) * 8 + square.charCodeAt(0) - 97;
}
function squareName(index) {
  return String.fromCharCode(97 + index % 8) + String(8 - Math.floor(index / 8));
}
function currentTurnIsWhite() { return state.fen.split(" ")[1] === "w"; }
function isOwnPiece(piece) {
  return piece !== "." && (piece === piece.toUpperCase()) === currentTurnIsWhite();
}
function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[ch]);
}
function formatMoveCount(count) {
  const number = new Intl.NumberFormat("ar").format(count);
  if (count === 0) return "لا توجد نقلات قانونية";
  if (count === 1) return "نقلة قانونية واحدة";
  if (count === 2) return "نقلتان قانونيتان";
  if (count >= 3 && count <= 10) return number + " نقلات قانونية";
  return number + " نقلة قانونية";
}

async function postJson(url, payload, signal) {
  const response = await fetch(url, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
    signal
  });
  let data;
  try {
    data = await response.json();
  } catch (_) {
    data = {};
  }
  if (!response.ok) {
    const error = new Error(data.error || "تعذر إكمال الطلب");
    error.status = response.status;
    error.stale = response.status === 409 || data.stale === true;
    throw error;
  }
  return data;
}

function cancelActiveRequest() {
  const activeId = state.activeRequestId;
  state.activeRequestId = null;
  if (state.requestController) {
    state.requestController.abort();
    state.requestController = null;
  }
  state.requestId += 1;
  state.busy = false;
  $("busy").hidden = true;
  if (activeId !== null) {
    postJson("/api/cancel", {clientId: CLIENT_ID, requestId: activeId}).catch(() => {});
  }
  return state.requestId;
}
function isCurrentRequest(request, fen, mode, square) {
  return request === state.requestId &&
    fen === state.fen &&
    mode === state.mode &&
    (square === undefined || square === state.selected);
}

function renderBoard() {
  const pieces = fenPieces(state.fen);
  const legalTargets = new Set(state.mode === "play" ? state.legalMoves.map(m => m.to) : []);
  boardEl.innerHTML = "";
  for (let row = 0; row < 8; row += 1) {
    const rowEl = document.createElement("div");
    rowEl.className = "board-row";
    rowEl.setAttribute("role", "row");
    for (let file = 0; file < 8; file += 1) {
      const index = row * 8 + file;
      const piece = pieces[index];
      const square = squareName(index);
      const cell = document.createElement("button");
      cell.type = "button";
      // With a1 dark: a8/h1 are light and h8 is dark.
      cell.className = "square " + ((row + file) % 2 === 1 ? "dark" : "light");
      cell.dataset.square = square;
      cell.id = "sq-" + square;
      cell.setAttribute("role", "gridcell");
      cell.setAttribute("aria-label", square + (piece === "." ? " empty" : " " + piece));
      cell.setAttribute("aria-pressed", String(state.selected === square));
      if (state.selected === square) cell.classList.add("selected");
      if (state.lastMove && state.lastMove.from === square) cell.classList.add("last-from");
      if (state.lastMove && state.lastMove.to === square) cell.classList.add("last-to");
      if (piece !== ".") {
        const span = document.createElement("span");
        span.className = "piece " + (piece === piece.toUpperCase() ? "white" : "black");
        span.textContent = PIECES[piece] || piece;
        span.setAttribute("aria-hidden", "true");
        cell.appendChild(span);
      }
      if (legalTargets.has(square)) {
        const dot = document.createElement("span");
        dot.className = "legal-dot";
        dot.setAttribute("aria-hidden", "true");
        cell.appendChild(dot);
        cell.setAttribute("aria-label", square + " legal move target");
      }
      if (row === 7) {
        const coord = document.createElement("span");
        coord.className = "coord file";
        coord.textContent = String.fromCharCode(97 + file);
        coord.setAttribute("aria-hidden", "true");
        cell.appendChild(coord);
      }
      if (file === 0) {
        const coord = document.createElement("span");
        coord.className = "coord rank";
        coord.textContent = String(8 - row);
        coord.setAttribute("aria-hidden", "true");
        cell.appendChild(coord);
      }
      cell.addEventListener("click", () => onSquareClick(square));
      rowEl.appendChild(cell);
    }
    boardEl.appendChild(rowEl);
  }
  $("position-label").textContent = "الدور: " + sideToMove();
  drawArrows();
}

function coord(square) {
  const file = square.charCodeAt(0) - 97;
  const row = 8 - Number(square[1]);
  return {x: file * 100 + 50, y: row * 100 + 50};
}
function gcd(a, b) {
  a = Math.abs(a);
  b = Math.abs(b);
  while (b) [a, b] = [b, a % b];
  return a || 1;
}
function rayKey(move) {
  const a = coord(move.from);
  const b = coord(move.to);
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const divisor = gcd(dx, dy);
  return move.from + ":" + (dx / divisor) + ":" + (dy / divisor);
}
function distancePointToSegment(p, a, b) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const length2 = dx * dx + dy * dy;
  if (length2 === 0) return Math.hypot(p.x - a.x, p.y - a.y);
  const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / length2));
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
}
function orientation(a, b, c) {
  return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
}
function segmentsIntersect(a, b, c, d) {
  const eps = 1e-7;
  const onSegment = (p, q, r) =>
    q.x <= Math.max(p.x, r.x) + eps && q.x + eps >= Math.min(p.x, r.x) &&
    q.y <= Math.max(p.y, r.y) + eps && q.y + eps >= Math.min(p.y, r.y);
  const o1 = orientation(a, b, c);
  const o2 = orientation(a, b, d);
  const o3 = orientation(c, d, a);
  const o4 = orientation(c, d, b);
  if (((o1 > eps && o2 < -eps) || (o1 < -eps && o2 > eps)) &&
      ((o3 > eps && o4 < -eps) || (o3 < -eps && o4 > eps))) return true;
  return (Math.abs(o1) <= eps && onSegment(a, c, b)) ||
    (Math.abs(o2) <= eps && onSegment(a, d, b)) ||
    (Math.abs(o3) <= eps && onSegment(c, a, d)) ||
    (Math.abs(o4) <= eps && onSegment(c, b, d));
}
function segmentDistance(a, b, c, d) {
  if (segmentsIntersect(a, b, c, d)) return 0;
  return Math.min(
    distancePointToSegment(a, c, d),
    distancePointToSegment(b, c, d),
    distancePointToSegment(c, a, b),
    distancePointToSegment(d, a, b)
  );
}
function groupedArrowMoves(moves) {
  // Promotion variants share one visible route; the move list keeps Q/R/B/N distinct.
  const byRoute = new Map();
  for (const move of moves) {
    const key = move.from + ":" + move.to;
    const list = byRoute.get(key) || [];
    list.push(move);
    byRoute.set(key, list);
  }
  return [...byRoute.values()].map(list => ({
    move: list[0],
    promotionCount: list.length,
    variants: list
  }));
}
function drawArrows() {
  arrowsEl.innerHTML = "";
  const visible = state.arrowsVisible && state.mode === "teach";
  arrowLayer.style.display = visible ? "block" : "none";
  arrowLayer.setAttribute("aria-hidden", String(!visible));
  $("arrow-alternative-hint").hidden = true;
  if (!visible || !state.moves.length || !state.selected) return;

  const ns = "http://www.w3.org/2000/svg";
  const grouped = groupedArrowMoves(state.moves);
  const rayGroups = new Map();
  for (const entry of grouped) {
    const key = rayKey(entry.move);
    const lane = rayGroups.get(key) || [];
    lane.push(entry);
    rayGroups.set(key, lane);
  }
  const laneOffsets = new Map();
  for (const entries of rayGroups.values()) {
    entries.forEach((entry, index) => {
      laneOffsets.set(entry.move.uci, index - (entries.length - 1) / 2);
    });
  }

  const scale = Math.max(boardEl.getBoundingClientRect().width / 800, 0.1);
  const laneStep = 9 / scale; // 9 CSS px, independent of board size.
  const maxHitWidth = 36;     // CSS px, not SVG viewBox units.
  const acceptedTargets = [];
  let requiresListAlternative = false;

  grouped.forEach(({move, promotionCount, variants}) => {
    const a = coord(move.from);
    const b = coord(move.to);
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const length = Math.hypot(dx, dy);
    if (!length) return;
    const divisor = gcd(dx, dy);
    const ux = dx / divisor;
    const uy = dy / divisor;
    const unitLength = Math.hypot(ux, uy);
    const offset = (laneOffsets.get(move.uci) || 0) * laneStep;
    const px = -uy / unitLength;
    const py = ux / unitLength;
    const start = {x: a.x + px * offset, y: a.y + py * offset};
    const end = {x: b.x + px * offset, y: b.y + py * offset};

    const visiblePath = document.createElementNS(ns, "path");
    visiblePath.setAttribute("d", "M " + start.x + " " + start.y + " L " + end.x + " " + end.y);
    visiblePath.setAttribute("class", "arrow-path " + move.color + (state.selectedMove === move.uci ? " active" : ""));
    visiblePath.setAttribute("marker-end", "url(#head-" + move.color + ")");
    visiblePath.dataset.uci = move.uci;
    visiblePath.setAttribute("aria-hidden", "true");
    arrowsEl.appendChild(visiblePath);

    const hitStart = {x: start.x + (end.x - start.x) * 0.28, y: start.y + (end.y - start.y) * 0.28};
    const hitEnd = {x: start.x + (end.x - start.x) * 0.82, y: start.y + (end.y - start.y) * 0.82};
    const hasOverlap = acceptedTargets.some(segment =>
      segmentDistance(hitStart, hitEnd, segment.start, segment.end) * scale < maxHitWidth + 2
    );
    if (hasOverlap) {
      requiresListAlternative = true;
    } else {
      const selectMove = event => {
        event.stopPropagation();
        showMove(move.uci);
      };
      const hitPath = document.createElementNS(ns, "path");
      hitPath.setAttribute("d", "M " + hitStart.x + " " + hitStart.y + " L " + hitEnd.x + " " + hitEnd.y);
      hitPath.setAttribute("class", "arrow-hit-path");
      hitPath.dataset.uci = move.uci;
      hitPath.addEventListener("click", selectMove);
      arrowsEl.appendChild(hitPath);

      const hit = document.createElementNS(ns, "circle");
      hit.setAttribute("cx", (hitStart.x + hitEnd.x) / 2);
      hit.setAttribute("cy", (hitStart.y + hitEnd.y) / 2);
      hit.setAttribute("r", (maxHitWidth / 2) / scale);
      hit.setAttribute("class", "arrow-hit");
      hit.dataset.uci = move.uci;
      hit.setAttribute("aria-label", "Select move " + move.uci);
      hit.setAttribute("role", "button");
      hit.setAttribute("tabindex", "0");
      hit.addEventListener("click", selectMove);
      hit.addEventListener("keydown", event => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          showMove(move.uci);
        }
      });
      arrowsEl.appendChild(hit);
      acceptedTargets.push({start: hitStart, end: hitEnd});
    }

    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", end.x + px * 7);
    label.setAttribute("y", end.y + py * 7 - 12);
    label.setAttribute("class", "arrow-label");
    label.textContent = promotionCount > 1 ? "ترقية ×" + promotionCount : (move.scoreShort || move.scoreText || "");
    arrowsEl.appendChild(label);
  });
  $("arrow-alternative-hint").hidden = !requiresListAlternative;
}

function updateArrowToggle() {
  const button = $("toggle-arrows");
  button.textContent = state.arrowsVisible ? "إخفاء الأسهم" : "إظهار الأسهم";
  button.setAttribute("aria-pressed", String(state.arrowsVisible));
  button.hidden = state.mode === "play";
  button.disabled = state.mode !== "teach" || state.moves.length === 0;
  drawArrows();
}
function setBusy(value) {
  state.busy = value;
  $("busy").hidden = !value;
  updateArrowToggle();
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
  $("arrow-alternative-hint").hidden = true;
  $("move-detail").innerHTML =
    '<div class="panel-title"><h2>تفاصيل النقلة</h2></div>' +
    '<p class="empty-detail">اضغط على سهم أو نقلة في القائمة لعرض التقييم والخط الرئيسي والبديل الأفضل</p>';
  updateArrowToggle();
}

async function analyzeSelected() {
  if (!state.selected || state.mode !== "teach") return;
  cancelActiveRequest();
  const request = ++state.requestId;
  const fenAtStart = state.fen;
  const squareAtStart = state.selected;
  const modeAtStart = state.mode;
  const controller = new AbortController();
  state.requestController = controller;
  state.activeRequestId = request;
  state.moves = [];
  state.selectedMove = null;
  $("move-list").className = "move-list empty";
  $("move-list").textContent = "يحلل المحرك النقلات القانونية...";
  $("move-count").textContent = "…";
  $("analysis-warning").hidden = true;
  $("analysis-depth").textContent = "قيد التحليل";
  setBusy(true);
  try {
    const result = await postJson("/api/analyze", {
      fen: fenAtStart,
      from: squareAtStart,
      depth: Number($("depth").value),
      clientId: CLIENT_ID,
      requestId: request
    }, controller.signal);
    if (!isCurrentRequest(request, fenAtStart, modeAtStart, squareAtStart)) return;
    if (result.stale) return;
    state.moves = result.moves || [];
    $("move-count").textContent = String(state.moves.length);
    $("analysis-depth").textContent = "عمق " + result.depth;
    if (result.warning) {
      $("analysis-warning").textContent = result.warning;
      $("analysis-warning").hidden = false;
    }
    if (state.moves.length) {
      renderMoveList();
      showMove(state.moves[0].uci);
      $("status").textContent = result.complete
        ? "عُثر على " + formatMoveCount(result.legalMoveCount)
        : "أظهر المحرك نتائج جزئية غير مكتملة؛ لا تعتمدها تصنيفًا نهائيًا.";
    } else {
      $("move-list").className = "move-list empty";
      $("move-list").textContent = result.complete
        ? "لا توجد نقلات قانونية لهذه القطعة في هذا الوضع"
        : "لم يكتمل أي عمق MultiPV؛ أعد التحليل أو اختر عمقًا آخر.";
      $("move-detail").innerHTML =
        '<div class="panel-title"><h2>تفاصيل النقلة</h2></div><p class="empty-detail">لا توجد مجموعة مكتملة لعرضها</p>';
      drawArrows();
    }
  } catch (error) {
    if (error.name === "AbortError" || error.stale) return;
    if (!isCurrentRequest(request, fenAtStart, modeAtStart, squareAtStart)) return;
    $("move-list").className = "move-list empty";
    $("move-list").textContent = error.message;
    $("analysis-depth").textContent = "تعذر التحليل";
    $("status").textContent = error.message;
  } finally {
    if (request === state.requestId) {
      if (state.activeRequestId === request) state.activeRequestId = null;
      if (state.requestController === controller) state.requestController = null;
      setBusy(false);
    }
  }
}

function colorDot(color) {
  return '<i class="swatch ' + escapeHtml(color) + '"></i>';
}
function renderMoveList() {
  const list = $("move-list");
  list.className = "move-list";
  list.innerHTML = "";
  state.moves.forEach((move, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "move-option" + (state.selectedMove === move.uci ? " active" : "");
    button.dataset.uci = move.uci;
    button.setAttribute("aria-pressed", String(state.selectedMove === move.uci));
    const difference = index === 0 ? "الأفضل لهذه القطعة" : (move.relativeLabel || "نتيجة مختلفة");
    button.innerHTML = colorDot(move.color) + "<strong>" + escapeHtml(move.uci) +
      "</strong><span class=\"move-score\" dir=\"ltr\">" + escapeHtml(move.scoreText) +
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
    '<div class="detail-score" dir="ltr">' + escapeHtml(move.scoreText) + '</div>' +
    '<p class="detail-copy"><strong>الأفضلية النسبية داخل نقلات هذه القطعة:</strong> ' + escapeHtml(diffText) + '</p>' +
    '<div class="detail-line" dir="ltr">' + escapeHtml(pv || "لم يُرجع المحرك خطًا رئيسيًا") + '</div>' +
    '<p class="detail-copy"><strong>وقائع النقلة:</strong> ' + escapeHtml(move.reason) + '</p>' + altHtml;
}

function updateSelectedPiece(square) {
  state.selected = square;
  renderBoard();
}
async function selectEducationalPiece(square) {
  const piece = fenPieces(state.fen)[squareIndex(square)];
  if (!isOwnPiece(piece)) {
    cancelActiveRequest();
    state.selected = null;
    clearAnalysis("اختر قطعة من صاحب الدور لبدء التحليل");
    $("status").textContent = "اختر قطعة من صاحب الدور الحالي";
    renderBoard();
    return;
  }
  cancelActiveRequest();
  state.selected = square;
  clearAnalysis("يستعد المحرك لتحليل هذه القطعة...");
  $("status").textContent = "تم تحديد " + square + "؛ يجري استخراج النقلات القانونية وتحليلها";
  renderBoard();
  await analyzeSelected();
}
function choosePromotion(moves) {
  if (!promotionDialog || typeof promotionDialog.showModal !== "function") {
    const entered = window.prompt("اختر الترقية: Q وزير، R قلعة، B فيل، N حصان", "q");
    const found = moves.find(move => move.uci.endsWith(String(entered || "").toLowerCase()));
    return Promise.resolve(found || null);
  }
  const allowed = new Map(moves.map(move => [move.uci.slice(-1), move]));
  for (const button of promotionDialog.querySelectorAll("[data-promotion]")) {
    const promotion = button.dataset.promotion;
    button.hidden = !allowed.has(promotion);
  }
  return new Promise(resolve => {
    const finish = move => {
      promotionDialog.close();
      cleanup();
      resolve(move);
    };
    const click = event => {
      const button = event.target.closest("[data-promotion]");
      if (!button || !allowed.has(button.dataset.promotion)) return;
      finish(allowed.get(button.dataset.promotion));
    };
    const cancel = () => {
      cleanup();
      resolve(null);
    };
    const cleanup = () => {
      promotionDialog.removeEventListener("click", click);
      promotionDialog.removeEventListener("cancel", cancel);
      promotionDialog.removeEventListener("close", cancel);
    };
    promotionDialog.addEventListener("click", click);
    promotionDialog.addEventListener("cancel", cancel);
    promotionDialog.addEventListener("close", cancel, {once: true});
    promotionDialog.showModal();
  });
}
async function selectPlayPiece(square) {
  if (state.gameStatus) return;
  const fenAtStart = state.fen;
  const modeAtStart = state.mode;
  const piece = fenPieces(fenAtStart)[squareIndex(square)];
  if (state.selected) {
    const matching = state.legalMoves.filter(move => move.to === square);
    if (matching.length === 1) {
      await playMove(matching[0].uci);
      return;
    }
    if (matching.length > 1) {
      const chosen = await choosePromotion(matching);
      if (chosen && state.mode === modeAtStart && state.fen === fenAtStart) {
        await playMove(chosen.uci);
      }
      return;
    }
  }
  state.requestId += 1;
  const request = state.requestId;
  if (!isOwnPiece(piece)) {
    state.selected = null;
    state.legalMoves = [];
    renderBoard();
    $("move-list").textContent = "اختر قطعة بيضاء لعرض نقلاتها القانونية";
    return;
  }
  state.selected = square;
  state.legalMoves = [];
  clearAnalysis("اختر مربعًا مضاءً لإتمام النقلة");
  $("status").textContent = "يتم استخراج النقلات القانونية للقطعة " + square;
  renderBoard();
  try {
    const data = await postJson("/api/legal", {fen: fenAtStart, from: square});
    if (!isCurrentRequest(request, fenAtStart, modeAtStart, square)) return;
    state.legalMoves = data.moves || [];
    $("move-count").textContent = String(state.legalMoves.length);
    $("move-list").className = "move-list empty";
    $("move-list").textContent = state.legalMoves.length
      ? "اختر أحد المربعات المعلّمة على الرقعة"
      : "لا توجد نقلات قانونية";
    $("analysis-depth").textContent = "قانونية فقط";
    $("status").textContent = state.legalMoves.length
      ? "تم استخراج " + formatMoveCount(state.legalMoves.length)
      : "لا توجد نقلات قانونية لهذه القطعة";
    renderBoard();
  } catch (error) {
    if (request === state.requestId && !error.stale) $("status").textContent = error.message;
  }
}
async function onSquareClick(square) {
  if (state.busy || (state.mode === "play" && state.gameStatus)) return;
  if (state.mode === "teach") await selectEducationalPiece(square);
  else await selectPlayPiece(square);
}

async function claimDraw(kind, intendedMove) {
  if (state.busy || state.gameStatus) return;
  cancelActiveRequest();
  const request = ++state.requestId;
  const fenAtStart = state.fen;
  const movesAtStart = state.gameMoves.slice();
  const controller = new AbortController();
  state.requestController = controller;
  state.activeRequestId = request;
  setBusy(true);
  try {
    const result = await postJson("/api/claim", {
      fen: fenAtStart,
      startFen: state.gameStartFen,
      moves: movesAtStart,
      kind,
      intendedMove: intendedMove || null
    }, controller.signal);
    if (request !== state.requestId || state.mode !== "play" || state.fen !== fenAtStart) return;
    applyGameState(result);
    $("status").textContent = result.message || "تم اعتماد مطالبة التعادل";
    renderBoard();
  } catch (error) {
    if (request === state.requestId && error.name !== "AbortError") {
      $("status").textContent = error.message;
    }
  } finally {
    if (request === state.requestId) {
      if (state.activeRequestId === request) state.activeRequestId = null;
      if (state.requestController === controller) state.requestController = null;
      setBusy(false);
    }
  }
}

async function playMove(uci) {
  if (state.gameStatus) {
    $("status").textContent = $("game-result").textContent || "انتهت المباراة؛ ابدأ مباراة جديدة";
    return;
  }
  cancelActiveRequest();
  const request = ++state.requestId;
  const oldFen = state.fen;
  const modeAtStart = state.mode;
  const controller = new AbortController();
  state.requestController = controller;
  state.activeRequestId = request;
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
      fen: oldFen,
      startFen: state.gameStartFen,
      moves: state.gameMoves,
      claim: state.gameClaim,
      move: uci,
      depth: Number($("depth").value),
      clientId: CLIENT_ID,
      requestId: request
    }, controller.signal);
    if (!isCurrentRequest(request, oldFen, modeAtStart)) return;
    applyGameState(result);
    if (result.humanMove) {
      state.lastMove = {from: result.humanMove.slice(0, 2), to: result.humanMove.slice(2, 4)};
    }
    if (result.engineMove) {
      state.lastMove = {from: result.engineMove.slice(0, 2), to: result.engineMove.slice(2, 4)};
    }
    if (result.status) {
      $("status").textContent = result.message || "انتهت المباراة";
    } else if (result.engineMove) {
      $("status").textContent = "نقلتك " + uci + "؛ رد المحرك " + result.engineMove;
    } else {
      $("status").textContent = "لم يقدم المحرك ردًا؛ لم تُعتمد النقلة";
      throw new Error("لم يقدم المحرك ردًا قانونيًا؛ لم تُعتمد حالة اللعب.");
    }
    renderBoard();
  } catch (error) {
    if (request === state.requestId && !error.stale && error.name !== "AbortError") {
      $("status").textContent = error.message;
    }
  } finally {
    if (request === state.requestId) {
      if (state.activeRequestId === request) state.activeRequestId = null;
      if (state.requestController === controller) state.requestController = null;
      setBusy(false);
    }
  }
}

function setMode(mode) {
  cancelActiveRequest();
  if (promotionDialog && promotionDialog.open) promotionDialog.close();
  state.mode = mode;
  // Keep the persisted mode in sync with the visible mode selector. Without
  // this write, switching from play back to teach can be undone on reload by
  // a stale `mode: "play"` saved by the preceding game-state refresh.
  persistGameState();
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
  $("status").textContent = mode === "teach"
    ? "اختر قطعة من صاحب الدور لعرض نقلاتها القانونية وتحليلها"
    : "أنت تلعب بالأبيض؛ اختر قطعة ثم مربعًا قانونيًا";
  updateArrowToggle();
  renderGameHistory();
  renderDrawClaims();
  renderBoard();
  if (mode === "play") refreshGameState();
}
function resetBoard() {
  cancelActiveRequest();
  if (promotionDialog && promotionDialog.open) promotionDialog.close();
  state.fen = START_FEN;
  state.gameStartFen = START_FEN;
  state.gameMoves = [];
  state.gameStatus = null;
  state.gameClaim = null;
  state.gameHistoryNotice = null;
  state.claimable = null;
  state.claimMoves = null;
  state.lastMove = null;
  persistGameState();
  state.selected = null;
  state.moves = [];
  state.legalMoves = [];
  state.selectedMove = null;
  state.arrowsVisible = true;
  clearAnalysis("اختر قطعة من الرقعة لبدء التحليل");
  renderGameHistory();
  renderDrawClaims();
  $("game-result").hidden = true;
  $("game-result").textContent = "";
  $("status").textContent = state.mode === "teach"
    ? "اختر قطعة من صاحب الدور لعرض نقلاتها القانونية وتحليلها"
    : "مباراة جديدة؛ أنت تلعب بالأبيض";
  updateArrowToggle();
  renderBoard();
}

$("mode-teach").addEventListener("click", () => setMode("teach"));
$("mode-play").addEventListener("click", () => setMode("play"));
$("toggle-arrows").addEventListener("click", () => {
  state.arrowsVisible = !state.arrowsVisible;
  updateArrowToggle();
});
$("reset-board").addEventListener("click", resetBoard);
$("depth").addEventListener("change", () => {
  if (state.mode === "teach" && state.selected) analyzeSelected();
});


if (new URLSearchParams(window.location.search).get("test") === "1") {
  window.__PYCHESS_TEST__ = Object.freeze({
    setPosition(fen, mode = "teach") {
      setMode(mode);
      // setMode("play") starts an async state refresh in normal use. Isolate
      // test fixtures from that request so a prior game cannot race a fixture.
      cancelActiveRequest();
      state.fen = fen;
      state.gameStartFen = fen;
      state.gameMoves = [];
      state.gameStatus = null;
      state.gameClaim = null;
      state.gameHistoryNotice = null;
      state.claimable = null;
      state.claimMoves = null;
      persistGameState();
      state.selected = null;
      state.moves = [];
      state.legalMoves = [];
      state.selectedMove = null;
      state.lastMove = null;
      $("game-result").hidden = true;
      $("game-result").textContent = "";
      renderGameHistory();
      renderDrawClaims();
      renderBoard();
    },
    renderMoves(fen, from, moves) {
      setMode("teach");
      state.fen = fen;
      state.selected = from;
      state.moves = moves;
      state.selectedMove = moves.length ? moves[0].uci : null;
      state.arrowsVisible = true;
      renderBoard();
      renderMoveList();
      if (moves.length) showMove(moves[0].uci);
      updateArrowToggle();
    },
    choosePromotion,
    selectPiece(square) { return selectEducationalPiece(square); },
    snapshot() {
      return {
        fen: state.fen,
        mode: state.mode,
        selected: state.selected,
        moves: state.moves.map(move => ({uci: move.uci, scoreText: move.scoreText, color: move.color})),
        legalMoves: state.legalMoves.map(move => move.uci),
        arrowsVisible: state.arrowsVisible,
        activeRequestId: state.activeRequestId,
        requestId: state.requestId,
        selectedMove: state.selectedMove,
        busy: state.busy,
        lastMove: state.lastMove,
        gameStartFen: state.gameStartFen,
        gameMoves: state.gameMoves.slice(),
        gameStatus: state.gameStatus,
        gameClaim: state.gameClaim,
        claimable: state.claimable,
        claimMoves: state.claimMoves
      };
    }
  });
}

restoreSavedGame();
renderBoard();
renderGameHistory();
renderDrawClaims();
updateArrowToggle();
fetch("/api/health").then(response => response.json()).then(data => {
  if (!data.ok) $("status").textContent = "تعذر الوصول إلى محرك PyChess";
}).catch(() => {
  $("status").textContent = "تعذر الوصول إلى خادم PyChess المحلي";
});
