"use strict";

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
  bestMoveBusy: false,
  bestMoveResult: null,
  lastMove: null,
  history: [],
  gameStartFen: START_FEN,
  gameStatus: null,
  gameClaim: null,
  playHistoryUnavailable: false,
  restoredFromRecovery: false,
  gameVerified: false,
  storageNotice: null,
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
const RECOVERY_STORAGE_KEY = "pychess.game.recovery.v1";
const CORRUPT_STORAGE_KEY = "pychess.game.corrupt.v1";
const RECOVERY_CORRUPT_STORAGE_KEY = "pychess.game.recovery.corrupt.v1";
const MAX_GAME_HISTORY_PLY = 2048;
const UCI_MOVE_PATTERN = /^[a-h][1-8][a-h][1-8][qrbn]?$/;
const VALID_GAME_STATUSES = new Set([
  "checkmate", "stalemate", "dead_position", "fivefold_repetition",
  "seventyfive_moves", "threefold_repetition", "fifty_moves",
  "draw_claimed_by_engine", "threefold_claim", "fifty_moves_claim"
]);
let lastVerifiedGameJSON = null;
let restoreSource = "none";
let restoreRawJSON = null;
let activeStorageWritable = true;
let recoveryStorageWritable = true;
let savedGameNeedsValidation = false;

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
  $("mode-teach").classList.toggle("active", state.mode === "teach");
  $("mode-play").classList.toggle("active", state.mode === "play");
  $("mode-teach").setAttribute("aria-pressed", String(state.mode === "teach"));
  $("mode-play").setAttribute("aria-pressed", String(state.mode === "play"));
  $("board-title").textContent = state.mode === "teach" ? "الوضع التعليمي" : "اللعب ضد المحرك";
  $("play-help").hidden = state.mode !== "play";
}

function isDisplayableFen(fen) {
  if (typeof fen !== "string" || !fen || fen.length > 160) return false;
  const fields = fen.trim().split(/\s+/);
  if (fields.length !== 6 || !/^[wb]$/.test(fields[1])) return false;
  const ranks = fields[0].split("/");
  if (ranks.length !== 8) return false;
  for (const rank of ranks) {
    let squares = 0;
    for (const token of rank) {
      if (/[1-8]/.test(token)) squares += Number(token);
      else if (/[prnbqkPRNBQK]/.test(token)) squares += 1;
      else return false;
    }
    if (squares !== 8) return false;
  }
  if (!/^(?:-|K?Q?k?q?)$/.test(fields[2])) return false;
  if (!(fields[3] === "-" || /^[a-h][36]$/.test(fields[3]))) return false;
  if (!/^\d+$/.test(fields[4]) || !/^[1-9]\d*$/.test(fields[5])) return false;
  return true;
}

function readStorageItem(key) {
  try {
    return {ok: true, value: localStorage.getItem(key), error: null};
  } catch (error) {
    return {ok: false, value: null, error};
  }
}

function writeStorageItem(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (error) {
    return {ok: false, error, stage: "write"};
  }
  const readBack = readStorageItem(key);
  if (!readBack.ok) return {ok: false, error: readBack.error, stage: "read-back"};
  if (readBack.value !== value) {
    return {ok: false, error: new Error("Storage read-back did not match the written value"), stage: "read-back-mismatch"};
  }
  return {ok: true, error: null};
}

function inspectSavedGameRecord(record) {
  if (!record || typeof record !== "object" || Array.isArray(record)) {
    return {displayable: false, structurallyValid: false, error: "saved game must be an object"};
  }
  const fenValid = isDisplayableFen(record.fen);
  const modeValid = record.mode === "teach" || record.mode === "play";
  const hasHistory = Object.prototype.hasOwnProperty.call(record, "history");
  const history = hasHistory ? record.history : null;
  const historyValid = history === null || (
    Array.isArray(history) &&
    history.length <= MAX_GAME_HISTORY_PLY &&
    history.every(move => typeof move === "string" && UCI_MOVE_PATTERN.test(move))
  );
  const savedStartFen = record.startFen === undefined
    ? (history === null ? record.fen : START_FEN)
    : record.startFen;
  const startFenValid = isDisplayableFen(savedStartFen);
  const rawClaim = record.gameClaim === undefined ? null : record.gameClaim;
  const normalizedClaim = normalizeSavedClaim(rawClaim);
  const claimValid = rawClaim === null || (
    normalizedClaim !== null &&
    (normalizedClaim.move === null || UCI_MOVE_PATTERN.test(normalizedClaim.move))
  );
  const status = record.gameStatus === undefined ? null : record.gameStatus;
  const statusValid = status === null || (
    typeof status === "string" && VALID_GAME_STATUSES.has(status)
  );
  const lastMove = record.lastMove === undefined ? null : record.lastMove;
  const lastMoveValid = lastMove === null || (
    lastMove && typeof lastMove === "object" &&
    /^[a-h][1-8]$/.test(lastMove.from || "") &&
    /^[a-h][1-8]$/.test(lastMove.to || "")
  );
  const unavailableValid = record.playHistoryUnavailable === undefined ||
    typeof record.playHistoryUnavailable === "boolean";
  const recoveredValid = record.restoredFromRecovery === undefined ||
    typeof record.restoredFromRecovery === "boolean";
  const noticeValid = record.restoreNotice === undefined ||
    record.restoreNotice === null ||
    (typeof record.restoreNotice === "string" && record.restoreNotice.length <= 1200);
  const structurallyValid = fenValid && modeValid && historyValid &&
    startFenValid && claimValid && statusValid && lastMoveValid &&
    unavailableValid && recoveredValid && noticeValid;
  return {
    displayable: fenValid,
    structurallyValid,
    history,
    historyValid,
    startFen: savedStartFen,
    startFenValid,
    modeValid,
    claimValid,
    statusValid,
    lastMoveValid,
    normalizedClaim,
    error: structurallyValid ? null : "saved game fields failed structural validation"
  };
}

function preserveCorruptRecord(key, raw) {
  if (typeof raw !== "string" || raw.length > 32 * 1024) {
    return {ok: false, error: new Error("Corrupt record exceeds the bounded recovery archive limit; original key was left untouched")};
  }
  const archiveKey = key === RECOVERY_STORAGE_KEY
    ? RECOVERY_CORRUPT_STORAGE_KEY
    : CORRUPT_STORAGE_KEY;
  const existing = readStorageItem(archiveKey);
  if (!existing.ok) return {ok: false, error: existing.error};
  if (existing.value === raw) return {ok: true};
  if (existing.value !== null) {
    return {ok: false, error: new Error("The bounded corruption archive already contains another record")};
  }
  return writeStorageItem(archiveKey, raw);
}

function snapshotGameState() {
  return {
    fen: state.fen,
    mode: state.mode,
    lastMove: state.lastMove ? {from: state.lastMove.from, to: state.lastMove.to} : null,
    history: Array.isArray(state.history) ? state.history.slice() : state.history,
    startFen: state.gameStartFen,
    gameStatus: state.gameStatus,
    gameClaim: state.gameClaim && typeof state.gameClaim === "object"
      ? JSON.parse(JSON.stringify(state.gameClaim))
      : state.gameClaim,
    playHistoryUnavailable: Boolean(state.playHistoryUnavailable),
    restoredFromRecovery: Boolean(state.restoredFromRecovery),
    restoreNotice: state.restoreNotice
  };
}

function persistenceFailure(stage, error) {
  return {ok: false, stage, error: error || new Error("Storage operation failed")};
}

function persistGameState() {
  if (!state.gameVerified) {
    return persistenceFailure("verification", new Error("The current game has not been verified by the server"));
  }
  if (!activeStorageWritable) {
    return persistenceFailure("preserve-active", new Error("The original active record could not be safely preserved"));
  }
  if (!recoveryStorageWritable) {
    return persistenceFailure("preserve-recovery", new Error("The recovery record could not be safely read or preserved"));
  }

  let snapshot;
  let serialized;
  try {
    snapshot = snapshotGameState();
    const inspection = inspectSavedGameRecord(snapshot);
    if (!inspection.structurallyValid) {
      return persistenceFailure("validate", new Error(inspection.error || "Invalid game snapshot"));
    }
    serialized = JSON.stringify(snapshot);
    if (typeof serialized !== "string" || new TextEncoder().encode(serialized).byteLength > 32 * 1024) {
      return persistenceFailure("serialize", new Error("The saved game exceeds the 32 KiB storage safety limit"));
    }
  } catch (error) {
    return persistenceFailure("serialize", error);
  }

  // Read the active slot before deciding whether this is a no-op verification
  // or a real state transition. A read exception is never treated as absence.
  const activeRead = readStorageItem(GAME_STORAGE_KEY);
  if (!activeRead.ok) return persistenceFailure("read-active", activeRead.error);

  const recoveryRead = readStorageItem(RECOVERY_STORAGE_KEY);
  if (!recoveryRead.ok) return persistenceFailure("read-recovery", recoveryRead.error);

  // Revalidating an unchanged active game must not rotate the recovery slot:
  // it remains the previous verified snapshot until a different state is
  // about to replace the active slot.
  if (activeRead.value === serialized) {
    if (recoveryRead.value === null) {
      const seedWrite = writeStorageItem(RECOVERY_STORAGE_KEY, serialized);
      if (!seedWrite.ok) {
        return persistenceFailure("write-recovery-" + (seedWrite.stage || "failed"), seedWrite.error);
      }
    } else {
      let existingRecovery = null;
      try { existingRecovery = JSON.parse(recoveryRead.value); }
      catch (_) { existingRecovery = null; }
      if (!inspectSavedGameRecord(existingRecovery).structurallyValid) {
        const archived = preserveCorruptRecord(RECOVERY_STORAGE_KEY, recoveryRead.value);
        if (!archived.ok) {
          recoveryStorageWritable = false;
          return persistenceFailure("preserve-recovery", archived.error);
        }
        const seedWrite = writeStorageItem(RECOVERY_STORAGE_KEY, serialized);
        if (!seedWrite.ok) {
          return persistenceFailure("write-recovery-" + (seedWrite.stage || "failed"), seedWrite.error);
        }
      }
    }

    lastVerifiedGameJSON = serialized;
    restoreSource = "active";
    restoreRawJSON = serialized;
    savedGameNeedsValidation = false;
    state.storageNotice = null;
    return {ok: true, stage: "already-committed", error: null};
  }

  // A changed game may only rotate recovery from a snapshot which already
  // passed server verification. On a first save (no active slot), seed both
  // slots from the newly verified snapshot. Never promote arbitrary raw active
  // bytes into the recovery slot.
  let recoveryJSON = lastVerifiedGameJSON;
  if (!recoveryJSON && activeRead.value === null) {
    recoveryJSON = serialized;
  }
  if (!recoveryJSON && restoreSource === "active" && restoreRawJSON !== null) {
    recoveryJSON = restoreRawJSON;
  }
  if (!recoveryJSON && restoreSource === "recovery" && restoreRawJSON !== null) {
    recoveryJSON = restoreRawJSON;
  }
  if (!recoveryJSON) {
    return persistenceFailure(
      "previous-active-unverified",
      new Error("The previous active record has not been verified and cannot be promoted to recovery")
    );
  }

  let parsedRecovery;
  try { parsedRecovery = JSON.parse(recoveryJSON); }
  catch (error) { return persistenceFailure("validate-recovery", error); }
  if (!inspectSavedGameRecord(parsedRecovery).structurallyValid) {
    return persistenceFailure("validate-recovery", new Error("The previous verified snapshot failed structural validation"));
  }

  if (recoveryRead.value !== recoveryJSON) {
    if (recoveryRead.value !== null) {
      let existingRecovery = null;
      try { existingRecovery = JSON.parse(recoveryRead.value); }
      catch (_) { existingRecovery = null; }
      if (!inspectSavedGameRecord(existingRecovery).structurallyValid) {
        const archived = preserveCorruptRecord(RECOVERY_STORAGE_KEY, recoveryRead.value);
        if (!archived.ok) {
          recoveryStorageWritable = false;
          return persistenceFailure("preserve-recovery", archived.error);
        }
      }
    }
    const recoveryWrite = writeStorageItem(RECOVERY_STORAGE_KEY, recoveryJSON);
    if (!recoveryWrite.ok) {
      return persistenceFailure("write-recovery-" + (recoveryWrite.stage || "failed"), recoveryWrite.error);
    }
  }

  // If another tab/process changed the active slot after this page loaded,
  // preserve those exact raw bytes before replacing them. Never assume a raw
  // mismatch is simply an older copy of the current in-memory game.
  if (activeRead.value !== null &&
      activeRead.value !== restoreRawJSON &&
      activeRead.value !== lastVerifiedGameJSON) {
    const archived = preserveCorruptRecord(GAME_STORAGE_KEY, activeRead.value);
    if (!archived.ok) {
      activeStorageWritable = false;
      return persistenceFailure("preserve-active", archived.error);
    }
  }

  const activeWrite = writeStorageItem(GAME_STORAGE_KEY, serialized);
  if (!activeWrite.ok) {
    return persistenceFailure("write-active-" + (activeWrite.stage || "failed"), activeWrite.error);
  }
  let activeRecord = null;
  try { activeRecord = JSON.parse(serialized); }
  catch (error) { return persistenceFailure("validate-active", error); }
  if (!inspectSavedGameRecord(activeRecord).structurallyValid) {
    return persistenceFailure("validate-active", new Error("The active record failed validation"));
  }

  lastVerifiedGameJSON = serialized;
  restoreSource = "active";
  restoreRawJSON = serialized;
  savedGameNeedsValidation = false;
  state.storageNotice = null;
  return {ok: true, stage: "committed", error: null};
}

function reportPersistenceResult(result) {
  if (result && result.ok) {
    state.storageNotice = null;
    return;
  }
  if (!result || result.stage === "verification") return;
  const cause = result.error && (result.error.message || result.error.name)
    ? (result.error.message || result.error.name)
    : "خطأ تخزين غير محدد";
  state.storageNotice = "تعذر تأكيد حفظ المباراة محليًا (" + result.stage + "). بقيت المباراة في الذاكرة ولم نستبدل نسخة الاسترداد السليمة. السبب: " + cause;
  const status = $("status");
  if (status) status.textContent = state.storageNotice;
}

function lockUntrustedSavedPlay(message) {
  // Preserve the exact active record first. If its semantic validation fails,
  // offer the independently stored previous verified snapshot and revalidate
  // that snapshot before allowing play.
  const failedSource = restoreSource;
  const failedRaw = restoreRawJSON;
  state.gameVerified = false;
  state.playHistoryUnavailable = true;
  state.mode = "teach";
  state.claimOptions = [];
  state.restoreNotice = message;
  savedGameNeedsValidation = false;

  if (failedRaw !== null && (failedSource === "active" || failedSource === "recovery")) {
    const failedKey = failedSource === "recovery" ? RECOVERY_STORAGE_KEY : GAME_STORAGE_KEY;
    const archived = preserveCorruptRecord(failedKey, failedRaw);
    if (!archived.ok) {
      if (failedKey === GAME_STORAGE_KEY) activeStorageWritable = false;
      else recoveryStorageWritable = false;
    }
  }

  if (failedSource === "active") {
    const recoveryRead = readStorageItem(RECOVERY_STORAGE_KEY);
    if (!recoveryRead.ok) {
      recoveryStorageWritable = false;
    } else if (recoveryRead.value !== null) {
      let recoveryRecord = null;
      try { recoveryRecord = JSON.parse(recoveryRead.value); }
      catch (_) {
        const archived = preserveCorruptRecord(RECOVERY_STORAGE_KEY, recoveryRead.value);
        if (!archived.ok) recoveryStorageWritable = false;
      }
      if (recoveryRecord && inspectSavedGameRecord(recoveryRecord).structurallyValid) {
        const recoveryWarning =
          "تعذر اعتماد المباراة النشطة: " + message +
          " استُعيدت نسخة الاسترداد السابقة؛ لم تُحذف النسخة النشطة، ويجري التحقق من النسخة السابقة قبل السماح باللعب.";
        if (loadV2Record(recoveryRecord, recoveryRead.value, "recovery", recoveryWarning)) {
          savedGameNeedsValidation = true;
          state.gameVerified = false;
          state.playHistoryUnavailable = state.playHistoryUnavailable || !Array.isArray(state.history);
          $("status").textContent = recoveryWarning;
          renderBoard();
          Promise.resolve().then(() => refreshGameStatus());
          return;
        }
      }
    }
  }

  applySavedGameUi();
  renderBoard();
}

function loadV2Record(record, raw, source, warning) {
  const check = inspectSavedGameRecord(record);
  if (!check.displayable) return false;
  if (!check.structurallyValid && raw !== null && source !== "legacy") {
    const key = source === "recovery" ? RECOVERY_STORAGE_KEY : GAME_STORAGE_KEY;
    const archived = preserveCorruptRecord(key, raw);
    if (!archived.ok) {
      if (key === GAME_STORAGE_KEY) activeStorageWritable = false;
      else recoveryStorageWritable = false;
    }
  }

  state.fen = record.fen;
  state.mode = check.modeValid ? record.mode : "teach";
  state.gameStartFen = check.startFenValid ? check.startFen : record.fen;
  state.history = Array.isArray(check.history) ? check.history.slice() : check.history;
  state.gameClaim = check.claimValid
    ? check.normalizedClaim
    : (record.gameClaim === undefined ? null : record.gameClaim);
  state.gameStatus = typeof record.gameStatus === "string" ? record.gameStatus : null;
  state.playHistoryUnavailable = Boolean(record.playHistoryUnavailable) ||
    !check.structurallyValid || !Array.isArray(state.history);
  state.restoredFromRecovery = source === "recovery" || record.restoredFromRecovery === true;
  state.lastMove = check.lastMoveValid && record.lastMove
    ? {from: record.lastMove.from, to: record.lastMove.to}
    : (Array.isArray(state.history) && state.history.length
      ? {from: state.history[state.history.length - 1].slice(0, 2), to: state.history[state.history.length - 1].slice(2, 4)}
      : null);
  state.restoreNotice = warning ||
    (typeof record.restoreNotice === "string" ? record.restoreNotice : null);
  state.gameVerified = false;
  restoreSource = source;
  restoreRawJSON = raw;
  savedGameNeedsValidation = check.structurallyValid &&
    (Array.isArray(state.history) || state.history === null);
  if (state.playHistoryUnavailable && !state.restoreNotice) {
    state.restoreNotice = "استُعيدت الوضعية للدراسة، لكن سجل النقلات أو بيانات المباراة غير مكتملة؛ لن نسمح بمتابعة مباراة غير موثوقة.";
  }
  if (state.mode === "play" && state.playHistoryUnavailable) state.mode = "teach";
  applySavedGameUi();
  return true;
}

function restoreGameState() {
  lastVerifiedGameJSON = null;
  restoreSource = "none";
  restoreRawJSON = null;
  activeStorageWritable = true;
  recoveryStorageWritable = true;
  savedGameNeedsValidation = false;
  state.gameVerified = false;
  state.restoredFromRecovery = false;
  state.storageNotice = null;

  const activeRead = readStorageItem(GAME_STORAGE_KEY);
  let activeUnavailableNotice = null;
  let activeStudyFallback = null;
  if (!activeRead.ok) {
    activeStorageWritable = false;
    activeUnavailableNotice = "تعذر الوصول إلى سجل المباراة النشط؛ لم نحذف أو نستبدل أي بيانات.";
  } else if (activeRead.value !== null) {
    let activeRecord = null;
    let activeParsed = false;
    try {
      activeRecord = JSON.parse(activeRead.value);
      activeParsed = true;
    } catch (_) {
      const archived = preserveCorruptRecord(GAME_STORAGE_KEY, activeRead.value);
      if (!archived.ok) activeStorageWritable = false;
      activeUnavailableNotice = "تعذر تحليل سجل المباراة النشط؛ احتُفظ بالنص الأصلي وحاولنا الاسترداد من النسخة الاحتياطية.";
    }
    if (activeParsed) {
      const activeCheck = inspectSavedGameRecord(activeRecord);
      if (activeCheck.displayable && activeCheck.structurallyValid) {
        loadV2Record(activeRecord, activeRead.value, "active", null);
        return;
      }
      if (activeCheck.displayable) {
        activeStudyFallback = {record: activeRecord, raw: activeRead.value};
        const archived = preserveCorruptRecord(GAME_STORAGE_KEY, activeRead.value);
        if (!archived.ok) activeStorageWritable = false;
        activeUnavailableNotice =
          "تعذر التحقق من بعض حقول المباراة النشطة؛ احتُفظ بالبيانات الأصلية، ونفحص الآن آخر نسخة استرداد سليمة.";
      } else {
        const archived = preserveCorruptRecord(GAME_STORAGE_KEY, activeRead.value);
        if (!archived.ok) activeStorageWritable = false;
        activeUnavailableNotice = "بيانات سجل المباراة النشط JSON صالح شكليًا لكن بنية المباراة غير صالحة؛ احتُفظ بالنص الأصلي.";
      }
    }
  }

  const recoveryRead = readStorageItem(RECOVERY_STORAGE_KEY);
  if (!recoveryRead.ok) {
    recoveryStorageWritable = false;
  } else if (recoveryRead.value !== null) {
    let recoveryRecord = null;
    let recoveryParsed = false;
    try {
      recoveryRecord = JSON.parse(recoveryRead.value);
      recoveryParsed = true;
    } catch (_) {
      const archived = preserveCorruptRecord(RECOVERY_STORAGE_KEY, recoveryRead.value);
      if (!archived.ok) recoveryStorageWritable = false;
    }
    if (recoveryParsed) {
      const recoveryCheck = inspectSavedGameRecord(recoveryRecord);
      if (recoveryCheck.structurallyValid) {
        const warning = activeUnavailableNotice
          ? activeUnavailableNotice + " استُعيدت نسخة الاسترداد الأقدم؛ لن تُعتمد إلا بعد إعادة التحقق من الخادم."
          : "استُعيدت نسخة الاسترداد الأقدم؛ تعذر اعتماد السجل النشط، والنسخة المستعادة تحتاج إعادة تحقق.";
        if (loadV2Record(recoveryRecord, recoveryRead.value, "recovery", warning)) return;
      } else {
        const archived = preserveCorruptRecord(RECOVERY_STORAGE_KEY, recoveryRead.value);
        if (!archived.ok) recoveryStorageWritable = false;
      }
    }
  }

  if (activeStudyFallback) {
    loadV2Record(
      activeStudyFallback.record,
      activeStudyFallback.raw,
      "active",
      (activeUnavailableNotice || "تعذر التحقق من المباراة النشطة.") +
        " لم توجد نسخة استرداد سابقة قابلة للاعتماد؛ احتُفظ بالوضعية للدراسة فقط."
    );
    return;
  }

  const legacyRead = readStorageItem(LEGACY_GAME_STORAGE_KEY);
  if (!legacyRead.ok) {
    state.restoreNotice = (activeUnavailableNotice ? activeUnavailableNotice + " " : "") +
      "تعذر الوصول إلى سجل الإصدار القديم؛ بقيت بياناته دون تغيير.";
    return;
  }
  if (legacyRead.value === null) {
    state.restoreNotice = activeUnavailableNotice;
    return;
  }

  let legacy;
  try { legacy = JSON.parse(legacyRead.value); }
  catch (_) {
    state.restoreNotice = (activeUnavailableNotice ? activeUnavailableNotice + " " : "") +
      "تعذر تحليل سجل الإصدار القديم؛ لم نحذف بياناته.";
    return;
  }
  if (!legacy || typeof legacy !== "object" || !isDisplayableFen(legacy.fen)) {
    state.restoreNotice = (activeUnavailableNotice ? activeUnavailableNotice + " " : "") +
      "تعذر التحقق من وضعية الإصدار القديم؛ احتُفظ بالنص الأصلي.";
    return;
  }

  const hasFullHistory = Array.isArray(legacy.moves);
  const moves = hasFullHistory ? legacy.moves.slice() : null;
  const startFen = typeof legacy.startFen === "string"
    ? legacy.startFen
    : (hasFullHistory ? START_FEN : legacy.fen);
  const oldClaim = normalizeSavedClaim(legacy.claim);
  const legacyRecord = {
    fen: legacy.fen,
    mode: legacy.mode === "play" && hasFullHistory ? "play" : "teach",
    lastMove: legacy.lastMove || null,
    history: moves,
    startFen,
    gameStatus: oldClaim ? oldClaim.claim : null,
    gameClaim: oldClaim,
    playHistoryUnavailable: !hasFullHistory,
    restoreNotice: hasFullHistory
      ? "تم العثور على مباراة v1 كاملة؛ يجري التحقق منها قبل ترحيلها إلى v2، مع الاحتفاظ بنسخة v1 الأصلية."
      : "استُعيدت وضعية v1 للدراسة فقط؛ لم يتوفر سجل نقلات كامل، ولذلك لا يمكن استكمال المباراة."
  };
  const warning = activeUnavailableNotice || null;
  loadV2Record(legacyRecord, legacyRead.value, "legacy", warning || legacyRecord.restoreNotice);
}

function renderGameHistory() {
  const list = $("game-moves");
  if (!list) return;
  list.replaceChildren();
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
      (state.history[i + 1] ? "   " + state.history[i + 1] : "   …");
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
  const body = JSON.stringify(payload);
  if (new TextEncoder().encode(body).byteLength > 32 * 1024) {
    throw new Error("تجاوز الطلب حد 32 KiB؛ لم يُرسل إلى الخادم.");
  }
  const response = await fetch(url, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body,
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
  state.statusRequestId += 1;
  state.busy = false;
  $("busy").hidden = true;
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
  renderGameHistory();
  const resultPanel = $("game-result");
  if (resultPanel) {
    resultPanel.hidden = !state.gameStatus;
    resultPanel.textContent = state.gameStatus
      ? (state.gameVerified ? terminalStatusText(state.gameStatus) : "نتيجة محفوظة غير متحقق منها: " + terminalStatusText(state.gameStatus))
      : "";
  }
  const restoreNotice = state.restoreNotice;
  if (state.storageNotice) $("status").textContent = state.storageNotice;
  else if (restoreNotice && !state.gameStatus) $("status").textContent = restoreNotice;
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
  const bestMoveVisible = Boolean(state.bestMoveResult && state.mode === "teach");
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
  drawBestMoveArrow();
  if (state.mode !== "teach") {
    arrowsEl.style.display = "none";
    bestMoveLayer.innerHTML = "";
    arrowLayer.style.display = "none";
    arrowLayer.style.visibility = "hidden";
    arrowLayer.setAttribute("visibility", "hidden");
    arrowLayer.setAttribute("aria-hidden", "true");
  }
}
function updateBestMoveButton() {
  const button = $("best-move-button");
  if (!button) return;
  button.textContent = state.bestMoveBusy ? "إلغاء تحليل أفضل نقلة" : "تحليل أفضل نقلة للموقف";
  button.setAttribute("aria-pressed", String(state.bestMoveBusy));
  button.disabled = state.mode !== "teach" || (state.busy && !state.bestMoveBusy);
}
function drawBestMoveArrow() {
  if (!bestMoveLayer) return;
  bestMoveLayer.innerHTML = "";
  const result = state.bestMoveResult;
  if (state.mode !== "teach" || !result || !result.from || !result.to) return;
  const a = coord(result.from);
  const b = coord(result.to);
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const length = Math.hypot(dx, dy);
  if (!length) return;
  const px = -dy / length;
  const py = dx / length;
  const start = {x: a.x + dx * 0.20 + px * 16, y: a.y + dy * 0.20 + py * 16};
  const end = {x: b.x - dx * 0.23 + px * 16, y: b.y - dy * 0.23 + py * 16};
  const ns = "http://www.w3.org/2000/svg";

  const origin = document.createElementNS(ns, "circle");
  origin.setAttribute("cx", a.x);
  origin.setAttribute("cy", a.y);
  origin.setAttribute("r", "42");
  origin.setAttribute("class", "best-move-square best-move-origin");
  bestMoveLayer.appendChild(origin);

  const target = document.createElementNS(ns, "circle");
  target.setAttribute("cx", b.x);
  target.setAttribute("cy", b.y);
  target.setAttribute("r", "44");
  target.setAttribute("class", "best-move-square best-move-target");
  bestMoveLayer.appendChild(target);

  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", "M " + start.x + " " + start.y + " L " + end.x + " " + end.y);
  path.setAttribute("class", "best-move-path");
  path.setAttribute("marker-end", "url(#head-best-move)");
  path.dataset.uci = result.uci;
  path.setAttribute("aria-label", "أفضل نقلة للموقف " + result.uci);
  bestMoveLayer.appendChild(path);
}
function clearBestMove(message) {
  state.bestMoveResult = null;
  const result = $("best-move-result");
  result.className = "best-move-result empty";
  result.textContent = message || "اضغط على الزر لعرض أفضل نقلة وتقييم المحرك والخط الرئيسي.";
  updateArrowToggle();
}
function renderBestMoveResult(result) {
  const element = $("best-move-result");
  if (result.terminal) {
    element.className = "best-move-result empty";
    element.textContent = result.terminalText || "الوضعية منتهية؛ لا توجد نقلة للبحث.";
    drawBestMoveArrow();
    return;
  }
  const score = result.scoreText || "لم يتوفر تقييم متطابق مع النقلة";
  const pv = Array.isArray(result.pv) && result.pv.length
    ? result.pv.join("  →  ") : "لم يتوفر خط رئيسي متطابق";
  const promotionText = result.promotion ? " · ترقية " + result.promotion.toUpperCase() : "";
  element.className = "best-move-result";
  element.innerHTML =
    '<div class="best-move-result-heading"><span>النقلة المختارة</span><strong class="best-move-uci" dir="ltr">' +
    escapeHtml(result.uci || result.bestMove) + '</strong></div>' +
    '<div class="best-move-metrics">' +
      '<div><span>تقييم المحرك · من منظور صاحب الدور</span><strong dir="ltr">' + escapeHtml(score) + '</strong></div>' +
      '<div><span>عمق البحث الفعلي</span><strong dir="ltr">' + escapeHtml(result.depth || 0) + '</strong></div>' +
    '</div>' +
    '<p class="best-move-pv"><strong>الخط الرئيسي:</strong> <span dir="ltr">' + escapeHtml(pv) + '</span></p>' +
    '<p class="best-move-fact"><strong>وقائع النقلة:</strong> ' + escapeHtml(result.reason || "لا توجد وقائع مباشرة إضافية.") +
      escapeHtml(promotionText) + '</p>' +
    '<p class="best-move-source">المصدر: ' + escapeHtml(result.source || "PyChess UCI") +
      ' · عمق مطلوب ' + escapeHtml(result.requestedDepth || "—") + '</p>' +
    (result.warning ? '<p class="best-move-warning">' + escapeHtml(result.warning) + '</p>' : "");
}
function setBusy(value) {
  state.busy = value;
  $("busy").hidden = !value;
  updateArrowToggle();
  updateBestMoveButton();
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

async function analyzeBestMove() {
  if (state.mode !== "teach") return;
  if (state.bestMoveBusy) {
    cancelActiveRequest();
    clearBestMove("تم إلغاء تحليل أفضل نقلة.");
    $("status").textContent = "أُلغي تحليل الوضعية كاملة.";
    setBusy(false);
    return;
  }

  cancelActiveRequest();
  const request = ++state.requestId;
  const fenAtStart = state.fen;
  const modeAtStart = state.mode;
  const historyAtStart = Array.isArray(state.history) ? state.history.slice() : null;
  const controller = new AbortController();
  state.requestController = controller;
  state.activeRequestId = request;
  state.bestMoveBusy = true;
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
      startFen: state.gameStartFen
    }, controller.signal);
    if (!isCurrentRequest(request, fenAtStart, modeAtStart)) return;
    if (result.stale) return;
    if (result.terminal) {
      state.bestMoveResult = null;
      renderBestMoveResult(result);
      updateArrowToggle();
      $("status").textContent = result.terminalText || "الوضعية منتهية.";
      return;
    }
    if (!result.uci || result.from !== result.uci.slice(0, 2) || result.to !== result.uci.slice(2, 4)) {
      throw new Error("لم يُرجع المحرك نقلة مكتملة ومتسقة.");
    }
    state.bestMoveResult = result;
    renderBestMoveResult(result);
    updateArrowToggle();
    $("status").textContent = "أفضل نقلة للموقف كله: " + result.uci +
      (result.scoreText ? " · " + result.scoreText : "");
  } catch (error) {
    if (error.name === "AbortError" || error.stale) return;
    if (!isCurrentRequest(request, fenAtStart, modeAtStart)) return;
    clearBestMove(error.message);
    $("status").textContent = error.message;
  } finally {
    if (request === state.requestId) {
      if (state.activeRequestId === request) state.activeRequestId = null;
      if (state.requestController === controller) state.requestController = null;
      state.bestMoveBusy = false;
      setBusy(false);
    }
  }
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
      requestId: request,
      history: state.history,
      startFen: state.gameStartFen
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
  if (state.busy) return;
  if (state.mode === "play" &&
      (state.gameStatus !== null || state.playHistoryUnavailable || !Array.isArray(state.history) || !state.gameVerified)) return;
  if (state.mode === "teach") await selectEducationalPiece(square);
  else await selectPlayPiece(square);
}

async function playMove(uci) {
  if (
    !state.gameVerified || state.playHistoryUnavailable ||
    !Array.isArray(state.history) || state.history.length > MAX_GAME_HISTORY_PLY - 2 ||
    state.gameStatus !== null
  ) {
    $("status").textContent = state.restoreNotice ||
      "لا يمكن متابعة المباراة قبل التحقق من سجلها وحفظ حالتها؛ أعد التحقق أو ابدأ مباراة جديدة.";
    return;
  }
  cancelActiveRequest();
  clearBestMove();
  const request = ++state.requestId;
  const oldFen = state.fen;
  const modeAtStart = state.mode;
  const historyAtStart = state.history.slice();
  const startFenAtStart = state.gameStartFen;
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
      move: uci,
      depth: Number($("depth").value),
      clientId: CLIENT_ID,
      requestId: request,
      history: historyAtStart,
      startFen: startFenAtStart
    }, controller.signal);
    if (!isCurrentRequest(request, oldFen, modeAtStart) ||
        JSON.stringify(state.history) !== JSON.stringify(historyAtStart) ||
        state.gameStartFen !== startFenAtStart) return;

    const expectedPrefix = historyAtStart.concat([uci]);
    const responseHistory = result && result.history;
    const historyValid = Array.isArray(responseHistory) &&
      responseHistory.length <= MAX_GAME_HISTORY_PLY &&
      responseHistory.every(move => typeof move === "string" && UCI_MOVE_PATTERN.test(move)) &&
      responseHistory.length >= expectedPrefix.length &&
      expectedPrefix.every((move, index) => responseHistory[index] === move);
    const engineMoveValid = result && result.engineMove === null ||
      (result && typeof result.engineMove === "string" && UCI_MOVE_PATTERN.test(result.engineMove));
    const statusValid = result && (result.status === null ||
      (typeof result.status === "string" && VALID_GAME_STATUSES.has(result.status)));
    const claimOptionsValid = result && (result.claimOptions === undefined ||
      (Array.isArray(result.claimOptions) && result.claimOptions.every(option =>
        option && typeof option.claim === "string" &&
        ["threefold_repetition", "fifty_moves"].includes(option.claim) &&
        (option.move === null || option.move === undefined ||
          (typeof option.move === "string" && UCI_MOVE_PATTERN.test(option.move)))
      )));
    const fenValid = result && isDisplayableFen(result.fen);
    const startFenValid = result && (result.startFen === undefined || result.startFen === startFenAtStart);
    const finalHistoryValid = historyValid && engineMoveValid && (
      result.engineMove
        ? responseHistory[responseHistory.length - 1] === result.engineMove
        : responseHistory.length === expectedPrefix.length && result.status !== null
    );
    if (!fenValid || !startFenValid || !finalHistoryValid || !statusValid || !claimOptionsValid) {
      throw new Error("رفضنا استجابة اللعب لأنها لا تطابق عقد المباراة؛ احتُفظ بالوضعية والسجل السابقين دون تغيير.");
    }

    state.fen = result.fen;
    state.gameStartFen = startFenAtStart;
    state.history = responseHistory.slice();
    state.gameStatus = result.status;
    state.gameClaim = result.drawClaimedByEngine
      ? {claim: result.drawClaimedByEngine.claim, move: result.drawClaimedByEngine.move || null}
      : null;
    state.claimOptions = result.claimOptions || [];
    state.playHistoryUnavailable = false;
    state.gameVerified = true;
    savedGameNeedsValidation = false;
    state.restoreNotice = null;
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
    }
    renderClaimOptions(state.claimOptions);
    const saveResult = persistGameState();
    reportPersistenceResult(saveResult);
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

function renderClaimOptions(options) {
  const picker = $("claim-option");
  const button = $("claim-draw");
  if (!picker || !button) return;
  picker.replaceChildren();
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
  if (!isDisplayableFen(state.fen)) {
    lockUntrustedSavedPlay("الوضعية المحفوظة ليست FEN صالحًا؛ احتُفظ بالبيانات الأصلية ومنعنا متابعة المباراة.");
    return;
  }
  if (state.history !== null && (
    !Array.isArray(state.history) ||
    state.history.length > MAX_GAME_HISTORY_PLY ||
    !state.history.every(move => typeof move === "string" && UCI_MOVE_PATTERN.test(move))
  )) {
    lockUntrustedSavedPlay("تاريخ النقلات غير مكتمل أو غير صالح؛ احتُفظ بالوضعية والسجل كما هما ومنعنا متابعة المباراة.");
    return;
  }
  if (!savedGameNeedsValidation && state.gameVerified) return;

  const request = ++state.statusRequestId;
  const fen = state.fen;
  const history = Array.isArray(state.history) ? state.history.slice() : null;
  const startFen = state.gameStartFen;
  const mode = state.mode;
  const savedClaim = state.gameClaim && typeof state.gameClaim === "object"
    ? JSON.parse(JSON.stringify(state.gameClaim))
    : state.gameClaim;
  const savedStatus = state.gameStatus;
  try {
    const result = await postJson("/api/status", {fen, history, startFen});
    if (
      request !== state.statusRequestId ||
      state.mode !== mode ||
      state.fen !== fen ||
      state.gameStartFen !== startFen ||
      JSON.stringify(state.history) !== JSON.stringify(history) ||
      JSON.stringify(state.gameClaim) !== JSON.stringify(savedClaim) ||
      state.gameStatus !== savedStatus
    ) return;

    const responseHistory = result.history;
    const historyMatches = history === null
      ? responseHistory === null
      : Array.isArray(responseHistory) &&
        responseHistory.length === history.length &&
        history.every((move, index) => responseHistory[index] === move);
    const responseStatusValid = result.status === null ||
      (typeof result.status === "string" && VALID_GAME_STATUSES.has(result.status));
    const responseClaimsValid = Array.isArray(result.claimOptions) &&
      result.claimOptions.every(option =>
        option && typeof option.claim === "string" &&
        ["threefold_repetition", "fifty_moves"].includes(option.claim) &&
        (option.move === null || option.move === undefined ||
          (typeof option.move === "string" && UCI_MOVE_PATTERN.test(option.move)))
      );
    if (
      result.fen !== fen ||
      result.startFen !== startFen ||
      !historyMatches ||
      !responseStatusValid ||
      !responseClaimsValid
    ) {
      lockUntrustedSavedPlay("استجابة التحقق لا تطابق الوضعية أو تاريخ النقلات المحفوظ؛ احتُفظ بالبيانات الأصلية ومنعنا استئناف المباراة.");
      return;
    }

    if (savedClaim) {
      const claimStillAvailable = result.claimOptions.some(option =>
        option.claim === savedClaim.claim &&
        (option.move || null) === (savedClaim.move || null)
      );
      if (!claimStillAvailable) {
        lockUntrustedSavedPlay(
          "المطالبة المحفوظة لا تتطابق مع قواعد المحرك في هذه الوضعية؛ احتُفظ بالوضعية والسجل والنتيجة ومنعنا استئناف المباراة."
        );
        return;
      }
    }
    if (savedClaim && savedStatus !== null) {
      const compatibleClaimStatuses = savedClaim.claim === "threefold_repetition"
        ? ["threefold_repetition", "threefold_claim", "draw_claimed_by_engine"]
        : ["fifty_moves", "fifty_moves_claim", "draw_claimed_by_engine"];
      if (!compatibleClaimStatuses.includes(savedStatus)) {
        lockUntrustedSavedPlay(
          "نوع مطالبة التعادل المحفوظة لا يتوافق مع نتيجة المباراة؛ احتُفظ بالبيانات الأصلية ومنعنا متابعة اللعب."
        );
        return;
      }
    }
    if (!savedClaim && savedStatus !== null && result.status !== savedStatus) {
      lockUntrustedSavedPlay(
        "نتيجة المباراة المحفوظة لا تطابق نتيجة إعادة التحقق من المحرك؛ احتُفظ بالوضعية والسجل والنتيجة الأصلية للدراسة فقط."
      );
      return;
    }

    // Capture the exact source record only after server validation. This
    // seeds the recovery baseline without rotating it on a no-op revalidation.
    if (!lastVerifiedGameJSON &&
        (restoreSource === "active" || restoreSource === "recovery") &&
        typeof restoreRawJSON === "string") {
      lastVerifiedGameJSON = restoreRawJSON;
    }

    // Only a successful server response changes the trust state. Keep
    // accepted claims/results from the save; never overwrite them from a
    // transport failure or from an untrusted client-side guess.
    state.gameVerified = true;
    savedGameNeedsValidation = false;
    state.playHistoryUnavailable = state.playHistoryUnavailable ||
      !Array.isArray(state.history);
    state.claimOptions = (state.mode === "play" && !state.playHistoryUnavailable && savedStatus === null && !savedClaim)
      ? result.claimOptions
      : [];
    if (savedStatus === null && !savedClaim) state.gameStatus = result.status;
    renderClaimOptions(state.claimOptions);

    const verifiedNotice = state.restoreNotice;
    const usedRecovery = state.restoredFromRecovery || restoreSource === "recovery";
    let verificationMessage = null;
    if (usedRecovery) {
      verificationMessage =
        "هذه المباراة مستعادة من نسخة الاسترداد السابقة بعد تعذر التحقق من النسخة النشطة الأحدث؛ احتُفظ بالبيانات الأحدث في الأرشيف.";
      state.restoredFromRecovery = true;
      state.restoreNotice = verificationMessage;
    } else {
      state.restoreNotice = null;
      if (verifiedNotice) {
        verificationMessage = history === null
          ? "استُعيدت وضعية المباراة وتحقق الخادم من صحتها؛ لا يتوفر سجل نقلات كامل، لذا يمكن الدراسة فقط."
          : (verifiedNotice.includes("v1")
            ? "تم التحقق من مباراة الإصدار القديم وترحيلها؛ احتُفظ بنسخة v1 الأصلية."
            : "تم التحقق من سجل المباراة؛ يمكنك متابعة اللعب.");
      }
    }
    if (state.gameStatus) {
      $("status").textContent = terminalStatusText(state.gameStatus) +
        (usedRecovery ? " — استُعيدت من نسخة الاسترداد السابقة." : "");
    } else if (verificationMessage) {
      $("status").textContent = verificationMessage;
    }
    else if (state.claimOptions.length) $("status").textContent = "تتوفر مطالبة قانونية بالتعادل؛ يمكنك المطالبة أو متابعة اللعب";

    const saveResult = persistGameState();
    reportPersistenceResult(saveResult);
  } catch (error) {
    if (request === state.statusRequestId && !error.stale && error.name !== "AbortError") {
      const message = String(error.message || "");
      const integrityFailure = error.status === 400 || error.status === 413 ||
        message.includes("FEN does not match the supplied game move history") ||
        message.includes("FEN does not match the supplied") ||
        message.includes("Illegal move in history") ||
        message.includes("Illegal UCI move") ||
        message.includes("Invalid UCI move") ||
        message.includes("history must be") ||
        message.includes("startFen must") ||
        message.includes("Invalid FEN") ||
        message.includes("draw claim") ||
        message.includes("draw claim is not available");
      if (integrityFailure) {
        lockUntrustedSavedPlay(
          "رفض الخادم التحقق من سجل المباراة أو مطالبتها؛ احتُفظ بالبيانات الأصلية ومنعنا متابعة مباراة غير موثوقة. السبب: " + message
        );
      } else {
        // Network errors, timeouts, 5xx and engine-not-ready errors do not
        // change game state or any storage key.
        $("status").textContent =
          "تعذر التحقق من المباراة مؤقتًا. لم تتغير الوضعية أو سجل النقلات أو المطالبة أو النتيجة المحفوظة؛ عند عودة الخادم اضغط زر «اللعب ضد المحرك» لإعادة المحاولة. " +
          message;
      }
    }
  }
}

async function claimDraw() {
  const picker = $("claim-option");
  if (!picker || !picker.value || !state.gameVerified || !Array.isArray(state.history)) return;
  const [claim, move] = picker.value.split("|");
  const request = ++state.statusRequestId;
  const fen = state.fen;
  const history = state.history.slice();
  const startFen = state.gameStartFen;
  const mode = state.mode;
  try {
    const result = await postJson("/api/claim", {
      fen,
      history,
      startFen,
      claim,
      move: move || null
    });
    if (
      request !== state.statusRequestId ||
      state.fen !== fen ||
      state.mode !== mode ||
      state.gameStartFen !== startFen ||
      JSON.stringify(state.history) !== JSON.stringify(history)
    ) return;
    if (
      !result || !VALID_GAME_STATUSES.has(result.status) ||
      result.fen !== fen || result.startFen !== startFen ||
      !Array.isArray(result.history) ||
      result.history.length !== history.length ||
      !history.every((item, index) => result.history[index] === item)
    ) {
      lockUntrustedSavedPlay("استجابة مطالبة التعادل لا تطابق المباراة الحالية؛ احتُفظ بالسجل الأصلي ومنعنا متابعة اللعب.");
      return;
    }
    state.gameStatus = result.status;
    state.gameStartFen = startFen;
    state.gameClaim = {claim: result.claim || claim, move: result.announcedMove || (move || null)};
    state.claimOptions = [];
    state.gameVerified = true;
    renderClaimOptions([]);
    $("status").textContent = result.message || terminalStatusText(result.status);
    const saveResult = persistGameState();
    reportPersistenceResult(saveResult);
    renderBoard();
  } catch (error) {
    if (request === state.statusRequestId && !error.stale && error.name !== "AbortError") {
      $("status").textContent =
        "تعذر إتمام مطالبة التعادل مؤقتًا؛ بقيت المباراة المحفوظة كما هي. " + error.message;
    }
  }
}

function setMode(mode) {
  if (mode === "play" && (state.playHistoryUnavailable || !Array.isArray(state.history))) {
    $("status").textContent = state.restoreNotice ||
      "لا يمكن متابعة المباراة لأن سجل النقلات الموثوق غير متوفر؛ ابدأ مباراة جديدة.";
    return;
  }
  cancelActiveRequest();
  if (promotionDialog && promotionDialog.open) promotionDialog.close();
  state.mode = mode;
  state.selected = null;
  state.moves = [];
  state.legalMoves = [];
  state.selectedMove = null;
  state.arrowsVisible = true;
  clearAnalysis(mode === "teach" ? "اختر قطعة من الرقعة لبدء التحليل" : "اختر قطعة بيضاء ثم مربعًا قانونيًا");
  clearBestMove();
  $("best-move-panel").hidden = mode !== "teach";
  $("mode-teach").classList.toggle("active", mode === "teach");
  $("mode-play").classList.toggle("active", mode === "play");
  $("mode-teach").setAttribute("aria-pressed", String(mode === "teach"));
  $("mode-play").setAttribute("aria-pressed", String(mode === "play"));
  $("board-title").textContent = mode === "teach" ? "الوضع التعليمي" : "اللعب ضد المحرك";
  $("play-help").hidden = mode !== "play";
  state.claimOptions = [];
  $("status").textContent = mode === "teach"
    ? "اختر قطعة من صاحب الدور لعرض نقلاتها القانونية وتحليلها"
    : "أنت تلعب بالأبيض؛ اختر قطعة ثم مربعًا قانونيًا";
  renderClaimOptions([]);
  updateArrowToggle();
  updateBestMoveButton();
  renderBoard();
  if (state.gameVerified) reportPersistenceResult(persistGameState());
  else if (savedGameNeedsValidation || mode === "play") refreshGameStatus();
}
function resetBoard() {
  cancelActiveRequest();
  if (promotionDialog && promotionDialog.open) promotionDialog.close();
  state.fen = START_FEN;
  state.gameStartFen = START_FEN;
  state.lastMove = null;
  state.history = [];
  state.gameStatus = null;
  state.gameClaim = null;
  state.playHistoryUnavailable = false;
  state.restoredFromRecovery = false;
  state.gameVerified = false;
  savedGameNeedsValidation = true;
  state.restoreNotice = "مباراة جديدة في الذاكرة؛ يجري التحقق منها قبل حفظها.";
  state.claimOptions = [];
  state.selected = null;
  state.moves = [];
  state.legalMoves = [];
  state.selectedMove = null;
  state.arrowsVisible = true;
  clearAnalysis("اختر قطعة من الرقعة لبدء التحليل");
  clearBestMove();
  $("status").textContent = state.mode === "teach"
    ? "اختر قطعة من صاحب الدور لعرض نقلاتها القانونية وتحليلها"
    : "مباراة جديدة؛ أنت تلعب بالأبيض";
  updateArrowToggle();
  renderClaimOptions([]);
  renderBoard();
  refreshGameStatus();
}

$("mode-teach").addEventListener("click", () => setMode("teach"));
$("mode-play").addEventListener("click", () => setMode("play"));
$("toggle-arrows").addEventListener("click", () => {
  state.arrowsVisible = !state.arrowsVisible;
  updateArrowToggle();
});
$("reset-board").addEventListener("click", resetBoard);
$("claim-draw").addEventListener("click", claimDraw);
$("best-move-button").addEventListener("click", analyzeBestMove);
$("depth").addEventListener("change", () => {
  if (state.bestMoveBusy) cancelActiveRequest();
  if (state.bestMoveResult) clearBestMove("تغيّر عمق البحث؛ أعد تحليل الوضعية.");
  if (state.mode === "teach" && state.selected) analyzeSelected();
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
      state.gameVerified = false;
      savedGameNeedsValidation = true;
      state.gameStatus = null;
      state.gameClaim = null;
      state.playHistoryUnavailable = false;
      state.restoredFromRecovery = false;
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
      state.gameVerified = false;
      savedGameNeedsValidation = true;
      state.gameStatus = null;
      state.gameClaim = null;
      state.playHistoryUnavailable = false;
      state.restoredFromRecovery = false;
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
    retryStatus() { savedGameNeedsValidation = true; return refreshGameStatus(); },
    cancelPending() { cancelActiveRequest(); return state.statusRequestId; },
    persistNow() { const result = persistGameState(); reportPersistenceResult(result); return result; },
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
        history: state.history,
        startFen: state.gameStartFen,
        gameStatus: state.gameStatus,
        gameClaim: state.gameClaim,
        gameVerified: state.gameVerified,
        storageNotice: state.storageNotice,
        playHistoryUnavailable: state.playHistoryUnavailable,
        restoredFromRecovery: state.restoredFromRecovery,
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
          promotion: state.bestMoveResult.promotion
        } : null
      };
    }
  });
}

restoreGameState();
renderBoard();
updateArrowToggle();
updateBestMoveButton();
if (savedGameNeedsValidation || (state.mode === "play" && !state.playHistoryUnavailable && Array.isArray(state.history))) {
  refreshGameStatus();
}
fetch("/api/health").then(response => response.json()).then(data => {
  if (!data.ok) $("status").textContent = "تعذر الوصول إلى محرك PyChess";
}).catch(() => {
  $("status").textContent = "تعذر الوصول إلى خادم PyChess المحلي";
});
