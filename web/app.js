"use strict";

const pyChessNativeHost = navigator.userAgent.includes("PyChessAndroidHost/1");
let resolvePyChessSessionReady;
const pyChessSessionReady = new Promise(resolve => {
  resolvePyChessSessionReady = resolve;
  if (!pyChessNativeHost) resolve(null);
});
let pyChessSessionToken = null;

window.__pyChessSetSessionToken = token => {
  if (typeof token !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(token)) {
    return false;
  }
  if (pyChessSessionToken !== null) {
    return pyChessSessionToken === token;
  }
  pyChessSessionToken = token;
  resolvePyChessSessionReady(token);
  return true;
};

async function authenticatedFetch(url, options = {}) {
  const target = new URL(url, window.location.href);
  if (
    target.origin !== window.location.origin ||
    !target.pathname.startsWith("/api/")
  ) {
    throw new TypeError("Authenticated requests are restricted to this app's API");
  }
  const token = await pyChessSessionReady;
  const headers = new Headers(options.headers || {});
  if (token !== null) headers.set("X-PyChess-Token", token);
  return fetch(target.href, {
    ...options,
    headers,
    credentials: "same-origin",
    redirect: "error"
  });
}

window.__pyChessAuthenticatedFetch = authenticatedFetch;

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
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
function createClientToken() {
  return (typeof crypto !== "undefined" && crypto.randomUUID)
    ? crypto.randomUUID()
    : "browser-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
}
function loadClientId() {
  try {
    const key = "pychess.client-id.v1";
    let value = localStorage.getItem(key);
    if (!value || !/^[A-Za-z0-9-]{16,80}$/.test(value)) {
      value = createClientToken();
      localStorage.setItem(key, value);
    }
    return value;
  } catch (_) {
    return createClientToken();
  }
}
let CLIENT_ID = loadClientId();

const state = {
  fen: START_FEN,
  mode: "play",
  studyAnalysisEnabled: false,
  playAnalysisEnabled: false,
  selected: null,
  moves: [],
  legalMoves: [],
  selectedMove: null,
  arrowsVisible: true,
  requestId: 0,
  activeRequestId: null,
  requestController: null,
  activeAnalysisKind: null,
  analysisScheduleId: 0,
  analysisQueue: Promise.resolve(),
  studyAnalysisKey: null,
  playAnalysisKey: null,
  busy: false,
  analysisBusy: false,
  undoBusy: false,
  opponentLevel: 3,
  bestMoveBusy: false,
  bestMoveResult: null,
  lastMove: null,
  history: [],
  gameStartFen: START_FEN,
  gameStatus: null,
  gameStatusReady: false,
  gameClaim: null,
  playHistoryUnavailable: false,
  restoreNotice: null,
  claimOptions: [],
  statusRequestId: 0
};

const $ = (id) => document.getElementById(id);
const boardEl = $("board");
const arrowsEl = $("arrows");
const arrowLayer = $("arrow-layer");
const bestMoveLayer = $("best-move-layer");
const promotionDialog = $("promotion-picker");

const GAME_STORAGE_KEY = "pychess.game.v2";
const LEGACY_GAME_STORAGE_KEY = "pychess.game.v1";
const MAX_GAME_HISTORY_PLY = 2048;
const UCI_MOVE_PATTERN = /^[a-h][1-8][a-h][1-8][qrbn]?$/;

function normalizeSavedClaim(claim) {
  if (!claim || typeof claim !== "object") return null;
  const kind = claim.kind || claim.claim;
  if (kind === "threefold") {
    return {claim: "threefold_repetition", move: claim.intendedMove || claim.move || null};
  }
  if (kind === "fiftyMove") {
    return {claim: "fifty_moves", move: claim.intendedMove || claim.move || null};
  }
  if (kind === "threefold_repetition" || kind === "fifty_moves") {
    return {claim: kind, move: claim.move || claim.intendedMove || null};
  }
  return null;
}

function applySavedGameUi() {
  const studyActive = state.studyAnalysisEnabled;
  const playAnalysisActive = state.playAnalysisEnabled;
  $("mode-teach").classList.toggle("active", studyActive);
  $("mode-play").classList.toggle("active", playAnalysisActive);
  $("mode-teach").setAttribute("aria-pressed", String(studyActive));
  $("mode-play").setAttribute("aria-pressed", String(playAnalysisActive));
  $("mode-teach").textContent = studyActive ? "إيقاف دراسة الوضعية" : "دراسة الوضعية: قطعة واحدة";
  $("mode-play").textContent = playAnalysisActive ? "إيقاف تحليل اللعب" : "تحليل اللعب: كل النقلات";
  $("board-title").textContent = "اللعب مستمر دائمًا";
  $("play-help").hidden = false;
  $("best-move-panel").hidden = false;
  $("depth-settings").hidden = false;
  const levelPicker = $("opponent-level");
  if (levelPicker) levelPicker.value = String(state.opponentLevel);
}

function lockUntrustedSavedPlay(message) {
  // Preserve the saved FEN/history for recovery, but never resume a game
  // whose history or terminal result cannot be confirmed by the server.
  state.playHistoryUnavailable = true;
  state.mode = "teach";
  state.studyAnalysisEnabled = true;
  state.gameClaim = null;
  state.gameStatus = null;
  state.gameStatusReady = false;
  state.claimOptions = [];
  state.restoreNotice = message;
  applySavedGameUi();
  clearAnalysis("الوضعية محفوظة للدراسة فقط؛ لم يبدأ تحليل القطعة.");
  clearBestMove();
  persistGameState();
  renderBoard();
}

function updateStorageWarning(message) {
  const warning = $("storage-warning");
  if (!warning) return;
  warning.textContent = message || "";
  warning.hidden = !message;
}

function persistGameState() {
  try {
    localStorage.setItem(GAME_STORAGE_KEY, JSON.stringify({
      fen: state.fen,
      mode: state.mode,
      studyAnalysisEnabled: state.studyAnalysisEnabled,
      playAnalysisEnabled: state.playAnalysisEnabled,
      opponentLevel: state.opponentLevel,
      lastMove: state.lastMove,
      history: state.history,
      startFen: state.gameStartFen,
      gameStatus: state.gameStatus,
      gameClaim: state.gameClaim,
      playHistoryUnavailable: state.playHistoryUnavailable,
      restoreNotice: state.restoreNotice
    }));
    updateStorageWarning("");
    return true;
  } catch (_) {
    updateStorageWarning(
      "تعذر حفظ آخر تغييرات المباراة على هذا الجهاز. ستبقى المباراة متاحة الآن، " +
      "لكن قد تضيع التغييرات عند إغلاق التطبيق أو إعادة تحميل الصفحة."
    );
    return false;
  }
}

function restoreGameState() {
  let savedV2 = null;
  try {
    const rawV2 = localStorage.getItem(GAME_STORAGE_KEY);
    if (rawV2) savedV2 = JSON.parse(rawV2);
  } catch (_) {
    // Fall back to the retained v1 recovery copy if v2 is unreadable.
    updateStorageWarning(
      "تعذر قراءة المباراة المحفوظة من تخزين هذا الجهاز؛ لم تُحذف البيانات الأصلية."
    );
  }

  if (savedV2 && typeof savedV2.fen === "string" && savedV2.fen.length <= 160) {
    const validMode = savedV2.mode === "teach" || savedV2.mode === "play";
    const historyValid = savedV2.history === null ||
      (Array.isArray(savedV2.history) &&
       savedV2.history.length <= MAX_GAME_HISTORY_PLY &&
       savedV2.history.every(move => typeof move === "string" && UCI_MOVE_PATTERN.test(move)));
    const savedStartFen = savedV2.startFen === undefined ? START_FEN : savedV2.startFen;
    const startFenValid = typeof savedStartFen === "string" &&
      savedStartFen.length > 0 && savedStartFen.length <= 160;
    state.gameStartFen = startFenValid ? savedStartFen : START_FEN;
    state.fen = savedV2.fen;
    const savedLevel = Number(savedV2.opponentLevel);
    state.opponentLevel = Number.isInteger(savedLevel) && savedLevel >= 1 && savedLevel <= 5 ? savedLevel : 3;
    state.mode = validMode && savedV2.mode === "play" ? "play" : "teach";
    state.studyAnalysisEnabled = savedV2.studyAnalysisEnabled === true || savedV2.mode === "teach";
    state.playAnalysisEnabled = savedV2.playAnalysisEnabled === true;
    // Keep malformed history as a recovery copy. The play lock below prevents
    // unverified data from reaching the engine or repetition adjudication.
    state.history = Object.prototype.hasOwnProperty.call(savedV2, "history")
      ? savedV2.history
      : null;
    state.playHistoryUnavailable =
      Boolean(savedV2.playHistoryUnavailable) || !historyValid ||
      !startFenValid || !Array.isArray(state.history);
    state.restoreNotice = typeof savedV2.restoreNotice === "string" ? savedV2.restoreNotice : null;
    if (state.playHistoryUnavailable) {
      state.mode = "teach";
      // An untrusted game history must not resume play, but the preserved
      // position must remain available for study analysis.
      state.studyAnalysisEnabled = true;
      state.restoreNotice = state.restoreNotice ||
        "حُفظت الوضعية، لكن سجل النقلات غير مكتمل أو غير متوفر؛ استُعيدت للدراسة ولا يمكن متابعة المباراة السابقة بأمان.";
    } else if (validMode && Array.isArray(state.history)) {
      // Old versions used "teach" as a mode that stopped gameplay. In the
      // independent-toggle model, a verified history always restores live play;
      // the saved study-analysis preference remains enabled independently.
      state.mode = "play";
    }
    state.gameClaim = normalizeSavedClaim(savedV2.gameClaim);
    state.gameStatus = typeof savedV2.gameStatus === "string" ? savedV2.gameStatus : null;
    if (!state.gameStatus && state.gameClaim) state.gameStatus = state.gameClaim.claim;
    if (savedV2.lastMove && /^[a-h][1-8]$/.test(savedV2.lastMove.from) &&
        /^[a-h][1-8]$/.test(savedV2.lastMove.to)) {
      state.lastMove = savedV2.lastMove;
    } else if (Array.isArray(state.history) && state.history.length) {
      const last = state.history[state.history.length - 1];
      state.lastMove = {from: last.slice(0, 2), to: last.slice(2, 4)};
    }
    applySavedGameUi();
    return;
  }

  let legacy = null;
  try {
    const rawV1 = localStorage.getItem(LEGACY_GAME_STORAGE_KEY);
    if (!rawV1) return;
    legacy = JSON.parse(rawV1);
  } catch (_) {
    state.restoreNotice = "تعذر قراءة النسخة المحفوظة القديمة؛ لم تُحذف بياناتها.";
    return;
  }
  if (!legacy || typeof legacy.fen !== "string" || legacy.fen.length > 160) {
    state.restoreNotice = "تعذر التحقق من الوضعية القديمة؛ لم تُحذف نسخة التخزين الأصلية.";
    return;
  }

  const startFen = typeof legacy.startFen === "string" ? legacy.startFen : START_FEN;
  const startFenValid = startFen.length > 0 && startFen.length <= 160;
  const moves = Array.isArray(legacy.moves) ? legacy.moves : null;
  const replayable = startFenValid &&
    moves !== null &&
    moves.length <= MAX_GAME_HISTORY_PLY &&
    moves.every(move => typeof move === "string" && UCI_MOVE_PATTERN.test(move));

  state.fen = legacy.fen;
  state.gameStartFen = startFen;
  state.mode = replayable ? "play" : "teach";
  state.history = replayable ? moves.slice() : null;
  state.playHistoryUnavailable = !replayable;
  // Keep the old study preference, but never let a replayable legacy game
  // remain trapped in the former non-playing teaching mode.
  state.studyAnalysisEnabled = legacy.mode === "teach" || !replayable;
  state.playAnalysisEnabled = false;
  state.restoreNotice = replayable
    ? "تم ترحيل المباراة القديمة مع سجل نقلاتها؛ احتُفظ بنسخة v1 الأصلية للاسترداد."
    : "استُعيدت الوضعية القديمة للدراسة فقط؛ سجل النقلات أو نقطة بدايته غير صالحين أو غير مكتملين، ولذلك لم تُستكمل المباراة.";

  const oldClaim = normalizeSavedClaim(legacy.claim);
  if (oldClaim) {
    state.gameClaim = oldClaim;
    state.gameStatus = oldClaim.claim;
  }
  if (replayable && moves.length) {
    const last = moves[moves.length - 1];
    state.lastMove = {from: last.slice(0, 2), to: last.slice(2, 4)};
  } else if (legacy.lastMove && /^[a-h][1-8]$/.test(legacy.lastMove.from) &&
      /^[a-h][1-8]$/.test(legacy.lastMove.to)) {
    state.lastMove = legacy.lastMove;
  }
  applySavedGameUi();
  persistGameState();
}

function renderGameHistory() {
  const list = $("game-moves");
  if (!list) return;
  list.textContent = "";
  if (state.playHistoryUnavailable) {
    const item = document.createElement("li");
    item.className = "muted";
    item.textContent = state.restoreNotice || "سجل النقلات غير موثوق؛ احتُفظ بالبيانات للاسترداد والدراسة فقط.";
    list.appendChild(item);
    return;
  }
  if (!Array.isArray(state.history) || !state.history.length) {
    const empty = document.createElement("li");
    empty.className = "muted";
    empty.textContent = state.playHistoryUnavailable
      ? "سجل النقلات السابق غير مكتمل"
      : "لم تبدأ المباراة بعد";
    list.appendChild(empty);
    return;
  }
  for (let i = 0; i < state.history.length; i += 2) {
    const item = document.createElement("li");
    const number = Math.floor(i / 2) + 1;
    item.textContent = String(number) + ". " + state.history[i] +
      (state.history[i + 1]
        ? "   " + state.history[i + 1]
        : (state.gameStatus ? "" : "   …"));
    list.appendChild(item);
  }
  list.scrollTop = list.scrollHeight;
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
  const response = await authenticatedFetch(url, {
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
    error.stale = data.stale === true;
    error.finished = data.finished === true;
    error.gameStatus = data.status || null;
    error.sessionInvalid = data.sessionInvalid === true;
    throw error;
  }
  return data;
}

function cancelActiveRequest(kind = null, preserveSchedule = false) {
  if (kind && state.activeAnalysisKind !== kind) return state.requestId;
  if (!preserveSchedule) state.analysisScheduleId += 1;
  const activeId = state.activeRequestId;
  state.activeRequestId = null;
  state.activeAnalysisKind = null;
  if (state.requestController) {
    state.requestController.abort();
    state.requestController = null;
  }
  // Invalidate pending status and claim responses on every game transition.
  state.statusRequestId += 1;
  state.requestId += 1;
  state.busy = false;
  state.analysisBusy = false;
  state.undoBusy = false;
  $("busy").hidden = true;
  updateUndoButton();
  const cancelledBestMove = state.bestMoveBusy;
  state.bestMoveBusy = false;
  if (cancelledBestMove) clearBestMove("تم إلغاء تحليل أفضل نقلة.");
  updateBestMoveButton();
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
  persistGameState();
  renderGameHistory();
  const resultPanel = $("game-result");
  if (resultPanel) {
    const confirmedStatus = state.gameStatusReady ? state.gameStatus : null;
    resultPanel.hidden = !confirmedStatus;
    resultPanel.textContent = confirmedStatus ? terminalStatusText(confirmedStatus) : "";
  }
  renderGameResultOverlay();
  updateBestMoveButton();
  const restoreNotice = state.restoreNotice;
  if (restoreNotice && !state.gameStatus) $("status").textContent = restoreNotice;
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
  updateUndoButton();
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
  const visible = state.arrowsVisible && isPieceAnalysisEnabled();
  const bestMoveVisible = Boolean(state.bestMoveResult);
  const overlayVisible = visible || bestMoveVisible;
  arrowLayer.style.display = overlayVisible ? "block" : "none";
  arrowLayer.style.visibility = overlayVisible ? "visible" : "hidden";
  arrowLayer.setAttribute("visibility", overlayVisible ? "visible" : "hidden");
  arrowsEl.style.display = visible ? "inline" : "none";
  arrowLayer.setAttribute("aria-hidden", String(!overlayVisible));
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
        // In play mode, a selectable study arrow must not steal a click on a
        // legal destination square. Give the board move priority only when the
        // pointer is actually inside that destination and the UCI is legal for
        // the currently selected piece; clicks elsewhere on the arrow still
        // open the study detail as before.
        if (state.mode === "play" && state.selected &&
            state.legalMoves.some(candidate => candidate.uci === move.uci)) {
          const destination = $("sq-" + move.to);
          const rect = destination && destination.getBoundingClientRect();
          if (rect && event.clientX >= rect.left && event.clientX <= rect.right &&
              event.clientY >= rect.top && event.clientY <= rect.bottom) {
            void playMove(move.uci);
            return;
          }
        }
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
  button.hidden = !isPieceAnalysisEnabled();
  button.disabled = !isPieceAnalysisEnabled() || state.moves.length === 0;
  drawArrows();
  drawBestMoveMarker();
}
function updateBestMoveButton() {
  const button = $("best-move-button");
  if (!button) return;
  button.textContent = state.bestMoveBusy ? "إلغاء تحليل أفضل نقلة" : "تحليل أفضل نقلة للموقف";
  button.setAttribute("aria-pressed", String(state.bestMoveBusy));
  const hasGameContext = Array.isArray(state.history) && !state.playHistoryUnavailable;
  button.disabled = (hasGameContext &&
    (!state.gameStatusReady || state.gameStatus !== null)) ||
    (state.busy && !state.analysisBusy && !state.bestMoveBusy);
}
function drawBestMoveMarker() {
  if (!bestMoveLayer) return;
  bestMoveLayer.innerHTML = "";
  const result = state.bestMoveResult;
  if (!result || !result.from || !result.to) return;
  const origin = coord(result.from);
  const destination = coord(result.to);
  const dx = destination.x - origin.x;
  const dy = destination.y - origin.y;
  const distance = Math.hypot(dx, dy);
  if (!Number.isFinite(distance) || distance === 0) return;

  const ux = dx / distance;
  const uy = dy / distance;
  const startOffset = 28;
  const endOffset = 39;
  const start = {
    x: origin.x + ux * startOffset,
    y: origin.y + uy * startOffset
  };
  const end = {
    x: destination.x - ux * endOffset,
    y: destination.y - uy * endOffset
  };
  const ns = "http://www.w3.org/2000/svg";

  // Draw the full from-to direction independently of the selectable study arrows.
  const arrow = document.createElementNS(ns, "path");
  arrow.setAttribute("d", "M " + start.x + " " + start.y + " L " + end.x + " " + end.y);
  arrow.setAttribute("class", "best-move-arrow");
  arrow.setAttribute("marker-end", "url(#head-best-move)");
  arrow.dataset.from = result.from;
  arrow.dataset.to = result.to;
  arrow.setAttribute(
    "aria-label",
    "سهم أفضل نقلة للموقف من " + result.from + " إلى " + result.to
  );
  bestMoveLayer.appendChild(arrow);

  const source = document.createElementNS(ns, "circle");
  source.setAttribute("cx", origin.x);
  source.setAttribute("cy", origin.y);
  source.setAttribute("r", "31");
  source.setAttribute("class", "best-move-square best-move-origin");
  source.dataset.square = result.from;
  source.setAttribute("aria-label", "مربع انطلاق أفضل نقلة للموقف " + result.from);
  bestMoveLayer.appendChild(source);

  const target = document.createElementNS(ns, "circle");
  target.setAttribute("cx", destination.x);
  target.setAttribute("cy", destination.y);
  target.setAttribute("r", "36");
  target.setAttribute("class", "best-move-square best-move-target");
  target.dataset.square = result.to;
  target.setAttribute("aria-label", "مربع وصول أفضل نقلة للموقف " + result.to);
  bestMoveLayer.appendChild(target);
}
function clearBestMove(message) {
  state.playAnalysisKey = null;
  state.bestMoveResult = null;
  const result = $("best-move-result");
  result.className = "best-move-result empty";
  result.textContent = message || "اضغط على الزر لعرض أفضل نقلة وتقييم المحرك والخط الرئيسي.";
  updateArrowToggle();
}
function renderBestMoveResult(result) {
  const element = $("best-move-result");
  if (result.noRecommendation) {
    element.className = "best-move-result empty";
    element.textContent = result.message ||
      "تتوفر مطالبة قانونية بالتعادل؛ لم تُثبت نتيجة البحث نقلة أفضل منها.";
    return;
  }
  if (result.terminal) {
    element.className = "best-move-result empty";
    element.textContent = result.terminalText || "الوضعية منتهية؛ لا توجد نقلة للبحث.";
    drawBestMoveMarker();
    return;
  }
  const score = result.scoreText || "لم يتوفر تقييم متطابق مع النقلة";
  const pv = Array.isArray(result.pv) && result.pv.length
    ? result.pv.join("  →  ") : "لم يتوفر خط رئيسي متطابق";
  const comparison = result.comparison && typeof result.comparison === "object"
    ? result.comparison : null;
  const alternative = comparison && comparison.available === true
    && comparison.alternative && typeof comparison.alternative === "object"
    ? comparison.alternative : null;
  const alternativePv = alternative && Array.isArray(alternative.pv)
    ? alternative.pv.join("  →  ") : "";
  const comparisonHtml = alternative
    ? '<section class="best-move-comparison"><h3>مقارنة بالبديل المنافس</h3>' +
      '<p><strong>البديل الثاني:</strong> <span dir="ltr">' +
        escapeHtml(alternative.uci || "—") + '</span> · تقييمه ' +
        '<strong dir="ltr">' + escapeHtml(alternative.scoreText || "غير متاح") + '</strong>' +
        ' · العمق ' + escapeHtml(alternative.depth || comparison.depth || "—") + '</p>' +
      (alternative.reply
        ? '<p><strong>رد الخصم في خط البديل:</strong> <span dir="ltr">' +
          escapeHtml(alternative.reply) + '</span></p>'
        : '') +
      (alternativePv
        ? '<p><strong>خط البديل الذي بحثه المحرك:</strong> <span dir="ltr">' +
          escapeHtml(alternativePv) + '</span></p>'
        : '') +
      (alternative.facts
        ? '<p><strong>واقعة النقلة المنافسة:</strong> ' +
          escapeHtml(alternative.facts) + '</p>'
        : '') +
      (comparison.difference && comparison.difference.text
        ? '<p><strong>نتيجة المقارنة:</strong> ' +
          escapeHtml(comparison.difference.text) + '</p>'
        : '') +
      (comparison.note
        ? '<p class="best-move-comparison-note">' + escapeHtml(comparison.note) + '</p>'
        : '') +
      '</section>'
    : '<section class="best-move-comparison"><h3>مقارنة البدائل</h3><p>' +
      escapeHtml(comparison && comparison.note
        ? comparison.note
        : "لم تتوفر نتيجة بديل ثانية مكتملة وقانونية؛ لذلك لا نستنتج سبباً غير مثبت.") +
      '</p></section>';
  const promotionText = result.promotion ? " · ترقية " + result.promotion.toUpperCase() : "";
  const explanation = result.explanation && typeof result.explanation === "object"
    ? result.explanation : null;
  const explanationReasons = explanation && Array.isArray(explanation.reasons)
    ? explanation.reasons.filter(item => item && typeof item.text === "string") : [];
  const explanationHtml = explanation
    ? '<section class="best-move-explanation"><h3>لماذا هذه النقلة؟</h3>' +
      (explanation.description
        ? '<p class="best-move-explanation-description">' + escapeHtml(explanation.description) + '</p>'
        : '') +
      (explanationReasons.length
        ? '<ul>' + explanationReasons.map(item =>
            '<li>' + escapeHtml(item.text) + '</li>'
          ).join('') + '</ul>'
        : '<p class="best-move-explanation-fallback">' +
          escapeHtml(explanation.fallback || "لا توجد قرينة تكتيكية مباشرة كافية للجزم بسبب محدد.") +
          '</p>') +
      (explanation.line
        ? '<p class="best-move-explanation-line"><strong>تسلسل متوقع:</strong> ' +
          escapeHtml(explanation.line) + '</p>'
        : '') +
      (explanation.note
        ? '<p class="best-move-explanation-note">' + escapeHtml(explanation.note) + '</p>'
        : '') +
      '</section>'
    : '<p class="best-move-pv"><strong>الخط الرئيسي:</strong> <span dir="ltr">' +
      escapeHtml(pv) + '</span></p>';
  element.className = "best-move-result";
  element.innerHTML =
    '<div class="best-move-result-heading"><span>النقلة المختارة</span><strong class="best-move-uci" dir="ltr">' +
    escapeHtml(result.uci || result.bestMove) + '</strong></div>' +
    '<div class="best-move-metrics">' +
      '<div><span>تقييم المحرك · من منظور صاحب الدور</span><strong dir="ltr">' + escapeHtml(score) + '</strong></div>' +
      '<div><span>عمق البحث الفعلي</span><strong dir="ltr">' + escapeHtml(result.depth || 0) + '</strong></div>' +
    '</div>' +
    explanationHtml +
    comparisonHtml +
    '<p class="best-move-fact"><strong>وقائع النقلة:</strong> ' + escapeHtml(result.reason || "لا توجد وقائع مباشرة إضافية.") +
      escapeHtml(promotionText) + '</p>' +
    '<p class="best-move-source">المصدر: ' + escapeHtml(result.source || "PyChess UCI") +
      ' · عمق مطلوب ' + escapeHtml(result.requestedDepth || "—") + '</p>' +
    (result.warning ? '<p class="best-move-warning">' + escapeHtml(result.warning) + '</p>' : "");
}

function updateUndoButton() {
  const button = $("undo-move");
  if (!button) return;
  const hasKnownHistory = Array.isArray(state.history) && state.history.length > 0;
  button.disabled = state.mode !== "play" || !state.gameStatusReady ||
    (state.busy && !state.analysisBusy && !state.bestMoveBusy) || state.undoBusy ||
    state.playHistoryUnavailable || !hasKnownHistory;
  button.textContent = state.undoBusy ? "يجري التراجع..." : "↶ تراجع عن آخر دور";
}

function setBusy(value) {
  state.busy = value;
  $("busy").hidden = !value;
  updateArrowToggle();
  updateBestMoveButton();
  updateUndoButton();
}
function clearAnalysis(message) {
  state.studyAnalysisKey = null;
  state.moves = [];
  state.selectedMove = null;
  state.legalMoves = [];
  $("move-count").textContent = "0";
  $("move-list").className = "move-list empty";
  $("move-list").textContent = message || "اختر قطعة من الرقعة لبدء التحليل";
  $("analysis-depth").textContent = "لم يبدأ تحليل القطعة";
  $("analysis-warning").hidden = true;
  $("arrow-alternative-hint").hidden = true;
  $("move-detail").innerHTML =
    '<div class="panel-title"><h2>تفاصيل النقلة</h2></div>' +
    '<p class="empty-detail">اضغط على سهم أو نقلة في القائمة لعرض التقييم والخط الرئيسي والبديل الأفضل</p>';
  updateArrowToggle();
}

function setPieceAnalysisInactive(message) {
  // Status revalidation can finish after a player selects a piece. Updating the
  // piece-analysis panel must not erase the live legal-move display in play mode.
  const terminal = Boolean(state.gameStatus);
  const hasLiveLegalSelection = !terminal && state.mode === "play" &&
    Boolean(state.selected) && state.legalMoves.length > 0;
  const liveSelected = hasLiveLegalSelection ? state.selected : null;
  const liveLegalMoves = hasLiveLegalSelection ? state.legalMoves : null;
  if (terminal) state.selected = null;
  clearAnalysis(message);
  if (hasLiveLegalSelection) {
    state.selected = liveSelected;
    state.legalMoves = liveLegalMoves;
    $("move-count").textContent = String(liveLegalMoves.length);
    $("move-list").className = "move-list empty";
    $("move-list").textContent = "اختر أحد المربعات المعلّمة على الرقعة";
  }
  $("analysis-depth").textContent = terminal
    ? "انتهى اللعب"
    : state.studyAnalysisEnabled
      ? "دراسة القطعة مفعّلة؛ اختر قطعة"
      : state.playAnalysisEnabled
        ? "دراسة القطعة متوقفة؛ تحليل الموقف مفعّل"
        : "دراسة القطعة متوقفة أثناء اللعب";
}

async function analyzeBestMove(options = {}) {
  const cancelIfBusy = options.cancelIfBusy !== false;
  const source = options.source === "play" ? "play" : "manual";
  const hasGameContext = Array.isArray(state.history) && !state.playHistoryUnavailable;
  if (hasGameContext && !state.gameStatusReady) {
    clearBestMove("يجري التحقق من حالة المباراة؛ لن يبدأ التحليل قبل اكتمال التحقق.");
    $("status").textContent = "يجري التحقق من حالة المباراة قبل التحليل.";
    updateBestMoveButton();
    return false;
  }
  if (hasGameContext && state.gameStatus !== null) {
    if (state.bestMoveBusy || state.analysisBusy) cancelActiveRequest();
    clearBestMove("انتهت المباراة؛ لا توجد نقلة تالية للتحليل.");
    $("status").textContent = "انتهت المباراة؛ لا توجد نقلة تالية للتحليل.";
    updateBestMoveButton();
    renderGameResultOverlay();
    return false;
  }
  if (state.bestMoveBusy) {
    if (!cancelIfBusy) return false;
    cancelActiveRequest();
    clearBestMove("تم إلغاء تحليل أفضل نقلة.");
    $("status").textContent = "أُلغي تحليل الوضعية كاملة.";
    setBusy(false);
    return false;
  }

  cancelActiveRequest(null, true);
  const request = ++state.requestId;
  const fenAtStart = state.fen;
  const modeAtStart = state.mode;
  const historyAtStart = Array.isArray(state.history) ? state.history.slice() : null;
  const controller = new AbortController();
  state.requestController = controller;
  state.activeRequestId = request;
  state.bestMoveBusy = true;
  state.activeAnalysisKind = source;
  clearBestMove("يجري البحث في جميع النقلات القانونية للموقف...");
  $("status").textContent = "يبحث PyChess عن أفضل نقلة من كامل الوضعية...";
  setBusy(true);

  try {
    const result = await postJson("/api/best-move", {
      fen: fenAtStart,
      depth: Number($("depth").value),
      clientId: CLIENT_ID,
      requestId: request,
      history: historyAtStart,
      startFen: state.gameStartFen,
      gameContext: hasGameContext,
      gameStatus: hasGameContext ? state.gameStatus : null,
      gameClaim: hasGameContext ? state.gameClaim : null
    }, controller.signal);
    if (!isCurrentRequest(request, fenAtStart, modeAtStart)) return;
    if (result.stale) return;
    if (result.noRecommendation) {
      state.bestMoveResult = null;
      state.playAnalysisKey = JSON.stringify([fenAtStart, Number($("depth").value)]);
      renderBestMoveResult(result);
      updateArrowToggle();
      $("status").textContent = result.message ||
        "تتوفر مطالبة قانونية بالتعادل؛ لم تُثبت نتيجة البحث نقلة أفضل منها.";
      return;
    }
    if (result.terminal) {
      state.bestMoveResult = null;
      state.playAnalysisKey = JSON.stringify([fenAtStart, Number($("depth").value)]);
      renderBestMoveResult(result);
      updateArrowToggle();
      $("status").textContent = result.terminalText || "الوضعية منتهية.";
      return;
    }
    if (!result.uci || result.from !== result.uci.slice(0, 2) || result.to !== result.uci.slice(2, 4)) {
      throw new Error("لم يُرجع المحرك نقلة مكتملة ومتسقة.");
    }
    state.bestMoveResult = result;
    state.playAnalysisKey = JSON.stringify([fenAtStart, Number($("depth").value)]);
    renderBestMoveResult(result);
    updateArrowToggle();
    $("status").textContent = "أفضل نقلة للموقف كله: " + result.uci +
      (result.scoreText ? " · " + result.scoreText : "");
  } catch (error) {
    if (error.name === "AbortError" || error.stale) return;
    if (!isCurrentRequest(request, fenAtStart, modeAtStart)) return;
    if (error.finished && error.gameStatus) {
      state.gameStatus = error.gameStatus;
      state.gameStatusReady = true;
      state.claimOptions = [];
      renderClaimOptions([]);
      setPieceAnalysisInactive("انتهت المباراة؛ تحليل نقلات القطعة المحددة غير نشط.");
      clearBestMove("انتهت المباراة؛ لا توجد نقلة تالية للتحليل.");
      $("status").textContent = "انتهت المباراة؛ لا توجد نقلة تالية للتحليل.";
      renderBoard();
      persistGameState();
    } else {
      if (error.sessionInvalid) {
        state.gameStatusReady = false;
        updateBestMoveButton();
        updateUndoButton();
      }
      clearBestMove(error.message);
      $("status").textContent = error.message;
    }
  } finally {
    if (request === state.requestId) {
      if (state.activeRequestId === request) state.activeRequestId = null;
      if (state.requestController === controller) state.requestController = null;
      state.bestMoveBusy = false;
      state.activeAnalysisKind = null;
      setBusy(false);
      if (source === "manual" && (state.studyAnalysisEnabled || state.playAnalysisEnabled)) {
        scheduleEnabledAnalyses();
      }
    }
  }
}

function isPieceAnalysisEnabled() {
  return state.studyAnalysisEnabled;
}

function scheduleEnabledAnalyses() {
  if (state.mode === "play" &&
      (!state.gameStatusReady || state.gameStatus !== null)) return;
  const scheduleId = ++state.analysisScheduleId;
  const fenAtSchedule = state.fen;
  const selectedAtSchedule = state.selected;
  const depthAtSchedule = Number($("depth").value);
  const run = async () => {
    if (scheduleId !== state.analysisScheduleId || fenAtSchedule !== state.fen) return;
    // One UCI process: serialize independent piece and full-position searches.
    // A user-requested one-shot search has priority and is never interrupted by
    // a switch change; its finally block resumes any enabled automatic work.
    if (state.activeAnalysisKind === "manual") return;
    if (state.busy && !state.analysisBusy && !state.bestMoveBusy) return;
    if (state.studyAnalysisEnabled && selectedAtSchedule &&
        selectedAtSchedule === state.selected) {
      const key = JSON.stringify([fenAtSchedule, selectedAtSchedule, depthAtSchedule]);
      if (state.studyAnalysisKey !== key) await analyzeSelected();
    }
    if (scheduleId !== state.analysisScheduleId || fenAtSchedule !== state.fen) return;
    if (state.playAnalysisEnabled) {
      const key = JSON.stringify([fenAtSchedule, depthAtSchedule]);
      if (state.playAnalysisKey !== key) {
        await analyzeBestMove({cancelIfBusy: false, source: "play"});
      }
    }
  };
  state.analysisQueue = state.analysisQueue.catch(() => {}).then(run);
  return state.analysisQueue;
}

async function analyzeSelected() {
  if (!state.selected || !state.studyAnalysisEnabled) return false;
  cancelActiveRequest(null, true);
  const request = ++state.requestId;
  const fenAtStart = state.fen;
  const squareAtStart = state.selected;
  const modeAtStart = state.mode;
  const controller = new AbortController();
  state.requestController = controller;
  state.activeRequestId = request;
  state.analysisBusy = true;
  state.activeAnalysisKind = "study";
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
      requestId: request,
      history: state.history,
      startFen: state.gameStartFen
    }, controller.signal);
    if (!isCurrentRequest(request, fenAtStart, modeAtStart, squareAtStart)) return;
    if (result.stale) return;
    if (result.terminal) {
      state.studyAnalysisKey = JSON.stringify([fenAtStart, squareAtStart, Number($("depth").value)]);
      state.moves = [];
      state.selectedMove = null;
      $("move-count").textContent = "0";
      $("analysis-depth").textContent = "لا يوجد بحث؛ الوضعية منتهية";
      $("analysis-warning").textContent = result.terminalText || "انتهت المباراة؛ لا توجد نقلات للتحليل.";
      $("analysis-warning").hidden = false;
      $("move-list").className = "move-list empty";
      $("move-list").textContent = result.terminalText || "انتهت المباراة؛ لا توجد نقلات للتحليل.";
      $("move-detail").innerHTML =
        '<div class="panel-title"><h2>حالة المباراة</h2></div><p class="empty-detail">' +
        escapeHtml(result.terminalText || "انتهت المباراة.") + '</p>';
      drawArrows();
      $("status").textContent = result.terminalText || "انتهت المباراة.";
      return;
    }
    state.moves = result.moves || [];
    state.studyAnalysisKey = JSON.stringify([fenAtStart, squareAtStart, Number($("depth").value)]);
    $("move-count").textContent = String(state.moves.length);
    const actualAnalysisDepth = Number.isInteger(result.depth) ? result.depth : 0;
    const requestedAnalysisDepth = Number.isInteger(result.requestedDepth)
      ? result.requestedDepth : actualAnalysisDepth;
    $("analysis-depth").textContent = requestedAnalysisDepth !== actualAnalysisDepth
      ? "عمق فعلي " + actualAnalysisDepth + " / مطلوب " + requestedAnalysisDepth
      : "عمق " + actualAnalysisDepth;
    if (result.warning) {
      $("analysis-warning").textContent = result.warning;
      $("analysis-warning").hidden = false;
    }
    if (state.moves.length) {
      renderMoveList();
      showMove(state.moves[0].uci);
      $("status").textContent = !result.complete
        ? "أظهر المحرك مجموعة MultiPV جزئية؛ لا تعتمدها تصنيفًا نهائيًا."
        : result.depthReached === false
          ? "اكتملت مقارنة النقلات عند العمق الفعلي " + actualAnalysisDepth
            + "، لكن العمق المطلوب " + requestedAnalysisDepth + " لم يكتمل."
          : "عُثر على " + formatMoveCount(result.legalMoveCount);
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
      state.analysisBusy = false;
      state.activeAnalysisKind = null;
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
  await scheduleEnabledAnalyses();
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
  if (!isOwnPiece(piece)) {
    if (state.activeAnalysisKind === "study") {
      cancelActiveRequest("study", true);
    }
    state.selected = null;
    state.legalMoves = [];
    clearAnalysis("اختر قطعة بيضاء لعرض نقلاتها القانونية");
    renderBoard();
    $("move-count").textContent = "0";
    $("move-list").textContent = "اختر قطعة بيضاء لعرض نقلاتها القانونية";
    $("status").textContent = "اختر قطعة من صاحب الدور الحالي";
    // If the cancelled piece search was ahead of an enabled whole-position
    // search in the serial queue, resume that remaining independent search.
    if (state.playAnalysisEnabled) scheduleEnabledAnalyses();
    return;
  }
  state.requestId += 1;
  const request = state.requestId;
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
    if (state.legalMoves.length &&
        (state.studyAnalysisEnabled || state.playAnalysisEnabled)) {
      await scheduleEnabledAnalyses();
    }
  } catch (error) {
    if (request === state.requestId && !error.stale) $("status").textContent = error.message;
  }
}
async function onSquareClick(square) {
  if (state.busy && !state.analysisBusy && !state.bestMoveBusy) return;
  const squarePiece = state.mode === "play"
    ? fenPieces(state.fen)[squareIndex(square)] : null;
  const isLegalDestination = state.mode === "play" && state.selected &&
    state.legalMoves.some(move => move.to === square);
  const invalidPlayTap = state.mode === "play" &&
    !isLegalDestination && !isOwnPiece(squarePiece);
  if (state.analysisBusy || state.bestMoveBusy) {
    if (!invalidPlayTap) cancelActiveRequest();
    else if (state.activeAnalysisKind === "study") {
      cancelActiveRequest("study", true);
    }
  }
  if (state.mode === "play" &&
      (state.gameStatus !== null || !state.gameStatusReady ||
       state.playHistoryUnavailable || !Array.isArray(state.history))) return;
  if (state.mode === "teach") {
    if (state.studyAnalysisEnabled) await selectEducationalPiece(square);
  } else {
    await selectPlayPiece(square);
  }
}

async function playMove(uci) {
  if (!state.gameStatusReady || state.playHistoryUnavailable ||
      !Array.isArray(state.history) || state.gameStatus !== null) {
    $("status").textContent = state.restoreNotice ||
      "انتهت المباراة أو أن سجل النقلات الموثوق غير متوفر؛ ابدأ مباراة جديدة.";
    return;
  }
  cancelActiveRequest();
  // Invalidate a pending draw-claim response as soon as a move begins,
  // before the asynchronous /api/play response commits the next position.
  state.statusRequestId += 1;
  clearBestMove();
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
  setPieceAnalysisInactive("تحليل نقلات القطعة المحددة غير نشط أثناء اللعب.");
  $("status").textContent = "ينفّذ المحرك النقلة ويرد بالأسود...";
  renderBoard();
  let positionCommitted = false;
  try {
    const result = await postJson("/api/play", {
      fen: oldFen,
      move: uci,
      clientId: CLIENT_ID,
      requestId: request,
      history: state.history,
      startFen: state.gameStartFen,
      opponentLevel: state.opponentLevel,
      gameContext: true,
      gameStatus: state.gameStatus,
      gameClaim: state.gameClaim
    }, controller.signal);
    if (!isCurrentRequest(request, oldFen, modeAtStart)) return;
    state.fen = result.fen;
    state.gameStartFen = result.startFen || state.gameStartFen;
    state.history = result.history;
    state.opponentLevel = Number.isInteger(result.opponentLevel) ? result.opponentLevel : state.opponentLevel;
    state.gameStatus = result.status;
    state.gameStatusReady = true;
    state.gameClaim = result.drawClaimedByEngine
      ? {claim: result.drawClaimedByEngine.claim, move: result.drawClaimedByEngine.move || null}
      : null;
    state.claimOptions = result.claimOptions || [];
    state.lastMove = {from: uci.slice(0, 2), to: uci.slice(2, 4)};
    if (result.engineMove) {
      state.lastMove = {from: result.engineMove.slice(0, 2), to: result.engineMove.slice(2, 4)};
    }
    if (result.message) {
      $("status").textContent = result.message;
    } else if (result.engineMove) {
      $("status").textContent = "نقلتك " + uci + "؛ رد المحرك " + result.engineMove;
    } else if (result.status) {
      $("status").textContent = terminalStatusText(result.status);
    } else {
      $("status").textContent = "لم يقدم المحرك ردًا؛ لم تُعتمد النقلة";
      throw new Error("لم يقدم المحرك ردًا قانونيًا؛ لم تُعتمد حالة اللعب.");
    }
    setPieceAnalysisInactive(state.gameStatus
      ? "انتهت المباراة؛ تحليل نقلات القطعة المحددة غير نشط."
      : "اللعب مستمر؛ تحليل أفضل نقلة متاح من الزر المستقل.");
    renderClaimOptions(state.claimOptions);
    renderBoard();
    persistGameState();
    positionCommitted = true;
  } catch (error) {
    if (request === state.requestId && !error.stale && error.name !== "AbortError") {
      $("status").textContent = error.message;
      setPieceAnalysisInactive("تعذر إكمال طلب اللعب؛ تحليل نقلات القطعة المحددة غير نشط.");
    }
  } finally {
    if (request === state.requestId) {
      if (state.activeRequestId === request) state.activeRequestId = null;
      if (state.requestController === controller) state.requestController = null;
      setBusy(false);
      if (positionCommitted && state.playAnalysisEnabled) scheduleEnabledAnalyses();
    }
  }
}



async function undoLastTurn() {
  if (state.mode !== "play" ||
      (state.busy && !state.analysisBusy && !state.bestMoveBusy) || state.undoBusy ||
      !state.gameStatusReady || state.playHistoryUnavailable || !Array.isArray(state.history) ||
      state.history.length === 0) return;

  if (state.analysisBusy || state.bestMoveBusy) cancelActiveRequest();
  state.statusRequestId += 1;
  clearBestMove();
  const request = ++state.requestId;
  const fenAtStart = state.fen;
  const modeAtStart = state.mode;
  const controller = new AbortController();
  state.requestController = controller;
  state.undoBusy = true;
  state.selected = null;
  state.legalMoves = [];
  state.moves = [];
  state.selectedMove = null;
  setPieceAnalysisInactive("تحليل نقلات القطعة المحددة غير نشط أثناء التراجع.");
  $("status").textContent = "يجري التراجع عن آخر دور...";
  setBusy(true);
  renderBoard();
  let positionRestored = false;

  try {
    const result = await postJson("/api/undo", {
      fen: fenAtStart,
      startFen: state.gameStartFen,
      history: state.history,
      clientId: CLIENT_ID,
      gameContext: true,
      gameStatus: state.gameStatus,
      gameClaim: state.gameClaim
    }, controller.signal);
    if (!isCurrentRequest(request, fenAtStart, modeAtStart)) return;
    if (typeof result.fen !== "string" ||
        typeof result.startFen !== "string" ||
        !Array.isArray(result.history) ||
        !Number.isInteger(result.pliesUndone)) {
      throw new Error("أعاد الخادم بيانات غير مكتملة للتراجع.");
    }

    state.fen = result.fen;
    state.gameStartFen = result.startFen;
    state.history = result.history;
    state.gameStatus = result.status || null;
    state.gameStatusReady = true;
    state.gameClaim = null;
    state.claimOptions = Array.isArray(result.claimOptions) ? result.claimOptions : [];
    const lastUci = state.history.length ? state.history[state.history.length - 1] : null;
    state.lastMove = lastUci
      ? {from: lastUci.slice(0, 2), to: lastUci.slice(2, 4)}
      : null;
    state.selected = null;
    state.legalMoves = [];
    state.moves = [];
    state.selectedMove = null;
    setPieceAnalysisInactive(state.gameStatus
      ? "انتهت المباراة؛ تحليل نقلات القطعة المحددة غير نشط."
      : "تمت استعادة الوضعية؛ تحليل القطعة غير نشط أثناء اللعب.");
    renderClaimOptions(state.claimOptions);
    renderBoard();
    persistGameState();
    positionRestored = true;
    $("status").textContent = result.message || "تمت استعادة الوضعية السابقة.";
  } catch (error) {
    if (error.name === "AbortError" || error.stale) return;
    if (isCurrentRequest(request, fenAtStart, modeAtStart)) {
      $("status").textContent = error.message;
    }
  } finally {
    if (request === state.requestId) {
      if (state.requestController === controller) state.requestController = null;
      state.undoBusy = false;
      setBusy(false);
      if (positionRestored && state.playAnalysisEnabled) scheduleEnabledAnalyses();
    }
  }
}


function terminalStatusText(status) {
  const labels = {
    checkmate: "انتهت المباراة بكش مات",
    stalemate: "انتهت المباراة بجمود",
    dead_position: "تعادل تلقائي: وضعية ميتة",
    fivefold_repetition: "تعادل تلقائي: التكرار الخماسي",
    seventyfive_moves: "تعادل تلقائي: قاعدة الخمس والسبعين نقلة",
    threefold_repetition: "تعادل بمطالبة التكرار الثلاثي",
    fifty_moves: "تعادل بمطالبة قاعدة الخمسين نقلة",
    draw_claimed_by_engine: "طالب المحرك بالتعادل وفق قواعد المباراة"
  };
  return labels[status] || "انتهت المباراة";
}

function renderGameResultOverlay() {
  const overlay = $("game-result-overlay");
  if (!overlay) return;

  const status = state.gameStatusReady ? state.gameStatus : null;
  if (!status) {
    overlay.hidden = true;
    overlay.className = "game-result-overlay";
    overlay.removeAttribute("data-status");
    return;
  }

  const drawStatuses = new Set([
    "stalemate", "dead_position", "fivefold_repetition", "seventyfive_moves",
    "threefold_repetition", "threefold_claim", "fifty_moves", "fifty_moves_claim",
    "draw_claimed_by_engine"
  ]);
  const checkmate = status === "checkmate";
  if (!checkmate && !drawStatuses.has(status)) {
    overlay.hidden = true;
    overlay.className = "game-result-overlay";
    overlay.removeAttribute("data-status");
    return;
  }

  let title = "تعادل";
  let detail = "انتهت المباراة";
  if (checkmate) {
    const loser = sideToMove();
    const winner = loser === "الأبيض" ? "الأسود" : "الأبيض";
    title = "كش مات";
    detail = "الفائز: " + winner;
  } else if (status === "stalemate") {
    detail = "جمود — لا توجد نقلة قانونية";
  } else if (status === "dead_position") {
    detail = "تعادل تلقائي — وضعية ميتة";
  } else if (status === "fivefold_repetition") {
    detail = "تعادل تلقائي — التكرار الخماسي";
  } else if (status === "seventyfive_moves") {
    detail = "تعادل تلقائي — قاعدة 75 نقلة";
  } else if (status === "draw_claimed_by_engine") {
    detail = "تعادل بمطالبة المحرك";
  } else if (status === "threefold_repetition" || status === "threefold_claim") {
    detail = "تعادل بمطالبة التكرار الثلاثي";
  } else if (status === "fifty_moves" || status === "fifty_moves_claim") {
    detail = "تعادل بمطالبة قاعدة الخمسين نقلة";
  }

  overlay.className = "game-result-overlay " + (checkmate ? "checkmate" : "draw");
  overlay.dataset.status = status;
  overlay.querySelector(".game-result-mark").textContent = checkmate ? "×" : "✓";
  overlay.querySelector(".game-result-title").textContent = title;
  overlay.querySelector(".game-result-detail").textContent = detail;
  overlay.hidden = false;
}

function renderClaimOptions(options) {
  const picker = $("claim-option");
  const button = $("claim-draw");
  if (!picker || !button) return;
  picker.textContent = "";
  const labels = {
    threefold_repetition: "التكرار الثلاثي",
    fifty_moves: "قاعدة الخمسين نقلة"
  };
  for (const option of options || []) {
    const value = option.claim + "|" + (option.move || "");
    const label = labels[option.claim] +
      (option.move ? " بعد إعلان " + option.move : " — متاحة الآن");
    const element = document.createElement("option");
    element.value = value;
    element.textContent = label;
    picker.appendChild(element);
  }
  picker.hidden = !picker.options.length;
  button.hidden = !picker.options.length;
  if (!picker.options.length) button.disabled = true;
  else button.disabled = false;
}

async function refreshGameStatus() {
  if (
    state.playHistoryUnavailable ||
    !Array.isArray(state.history)
  ) return false;

  // Keep an already verified session playable during a redundant refresh.
  // Initial or reset sessions remain locked because readiness starts false.
  updateBestMoveButton();
  updateUndoButton();
  const request = ++state.statusRequestId;
  const fen = state.fen;
  const history = state.history.slice();
  const startFen = state.gameStartFen;
  const savedClaim = state.gameClaim;
  const savedStatus = state.gameStatus;

  try {
    const result = await postJson("/api/status", {
      fen, history, startFen,
      clientId: CLIENT_ID,
      gameContext: true,
      gameStatus: savedStatus,
      gameClaim: savedClaim
    });
    const historyStillMatches = Array.isArray(state.history) &&
      state.history.length === history.length &&
      history.every((move, index) => state.history[index] === move);
    if (
      request !== state.statusRequestId ||
      state.playHistoryUnavailable ||
      !Array.isArray(state.history) ||
      state.fen !== fen ||
      state.gameStartFen !== startFen ||
      !historyStillMatches
    ) return false;

    if (savedClaim) {
      const verifiedClaim = result.gameClaim;
      const sameClaim = verifiedClaim &&
        verifiedClaim.claim === savedClaim.claim &&
        (verifiedClaim.move || null) === (savedClaim.move || null);
      if (!sameClaim || !result.status ||
          (savedStatus !== null && result.status !== savedStatus)) {
        lockUntrustedSavedPlay(
          "المطالبة المحفوظة لا تطابق سجل المباراة الذي تحقّق منه الخادم؛ احتُفظ بالوضعية للدراسة فقط."
        );
        return false;
      }
      state.gameStatus = result.status;
      state.gameClaim = verifiedClaim;
      state.claimOptions = [];
    } else if (savedStatus !== null) {
      if (result.status !== savedStatus) {
        lockUntrustedSavedPlay(
          "نتيجة المباراة المحفوظة لا تطابق النتيجة التي أعاد الخادم حسابها؛ احتُفظ بالوضعية للدراسة فقط."
        );
        return false;
      }
      state.gameStatus = result.status;
      state.gameClaim = result.gameClaim || null;
      state.claimOptions = [];
    } else {
      state.gameStatus = result.status || null;
      state.gameClaim = result.gameClaim || null;
      state.claimOptions = result.claimOptions || [];
    }

    state.gameStatusReady = true;
    if (state.gameStatus) {
      if (state.bestMoveBusy || state.analysisBusy || state.activeRequestId !== null) {
        cancelActiveRequest();
      }
      clearBestMove("انتهت المباراة؛ لا توجد نقلة تالية للتحليل.");
      setPieceAnalysisInactive("انتهت المباراة؛ تحليل نقلات القطعة المحددة غير نشط.");
    } else if (state.mode === "play") {
      setPieceAnalysisInactive("تحليل نقلات القطعة المحددة غير نشط أثناء اللعب.");
    }

    renderClaimOptions(state.claimOptions);
    const hadRestoreNotice = Boolean(state.restoreNotice);
    if (hadRestoreNotice) state.restoreNotice = null;
    if (state.gameStatus) {
      $("status").textContent = terminalStatusText(state.gameStatus);
    } else if (state.claimOptions.length) {
      $("status").textContent = "تتوفر مطالبة قانونية بالتعادل؛ يمكنك المطالبة أو متابعة اللعب";
    } else if (hadRestoreNotice) {
      $("status").textContent = "تم التحقق من سجل المباراة؛ يمكنك متابعة اللعب.";
    }

    renderBoard();
    persistGameState();
    updateBestMoveButton();
    updateUndoButton();
    if (state.gameStatus === null && state.playAnalysisEnabled) scheduleEnabledAnalyses();
    return true;
  } catch (error) {
    if (request === state.statusRequestId && !error.stale) {
      const message = String(error.message || "");
      // A rejected status verification is authoritative evidence that this
      // saved play record cannot be resumed. Preserve it for study instead
      // of leaving the client indefinitely in an unverified play state.
      const rejectedSavedState = error.status === 400 || error.sessionInvalid;
      const historyMismatch =
        rejectedSavedState ||
        message.includes("FEN does not match the supplied game move history") ||
        message.includes("Illegal move in history") ||
        message.includes("Illegal UCI move") ||
        message.includes("Invalid UCI move") ||
        message.includes("history must be") ||
        message.includes("startFen") ||
        message.includes("Invalid FEN") ||
        message.includes("Saved draw claim") ||
        message.includes("Saved game status") ||
        message.includes("لا يمكن استعادة مطالبة") ||
        message.includes("المباراة منتهية") ||
        message.includes("الوضعية أو سجل النقلات تغيّر") ||
        error.sessionInvalid;
      if (historyMismatch) {
        lockUntrustedSavedPlay(
          "الوضعية أو سجل المباراة أو مطالبة التعادل المحفوظة لا تطابق ما تحقّق منه الخادم؛ احتُفظ بالبيانات للدراسة والاسترداد ومنعنا متابعة مباراة غير موثوقة."
        );
      } else {
        state.gameStatusReady = false;
        updateBestMoveButton();
        updateUndoButton();
        $("status").textContent =
          "تعذر التحقق من حالة المباراة؛ أوقفنا اللعب والتحليل حتى يستجيب الخادم بصورة موثوقة. " + message;
      }
    }
    return false;
  }
}

async function claimDraw() {
  const picker = $("claim-option");
  if (
    !picker ||
    !picker.value ||
    state.mode !== "play" ||
    (state.busy && !state.analysisBusy && !state.bestMoveBusy) ||
    state.undoBusy ||
    state.gameStatus !== null ||
    !state.gameStatusReady ||
    state.playHistoryUnavailable ||
    !Array.isArray(state.history)
  ) return;

  if (state.analysisBusy || state.bestMoveBusy) cancelActiveRequest();
  const [claim, move] = picker.value.split("|");
  const request = ++state.statusRequestId;
  const fenAtStart = state.fen;
  const historyAtStart = state.history.slice();
  const startFenAtStart = state.gameStartFen;
  const isCurrentClaim = () => {
    return request === state.statusRequestId &&
      state.mode === "play" &&
      state.fen === fenAtStart &&
      state.gameStartFen === startFenAtStart &&
      Array.isArray(state.history) &&
      state.history.length === historyAtStart.length &&
      historyAtStart.every((ply, index) => state.history[index] === ply);
  };

  try {
    const result = await postJson("/api/claim", {
      fen: fenAtStart,
      history: historyAtStart,
      startFen: startFenAtStart,
      clientId: CLIENT_ID,
      gameContext: true,
      gameStatus: state.gameStatus,
      gameClaim: state.gameClaim,
      claim,
      move: move || null
    });
    if (!isCurrentClaim()) return;
    state.gameStatus = result.status;
    state.gameStatusReady = true;
    state.gameStartFen = result.startFen || startFenAtStart;
    state.gameClaim = {claim: result.claim || claim, move: result.announcedMove || (move || null)};
    state.claimOptions = [];
    renderClaimOptions([]);
    setPieceAnalysisInactive("انتهت المباراة؛ تحليل نقلات القطعة المحددة غير نشط.");
    clearBestMove();
    $("status").textContent = result.message || terminalStatusText(result.status);
    renderBoard();
  } catch (error) {
    if (isCurrentClaim() && !error.stale) $("status").textContent = error.message;
  }
}

function setMode(mode) {
  if (mode !== "teach" && mode !== "play") return;
  if (mode === "play" && (state.playHistoryUnavailable || !Array.isArray(state.history))) {
    $("status").textContent = state.restoreNotice ||
      "لا يمكن متابعة المباراة لأن سجل النقلات الموثوق غير متوفر؛ ابدأ مباراة جديدة.";
    return;
  }
  cancelActiveRequest();
  if (promotionDialog && promotionDialog.open) promotionDialog.close();
  state.mode = mode;
  if (Array.isArray(state.history) && !state.playHistoryUnavailable) {
    state.gameStatusReady = false;
  }
  if (mode === "teach") state.studyAnalysisEnabled = true;
  state.selected = null;
  state.moves = [];
  state.legalMoves = [];
  state.selectedMove = null;
  state.arrowsVisible = true;
  clearAnalysis(isPieceAnalysisEnabled()
    ? "اختر قطعة من صاحب الدور لبدء التحليل"
    : "التحليل متوقف؛ يمكنك متابعة اللعب بصورة طبيعية.");
  clearBestMove();
  applySavedGameUi();
  state.claimOptions = [];
  $("status").textContent = mode === "teach"
    ? "شغّل تحليل دراسة الوضعية لعرض تحليل القطع؛ اللعب لا يتوقف."
    : "اللعب مستمر دائمًا؛ شغّل التحليل عند الحاجة.";
  renderClaimOptions([]);
  updateArrowToggle();
  updateBestMoveButton();
  renderBoard();
  persistGameState();
  if (Array.isArray(state.history) && !state.playHistoryUnavailable) {
    refreshGameStatus();
  }
}

function toggleAnalysis(kind) {
  if (kind !== "study" && kind !== "play") return;
  if (kind === "study") state.studyAnalysisEnabled = !state.studyAnalysisEnabled;
  else state.playAnalysisEnabled = !state.playAnalysisEnabled;

  // Invalidate pending queue work, but stop only the search owned by the
  // switch being disabled. The other search can finish and keep its result.
  state.analysisScheduleId += 1;
  if (kind === "study" && !state.studyAnalysisEnabled) {
    cancelActiveRequest("study", true);
    // A disabled automatic search must not be treated as completed when the
    // user turns the switch back on at the same position and depth.
    state.studyAnalysisKey = null;
    setPieceAnalysisInactive("دراسة القطعة متوقفة؛ يمكنك متابعة اللعب وتحليل الموقف كاملًا.");
  } else if (kind === "play" && !state.playAnalysisEnabled) {
    cancelActiveRequest("play", true);
    // A disabled automatic search must not be treated as a completed run when
    // the user turns the switch back on at the same position and depth.
    state.playAnalysisKey = null;
  }

  applySavedGameUi();
  if (state.studyAnalysisEnabled || state.playAnalysisEnabled) {
    scheduleEnabledAnalyses();
  } else if (kind === "study") {
    $("analysis-depth").textContent = "دراسة القطعة متوقفة";
  }
  updateArrowToggle();
  renderBoard();
  persistGameState();
}
async function resetBoard() {
  cancelActiveRequest();
  const resetRequestId = state.requestId;
  state.mode = "play";
  if (promotionDialog && promotionDialog.open) promotionDialog.close();
  state.fen = START_FEN;
  state.gameStartFen = START_FEN;
  state.lastMove = null;
  state.history = [];
  state.gameStatus = null;
  state.gameStatusReady = false;
  state.gameClaim = null;
  state.playHistoryUnavailable = false;
  state.restoreNotice = null;
  state.claimOptions = [];
  state.selected = null;
  state.moves = [];
  state.legalMoves = [];
  state.selectedMove = null;
  state.arrowsVisible = true;
  if (state.mode === "teach") {
    clearAnalysis("اختر قطعة من الرقعة لبدء التحليل");
  } else if (state.mode === "play") {
    setPieceAnalysisInactive("تحليل نقلات القطعة المحددة غير نشط أثناء اللعب.");
  } else {
    setPieceAnalysisInactive("الوضع متوقف. شغّل أحد الوضعين من زر التحكم الخاص به.");
  }
  clearBestMove();
  $("status").textContent = state.mode === "teach"
    ? "اختر قطعة من صاحب الدور لعرض نقلاتها القانونية وتحليلها"
    : state.mode === "play"
      ? "مباراة جديدة؛ يمكنك تحليل أفضل نقلة قبل اللعب أو أثناءه"
      : "الوضع متوقف؛ اختر أحد زري التحكم لتفعيله.";
  updateArrowToggle();
  renderClaimOptions([]);
  renderBoard();
  persistGameState();
  if (state.mode === "play") {
    $("status").textContent = "يجري بدء مباراة جديدة والتحقق من حالة اللعب...";
    updateBestMoveButton();
    updateUndoButton();
    try {
      const result = await postJson("/api/new-game", {
        clientId: CLIENT_ID,
        gameContext: true,
        startFen: START_FEN
      });
      if (resetRequestId !== state.requestId || state.mode !== "play") return false;
      state.fen = result.fen;
      state.gameStartFen = result.startFen;
      state.history = result.history;
      state.gameStatus = result.status || null;
      state.gameStatusReady = true;
      state.gameClaim = result.gameClaim || null;
      state.claimOptions = result.claimOptions || [];
      renderClaimOptions(state.claimOptions);
      renderBoard();
      persistGameState();
      $("status").textContent = "مباراة جديدة؛ يمكنك تحليل أفضل نقلة قبل اللعب أو أثناءه.";
      updateBestMoveButton();
      updateUndoButton();
      if (state.playAnalysisEnabled) scheduleEnabledAnalyses();
      return true;
    } catch (error) {
      if (resetRequestId === state.requestId) {
        state.gameStatusReady = false;
        $("status").textContent = "تعذر بدء المباراة على الخادم؛ أوقفنا اللعب والتحليل: " + error.message;
        updateBestMoveButton();
        updateUndoButton();
      }
      return false;
    }
  }
  return true;
}

$("mode-teach").addEventListener("click", () => toggleAnalysis("study"));
$("mode-play").addEventListener("click", () => toggleAnalysis("play"));
$("toggle-arrows").addEventListener("click", () => {
  state.arrowsVisible = !state.arrowsVisible;
  updateArrowToggle();
});
$("reset-board").addEventListener("click", resetBoard);
$("undo-move").addEventListener("click", undoLastTurn);
$("opponent-level").addEventListener("change", () => {
  const picker = $("opponent-level");
  const value = Number(picker.value);
  if (state.busy || !Number.isInteger(value) || value < 1 || value > 5) {
    picker.value = String(state.opponentLevel);
    return;
  }
  state.opponentLevel = value;
  persistGameState();
});
$("claim-draw").addEventListener("click", claimDraw);
$("best-move-button").addEventListener("click", () => {
  // Manual full-position search is independent of both switches.
  state.analysisScheduleId += 1;
  analyzeBestMove({source: "manual"});
});
$("depth").addEventListener("change", () => {
  cancelActiveRequest();
  clearAnalysis("تغيّر عمق البحث؛ أعد تحليل القطعة.");
  if (state.bestMoveResult) clearBestMove("تغيّر عمق البحث؛ أعد تحليل الوضعية.");
  if (state.studyAnalysisEnabled || state.playAnalysisEnabled) scheduleEnabledAnalyses();
});


if (new URLSearchParams(window.location.search).get("test") === "1") {
  window.__PYCHESS_TEST__ = Object.freeze({
    setPosition(fen, mode = "teach") {
      // Prime a self-contained test position before setMode(). The play-mode
      // guard requires a verified history array, even when this is a fresh
      // synthetic test position with no prior plies.
      state.fen = fen;
      state.gameStartFen = fen;
      state.history = mode === "play" ? [] : null;
      CLIENT_ID = createClientToken();
      try { localStorage.setItem("pychess.client-id.v1", CLIENT_ID); } catch (_) {}
      state.gameStatus = null;
      state.gameStatusReady = false;
      state.gameClaim = null;
      state.playHistoryUnavailable = false;
      state.restoreNotice = null;
      state.claimOptions = [];
      state.lastMove = null;
      setMode(mode);
    },
    setGameHistory(fen, history, mode = "play", startFen = START_FEN) {
      // Seed the requested history before setMode() applies the same play
      // eligibility guard used by the real UI.
      state.fen = fen;
      state.gameStartFen = startFen;
      state.history = history.slice();
      CLIENT_ID = createClientToken();
      try { localStorage.setItem("pychess.client-id.v1", CLIENT_ID); } catch (_) {}
      state.gameStatus = null;
      state.gameStatusReady = false;
      state.gameClaim = null;
      state.playHistoryUnavailable = false;
      state.restoreNotice = null;
      state.claimOptions = [];
      setMode(mode);
    },
    renderMoves(fen, from, moves) {
      setMode("teach");
      clearBestMove();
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
    selectPieceForResponseRace(square) {
      // Test-only escape hatch: bypass the production analysis queue so a
      // deliberately delayed A response can arrive after a newer B request.
      // Engine searches remain serialized by EngineBridge in production.
      if (!state.studyAnalysisEnabled) {
        throw new Error("Response-race helper requires enabled piece analysis");
      }
      if (!isOwnPiece(fenPieces(state.fen)[squareIndex(square)])) {
        throw new Error("Response-race helper requires a piece belonging to the side to move");
      }
      state.selected = square;
      state.legalMoves = [];
      renderBoard();
      return analyzeSelected();
    },
    refreshStatus() { return refreshGameStatus(); },
    analyzeBestMove(options = {}) { return analyzeBestMove(options); },
    undoLastTurn() { return undoLastTurn(); },
    snapshot() {
      return {
        fen: state.fen,
        mode: state.mode,
        studyAnalysisEnabled: state.studyAnalysisEnabled,
        playAnalysisEnabled: state.playAnalysisEnabled,
        opponentLevel: state.opponentLevel,
        selected: state.selected,
        moves: state.moves.map(move => ({uci: move.uci, scoreText: move.scoreText, color: move.color})),
        legalMoves: state.legalMoves.map(move => move.uci),
        arrowsVisible: state.arrowsVisible,
        activeRequestId: state.activeRequestId,
        activeAnalysisKind: state.activeAnalysisKind,
        requestId: state.requestId,
        selectedMove: state.selectedMove,
        busy: state.busy,
        analysisBusy: state.analysisBusy,
        undoBusy: state.undoBusy,
        lastMove: state.lastMove,
        history: state.history,
        startFen: state.gameStartFen,
        gameStatus: state.gameStatus,
        gameStatusReady: state.gameStatusReady,
        gameClaim: state.gameClaim,
        playHistoryUnavailable: state.playHistoryUnavailable,
        restoreNotice: state.restoreNotice,
        claimOptions: state.claimOptions.map(option => ({claim: option.claim, move: option.move})),
        bestMoveResult: state.bestMoveResult ? {
          uci: state.bestMoveResult.uci,
          from: state.bestMoveResult.from,
          to: state.bestMoveResult.to,
          scoreText: state.bestMoveResult.scoreText,
          requestedDepth: state.bestMoveResult.requestedDepth,
          depth: state.bestMoveResult.depth,
          pv: state.bestMoveResult.pv,
          promotion: state.bestMoveResult.promotion,
          comparison: state.bestMoveResult.comparison
        } : null
      };
    }
  });
}

restoreGameState();
applySavedGameUi();
renderBoard();
updateArrowToggle();
updateBestMoveButton();
if (
  state.mode === "play" &&
  !state.playHistoryUnavailable &&
  Array.isArray(state.history)
) refreshGameStatus();
if (state.playAnalysisEnabled) scheduleEnabledAnalyses();
authenticatedFetch("/api/health").then(response => response.json()).then(data => {
  if (!data.ok) $("status").textContent = "تعذر الوصول إلى محرك PyChess";
}).catch(() => {
  $("status").textContent = "تعذر الوصول إلى خادم PyChess المحلي";
});
