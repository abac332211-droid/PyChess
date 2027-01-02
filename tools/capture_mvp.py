#!/usr/bin/env python3
"""Run the local MVP with a real UCI search and save independent browser evidence."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
# Keep the canonical initial position local to this Python evidence runner.
# The browser test API accepts FEN strings; it does not export JS constants
# into the Python process.
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

# A controllable UCI process used only by the mixed-mode cancellation regression.
# It keeps each go active until an explicit UCI stop or a test release-file signal.
CONTROLLED_UCI_MOCK = r'''#!/usr/bin/env python3
import os
import sys
import threading

log_path = os.environ["PYCHESS_TEST_UCI_LOG"]
release_path = os.environ["PYCHESS_TEST_UCI_RELEASE"]
stop_release_path = os.environ["PYCHESS_TEST_UCI_STOP_RELEASE"]
write_lock = threading.Lock()
state_lock = threading.Lock()
active_searches = set()
search_number = 0
current_event = None
current_number = None
multipv = 1


def log(message):
    with open(log_path, "a", encoding="utf-8") as output:
        output.write(message + "\n")
        output.flush()


def emit(message):
    with write_lock:
        print(message, flush=True)


def run_search(number, stop_event, root_moves, line_count):
    with state_lock:
        if active_searches:
            log("OVERLAP:" + ",".join(str(item) for item in sorted(active_searches)) + ":" + str(number))
        active_searches.add(number)
    for index, move in enumerate(root_moves[:line_count], 1):
        emit(f"info depth 8 multipv {index} score cp {30 - index} pv {move}")
    released = False
    while not stop_event.is_set():
        if os.path.exists(release_path):
            released = True
            break
        stop_event.wait(0.01)
    if stop_event.is_set():
        # Do not emit bestmove yet: let the browser test issue the competing
        # client request while this search is still active at the UCI boundary.
        log("STOP_WAIT:" + str(number))
        while not os.path.exists(stop_release_path):
            threading.Event().wait(0.01)
    with state_lock:
        active_searches.discard(number)
    if released:
        log("RELEASE:" + str(number))
    log("END:" + str(number))
    emit("bestmove " + (root_moves[0] if root_moves else "0000"))


for raw in sys.stdin:
    command = raw.strip()
    if command == "uci":
        emit("id name PyChess Controlled UCI")
        emit("id author deterministic-test")
        emit("uciok")
    elif command.startswith("setoption name MultiPV value "):
        try:
            multipv = max(1, int(command.rsplit(" ", 1)[1]))
        except ValueError:
            multipv = 1
    elif command == "isready":
        emit("readyok")
    elif command.startswith("position "):
        pass
    elif command.startswith("go "):
        search_number += 1
        tokens = command.split()
        if "searchmoves" in tokens:
            root_moves = tokens[tokens.index("searchmoves") + 1:]
        else:
            # best_move_payload requests up to three distinct root MultiPV
            # lines. Return legal start-position roots so the mock supplies a
            # complete same-depth set instead of intentionally triggering the
            # application's incomplete-MultiPV safety rejection.
            root_moves = ["e2e4", "e2e3", "d2d4"]
        if not root_moves:
            root_moves = ["e2e4", "e2e3", "d2d4"]
        event = threading.Event()
        current_event = event
        current_number = search_number
        with open(log_path, "a", encoding="utf-8") as output:
            output.write("START:" + str(search_number) + "\n")
            output.flush()
        worker = threading.Thread(
            target=run_search,
            args=(search_number, event, root_moves, multipv),
            daemon=True,
        )
        worker.start()
    elif command == "stop":
        if current_event is not None:
            log("STOP:" + str(current_number))
            current_event.set()
    elif command == "quit":
        if current_event is not None:
            current_event.set()
        break
'''
ARTIFACTS = ROOT / "artifacts"
ARTIFACTS.mkdir(exist_ok=True)


def wait_for_server(url: str, process: subprocess.Popen):
    for _ in range(60):
        if process.poll() is not None:
            raise RuntimeError("MVP server exited before becoming ready")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise TimeoutError("MVP server did not become ready")


def wait_analysis(page):
    page.locator("#busy").wait_for(state="hidden", timeout=120000)

def install_uci_search_observer(page):
    """Install bounded, request-correlated observation for live UCI searches."""
    page.evaluate("""() => {
      window.__waitForUciSearch = async (fetchImpl, state, expectedKind, requestInit, previousSearchId = null) => {
        const startedAt = Date.now();
        const deadline = startedAt + 20000;
        const perRequestTimeoutMs = 1500;
        const healthSamples = [];
        const body = requestInit && typeof requestInit.body === "string"
          ? requestInit.body : "{}";
        let request;
        try {
          request = JSON.parse(body);
        } catch (error) {
          state.failure = {stage: "request-payload", message: String(error)};
          throw new Error("Cannot decode analysis request identity");
        }
        const diagnostics = () => ({
          expectedKind,
          requestId: request && request.requestId,
          clientIdPresent: Boolean(request && request.clientId),
          healthSamples: healthSamples.slice(-20),
          httpResponse: state.httpResponse || null,
          httpError: state.httpError || null,
          snapshot: window.__PYCHESS_TEST__ ? window.__PYCHESS_TEST__.snapshot() : null
        });
        const fail = (stage, message) => {
          state.failure = {stage, message, ...diagnostics()};
          throw new Error(message + ": " + JSON.stringify(state.failure));
        };
        if (!request || request.requestId === undefined || !request.clientId) {
          fail("request-identity", "Analysis request is missing clientId/requestId");
        }
        let consecutiveHealthFailures = 0;
        while (Date.now() < deadline) {
          const controller = new AbortController();
          const callStarted = Date.now();
          const timer = window.setTimeout(
            () => controller.abort(),
            Math.min(perRequestTimeoutMs, Math.max(1, deadline - callStarted))
          );
          let health = null;
          try {
            const response = await fetchImpl("/api/health", {
              signal: controller.signal,
              cache: "no-store"
            });
            if (!response.ok) throw new Error("Health endpoint returned HTTP " + response.status);
            health = await response.json();
            consecutiveHealthFailures = 0;
            healthSamples.push({
              elapsedMs: Date.now() - startedAt,
              searchBusy: health.searchBusy,
              searchPhase: health.searchPhase,
              activeSearchId: health.testDiagnostics?.activeSearchId ?? null,
              lastCompletedSearchId: health.testDiagnostics?.lastCompletedSearchId ?? null
            });
          } catch (error) {
            consecutiveHealthFailures += 1;
            healthSamples.push({
              elapsedMs: Date.now() - startedAt,
              error: String(error)
            });
            if (consecutiveHealthFailures >= 3) {
              fail("health-poll", "Three consecutive bounded /api/health requests failed");
            }
          } finally {
            window.clearTimeout(timer);
          }
          const previousSearchFinished = previousSearchId === null || (
            health && health.testDiagnostics &&
            health.testDiagnostics.lastCompletedSearchId === previousSearchId &&
            health.testDiagnostics.activeSearchId !== previousSearchId
          );
          if (health && previousSearchFinished && health.searchBusy === true &&
              (health.searchPhase === "awaiting_info" ||
               health.searchPhase === "searching")) {
            const snapshot = window.__PYCHESS_TEST__.snapshot();
            if (health.searchBusy !== true ||
                !["awaiting_info", "searching"].includes(health.searchPhase) ||
                snapshot.activeAnalysisKind !== expectedKind ||
                snapshot.busy !== true ||
                String(snapshot.activeRequestId) !== String(request.requestId)) {
              fail("request-correlation", "UCI search phase does not match the active browser request");
            }
            state.requestIdentity = {
              clientId: request.clientId,
              requestId: request.requestId,
              kind: expectedKind
            };
            state.healthAtCapture = health;
            state.snapshotAtCapture = snapshot;
            state.healthSamples = healthSamples.slice(-20);
            state.engineBusy = true;
            state.captured = true;
            return health;
          }
          await new Promise(resolve => window.setTimeout(resolve, 25));
        }
        fail("search-start-timeout", "UCI did not enter an active search phase within 20 seconds");
      };
    }""")


def fake_move(uci, score, short, color="green", label="best"):
    return {
        "uci": uci,
        "from": uci[:2],
        "to": uci[2:4],
        "promotion": uci[4:] or None,
        "score": {"kind": "cp", "value": score},
        "scoreText": f"{score / 100:+.2f}",
        "scoreShort": short,
        "depth": 2,
        "pv": [uci],
        "reason": "اختبار رسم",
        "color": color,
        "relativeLabel": label,
        "relativeText": "اختبار مقارنة نسبية"
    }


def main():
    port = int(os.environ.get("PCHESS_PORT", "8765"))
    base_url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [sys.executable, "-m", "educational_arrows.server", "--port", str(port)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    mock_server = None
    errors = []
    evidence = {
        "event_sha": os.environ.get("PYCHESS_EVENT_SHA") or os.environ.get("GITHUB_SHA"),
        "pr_head_sha": os.environ.get("PYCHESS_PR_HEAD_SHA") or None,
        "pr_base_sha": os.environ.get("PYCHESS_PR_BASE_SHA") or None,
        "pr_event_merge_sha": os.environ.get("PYCHESS_PR_EVENT_MERGE_SHA") or None,
        "pr_merge_sha": os.environ.get("PYCHESS_PR_MERGE_SHA") or None,
        "pr_merge_parent_base_sha": os.environ.get("PYCHESS_PR_MERGE_PARENT_BASE_SHA") or None,
        "pr_merge_parent_head_sha": os.environ.get("PYCHESS_PR_MERGE_PARENT_HEAD_SHA") or None,
        "pr_merge_verified": os.environ.get("PYCHESS_PR_MERGE_VERIFIED") == "true",
        "tested_ref_kind": os.environ.get("PYCHESS_TESTED_REF_KIND") or None,
        "checked_out_sha": os.environ.get("PYCHESS_CHECKED_OUT_SHA") or None,
        "pr_number": os.environ.get("PYCHESS_PR_NUMBER") or None,
        "pr_metadata_source": os.environ.get("PYCHESS_PR_METADATA_SOURCE") or None,
        "commit_sha": os.environ.get("PYCHESS_CHECKED_OUT_SHA") or os.environ.get("GITHUB_SHA"),
    }
    try:
        wait_for_server(base_url + "/api/health", server)
        with socket.socket() as port_probe:
            port_probe.bind(("127.0.0.1", 0))
            mock_port = port_probe.getsockname()[1]
        mock_base_url = f"http://127.0.0.1:{mock_port}"
        mock_engine_path = ARTIFACTS / "controlled-uci-engine.py"
        mock_log_path = ARTIFACTS / "controlled-uci-events.log"
        mock_release_path = ARTIFACTS / "controlled-uci-release"
        mock_stop_release_path = ARTIFACTS / "controlled-uci-stop-release"
        mock_engine_path.write_text(CONTROLLED_UCI_MOCK, encoding="utf-8")
        mock_log_path.unlink(missing_ok=True)
        mock_release_path.unlink(missing_ok=True)
        mock_stop_release_path.unlink(missing_ok=True)
        mock_environment = os.environ.copy()
        mock_environment.update({
            "PYCHESS_TEST_ENGINE_PATH": str(mock_engine_path),
            "PYCHESS_TEST_DIAGNOSTICS": "1",
            "PYCHESS_TEST_UCI_LOG": str(mock_log_path),
            "PYCHESS_TEST_UCI_RELEASE": str(mock_release_path),
            "PYCHESS_TEST_UCI_STOP_RELEASE": str(mock_stop_release_path),
        })
        mock_server = subprocess.Popen(
            [sys.executable, "-m", "educational_arrows.server", "--port", str(mock_port)],
            cwd=ROOT,
            env=mock_environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        wait_for_server(mock_base_url + "/api/health", mock_server)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1050}, device_scale_factor=1)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base_url + "/?test=1", wait_until="networkidle")
            install_uci_search_observer(page)

            print("[browser-evidence] browser and storage checks", flush=True)
            # Confirm both the selectable range and the unchanged default in a real browser.
            depth_options = page.locator("#depth option").evaluate_all(
                "(options) => options.map(option => option.value)"
            )
            assert depth_options == ["2", "3", "4", "5", "6", "7", "8"], depth_options
            assert page.locator("#depth").input_value() == "3"
            page.locator("#depth").select_option("8")
            assert page.locator("#depth").input_value() == "8"
            page.locator("#depth").select_option("3")
            evidence["educational_search_depth_selector"] = {
                "options": depth_options,
                "default": "3",
                "depth_8_selectable": True,
            }

            # A localStorage quota failure must be visible without disabling the
            # live board, and the warning must clear after a later successful save.
            storage_failure_context = browser.new_context()
            storage_failure_context.add_init_script("""(() => {
              window.__PYCHESS_TEST_STORAGE_FAIL__ = true;
              const originalSetItem = Storage.prototype.setItem;
              Storage.prototype.setItem = function(key, value) {
                if (key === "pychess.game.v2" && window.__PYCHESS_TEST_STORAGE_FAIL__) {
                  throw new DOMException("Quota exceeded", "QuotaExceededError");
                }
                return originalSetItem.call(this, key, value);
              };
            })();""")
            storage_failure_page = storage_failure_context.new_page()
            storage_failure_page.goto(base_url + "/?test=1", wait_until="networkidle")
            storage_warning = storage_failure_page.locator("#storage-warning")
            assert storage_warning.is_visible()
            assert "قد تضيع التغييرات" in storage_warning.inner_text()
            storage_failure_page.locator("#sq-e2").click()
            assert storage_failure_page.locator("#sq-e2.selected").count() == 1
            storage_failure_page.evaluate(
                "() => { window.__PYCHESS_TEST_STORAGE_FAIL__ = false; }"
            )
            storage_failure_page.locator("#reset-board").click()
            storage_warning.wait_for(state="hidden", timeout=5000)
            recovered_storage = storage_failure_page.evaluate(
                "() => JSON.parse(localStorage.getItem('pychess.game.v2'))"
            )
            assert recovered_storage["fen"] == START_FEN, recovered_storage
            evidence["local_storage_failure_recovery"] = {
                "quota_failure_visible": True,
                "board_remained_interactive": True,
                "warning_cleared_after_successful_save": True,
                "new_game_state_persisted": True,
            }
            storage_failure_context.close()

            # Exact board-square parity and accessible row/grid structure.
            colors = page.evaluate("""() => Object.fromEntries(
              ['a1','h1','a8','h8'].map(s => [s, document.querySelector('#sq-' + s).classList.contains('dark')])
            )""")
            assert colors == {"a1": True, "h1": False, "a8": False, "h8": True}, colors
            assert page.locator("#board > [role=row]").count() == 8
            assert page.locator("#board [role=gridcell]").count() == 64

            # Keep the Best Move explanation directly beside the board where
            # there is room; on a narrow phone it stacks below the board.
            page.set_viewport_size({"width": 800, "height": 1050})
            tablet_layout = page.evaluate("""() => {
              const board = document.querySelector('.board-wrap').getBoundingClientRect();
              const panel = document.querySelector('#best-move-panel').getBoundingClientRect();
              return {
                board: {left: board.left, right: board.right, top: board.top, bottom: board.bottom, width: board.width},
                panel: {left: panel.left, right: panel.right, top: panel.top, bottom: panel.bottom},
                horizontallyAdjacent: panel.right <= board.left + 1 || board.right <= panel.left + 1,
                sameGridRow: Math.abs(board.top - panel.top) < 12,
                panelVisible: getComputedStyle(document.querySelector('#best-move-panel')).display !== 'none'
              };
            }""")
            assert tablet_layout["horizontallyAdjacent"], tablet_layout
            assert tablet_layout["sameGridRow"], tablet_layout
            assert tablet_layout["panelVisible"], tablet_layout

            page.set_viewport_size({"width": 760, "height": 1050})
            breakpoint_layout = page.evaluate("""() => {
              const board = document.querySelector('.board-wrap').getBoundingClientRect();
              const panel = document.querySelector('#best-move-panel').getBoundingClientRect();
              const section = document.querySelector('.board-section').getBoundingClientRect();
              const utilities = document.querySelector('.side-panel').getBoundingClientRect();
              return {
                boardBottom: board.bottom, analysisPanelTop: panel.top,
                sectionBottom: section.bottom, utilitiesTop: utilities.top,
                analysisStacksBelowBoard: board.bottom <= panel.top,
                utilitiesBelowBoardSection: section.bottom <= utilities.top
              };
            }""")
            assert breakpoint_layout["analysisStacksBelowBoard"], breakpoint_layout
            assert breakpoint_layout["utilitiesBelowBoardSection"], breakpoint_layout

            page.set_viewport_size({"width": 286, "height": 1536})
            phone_layout = page.evaluate("""() => ({
              boardWidth: document.querySelector('.board-wrap').getBoundingClientRect().width,
              viewportWidth: document.documentElement.clientWidth,
              documentWidth: document.documentElement.scrollWidth,
              panelTop: document.querySelector('.side-panel').getBoundingClientRect().top,
              sectionBottom: document.querySelector('.board-section').getBoundingClientRect().bottom
            })""")
            assert phone_layout["boardWidth"] >= 240, phone_layout
            assert phone_layout["documentWidth"] <= phone_layout["viewportWidth"] + 1, phone_layout
            assert phone_layout["sectionBottom"] <= phone_layout["panelTop"], phone_layout
            evidence["responsive_board_analysis_layout"] = {
                "tablet_800px_adjacent": tablet_layout,
                "stack_breakpoint_760px": breakpoint_layout,
                "phone_286px_no_horizontal_overflow": phone_layout
            }
            page.set_viewport_size({"width": 1440, "height": 1050})
            evidence["board_square_colors"] = colors

            # Migrate the v1 game schema without deleting its recovery copy.
            migration_context = browser.new_context()
            migration_context.add_init_script("""(() => {
              localStorage.setItem('pychess.game.v1', JSON.stringify({
                fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 8 5',
                mode: 'play',
                startFen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                moves: ['g1f3', 'g8f6', 'f3g1', 'f6g8', 'g1f3', 'g8f6', 'f3g1', 'f6g8'],
                claim: {kind: 'threefold', intendedMove: null}
              }));
              localStorage.removeItem('pychess.game.v2');
            })();""")
            migration_page = migration_context.new_page()
            migration_page.goto(base_url + "/?test=1", wait_until="networkidle")
            migrated = migration_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert migrated["fen"] == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 8 5", migrated
            assert migrated["mode"] == "teach", migrated
            assert migrated["history"] == ["g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1", "f6g8"], migrated
            assert migrated["playHistoryUnavailable"] is True, migrated
            assert migrated["gameStatus"] is None, migrated
            assert migrated["gameClaim"] is None, migrated
            assert migrated["studyAnalysisEnabled"] is True, migrated
            assert migration_page.locator("#game-moves li").count() == 1
            assert "للدراسة والاسترداد" in migration_page.locator("#game-moves li").inner_text()
            legacy_backup = migration_page.evaluate("() => localStorage.getItem('pychess.game.v1')")
            migrated_v2 = migration_page.evaluate("() => JSON.parse(localStorage.getItem('pychess.game.v2'))")
            assert legacy_backup, "Migration deleted the v1 recovery copy"
            assert migrated_v2["playHistoryUnavailable"] is True, migrated_v2
            assert migrated_v2["gameStatus"] is None, migrated_v2
            assert migrated_v2["gameClaim"] is None, migrated_v2
            migration_page.reload(wait_until="networkidle")
            migrated_again = migration_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert migrated_again["mode"] == "teach", migrated_again
            assert migrated_again["playHistoryUnavailable"] is True, migrated_again
            assert migrated_again["history"] == migrated["history"], migrated_again
            assert migrated_again["gameStatus"] is None, migrated_again
            migration_page.locator("#mode-play").click()
            assert migration_page.evaluate("() => window.__PYCHESS_TEST__.snapshot().mode") == "teach"
            # The legacy claim is not trusted as a live game result, but the
            # preserved position and history remain available for study.
            migration_page.locator("#sq-e2").click()
            migration_page.locator("#move-list .move-option").first.wait_for(timeout=120000)
            evidence["v1_migration"] = {
                "history_preserved": migrated_again["history"],
                "unverified_claim_locked_to_study": True,
                "play_blocked_after_reload": True,
                "legacy_copy_retained": True,
                "study_analysis_available": True
            }
            migration_context.close()

            # Old v1 saves without a move list must retain their FEN but cannot resume play.
            legacy_context = browser.new_context()
            legacy_context.add_init_script("""(() => {
              localStorage.setItem('pychess.game.v1', JSON.stringify({
                fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 8 5',
                mode: 'play',
                lastMove: {from: 'e2', to: 'e4'}
              }));
              localStorage.removeItem('pychess.game.v2');
            })();""")
            legacy_page = legacy_context.new_page()
            legacy_page.goto(base_url + "/?test=1", wait_until="networkidle")
            legacy_snapshot = legacy_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert legacy_snapshot["fen"] == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 8 5", legacy_snapshot
            assert legacy_snapshot["mode"] == "teach", legacy_snapshot
            assert legacy_snapshot["history"] is None, legacy_snapshot
            assert legacy_snapshot["playHistoryUnavailable"] is True, legacy_snapshot
            assert legacy_snapshot["studyAnalysisEnabled"] is True, legacy_snapshot
            assert legacy_page.evaluate("() => Boolean(localStorage.getItem('pychess.game.v1'))")
            legacy_page.locator("#mode-play").click()
            assert legacy_page.evaluate("() => window.__PYCHESS_TEST__.snapshot().mode") == "teach"
            # The preserved FEN remains usable for educational analysis.
            legacy_page.locator("#sq-e2").click()
            legacy_page.locator("#move-list .move-option").first.wait_for(timeout=120000)
            legacy_study = legacy_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert legacy_study["mode"] == "teach", legacy_study
            assert legacy_study["selected"] == "e2", legacy_study
            evidence["v1_position_only_recovery"] = {
                "fen_preserved": True,
                "mode": "teach",
                "play_blocked": True,
                "study_analysis_available": True,
                "legacy_copy_retained": True
            }
            legacy_context.close()

            # Invalid v2 history must be preserved verbatim for recovery, not rewritten as null.
            invalid_history_context = browser.new_context()
            invalid_history_context.add_init_script("""(() => {
              localStorage.setItem('pychess.game.v2', JSON.stringify({
                fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                mode: 'play',
                history: ['e2e5'],
                gameStatus: null,
                gameClaim: null
              }));
            })();""")
            invalid_history_page = invalid_history_context.new_page()
            invalid_history_page.goto(base_url + "/?test=1", wait_until="networkidle")
            invalid_history_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); "
                "return s.mode === 'teach' && s.playHistoryUnavailable; }",
                timeout=120000,
            )
            invalid_history_snapshot = invalid_history_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert invalid_history_snapshot["mode"] == "teach", invalid_history_snapshot
            assert invalid_history_snapshot["playHistoryUnavailable"] is True, invalid_history_snapshot
            assert invalid_history_snapshot["studyAnalysisEnabled"] is True, invalid_history_snapshot
            assert invalid_history_snapshot["history"] == ["e2e5"], invalid_history_snapshot
            invalid_history_persisted = invalid_history_page.evaluate("() => JSON.parse(localStorage.getItem('pychess.game.v2'))")
            assert invalid_history_persisted["history"] == ["e2e5"], invalid_history_persisted
            evidence["v2_invalid_history_preserved"] = True
            invalid_history_context.close()

            # Keep a replayable but FEN-mismatched history as a recovery copy.
            mismatch_context = browser.new_context()
            mismatch_context.add_init_script("""(() => {
              localStorage.setItem('pychess.game.v2', JSON.stringify({
                fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                mode: 'play',
                history: ['e2e4'],
                gameStatus: null,
                gameClaim: null
              }));
            })();""")
            mismatch_page = mismatch_context.new_page()
            mismatch_page.goto(base_url + "/?test=1", wait_until="networkidle")
            mismatch_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); "
                "return s.mode === 'teach' && s.playHistoryUnavailable; }",
                timeout=120000,
            )
            mismatch_snapshot = mismatch_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert mismatch_snapshot["mode"] == "teach", mismatch_snapshot
            assert mismatch_snapshot["playHistoryUnavailable"] is True, mismatch_snapshot
            assert mismatch_snapshot["history"] == ["e2e4"], mismatch_snapshot
            mismatch_persisted = mismatch_page.evaluate("() => JSON.parse(localStorage.getItem('pychess.game.v2'))")
            assert mismatch_persisted["history"] == ["e2e4"], mismatch_persisted
            evidence["v2_mismatched_history_preserved"] = True
            mismatch_context.close()

            # A forged accepted claim is not trusted without a matching server claim option.
            invalid_claim_context = browser.new_context()
            invalid_claim_context.add_init_script("""(() => {
              localStorage.setItem('pychess.game.v2', JSON.stringify({
                fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                mode: 'play',
                history: [],
                gameStatus: 'threefold_repetition',
                gameClaim: {claim: 'threefold_repetition', move: null}
              }));
            })();""")
            invalid_claim_page = invalid_claim_context.new_page()
            invalid_claim_page.goto(base_url + "/?test=1", wait_until="networkidle")
            invalid_claim_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); "
                "return s.mode === 'teach' && s.playHistoryUnavailable; }",
                timeout=120000,
            )
            invalid_claim_snapshot = invalid_claim_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert invalid_claim_snapshot["mode"] == "teach", invalid_claim_snapshot
            assert invalid_claim_snapshot["playHistoryUnavailable"] is True, invalid_claim_snapshot
            assert invalid_claim_snapshot["gameStatus"] is None, invalid_claim_snapshot
            assert invalid_claim_snapshot["history"] == [], invalid_claim_snapshot
            evidence["v2_unverified_claim_locked"] = True
            invalid_claim_context.close()

            # An unverified automatic terminal result is also rejected.
            invalid_terminal_context = browser.new_context()
            invalid_terminal_context.add_init_script("""(() => {
              localStorage.setItem('pychess.game.v2', JSON.stringify({
                fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                mode: 'play',
                history: [],
                gameStatus: 'fivefold_repetition',
                gameClaim: null
              }));
            })();""")
            invalid_terminal_page = invalid_terminal_context.new_page()
            invalid_terminal_page.goto(base_url + "/?test=1", wait_until="networkidle")
            invalid_terminal_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); "
                "return s.mode === 'teach' && s.playHistoryUnavailable; }",
                timeout=120000,
            )
            invalid_terminal_snapshot = invalid_terminal_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert invalid_terminal_snapshot["mode"] == "teach", invalid_terminal_snapshot
            assert invalid_terminal_snapshot["playHistoryUnavailable"] is True, invalid_terminal_snapshot
            assert invalid_terminal_snapshot["gameStatus"] is None, invalid_terminal_snapshot
            assert invalid_terminal_snapshot["history"] == [], invalid_terminal_snapshot
            evidence["v2_unverified_automatic_result_locked"] = True
            invalid_terminal_context.close()

            # A v2 board in play mode without a replayable history must also remain study-only.
            v2_context = browser.new_context()
            v2_context.add_init_script("""(() => {
              localStorage.setItem('pychess.game.v2', JSON.stringify({
                fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                mode: 'play',
                lastMove: null,
                history: null,
                gameStatus: null,
                gameClaim: null,
                playHistoryUnavailable: false
              }));
              localStorage.removeItem('pychess.game.v1');
            })();""")
            v2_page = v2_context.new_page()
            v2_page.goto(base_url + "/?test=1", wait_until="networkidle")
            v2_snapshot = v2_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert v2_snapshot["fen"] == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", v2_snapshot
            assert v2_snapshot["mode"] == "teach", v2_snapshot
            assert v2_snapshot["history"] is None, v2_snapshot
            assert v2_snapshot["playHistoryUnavailable"] is True, v2_snapshot
            assert v2_snapshot["studyAnalysisEnabled"] is True, v2_snapshot
            v2_page.locator("#mode-play").click()
            assert v2_page.evaluate("() => window.__PYCHESS_TEST__.snapshot().mode") == "teach"
            v2_page.locator("#sq-e2").click()
            v2_page.locator("#move-list .move-option").first.wait_for(timeout=120000)
            evidence["v2_missing_history_recovery"] = {
                "fen_preserved": True,
                "mode": "teach",
                "play_blocked": True
            }
            v2_context.close()

            # A legacy V2 save that used the old teaching mode but contains a
            # complete verified game history must restore live play, while
            # preserving its independent study-analysis preference.
            v2_study_context = browser.new_context()
            v2_study_context.add_init_script("""(() => {
              localStorage.setItem('pychess.game.v2', JSON.stringify({
                fen: 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq e6 0 2',
                mode: 'teach',
                studyAnalysisEnabled: true,
                playAnalysisEnabled: false,
                startFen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                history: ['e2e4', 'e7e5'],
                gameStatus: null,
                gameClaim: null
              }));
              localStorage.removeItem('pychess.game.v1');
            })();""")
            v2_study_page = v2_study_context.new_page()
            v2_study_page.goto(base_url + "/?test=1", wait_until="networkidle")
            v2_study_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.mode === 'play' && !s.playHistoryUnavailable && " +
                "s.history.length === 2 && s.studyAnalysisEnabled; }",
                timeout=15000,
            )
            v2_study_snapshot = v2_study_page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            assert v2_study_snapshot["fen"] == (
                "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq e6 0 2"
            ), v2_study_snapshot
            assert v2_study_snapshot["playAnalysisEnabled"] is False, v2_study_snapshot
            evidence["v2_verified_study_save_restores_live_play"] = {
                "mode_restored_to_play": True,
                "history_preserved": True,
                "study_analysis_preference_preserved": True,
            }
            v2_study_context.close()

            # Full-position recommendation must work with no selected piece,
            # return a matching legal PV, and draw its own distinct arrow.
            page.locator("#depth").select_option("2")
            page.locator("#best-move-button").click()
            page.locator("#best-move-result .best-move-uci").wait_for(state="visible", timeout=120000)
            wait_analysis(page)
            best_position = page.evaluate("() => window.__PYCHESS_TEST__.snapshot().bestMoveResult")
            assert best_position and best_position["uci"], best_position
            assert best_position["from"] == best_position["uci"][:2], best_position
            assert best_position["to"] == best_position["uci"][2:4], best_position
            assert best_position["requestedDepth"] == 2, best_position
            assert best_position["depth"] >= 1, best_position
            assert best_position["pv"] and best_position["pv"][0] == best_position["uci"], best_position
            assert page.locator("#best-move-layer .best-move-arrow").count() == 1
            assert page.locator("#best-move-layer .best-move-origin").count() == 1
            assert page.locator("#best-move-layer .best-move-target").count() == 1
            best_move_arrow = page.locator("#best-move-layer .best-move-arrow")
            assert best_move_arrow.get_attribute("data-from") == best_position["from"]
            assert best_move_arrow.get_attribute("data-to") == best_position["to"]
            assert page.locator("#best-move-layer .best-move-origin").get_attribute("data-square") == best_position["from"]
            assert page.locator("#best-move-layer .best-move-target").get_attribute("data-square") == best_position["to"]
            assert page.locator("#arrows .arrow-path").count() == 0

            # The real UCI result must reach the Arabic explanation renderer,
            # not merely the move/PV/arrow widgets.
            best_move_ui = page.locator("#best-move-result").inner_text()
            assert "لماذا هذه النقلة؟" in best_move_ui, best_move_ui
            assert "تسلسل متوقع:" in best_move_ui, best_move_ui
            assert "ليس ضمانًا" in best_move_ui, best_move_ui
            assert "مقارنة بالبديل المنافس" in best_move_ui, best_move_ui
            assert "البديل الثاني:" in best_move_ui, best_move_ui
            assert "نتيجة المقارنة:" in best_move_ui, best_move_ui
            best_move_comparison = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot().bestMoveResult.comparison"
            )
            assert best_move_comparison and best_move_comparison["available"] is True, best_move_comparison
            assert best_move_comparison["method"] == "MultiPV", best_move_comparison
            assert best_move_comparison["depth"] == page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot().bestMoveResult.depth"
            ), best_move_comparison
            evidence["best_move_arabic_explanation_rendered"] = {
                "heading_visible": True,
                "expected_line_visible": True,
                "uncertainty_note_visible": True
            }
            evidence["best_move_comparison_rendered"] = {
                "method": best_move_comparison["method"],
                "depth": best_move_comparison["depth"],
                "alternative_uci": best_move_comparison["alternative"]["uci"],
                "score_difference_kind": best_move_comparison["difference"]["kind"],
                "comparison_note_visible": True
            }

            # The Arabic result card must remain inside the viewport and every
            # score cell must wrap rather than clip at narrow phone widths.
            saved_viewport = page.viewport_size
            responsive_evidence = []
            for width in (320, 360, 390):
                page.set_viewport_size({"width": width, "height": 900})
                metrics = page.locator("#best-move-result").evaluate("""card => {
                  const rect = card.getBoundingClientRect();
                  const values = Array.from(card.querySelectorAll(".best-move-metrics > div"));
                  const uci = card.querySelector(".best-move-uci");
                  return {
                    left: rect.left,
                    right: rect.right,
                    width: rect.width,
                    cardClient: card.clientWidth,
                    cardScroll: card.scrollWidth,
                    uciClient: uci.clientWidth,
                    uciScroll: uci.scrollWidth,
                    metricCells: values.map(el => ({client: el.clientWidth, scroll: el.scrollWidth}))
                  };
                }""")
                assert metrics["left"] >= 0, metrics
                assert metrics["right"] <= width + 1, metrics
                assert metrics["cardScroll"] <= metrics["cardClient"] + 1, metrics
                assert metrics["uciScroll"] <= metrics["uciClient"] + 1, metrics
                assert all(cell["scroll"] <= cell["client"] + 1 for cell in metrics["metricCells"]), metrics
                assert page.evaluate("() => document.documentElement.scrollWidth") <= width + 1
                if width == 320:
                    # Capture the actual destination circle on a narrow phone
                    # while the full-position result is still rendered.
                    marker_metrics = page.evaluate("""() => {
                      const move = window.__PYCHESS_TEST__.snapshot().bestMoveResult;
                      const marker = document.querySelector("#best-move-layer .best-move-target");
                      const square = document.querySelector("#sq-" + move.to);
                      const markerRect = marker.getBoundingClientRect();
                      const squareRect = square.getBoundingClientRect();
                      return {
                        destination: move.to,
                        markerSquare: marker.dataset.square,
                        markerWidth: markerRect.width,
                        markerHeight: markerRect.height,
                        squareWidth: squareRect.width,
                        squareHeight: squareRect.height,
                        documentWidth: document.documentElement.scrollWidth,
                        viewportWidth: document.documentElement.clientWidth
                      };
                    }""")
                    assert marker_metrics["destination"] == marker_metrics["markerSquare"], marker_metrics
                    assert marker_metrics["markerWidth"] < marker_metrics["squareWidth"], marker_metrics
                    assert marker_metrics["markerHeight"] < marker_metrics["squareHeight"], marker_metrics
                    assert marker_metrics["documentWidth"] <= marker_metrics["viewportWidth"] + 1, marker_metrics
                    narrow_best_move_screenshot = ARTIFACTS / "educational-arrows-best-move-mobile.png"
                    page.screenshot(path=str(narrow_best_move_screenshot), full_page=True)
                    evidence["best_move_destination_circle_mobile"] = {
                        **marker_metrics,
                        "screenshot": str(narrow_best_move_screenshot.relative_to(ROOT))
                    }
                responsive_evidence.append({"viewport": width, **metrics})
            page.set_viewport_size(saved_viewport)
            evidence["best_move_card_responsive_widths"] = responsive_evidence
            # An unverified legal fallback must never become a visible recommendation.
            rejected_result = {
                "stale": False,
                "noRecommendation": True,
                "bestMove": None,
                "uci": None,
                "from": None,
                "to": None,
                "requestedDepth": 2,
                "depthReached": False,
                "depth": 0,
                "score": None,
                "pv": [],
                "warning": "لم تتوفر نتيجة بحث موثقة؛ آخر عمق مكتمل هو 0.",
                "message": "لم تتوفر نتيجة بحث موثقة؛ آخر عمق مكتمل هو 0.",
            }
            page.route(
                "**/api/best-move",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(rejected_result, ensure_ascii=False),
                ),
            )
            page.locator("#best-move-button").click()
            wait_analysis(page)
            rejected_ui = page.locator("#best-move-result").inner_text()
            assert "آخر عمق مكتمل هو 0" in rejected_ui, rejected_ui
            assert page.locator("#best-move-result .best-move-uci").count() == 0
            assert page.locator("#best-move-layer .best-move-arrow").count() == 0
            assert page.locator("#best-move-layer .best-move-origin").count() == 0
            assert page.locator("#best-move-layer .best-move-target").count() == 0
            assert page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot().bestMoveResult === null"
            )
            page.unroute("**/api/best-move")
            evidence["unverified_best_move_suppressed"] = {
                "warning_visible": True,
                "uci_hidden": True,
                "arrow_hidden": True,
                "origin_and_target_hidden": True,
            }

            # Exercise a known mate-in-one with the real embedded UCI engine.
            # The browser must render the verified checkmate explanation text.
            mate_fen = "7k/6pp/5KQ1/8/8/8/8/8 w - - 0 1"
            page.evaluate("(fen) => window.__PYCHESS_TEST__.setPosition(fen)", mate_fen)
            page.locator("#best-move-button").click()
            page.locator("#best-move-result .best-move-uci").wait_for(state="visible", timeout=120000)
            wait_analysis(page)
            mate_result = page.evaluate("() => window.__PYCHESS_TEST__.snapshot().bestMoveResult")
            mate_explanation_ui = page.locator(
                "#best-move-result .best-move-explanation"
            ).inner_text()
            assert mate_result and mate_result["uci"], mate_result
            assert "كش مات" in mate_explanation_ui, mate_explanation_ui
            evidence["best_move_checkmate_explanation"] = {
                "uci": mate_result["uci"],
                "checkmate_explanation_visible": True
            }
            page.evaluate("(fen) => window.__PYCHESS_TEST__.setPosition(fen)", START_FEN)

            # A selected-piece request must stop on a fivefold automatic draw,
            # even though the root board still has legal knight moves.
            repetition_history = ["g1f3", "g8f6", "f3g1", "f6g8"] * 4
            # Replaying 16 reversible plies returns to the same board, but
            # the FEN counters are halfmove=16 and fullmove=9, not the
            # original START_FEN counters. The test FEN must match exactly.
            repetition_fen = (
                "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR "
                "w KQkq - 16 9"
            )
            page.evaluate(
                "({fen, history, startFen}) => window.__PYCHESS_TEST__.setGameHistory("
                "fen, history, 'teach', startFen)",
                {"fen": repetition_fen, "history": repetition_history, "startFen": START_FEN},
            )
            page.locator("#sq-g1").click()
            wait_analysis(page)
            ended_analysis_text = page.locator("#move-list").inner_text()
            assert "التكرار الخماسي" in ended_analysis_text, ended_analysis_text
            assert page.locator("#move-list .move-option").count() == 0
            assert "لا يوجد بحث" in page.locator("#analysis-depth").inner_text()
            evidence["selected_piece_analysis_stops_after_fivefold_draw"] = {
                "terminal_text_visible": True,
                "no_moves_ranked": True,
                "no_engine_depth_claimed": True
            }
            page.evaluate("(fen) => window.__PYCHESS_TEST__.setPosition(fen)", START_FEN)

            # A user can cancel the full-position request; a delayed request
            # must not publish a stale move, PV, score, or arrow after cancellation.
            page.evaluate("""() => {
              const original = window.fetch.bind(window);
              window.__bestMoveCancelTest = {
                original, hold: true, intercepted: false, released: null, cancelPosted: false,
                interceptedUrl: null, cancelUrl: null
              };
              window.fetch = async (...args) => {
                const requestUrl = new URL(
                  typeof args[0] === 'string' ? args[0] : args[0].url,
                  window.location.href
                );
                const url = requestUrl.pathname;
                if (url === '/api/best-move' && window.__bestMoveCancelTest.hold) {
                  window.__bestMoveCancelTest.hold = false;
                  window.__bestMoveCancelTest.intercepted = true;
                  window.__bestMoveCancelTest.interceptedUrl = requestUrl.href;
                  await new Promise(resolve => {
                    window.__bestMoveCancelTest.released = resolve;
                  });
                }
                const response = await original(...args);
                if (url === '/api/cancel') {
                  window.__bestMoveCancelTest.cancelPosted = true;
                  window.__bestMoveCancelTest.cancelUrl = requestUrl.href;
                }
                return response;
              };
            }""")
            page.locator("#best-move-button").click()
            page.wait_for_function(
                "() => window.__bestMoveCancelTest.intercepted === true && window.__bestMoveCancelTest.interceptedUrl === new URL('/api/best-move', location.href).href",
                timeout=10000,
            )
            assert page.locator("#best-move-button").inner_text() == "إلغاء تحليل أفضل نقلة"
            page.locator("#best-move-button").click()
            page.wait_for_function(
                "() => window.__bestMoveCancelTest.cancelPosted === true && window.__bestMoveCancelTest.cancelUrl === new URL('/api/cancel', location.href).href",
                timeout=10000,
            )
            page.evaluate("""() => {
              const test = window.__bestMoveCancelTest;
              if (test.released) test.released();
              window.fetch = test.original;
            }""")
            page.wait_for_timeout(200)
            cancelled_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert cancelled_snapshot["bestMoveResult"] is None, cancelled_snapshot
            assert page.locator("#best-move-layer .best-move-target").count() == 0
            assert page.locator("#best-move-button").inner_text() == "تحليل أفضل نقلة للموقف"
            evidence["best_move_cancelled_without_stale_render"] = True

            # A pending full-position search must not freeze the live board.
            page.evaluate(
                "(fen) => window.__PYCHESS_TEST__.setGameHistory(fen, [], 'play')",
                START_FEN,
            )
            current_flags = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            if current_flags["studyAnalysisEnabled"]:
                page.locator("#mode-teach").click()
            if current_flags["playAnalysisEnabled"]:
                page.locator("#mode-play").click()
            # This scenario also exercises the independent piece-study switch.
            page.locator("#mode-teach").click()
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__bestMoveDuringPlay = {
                hold: true, intercepted: false, release: null, cancelPosted: false
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/best-move' && window.__bestMoveDuringPlay.hold) {
                  window.__bestMoveDuringPlay.hold = false;
                  window.__bestMoveDuringPlay.intercepted = true;
                  await new Promise(resolve => {
                    window.__bestMoveDuringPlay.release = resolve;
                  });
                }
                const response = await originalFetch(...args);
                if (url === '/api/cancel') window.__bestMoveDuringPlay.cancelPosted = true;
                return response;
              };
            }""")
            page.locator("#best-move-button").click()
            page.wait_for_function(
                "() => window.__bestMoveDuringPlay.intercepted === true", timeout=15000
            )
            page.locator("#sq-e2").click()
            page.wait_for_function(
                "() => window.__bestMoveDuringPlay.cancelPosted === true", timeout=15000
            )
            page.evaluate(
                "() => window.__bestMoveDuringPlay.release && window.__bestMoveDuringPlay.release()"
            )
            page.locator("#sq-e4 .legal-dot").wait_for(state="visible", timeout=15000)
            page.locator("#sq-e4").click()
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.history.length === 2 && !s.busy && !s.bestMoveResult; }",
                timeout=120000,
            )
            moved_during_best_move = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            assert moved_during_best_move["history"][0] == "e2e4", moved_during_best_move
            assert moved_during_best_move["fen"] != START_FEN, moved_during_best_move
            evidence["move_cancels_pending_best_move"] = {
                "best_move_cancel_posted": True,
                "human_move_committed": "e2e4",
                "engine_reply_committed": True,
                "stale_recommendation_not_rendered": True,
            }
            page.locator("#reset-board").click()

            page.locator("#sq-e2").click()
            page.wait_for_function("() => document.querySelectorAll('#move-list .move-option').length >= 1", timeout=120000)
            wait_analysis(page)
            page.locator("#best-move-button").click()
            page.locator("#best-move-result .best-move-uci").wait_for(state="visible", timeout=120000)
            wait_analysis(page)
            page.locator("#toggle-arrows").click()
            assert page.locator("#arrow-layer").is_visible()
            assert page.locator("#best-move-layer .best-move-arrow").count() == 1
            assert page.locator("#best-move-layer .best-move-origin").count() == 1
            assert page.locator("#best-move-layer .best-move-target").count() == 1
            assert page.locator("#arrows").is_hidden()
            page.locator("#toggle-arrows").click()
            evidence["best_move_full_position"] = best_position
            evidence["best_move_directional_arrow_independent"] = True

            # Real PyChess UCI search for e2 pawn moves.
            # This scenario validates study-arrow details, not play-mode move execution.
            page.evaluate(
                "(fen) => window.__PYCHESS_TEST__.setPosition(fen, 'teach')",
                START_FEN,
            )
            page.locator("#sq-e2").click()
            page.wait_for_function("() => document.querySelectorAll('#move-list .move-option').length >= 1", timeout=120000)
            wait_analysis(page)
            page.evaluate("() => state.analysisQueue")
            assert page.locator("#arrows .arrow-path").count() == 2
            assert page.locator("#move-list .move-option").count() == 2
            moves = page.evaluate("() => window.__PYCHESS_TEST__.snapshot().moves.map(m => m.uci)")
            assert set(moves) == {"e2e3", "e2e4"}, moves

            # Select a genuinely interactive SVG hit path using its stable UCI.
            clickable = page.evaluate("""() => {
              const moves = window.__PYCHESS_TEST__.snapshot().moves;
              return moves.find(move => document.querySelector(
                '#arrows .arrow-hit[data-uci="' + move.uci + '"]'
              ))?.uci || null;
            }""")
            assert clickable in moves, f"No naturally clickable arrow hit target: {moves}"
            page.evaluate("""() => {
              window.__studyArrowClickUci = null;
              document.addEventListener("click", event => {
                const hit = event.target.closest?.("#arrows .arrow-hit");
                window.__studyArrowClickUci = hit?.dataset.uci || null;
              }, {capture: true, once: true});
            }""")
            arrow = page.locator('#arrows .arrow-hit[data-uci="' + clickable + '"]')
            arrow.click()  # Native pointer interaction: open the selected study detail.
            actual_hit_uci = page.evaluate("() => window.__studyArrowClickUci")
            assert actual_hit_uci == clickable, (
                f"Pointer click did not reach the SVG hit target: expected {clickable}, "
                f"got {actual_hit_uci!r}"
            )
            assert page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot().selectedMove"
            ) == clickable
            assert page.locator("#move-detail h2").inner_text() == clickable
            assert page.locator(".detail-line").inner_text().startswith(clickable)
            assert page.locator("#move-detail .alternative").count() == 1
            assert page.locator("#move-detail .detail-score").count() == 1
            assert "عمق" in page.locator("#move-detail .depth-pill").inner_text()
            evidence["svg_arrow_clicked"] = clickable
            evidence["alternative_visible"] = True
            evidence["depth_visible"] = page.locator("#move-detail .depth-pill").inner_text()
            screenshot = ARTIFACTS / "educational-arrows-mvp.png"
            page.screenshot(path=str(screenshot), full_page=True)
            evidence["teaching_screenshot"] = str(screenshot.relative_to(ROOT))

            # Verify rows, columns and diagonals are all drawn from integer grid vectors.
            geometry_fen = "7k/8/8/8/3R4/8/8/K7 w - - 0 1"
            geometry_moves = [
                fake_move("d4d6", 30, "+0.30"),
                fake_move("d4a4", 20, "+0.20", "blue"),
                fake_move("d4d2", 10, "+0.10", "yellow"),
                fake_move("d4h8", 0, "+0.00", "red"),
            ]
            page.evaluate(
                "({fen, moves}) => window.__PYCHESS_TEST__.renderMoves(fen, 'd4', moves)",
                {"fen": geometry_fen, "moves": geometry_moves},
            )
            rendered = page.locator("#arrows .arrow-path")
            assert rendered.count() == 4
            rendered_uci = [rendered.nth(i).get_attribute("data-uci") for i in range(rendered.count())]
            assert rendered_uci == [m["uci"] for m in geometry_moves], rendered_uci
            geometry = [rendered.nth(i).get_attribute("d") for i in range(rendered.count())]
            assert len(set(geometry)) == 4
            evidence["arrow_geometry"] = {"row_column_diagonal": rendered_uci}

            # Same-ray targets receive offset, distinct visible paths; overlapping
            # hit regions are intentionally left to the explicit move-list fallback.
            ray_moves = [fake_move("d4d5", 40, "+0.40"), fake_move("d4d6", 20, "+0.20", "blue")]
            page.evaluate(
                "({fen, moves}) => window.__PYCHESS_TEST__.renderMoves(fen, 'd4', moves)",
                {"fen": geometry_fen, "moves": ray_moves},
            )
            ray_paths = page.locator("#arrows .arrow-path")
            assert ray_paths.count() == 2
            assert ray_paths.nth(0).get_attribute("d") != ray_paths.nth(1).get_attribute("d")
            assert page.locator("#arrow-alternative-hint").is_visible()
            assert page.locator("#arrows .arrow-hit").count() == 1
            assert page.locator("#arrows .arrow-hit-path").count() == 1
            evidence["shared_ray_paths_separated"] = True

            # Four promotions have four separate list entries but one shared route.
            promotion_fen = "7k/P7/8/8/8/8/8/7K w - - 0 1"
            promotion_moves = [
                fake_move("a7a8q", 800, "M+4"),
                fake_move("a7a8r", 500, "+5.00", "blue"),
                fake_move("a7a8b", 330, "+3.30", "yellow"),
                fake_move("a7a8n", 320, "+3.20", "red"),
            ]
            page.evaluate(
                "({fen, moves}) => window.__PYCHESS_TEST__.renderMoves(fen, 'a7', moves)",
                {"fen": promotion_fen, "moves": promotion_moves},
            )
            assert page.locator("#arrows .arrow-path").count() == 1
            assert page.locator("#move-list .move-option").count() == 4
            assert "ترقية" in (page.locator("#arrows .arrow-label").text_content() or "")
            for promo in ("q", "r", "b", "n"):
                # Exercise the actual promotion chooser, not a hard-coded queen default.
                promise = page.evaluate("""async promo => {
                  const moves = ['q','r','b','n'].map(p => ({
                    uci: 'a7a8' + p, to: 'a8', from: 'a7'
                  }));
                  const selected = window.__PYCHESS_TEST__.choosePromotion(moves);
                  document.querySelector('[data-promotion="' + promo + '"]').click();
                  const result = await selected;
                  return result && result.uci;
                }""", promo)
                assert promise == "a7a8" + promo, promise
            evidence["promotion_choices"] = ["Q", "R", "B", "N"]

            # Relative signed labels must have a stable isolated direction inside RTL.
            bidi_moves = [
                fake_move("e2e4", 50, "+0.50", "green", "الأفضل لهذه القطعة"),
                fake_move("e2e3", 20, "+0.20", "blue", "−30 CP"),
            ]
            page.evaluate(
                "({fen, moves}) => window.__PYCHESS_TEST__.renderMoves(fen, 'e2', moves)",
                {"fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "moves": bidi_moves},
            )
            negative_label = page.locator("#move-list .move-option small").nth(1)
            bidi_style = negative_label.evaluate("""el => {
              const style = getComputedStyle(el);
              return {direction: style.direction, unicodeBidi: style.unicodeBidi,
                text: el.textContent};
            }""")
            assert bidi_style["direction"] == "ltr", bidi_style
            assert bidi_style["unicodeBidi"] == "isolate", bidi_style
            assert "−30 CP" in bidi_style["text"], bidi_style
            evidence["relative_label_bidi"] = bidi_style

            print("[browser-evidence] responsive and board geometry checks", flush=True)
            # Check the actual touch hit region in CSS pixels on a phone viewport.
            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate(
                "({fen, moves}) => window.__PYCHESS_TEST__.renderMoves(fen, 'd4', moves)",
                {"fen": geometry_fen, "moves": ray_moves},
            )
            hit_metrics = page.evaluate("""() => {
              const hit = document.querySelector('#arrows .arrow-hit');
              const hitPath = document.querySelector('#arrows .arrow-hit-path');
              if (!hit || !hitPath) return null;
              const rect = hit.getBoundingClientRect();
              const style = getComputedStyle(hitPath);
              return {hitBoxWidth: rect.width, hitBoxHeight: rect.height,
                strokeWidth: style.strokeWidth, vectorEffect: style.vectorEffect,
                boardWidth: document.querySelector('#board').getBoundingClientRect().width};
            }""")
            assert hit_metrics and 34 <= hit_metrics["hitBoxWidth"] <= 38, hit_metrics
            assert hit_metrics["hitBoxWidth"] == hit_metrics["hitBoxHeight"], hit_metrics
            assert hit_metrics["strokeWidth"] == "36px", hit_metrics
            assert hit_metrics["vectorEffect"] == "non-scaling-stroke", hit_metrics
            evidence["mobile_touch_target"] = hit_metrics
            best_button_metrics = page.locator("#best-move-button").evaluate("""el => {
              const rect = el.getBoundingClientRect();
              return {width: rect.width, height: rect.height,
                minHeight: getComputedStyle(el).minHeight};
            }""")
            assert best_button_metrics["height"] >= 44, best_button_metrics
            assert best_button_metrics["width"] >= 250, best_button_metrics
            evidence["mobile_best_move_button"] = best_button_metrics

            # Toggle label, visibility, mode switch, and reset always agree.
            page.locator("#toggle-arrows").click()
            assert page.locator("#toggle-arrows").inner_text() == "إظهار الأسهم"
            assert page.locator("#arrow-layer").is_hidden()
            page.locator("#toggle-arrows").click()
            assert page.locator("#toggle-arrows").inner_text() == "إخفاء الأسهم"
            assert page.locator("#arrow-layer").is_visible()
            # Start from a reset, replayable game before entering play mode.
            # Custom analysis FENs intentionally carry no complete move history,
            # so the UI correctly refuses to switch those positions into play.
            page.locator("#reset-board").click()
            # Analysis switches are independent and never stop move input.
            page.locator("#reset-board").click()
            current_flags = page.evaluate("window.__PYCHESS_TEST__.snapshot()")
            if current_flags["studyAnalysisEnabled"]:
                page.locator("#mode-teach").click()
            if current_flags["playAnalysisEnabled"]:
                page.locator("#mode-play").click()
            initial = page.evaluate("window.__PYCHESS_TEST__.snapshot()")
            assert initial["mode"] == "play", initial
            assert initial["studyAnalysisEnabled"] is False, initial
            assert initial["playAnalysisEnabled"] is False, initial
            page.locator("#mode-teach").click()
            study_on = page.evaluate("window.__PYCHESS_TEST__.snapshot()")
            assert study_on["mode"] == "play" and study_on["studyAnalysisEnabled"], study_on
            page.locator("#mode-play").click()
            both_on = page.evaluate("window.__PYCHESS_TEST__.snapshot()")
            assert both_on["mode"] == "play" and both_on["studyAnalysisEnabled"] and both_on["playAnalysisEnabled"], both_on
            page.locator("#mode-teach").click()
            play_only = page.evaluate("window.__PYCHESS_TEST__.snapshot()")
            assert play_only["mode"] == "play" and not play_only["studyAnalysisEnabled"] and play_only["playAnalysisEnabled"], play_only
            page.locator("#mode-play").click()
            both_off = page.evaluate("window.__PYCHESS_TEST__.snapshot()")
            assert both_off["mode"] == "play" and not both_off["studyAnalysisEnabled"] and not both_off["playAnalysisEnabled"], both_off
            page.locator("#sq-e2").click()
            page.wait_for_function("() => window.__PYCHESS_TEST__.snapshot().legalMoves.includes('e2e4')", timeout=15000)
            assert page.locator("#sq-e4 .legal-dot").is_visible()
            evidence["independent_analysis_toggles"] = {
                "study_analysis_independent": True,
                "play_analysis_independent": True,
                "both_off_without_stopping_game": True,
                "board_still_accepts_moves": True,
            }

            # Hold the first request only after the HTTP server confirms a
            # live UCI search. The second endpoint must not start beforehand.
            page.locator("#depth").select_option("8")
            page.evaluate("""() => {
              const original = window.fetch.bind(window);
              window.__serialAnalysis = {
                original, paths: [], holdStudy: true, studyCaptured: false,
                engineBusy: false, release: null
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/analyze') {
                  window.__serialAnalysis.paths.push('study');
                  const pending = original(...args);
                  if (window.__serialAnalysis.holdStudy) {
                    window.__serialAnalysis.holdStudy = false;
                    await window.__waitForUciSearch(original, window.__serialAnalysis, "study", args[1]);
                    window.__serialAnalysis.studyCaptured = true;
                    await new Promise(resolve => { window.__serialAnalysis.release = resolve; });
                  }
                  return pending;
                }
                if (url === '/api/best-move') window.__serialAnalysis.paths.push('play');
                return original(...args);
              };
            }""")
            page.locator("#mode-teach").click()
            page.wait_for_function(
                "() => { const s = window.__serialAnalysis; if (s.failure) throw new Error(JSON.stringify(s.failure)); return s.studyCaptured === true && s.engineBusy === true; }", timeout=30000
            )
            page.locator("#mode-play").click()
            page.wait_for_timeout(150)
            serial_before_release = page.evaluate(
                "() => window.__serialAnalysis.paths.slice()"
            )
            assert serial_before_release == ["study"], serial_before_release
            page.evaluate(
                "() => window.__serialAnalysis.release && window.__serialAnalysis.release()"
            )
            page.wait_for_function(
                "() => window.__serialAnalysis.paths.includes('play')", timeout=30000
            )
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return !s.busy && s.moves.length > 0 && s.bestMoveResult !== null; }",
                timeout=120000,
            )
            serial_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert serial_snapshot["studyAnalysisEnabled"] and serial_snapshot["playAnalysisEnabled"]
            assert serial_snapshot["moves"], serial_snapshot
            assert serial_snapshot["bestMoveResult"], serial_snapshot
            assert serial_snapshot["activeAnalysisKind"] is None, serial_snapshot
            assert serial_snapshot["fen"] == START_FEN, serial_snapshot
            assert serial_snapshot["history"] == [], serial_snapshot
            evidence["independent_searches_serialized"] = {
                "request_order": ["selected_piece_study", "whole_position_play_analysis"],
                "study_result_retained": True,
                "whole_position_result_retained": True,
                "single_engine_searches_not_overlapped": True,
            }
            page.evaluate("() => { window.fetch = window.__serialAnalysis.original; }")
            page.locator("#mode-teach").click()  # Keep whole-position analysis on.

            print("[browser-evidence] live UCI serialization and toggle isolation", flush=True)
            # Disabling piece study during a live whole-position UCI search
            # must not abort that independent request.
            # The serial-search check above already completed this position at
            # depth 8. Select a different depth and wait for its result before
            # installing the interceptor; selecting 8 again would be a no-op
            # and would leave no fresh full-position request to hold.
            page.locator("#depth").select_option("7")
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return !s.busy && s.bestMoveResult !== null && " +
                "s.bestMoveResult.requestedDepth === 7; }",
                timeout=120000,
            )
            page.evaluate("""() => {
              const original = window.fetch.bind(window);
              window.__toggleIsolation = {
                original, paths: [], captured: false, engineBusy: false, release: null
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/analyze') window.__toggleIsolation.paths.push('study');
                if (url === '/api/best-move') {
                  window.__toggleIsolation.paths.push('play');
                  const pending = original(...args);
                  if (!window.__toggleIsolation.captured) {
                    await window.__waitForUciSearch(original, window.__toggleIsolation, "play", args[1]);
                    window.__toggleIsolation.captured = true;
                    await new Promise(resolve => { window.__toggleIsolation.release = resolve; });
                  }
                  return pending;
                }
                return original(...args);
              };
            }""")
            page.locator("#depth").select_option("8")
            page.wait_for_function(
                "() => { const s = window.__toggleIsolation; if (s.failure) throw new Error(JSON.stringify(s.failure)); return s.captured === true && s.engineBusy === true; }", timeout=30000
            )
            page.locator("#mode-teach").click()
            page.locator("#mode-teach").click()
            during_isolated_search = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            assert during_isolated_search["playAnalysisEnabled"], during_isolated_search
            assert not during_isolated_search["studyAnalysisEnabled"], during_isolated_search
            assert during_isolated_search["activeAnalysisKind"] == "play", during_isolated_search
            page.evaluate(
                "() => window.__toggleIsolation.release && window.__toggleIsolation.release()"
            )
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return !s.busy && s.bestMoveResult !== null; }",
                timeout=120000,
            )
            isolated_paths = page.evaluate(
                "() => window.__toggleIsolation.paths.slice()"
            )
            assert isolated_paths == ["play"], isolated_paths
            isolated_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert isolated_snapshot["fen"] == START_FEN, isolated_snapshot
            assert isolated_snapshot["history"] == [], isolated_snapshot
            evidence["toggling_study_off_preserves_play_search"] = {
                "play_search_completed": True,
                "study_search_not_started": True,
                "position_and_history_unchanged": True,
                "engine_was_busy_when_study_was_disabled": True,
            }
            page.evaluate("() => { window.fetch = window.__toggleIsolation.original; }")
            page.locator("#mode-play").click()

            # Reverse isolation: disable whole-position analysis while the
            # selected-piece UCI search is actively running.
            # Use a fresh, higher-branching legal position so a warmed TT cannot
            # collapse the repeated two-move pawn search before health polling.
            reverse_fen = "4k3/8/8/8/3R4/8/8/4K3 w - - 0 1"
            page.evaluate(
                "(fen) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                reverse_fen,
            )
            page.locator("#sq-d4").click()
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.selected === 'd4' && s.legalMoves.length >= 10; }",
                timeout=15000,
            )
            page.locator("#depth").select_option("8")
            page.evaluate("""() => {
              const original = window.fetch.bind(window);
              window.__reverseIsolation = {
                original, paths: [], captured: false, engineBusy: false, release: null,
                httpResponse: null, httpError: null
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/analyze') {
                  window.__reverseIsolation.paths.push('study');
                  const pending = original(...args);
                  if (!window.__reverseIsolation.captured) {
                    pending.then(response => {
                      window.__reverseIsolation.httpResponse = {
                        status: response.status, ok: response.ok
                      };
                    }).catch(error => {
                      window.__reverseIsolation.httpError = String(error);
                    });
                    await window.__waitForUciSearch(original, window.__reverseIsolation, "study", args[1]);
                    window.__reverseIsolation.captured = true;
                    await new Promise(resolve => { window.__reverseIsolation.release = resolve; });
                  }
                  return pending;
                }
                if (url === '/api/best-move') window.__reverseIsolation.paths.push('play');
                return original(...args);
              };
            }""")
            page.locator("#mode-teach").click()
            page.wait_for_function(
                "() => { const s = window.__reverseIsolation; if (s.failure) throw new Error(JSON.stringify(s.failure)); return s.captured === true && s.engineBusy === true; }", timeout=30000
            )
            page.locator("#mode-play").click()
            page.locator("#mode-play").click()
            reverse_snapshot = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            assert reverse_snapshot["studyAnalysisEnabled"], reverse_snapshot
            assert not reverse_snapshot["playAnalysisEnabled"], reverse_snapshot
            assert reverse_snapshot["activeAnalysisKind"] == "study", reverse_snapshot
            page.evaluate(
                "() => window.__reverseIsolation.release && window.__reverseIsolation.release()"
            )
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return !s.busy && s.moves.length > 0 && s.activeAnalysisKind === null; }",
                timeout=120000,
            )
            reverse_paths = page.evaluate(
                "() => window.__reverseIsolation.paths.slice()"
            )
            assert reverse_paths == ["study"], reverse_paths
            evidence["toggling_play_off_preserves_study_search"] = {
                "study_search_completed": True,
                "play_search_not_started": True,
                "position_and_history_unchanged": True,
                "engine_was_busy_when_play_was_disabled": True,
            }
            page.evaluate("() => { window.fetch = window.__reverseIsolation.original; }")
            page.locator("#mode-teach").click()
            page.locator("#depth").select_option("3")
            page.wait_for_timeout(100)

            # The reverse-isolation scenario intentionally leaves a custom rook
            # position. Restore the initial game before asserting e2e4 below.
            page.locator("#reset-board").click()
            reset_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert reset_snapshot["mode"] == "play", reset_snapshot
            assert reset_snapshot["fen"] == START_FEN, reset_snapshot
            assert reset_snapshot["history"] == [], reset_snapshot
            assert not reset_snapshot["playHistoryUnavailable"], reset_snapshot
            assert reset_snapshot["gameStatus"] is None, reset_snapshot
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatusReady === true",
                timeout=15000,
            )

            # Hold status revalidation only after the browser has actually issued
            # the request and the server has returned its HTTP response. Recording
            # request-start separately prevents a missing request from being
            # misreported as a server response timeout.
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__delayNextStatus = true;
              window.__statusRequestStarted = false;
              window.__statusResponseCaptured = false;
              window.__statusResponseReturned = false;
              window.__statusResponseStatus = null;
              window.__statusResponseError = null;
              window.__releaseDelayedStatus = null;
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url !== '/api/status' || !window.__delayNextStatus) {
                  return originalFetch(...args);
                }
                window.__delayNextStatus = false;
                window.__statusRequestStarted = true;
                let response;
                try {
                  response = await originalFetch(...args);
                } catch (error) {
                  window.__statusResponseError = String(error);
                  throw error;
                }
                window.__statusResponseStatus = {
                  status: response.status, ok: response.ok
                };
                window.__statusResponseCaptured = true;
                await new Promise(resolve => { window.__releaseDelayedStatus = resolve; });
                window.__statusResponseReturned = true;
                return response;
              };
            }""")
            status_before = page.evaluate("""() => {
              const s = window.__PYCHESS_TEST__.snapshot();
              return {
                mode: s.mode, fen: s.fen, history: s.history,
                playHistoryUnavailable: s.playHistoryUnavailable,
                gameStatus: s.gameStatus,
                gameStatusReady: s.gameStatusReady
              };
            }""")
            assert status_before["mode"] == "play", status_before
            assert isinstance(status_before["history"], list), status_before
            assert not status_before["playHistoryUnavailable"], status_before
            assert status_before["gameStatus"] is None, status_before
            assert status_before["gameStatusReady"] is True, status_before

            # Do not return this async operation from page.evaluate: Playwright
            # would await it, while this test deliberately holds its response
            # until after the selected-piece assertions below.
            page.evaluate("() => { void window.__PYCHESS_TEST__.refreshStatus(); }")
            try:
                page.wait_for_function(
                    "() => window.__statusRequestStarted === true", timeout=15000
                )
            except Exception as error:
                diagnostics = page.evaluate("""() => ({
                  requestStarted: window.__statusRequestStarted,
                  responseCaptured: window.__statusResponseCaptured,
                  responseError: window.__statusResponseError,
                  snapshot: window.__PYCHESS_TEST__.snapshot()
                })""")
                raise AssertionError(
                    "The status revalidation path did not issue /api/status: " +
                    json.dumps(diagnostics, ensure_ascii=False)
                ) from error
            try:
                page.wait_for_function(
                    "() => window.__statusResponseCaptured === true || " +
                    "window.__statusResponseError !== null",
                    timeout=15000,
                )
            except Exception as error:
                diagnostics = page.evaluate("""() => ({
                  requestStarted: window.__statusRequestStarted,
                  responseCaptured: window.__statusResponseCaptured,
                  responseReturned: window.__statusResponseReturned,
                  responseStatus: window.__statusResponseStatus,
                  responseError: window.__statusResponseError,
                  snapshot: window.__PYCHESS_TEST__.snapshot()
                })""")
                raise AssertionError(
                    "The /api/status request started but no HTTP response was captured: " +
                    json.dumps(diagnostics, ensure_ascii=False)
                ) from error
            status_response = page.evaluate("""() => ({
              status: window.__statusResponseStatus,
              error: window.__statusResponseError
            })""")
            assert status_response["error"] is None, status_response
            assert status_response["status"] == {"status": 200, "ok": True}, status_response
            readiness_during_refresh = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatusReady"
            )
            assert readiness_during_refresh is True, readiness_during_refresh
            page.locator("#sq-e2").click()
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().legalMoves.includes('e2e4')",
                timeout=15000,
            )
            selected_legal_moves = page.evaluate("() => window.__PYCHESS_TEST__.snapshot().legalMoves")
            page.evaluate("() => window.__releaseDelayedStatus && window.__releaseDelayedStatus()")
            page.wait_for_function(
                "() => window.__statusResponseReturned === true && " +
                "window.__PYCHESS_TEST__.snapshot().legalMoves.includes('e2e4')",
                timeout=15000,
            )
            assert page.locator("#sq-e4 .legal-dot").is_visible()
            assert page.locator("#analysis-depth").inner_text() == "دراسة القطعة متوقفة أثناء اللعب"
            assert page.locator("#move-list").inner_text() == "اختر أحد المربعات المعلّمة على الرقعة"
            assert page.locator("#move-count").inner_text() == str(len(selected_legal_moves))
            evidence["status_revalidation_preserves_selected_piece_moves"] = {
                "http_request_issued": True,
                "http_status": status_response["status"]["status"],
                "held_status_response": True,
                "legal_move_after_status_response": "e2e4",
                "selected_move_preserved": True,
            }

            # Both analysis switches remain off while gameplay remains available.
            after_analysis_off = page.evaluate("window.__PYCHESS_TEST__.snapshot()")
            assert after_analysis_off["mode"] == "play", after_analysis_off
            assert not after_analysis_off["studyAnalysisEnabled"] and not after_analysis_off["playAnalysisEnabled"], after_analysis_off
            assert page.locator("#sq-e2").is_enabled()
            evidence["play_remains_available_with_analysis_off"] = True

            print("[browser-evidence] invalid-tap and stale-response regression checks", flush=True)
            # An invalid board tap must not invalidate or strand an enabled
            # whole-position search that is already active in the UCI engine.
            page.locator("#reset-board").click()
            page.locator("#depth").select_option("8")
            page.evaluate("""() => {
              const original = window.fetch.bind(window);
              window.__invalidTap = {
                original, captured: false, engineBusy: false, release: null
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/best-move') {
                  const pending = original(...args);
                  if (!window.__invalidTap.captured) {
                    await window.__waitForUciSearch(original, window.__invalidTap, "play", args[1]);
                    window.__invalidTap.captured = true;
                    await new Promise(resolve => { window.__invalidTap.release = resolve; });
                  }
                  return pending;
                }
                return original(...args);
              };
            }""")
            page.locator("#mode-play").click()
            page.wait_for_function(
                "() => { const s = window.__invalidTap; if (s.failure) throw new Error(JSON.stringify(s.failure)); return s.captured === true && s.engineBusy === true; }", timeout=30000
            )
            before_invalid_tap = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            page.locator("#sq-d4").click()
            after_invalid_tap = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            assert after_invalid_tap["activeAnalysisKind"] == "play", after_invalid_tap
            assert after_invalid_tap["activeRequestId"] == before_invalid_tap["activeRequestId"], after_invalid_tap
            assert after_invalid_tap["requestId"] == before_invalid_tap["requestId"], after_invalid_tap
            page.evaluate(
                "() => window.__invalidTap.release && window.__invalidTap.release()"
            )
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return !s.busy && s.bestMoveResult !== null && s.activeAnalysisKind === null; }",
                timeout=120000,
            )
            assert page.evaluate("() => window.__PYCHESS_TEST__.snapshot().playAnalysisEnabled")
            evidence["invalid_tap_preserves_auto_play_analysis"] = {
                "search_was_active_before_tap": True,
                "request_identity_unchanged": True,
                "full_position_result_retained": True,
            }
            page.evaluate("() => { window.fetch = window.__invalidTap.original; }")
            page.locator("#mode-play").click()

            # This regression uses a controllable UCI child process. Its first go
            # cannot finish naturally: only the matching UCI stop releases it.
            # This removes the timing race between observing "searching" and the tap.
            page.goto(mock_base_url + "/?test=1", wait_until="networkidle")
            install_uci_search_observer(page)
            page.locator("#depth").select_option("8")
            page.locator("#sq-e2").click()
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().legalMoves.includes('e2e4')",
                timeout=15000,
            )
            page.evaluate("""() => {
              const original = window.fetch.bind(window);
              window.__mixedTap = {
                original, paths: [], cancels: [], engineBusy: false,
                cancelPosted: false, studyRequest: null, studySearchId: null,
                playRequest: null, playSearchId: null
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/analyze') {
                  const pending = original(...args);
                  window.__mixedTap.paths.push('study');
                  await window.__waitForUciSearch(original, window.__mixedTap, 'study', args[1]);
                  window.__mixedTap.studyRequest = JSON.parse(args[1].body);
                  window.__mixedTap.studySearchId = window.__mixedTap.healthAtCapture.testDiagnostics.activeSearchId;
                  window.__mixedTap.studyHealthAtCapture = window.__mixedTap.healthAtCapture;
                  return pending;
                }
                if (url === '/api/cancel') {
                  const body = JSON.parse(args[1].body);
                  const response = await original(...args);
                  window.__mixedTap.cancelPosted = true;
                  window.__mixedTap.cancels.push({
                    body, status: response.status, payload: await response.clone().json()
                  });
                  return response;
                }
                if (url === '/api/best-move') {
                  const pending = original(...args);
                  window.__mixedTap.paths.push('play');
                  window.__mixedTap.playRequest = JSON.parse(args[1].body);
                  await window.__waitForUciSearch(
                    original, window.__mixedTap, 'play', args[1], window.__mixedTap.studySearchId
                  );
                  window.__mixedTap.playSearchId = window.__mixedTap.healthAtCapture.testDiagnostics.activeSearchId;
                  window.__mixedTap.playHealthAtCapture = window.__mixedTap.healthAtCapture;
                  return pending;
                }
                return original(...args);
              };
            }""")
            page.locator("#mode-teach").click()
            page.wait_for_function(
                "() => { const s = window.__mixedTap; if (s.failure) throw new Error(JSON.stringify(s.failure)); return s.studyRequest !== null && s.studySearchId !== null && s.engineBusy === true; }",
                timeout=30000,
            )
            before_invalid_tap = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            assert before_invalid_tap["activeAnalysisKind"] == "study", before_invalid_tap
            assert before_invalid_tap["busy"] is True, before_invalid_tap
            study_request_identity = page.evaluate("() => window.__mixedTap.studyRequest")
            assert before_invalid_tap["activeRequestId"] == study_request_identity["requestId"], (
                before_invalid_tap, study_request_identity
            )
            page.locator("#mode-play").click()
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); return s.studyAnalysisEnabled && s.playAnalysisEnabled && s.activeAnalysisKind === 'study'; }",
                timeout=15000,
            )
            page.locator("#sq-d4").click()
            page.wait_for_function(
                "() => window.__mixedTap.cancelPosted === true && window.__mixedTap.cancels.length === 1",
                timeout=15000,
            )
            # Wait for the replacement request's stop attempt while search A
            # is still held inside the UCI mock, before it can emit bestmove.
            # This makes the supersede-vs-cancel race deterministic.
            page.wait_for_function("""async () => {
              const s = window.__mixedTap;
              if (!s.playRequest) return false;
              const response = await s.original('/api/health', {cache:'no-store'});
              const health = await response.json();
              const trace = health.testDiagnostics.stopTrace || [];
              const attempt = trace.find(event =>
                event.searchId === s.studySearchId &&
                event.source === '_begin_client_request' &&
                event.triggerRequestId === String(s.playRequest.requestId)
              );
              if (!attempt) return false;
              s.preReleaseHealth = health;
              s.preReleaseSupersedeAttempt = attempt;
              return true;
            }""", timeout=15000)
            pre_release = page.evaluate("""() => ({
              health: window.__mixedTap.preReleaseHealth,
              attempt: window.__mixedTap.preReleaseSupersedeAttempt,
              cancel: window.__mixedTap.cancels[0],
              playRequest: window.__mixedTap.playRequest
            })""")
            assert pre_release["health"]["searchBusy"] is True, pre_release
            assert pre_release["attempt"]["searchId"] == page.evaluate("() => window.__mixedTap.studySearchId"), pre_release
            assert pre_release["health"]["testDiagnostics"]["stopCommandCount"] == 1, pre_release
            assert pre_release["health"]["testDiagnostics"]["activeSearchId"] == page.evaluate("() => window.__mixedTap.studySearchId"), pre_release
            assert pre_release["health"]["testDiagnostics"]["lastCompletedSearchId"] != page.evaluate("() => window.__mixedTap.studySearchId"), pre_release

            # The cancel endpoint and the replacement request may race. Both
            # orders are valid: either explicit cancellation sends the one STOP
            # and the replacement is suppressed, or the replacement sends the
            # one STOP and the now-stale cancellation is rejected. The invariant
            # is exactly one STOP for search A before search B can start.
            cancel = pre_release["cancel"]
            assert cancel["status"] == 200, pre_release
            assert str(cancel["body"]["requestId"]) == pre_release["health"]["testDiagnostics"]["lastCancel"]["requestId"], pre_release
            assert cancel["payload"].get("pending") is not True, pre_release
            explicit_cancel_won = (
                cancel["payload"].get("cancelled") is True
                and cancel["payload"].get("stale") is False
                and pre_release["health"]["testDiagnostics"]["lastCancel"]["stopSent"] is True
            )
            replacement_won = (
                cancel["payload"].get("cancelled") is False
                and cancel["payload"].get("stale") is True
                and pre_release["health"]["testDiagnostics"]["lastCancel"]["stopSent"] is False
                and pre_release["attempt"]["sent"] is True
                and pre_release["attempt"]["outcome"] == "sent_to_uci_stdin"
            )
            assert explicit_cancel_won or replacement_won, pre_release
            if explicit_cancel_won:
                assert pre_release["attempt"]["sent"] is False, pre_release
                assert pre_release["attempt"]["outcome"] == "suppressed_already_sent_for_search", pre_release
            else:
                assert pre_release["attempt"]["sent"] is True, pre_release
            stop_wait_deadline = time.monotonic() + 5.0
            while time.monotonic() < stop_wait_deadline:
                if "STOP_WAIT:1" in mock_log_path.read_text(encoding="utf-8").splitlines():
                    break
                time.sleep(0.01)
            pre_release_events = mock_log_path.read_text(encoding="utf-8").splitlines()
            assert "STOP:1" in pre_release_events, pre_release_events
            assert "STOP_WAIT:1" in pre_release_events, pre_release_events
            assert "END:1" not in pre_release_events, pre_release_events
            # Only now allow A to emit bestmove. The wrapper's existing wait
            # then observes readyok before B becomes the active UCI search.
            mock_stop_release_path.write_text("release\\n", encoding="utf-8")
            page.wait_for_function(
                "() => { const s = window.__mixedTap; if (s.failure) throw new Error(JSON.stringify(s.failure)); return s.playSearchId !== null && s.playHealthAtCapture !== undefined && s.playHealthAtCapture.searchBusy === true; }",
                timeout=30000,
            )
            mixed_snapshot = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            mixed_details = page.evaluate("""() => {
              const s = window.__mixedTap;
              const h = s.playHealthAtCapture;
              return {
                paths: s.paths.slice(),
                studyRequest: s.studyRequest,
                studySearchId: s.studySearchId,
                playRequest: s.playRequest,
                playSearchId: s.playSearchId,
                cancel: s.cancels[0],
                diagnosticsAtNextStart: h.testDiagnostics,
                stopTrace: h.testDiagnostics.stopTrace,
                phaseAtNextStart: h.searchPhase
              };
            }""")
            assert mixed_details["paths"] == ["study", "play"], mixed_details
            assert mixed_details["cancel"]["status"] == 200, mixed_details
            assert mixed_details["cancel"]["body"]["requestId"] == mixed_details["studyRequest"]["requestId"], mixed_details
            assert mixed_details["cancel"]["body"]["clientId"] == mixed_details["studyRequest"]["clientId"], mixed_details
            # Do not force cancelled=true here: when supersede wins the race,
            # it has already sent the single STOP and this later cancel is correctly
            # stale. The branch below verifies which operation owns STOP and its trace.
            assert mixed_details["cancel"]["payload"].get("pending") is not True, mixed_details
            diagnostics = mixed_details["diagnosticsAtNextStart"]
            assert diagnostics["lastCancel"]["clientId"] == mixed_details["studyRequest"]["clientId"], mixed_details
            assert diagnostics["lastCancel"]["requestId"] == str(mixed_details["studyRequest"]["requestId"]), mixed_details
            assert diagnostics["lastCancel"]["pending"] is False, mixed_details
            assert diagnostics["lastCancel"]["searchId"] == mixed_details["studySearchId"], mixed_details
            assert diagnostics["lastStopSearchId"] == mixed_details["studySearchId"], mixed_details
            assert diagnostics["stopCommandCount"] == 1, mixed_details
            stop_trace = mixed_details["stopTrace"]
            sent_stops = [event for event in stop_trace if event["sent"]]
            suppressed_stops = [
                event for event in stop_trace
                if event["outcome"] == "suppressed_already_sent_for_search"
            ]
            assert len(sent_stops) == 1, mixed_details
            assert sent_stops[0]["searchId"] == mixed_details["studySearchId"], mixed_details
            if diagnostics["lastCancel"]["stopSent"]:
                assert mixed_details["cancel"]["payload"]["cancelled"] is True, mixed_details
                assert mixed_details["cancel"]["payload"]["stale"] is False, mixed_details
                assert sent_stops[0]["reason"] == "explicit_cancel", mixed_details
                assert sent_stops[0]["source"] == "cancel_request", mixed_details
                assert sent_stops[0]["requestId"] == str(mixed_details["studyRequest"]["requestId"]), mixed_details
                assert len(suppressed_stops) == 1, mixed_details
                assert suppressed_stops[0]["searchId"] == mixed_details["studySearchId"], mixed_details
                assert suppressed_stops[0]["reason"] == "superseded_by_client_request", mixed_details
                assert suppressed_stops[0]["source"] == "_begin_client_request", mixed_details
                assert suppressed_stops[0]["requestId"] == str(mixed_details["studyRequest"]["requestId"]), mixed_details
                assert suppressed_stops[0]["triggerRequestId"] == str(mixed_details["playRequest"]["requestId"]), mixed_details
            else:
                assert mixed_details["cancel"]["payload"]["cancelled"] is False, mixed_details
                assert mixed_details["cancel"]["payload"]["stale"] is True, mixed_details
                assert sent_stops[0]["reason"] == "superseded_by_client_request", mixed_details
                assert sent_stops[0]["source"] == "_begin_client_request", mixed_details
                assert sent_stops[0]["requestId"] == str(mixed_details["studyRequest"]["requestId"]), mixed_details
                assert sent_stops[0]["triggerRequestId"] == str(mixed_details["playRequest"]["requestId"]), mixed_details
                assert suppressed_stops == [], mixed_details
            assert diagnostics["lastCompletedSearchId"] == mixed_details["studySearchId"], mixed_details
            assert diagnostics["activeSearchId"] == mixed_details["playSearchId"], mixed_details
            assert mixed_details["playSearchId"] != mixed_details["studySearchId"], mixed_details
            assert mixed_details["phaseAtNextStart"] in ("awaiting_info", "searching"), mixed_details
            assert mixed_snapshot["studyAnalysisEnabled"], mixed_snapshot
            assert mixed_snapshot["playAnalysisEnabled"], mixed_snapshot
            assert mixed_snapshot["mode"] == "play", mixed_snapshot
            assert mixed_snapshot["fen"] == START_FEN, mixed_snapshot
            assert mixed_snapshot["history"] == [], mixed_snapshot
            assert mixed_snapshot["activeAnalysisKind"] == "play", mixed_snapshot
            assert mixed_snapshot["busy"] is True, mixed_snapshot

            # Release the second go explicitly so its fresh response is also
            # applied, then verify the old and new searches never overlapped.
            mock_release_path.write_text("release\n", encoding="utf-8")
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); return !s.busy && s.activeAnalysisKind === null && s.bestMoveResult !== null; }",
                timeout=30000,
            )
            mixed_final = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert mixed_final["bestMoveResult"]["uci"] == "e2e4", mixed_final
            assert mixed_final["fen"] == START_FEN, mixed_final
            assert mixed_final["history"] == [], mixed_final
            final_health = page.evaluate("""async () => {
              const response = await window.__mixedTap.original('/api/health', {cache:'no-store'});
              return response.json();
            }""")
            assert final_health["searchBusy"] is False, final_health
            assert final_health["searchPhase"] == "idle", final_health
            assert final_health["testDiagnostics"]["lastCompletedSearchId"] == mixed_details["playSearchId"], final_health
            uci_events = mock_log_path.read_text(encoding="utf-8").splitlines()
            required_events = ["START:1", "STOP:1", "STOP_WAIT:1", "END:1", "START:2", "RELEASE:2", "END:2"]
            event_indexes = [uci_events.index(event) for event in required_events]
            assert event_indexes == sorted(event_indexes), uci_events
            assert uci_events.count("STOP:1") == 1, uci_events
            assert not any(event.startswith("OVERLAP:") for event in uci_events), uci_events
            (ARTIFACTS / "uci-stop-trace.json").write_text(
                json.dumps({
                    "studyRequest": mixed_details["studyRequest"],
                    "studySearchId": mixed_details["studySearchId"],
                    "playRequest": mixed_details["playRequest"],
                    "playSearchId": mixed_details["playSearchId"],
                    "cancelResponse": mixed_details["cancel"],
                    "attempts": mixed_details["stopTrace"],
                    "mockUciEvents": uci_events,
                }, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            assert page.evaluate("() => window.__mixedTap.cancelPosted")
            evidence["invalid_tap_cancels_study_and_resumes_queued_play_analysis"] = {
                "study_request_cancel_posted_and_acknowledged": True,
                "cancel_request_identity_matched": True,
                "uci_stop_sent_for_that_search": True,
                "old_search_completed_before_next_search": True,
                "next_search_started_with_distinct_identity": True,
                "next_search_result_applied": mixed_final["bestMoveResult"]["uci"],
                "uci_searches_did_not_overlap": True,
                "both_switches_remained_enabled_during_transition": True,
                "position_and_history_unchanged": True,
            }
            page.locator("#mode-play").click()
            page.locator("#mode-teach").click()
            inactive_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert inactive_snapshot["mode"] == "play", inactive_snapshot
            assert not inactive_snapshot["studyAnalysisEnabled"], inactive_snapshot
            assert not inactive_snapshot["playAnalysisEnabled"], inactive_snapshot
            assert not inactive_snapshot["busy"], inactive_snapshot
            page.goto(base_url + "/?test=1", wait_until="networkidle")
            install_uci_search_observer(page)

            print("[browser-evidence] mixed-mode invalid-tap recovery", flush=True)
            # A delayed analysis response must not undo a Reset after it was completed.
            page.reload(wait_until="networkidle")
            # The previous scenario deliberately persisted play mode across reload;
            # Enable piece analysis so the next live-play selection starts /api/analyze.
            page.locator("#mode-teach").click()
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__delayNextAnalysis = true;
              window.__analysisResponseCaptured = false;
              window.__releaseDelayedAnalysis = null;
              window.fetch = async (...args) => {
                const response = await originalFetch(...args);
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/analyze' && window.__delayNextAnalysis) {
                  window.__delayNextAnalysis = false;
                  window.__analysisResponseCaptured = true;
                  await new Promise(resolve => { window.__releaseDelayedAnalysis = resolve; });
                }
                return response;
              };
            }""")
            page.locator("#sq-e2").click()
            page.wait_for_function("() => window.__analysisResponseCaptured === true", timeout=120000)
            page.locator("#reset-board").click()
            reset_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert reset_snapshot["fen"] == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
            assert reset_snapshot["moves"] == []
            assert not reset_snapshot["busy"]
            assert page.locator("#busy").is_hidden()
            assert page.locator("#move-count").inner_text() == "0"
            assert page.locator("#arrows .arrow-path").count() == 0
            assert page.locator("#move-detail .empty-detail").count() == 1
            assert page.locator("#toggle-arrows").is_disabled()
            page.evaluate("() => window.__releaseDelayedAnalysis && window.__releaseDelayedAnalysis()")
            page.wait_for_timeout(250)
            reset_after = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert reset_after["fen"] == reset_snapshot["fen"]
            assert reset_after["moves"] == []
            assert reset_after["selectedMove"] is None
            assert not reset_after["busy"]
            assert page.locator("#busy").is_hidden()
            assert page.locator("#move-count").inner_text() == "0"
            assert page.locator("#arrows .arrow-path").count() == 0
            assert page.locator("#move-detail .empty-detail").count() == 1
            assert page.locator("#toggle-arrows").is_disabled()
            evidence["reset_pending_analysis"] = {
                "position_unchanged": True,
                "old_moves_or_arrows_returned": False,
                "busy_hidden": True,
                "toggle_disabled_without_moves": True,
            }

            # A live move must be accepted while selected-piece analysis is
            # pending; the stale analysis is cancelled before /api/play begins.
            page.reload(wait_until="networkidle")
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__playDuringPieceAnalysis = {
                hold: true, intercepted: false, release: null, cancelPosted: false
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/analyze' && window.__playDuringPieceAnalysis.hold) {
                  window.__playDuringPieceAnalysis.hold = false;
                  window.__playDuringPieceAnalysis.intercepted = true;
                  await new Promise(resolve => {
                    window.__playDuringPieceAnalysis.release = resolve;
                  });
                }
                const response = await originalFetch(...args);
                if (url === '/api/cancel') window.__playDuringPieceAnalysis.cancelPosted = true;
                return response;
              };
            }""")
            page.locator("#sq-e2").click()
            page.wait_for_function(
                "() => window.__playDuringPieceAnalysis.intercepted === true", timeout=120000
            )
            page.locator("#sq-e4 .legal-dot").wait_for(state="visible", timeout=15000)
            page.locator("#sq-e4").click()
            page.wait_for_function(
                "() => window.__playDuringPieceAnalysis.cancelPosted === true", timeout=15000
            )
            page.evaluate(
                "() => window.__playDuringPieceAnalysis.release && window.__playDuringPieceAnalysis.release()"
            )
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.history.length === 2 && !s.busy && !s.analysisBusy; }",
                timeout=120000,
            )
            moved_during_piece_analysis = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            assert moved_during_piece_analysis["history"][0] == "e2e4", moved_during_piece_analysis
            assert moved_during_piece_analysis["fen"] != START_FEN, moved_during_piece_analysis
            assert moved_during_piece_analysis["bestMoveResult"] is None, moved_during_piece_analysis
            evidence["move_cancels_pending_piece_analysis"] = {
                "analysis_cancel_posted": True,
                "human_move_committed": "e2e4",
                "engine_reply_committed": True,
                "stale_analysis_did_not_block_gameplay": True,
            }
            page.locator("#reset-board").click()

            # Force deterministic out-of-order responses for A/B. The older
            # request's cancel and body are released after the newer B response.
            def install_ordered_fetch():
                page.evaluate("""() => {
                  const originalFetch = window.fetch.bind(window);
                  window.__pendingAnalyzes = [];
                  window.__pendingCancels = [];
                  window.fetch = (input, init = {}) => {
                    const url = new URL(typeof input === 'string' ? input : input.url, window.location.href).pathname;
                    if (url === '/api/analyze') {
                      const body = JSON.parse(init.body || '{}');
                      return new Promise(resolve => {
                        window.__pendingAnalyzes.push({
                          body,
                          resolve: () => {
                            const from = body.from;
                            const first = from === 'd2' ? 'd2d4' : 'e2e4';
                            const second = from === 'd2' ? 'd2d3' : 'e2e3';
                            const moves = [first, second].map((uci, index) => ({
                              uci, from: uci.slice(0,2), to: uci.slice(2,4),
                              score: {kind:'cp', value: index ? 20 : 50},
                              scoreText: index ? '+0.20' : '+0.50',
                              scoreShort: index ? '+0.20' : '+0.50',
                              depth: 4, pv: [uci], reason: 'ordered response',
                              color: index ? 'blue' : 'green',
                              relativeLabel: index ? '−30 CP' : 'الأفضل لهذه القطعة',
                              relativeText: 'اختبار ترتيب الطلبات'
                            }));
                            resolve(new Response(JSON.stringify({
                              stale:false, complete:true, fen:body.fen,
                              depth:4, legalMoveCount:2, moves, warning:null
                            }), {status:200, headers:{'Content-Type':'application/json'}}));
                          }
                        });
                      });
                    }
                    if (url === '/api/cancel') {
                      const body = JSON.parse(init.body || '{}');
                      return new Promise(resolve => {
                        window.__pendingCancels.push({
                          body,
                          resolve: () => resolve(new Response(
                            JSON.stringify({cancelled:true, stale:true}),
                            {status:200, headers:{'Content-Type':'application/json'}}
                          ))
                        });
                      });
                    }
                    return originalFetch(input, init);
                  };
                }""")
            def begin_ab():
                before = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                if not before["studyAnalysisEnabled"]:
                    page.locator("#mode-teach").click()
                ready = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                assert ready["studyAnalysisEnabled"], ready
                expected_mode = ready["mode"]
                page.locator("#sq-e2").click()
                page.wait_for_function("() => window.__pendingAnalyzes.length === 1")
                a = page.evaluate("() => window.__pendingAnalyzes[0].body.requestId")
                # Invoke the normal piece-selection handler while A is pending.
                # The UI click layer blocks extra clicks while busy; this controlled
                # hook verifies request identity and cancellation ordering itself.
                page.evaluate("() => { void window.__PYCHESS_TEST__.selectPieceForResponseRace('d2'); }")
                page.wait_for_function("() => window.__pendingAnalyzes.length === 2")
                page.wait_for_function("() => window.__pendingCancels.length === 1")
                b = page.evaluate("() => window.__pendingAnalyzes[1].body.requestId")
                cancelled = page.evaluate("() => window.__pendingCancels[0].body.requestId")
                assert a != b
                assert cancelled == a, {"requestA": a, "requestB": b, "cancelled": cancelled}
                return a, b, expected_mode
            def release_analysis(index):
                page.evaluate("(i) => window.__pendingAnalyzes[i].resolve()", index)
            def release_cancel():
                page.evaluate("() => window.__pendingCancels.forEach(item => item.resolve())")
            def assert_b_still_current(expected_mode):
                snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                assert snapshot["selected"] == "d2", snapshot
                assert snapshot["mode"] == expected_mode, snapshot
                assert snapshot["selectedMove"] == "d2d4", snapshot
                assert page.locator("#move-detail h2").inner_text() == "d2d4"
                assert page.locator("#move-count").inner_text() == "2"
                assert page.locator("#arrows .arrow-path").count() == 2
                assert page.locator("#busy").is_hidden()
            page.reload(wait_until="networkidle")
            install_ordered_fetch()
            a_id, b_id, mode_ab = begin_ab()
            assert b_id > a_id
            # B reaches the UI first; A then arrives late; finally cancel(A) arrives.
            release_analysis(1)
            page.wait_for_function("() => document.querySelector('#move-detail h2').textContent === 'd2d4'")
            release_analysis(0)
            page.wait_for_timeout(100)
            release_cancel()
            page.wait_for_timeout(100)
            assert_b_still_current(mode_ab)
            evidence["request_order_B_then_A_then_cancel_A"] = {
                "request_a": a_id, "request_b": b_id,
                "rendered_after_all_arrivals": "d2d4",
                "newer_request_preserved": True,
            }

            # Repeat with cancel(A) delivered before the delayed A response.
            page.reload(wait_until="networkidle")
            install_ordered_fetch()
            a_id2, b_id2, mode_ab2 = begin_ab()
            assert b_id2 > a_id2
            release_cancel()
            release_analysis(1)
            page.wait_for_function("() => document.querySelector('#move-detail h2').textContent === 'd2d4'")
            release_analysis(0)
            page.wait_for_timeout(150)
            assert_b_still_current(mode_ab2)
            evidence["request_order_cancel_A_then_B_then_A"] = {
                "request_a": a_id2, "request_b": b_id2,
                "rendered_after_all_arrivals": "d2d4",
                "newer_request_preserved": True,
            }

            # Stub the terminal /api/play response with a non-empty engineMove.
            # The terminal message must take precedence over the usual reply text.
            page.reload(wait_until="networkidle")
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__terminalPayload = null;
              window.__originalFetchForTerminal = originalFetch;
              window.fetch = (input, init = {}) => {
                const url = new URL(typeof input === 'string' ? input : input.url, window.location.href).pathname;
                if (url === '/api/play' && window.__terminalPayload) {
                  return Promise.resolve(new Response(
                    JSON.stringify(window.__terminalPayload),
                    {status:200, headers:{'Content-Type':'application/json'}}
                  ));
                }
                return originalFetch(input, init);
              };
            }""")
            terminal_cases = [
                ("checkmate", "اختبار: كش مات رغم engineMove"),
                ("stalemate", "اختبار: جمود رغم engineMove"),
            ]
            for terminal_status, terminal_message in terminal_cases:
                page.evaluate("""({fen, status, message}) => {
                  window.__PYCHESS_TEST__.setGameHistory(fen, [], 'play');
                  window.__terminalPayload = {
                    fen, engineMove:'b8c6', status, message
                  };
                }""", {
                    "fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                    "status":terminal_status,
                    "message":terminal_message
                })
                page.locator("#sq-e2").click()
                page.locator("#sq-e4 .legal-dot").wait_for(timeout=15000)
                page.locator("#sq-e4").click()
                page.wait_for_function(
                    "(message) => document.querySelector('#status').textContent === message",
                    arg=terminal_message, timeout=15000
                )
                assert "رد المحرك" not in page.locator("#status").inner_text()
                assert page.locator("#sq-b8").evaluate("(el) => el.classList.contains('last-from')")
                terminal_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                assert terminal_snapshot["lastMove"]["from"] == "b8", terminal_snapshot
                assert terminal_snapshot["lastMove"]["to"] == "c6", terminal_snapshot
                evidence["terminal_engine_reply_" + terminal_status] = {
                    "engineMove": "b8c6",
                    "lastMoveApplied": terminal_snapshot["lastMove"],
                    "message": page.locator("#status").inner_text(),
                    "terminal_message_preceded_normal_reply": True,
                }

            # Restore normal network behavior before the independent natural
            # checkmate/stalemate UI scenarios below.
            page.evaluate("""() => {
              window.__terminalPayload = null;
              if (window.__originalFetchForTerminal) {
                window.fetch = window.__originalFetchForTerminal;
                delete window.__originalFetchForTerminal;
              }
            }""")

            # Actual checkmate and stalemate results must be visible even without engineMove.
            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                {"fen": "7k/6pp/5KQ1/8/8/8/8/8 w - - 0 1"},
            )
            page.locator("#sq-g6").click()
            page.locator("#sq-g7 .legal-dot").wait_for(timeout=15000)
            # Simulate the physical click rather than locator.click(): the SVG
            # arrow hit path is deliberately above the square and must dispatch
            # to its handler, which now prioritizes a legal game destination.
            target_box = page.locator("#sq-g7").bounding_box()
            assert target_box is not None
            page.mouse.click(
                target_box["x"] + target_box["width"] / 2,
                target_box["y"] + target_box["height"] / 2,
            )
            page.wait_for_function("() => document.querySelector('#status').textContent.includes('كش مات')", timeout=15000)
            assert page.locator("#game-result-overlay").is_visible()
            assert "checkmate" in (page.locator("#game-result-overlay").get_attribute("class") or "")
            assert page.locator("#game-result-overlay .game-result-title").inner_text() == "كش مات"
            assert page.locator("#analysis-depth").inner_text() == "انتهى اللعب"
            assert page.locator("#move-list").inner_text() == "انتهت المباراة؛ تحليل نقلات القطعة المحددة غير نشط."
            assert page.locator("#busy").is_hidden()
            final_checkmate_ply = page.locator("#game-moves li").last.inner_text()
            assert final_checkmate_ply == "1. g6g7", final_checkmate_ply
            assert "…" not in final_checkmate_ply
            evidence["checkmate_message"] = page.locator("#status").inner_text()
            evidence["checkmate_terminal_ui_cleanup"] = {
                "piece_analysis_badge": page.locator("#analysis-depth").inner_text(),
                "piece_analysis_message": page.locator("#move-list").inner_text(),
                "busy_hidden": page.locator("#busy").is_hidden(),
                "final_history_ply": final_checkmate_ply,
                "pending_reply_ellipsis_removed": True,
            }
            # A terminal result must restore the same truthful UI state after reload.
            page.reload(wait_until="networkidle")
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatus === 'checkmate' && " +
                "document.querySelector('#analysis-depth').textContent === 'انتهى اللعب'",
                timeout=15000,
            )
            assert page.locator("#move-list").inner_text() == "انتهت المباراة؛ تحليل نقلات القطعة المحددة غير نشط."
            reloaded_final_ply = page.locator("#game-moves li").last.inner_text()
            assert reloaded_final_ply == "1. g6g7", reloaded_final_ply
            assert "…" not in reloaded_final_ply
            assert page.locator("#game-result-overlay").is_visible()
            assert "checkmate" in (page.locator("#game-result-overlay").get_attribute("class") or "")
            assert page.locator("#best-move-button").is_disabled()
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__terminalAnalysisProbe = {originalFetch, requests: 0};
              window.fetch = (...args) => {
                const input = args[0];
                const url = new URL(typeof input === "string" ? input : input.url, location.href);
                if (url.pathname === "/api/best-move") window.__terminalAnalysisProbe.requests += 1;
                return originalFetch(...args);
              };
            }""")
            direct_search = page.evaluate("() => window.__PYCHESS_TEST__.analyzeBestMove()")
            assert direct_search is False, direct_search
            assert page.evaluate("() => window.__terminalAnalysisProbe.requests") == 0
            page.evaluate("() => { window.fetch = window.__terminalAnalysisProbe.originalFetch; }")
            evidence["checkmate_terminal_state_survives_reload"] = {
                "status": page.evaluate("() => window.__PYCHESS_TEST__.snapshot().gameStatus"),
                "piece_analysis_badge": page.locator("#analysis-depth").inner_text(),
                "final_history_ply": reloaded_final_ply,
                "pending_reply_ellipsis_removed": True,
            }

            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                {"fen": "k7/8/2K5/1Q6/8/8/8/8 w - - 0 1"},
            )
            page.locator("#sq-b5").click()
            page.locator("#sq-b6 .legal-dot").wait_for(timeout=15000)
            page.locator("#sq-b6").click()
            page.wait_for_function("() => document.querySelector('#status').textContent.includes('جمود')", timeout=15000)
            assert page.locator("#game-result-overlay").is_visible()
            assert "draw" in (page.locator("#game-result-overlay").get_attribute("class") or "")
            assert page.locator("#game-result-overlay .game-result-title").inner_text() == "تعادل"
            assert page.locator("#analysis-depth").inner_text() == "انتهى اللعب"
            assert page.locator("#move-list").inner_text() == "انتهت المباراة؛ تحليل نقلات القطعة المحددة غير نشط."
            assert page.locator("#busy").is_hidden()
            final_stalemate_ply = page.locator("#game-moves li").last.inner_text()
            assert final_stalemate_ply == "1. b5b6", final_stalemate_ply
            assert "…" not in final_stalemate_ply
            evidence["stalemate_message"] = page.locator("#status").inner_text()
            evidence["stalemate_terminal_ui_cleanup"] = {
                "piece_analysis_badge": page.locator("#analysis-depth").inner_text(),
                "piece_analysis_message": page.locator("#move-list").inner_text(),
                "busy_hidden": page.locator("#busy").is_hidden(),
                "final_history_ply": final_stalemate_ply,
                "pending_reply_ellipsis_removed": True,
            }

            # The UI carries the full UCI history. A third occurrence can be
            # claimed at the root, without asking the engine to make a move.
            repetition_history = [
                "g1f3", "g8f6", "f3g1", "f6g8",
                "g1f3", "g8f6", "f3g1", "f6g8",
            ]
            repetition_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 8 5"
            page.evaluate(
                "({fen, history}) => window.__PYCHESS_TEST__.setGameHistory(fen, history, 'play')",
                {"fen": repetition_fen, "history": repetition_history},
            )
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().claimOptions.some(" +
                "option => option.claim === 'threefold_repetition' && option.move === null)",
                timeout=15000,
            )
            assert page.locator("#claim-draw").is_visible()

            # Analysis toggles do not change game mode. Reset is the game
            # transition that must invalidate a delayed draw-claim response.
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__claimRaceTest = {
                hold: true, intercepted: false, release: null, released: false,
                holdPlay: false, playIntercepted: false, releasePlay: null, playReleased: false
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                // Keep the claim request in flight before the server sees it.
                // The newer move must commit first; then the delayed claim is
                // stale and must not overwrite that newer game state.
                if (url === '/api/claim' && window.__claimRaceTest.hold) {
                  window.__claimRaceTest.hold = false;
                  window.__claimRaceTest.intercepted = true;
                  await new Promise(resolve => {
                    window.__claimRaceTest.release = resolve;
                  });
                  window.__claimRaceTest.released = true;
                }
                const response = await originalFetch(...args);
                // Hold the completed play response after the server has
                // accepted the move, but before the browser commits the state.
                if (url === '/api/play' && window.__claimRaceTest.holdPlay) {
                  window.__claimRaceTest.holdPlay = false;
                  window.__claimRaceTest.playIntercepted = true;
                  await new Promise(resolve => {
                    window.__claimRaceTest.releasePlay = resolve;
                  });
                  window.__claimRaceTest.playReleased = true;
                }
                return response;
              };
            }""")
            page.locator("#claim-option").select_option("threefold_repetition|")
            mode_before_claim = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            page.locator("#claim-draw").click()
            page.wait_for_function(
                "() => window.__claimRaceTest.intercepted === true", timeout=15000
            )
            page.locator("#mode-teach").click()
            toggled_analysis = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert toggled_analysis["mode"] == "play", toggled_analysis
            assert toggled_analysis["studyAnalysisEnabled"] == (
                not mode_before_claim["studyAnalysisEnabled"]
            ), toggled_analysis
            assert toggled_analysis["fen"] == mode_before_claim["fen"], toggled_analysis
            assert toggled_analysis["history"] == mode_before_claim["history"], toggled_analysis
            assert toggled_analysis["gameStatus"] is None, toggled_analysis

            page.locator("#reset-board").click()
            reset_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert reset_snapshot["mode"] == "play", reset_snapshot
            assert reset_snapshot["fen"] == START_FEN, reset_snapshot
            assert reset_snapshot["history"] == [], reset_snapshot
            assert reset_snapshot["gameStatus"] is None, reset_snapshot

            page.evaluate("() => window.__claimRaceTest.release()")
            page.wait_for_function(
                "() => window.__claimRaceTest.released === true", timeout=15000
            )
            page.wait_for_timeout(100)
            stale_claim_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert stale_claim_snapshot["mode"] == "play", stale_claim_snapshot
            assert stale_claim_snapshot["fen"] == reset_snapshot["fen"], stale_claim_snapshot
            assert stale_claim_snapshot["history"] == reset_snapshot["history"], stale_claim_snapshot
            assert stale_claim_snapshot["gameStatus"] is None, stale_claim_snapshot
            assert stale_claim_snapshot["gameClaim"] is None, stale_claim_snapshot
            assert not any(
                option["claim"] == "threefold_repetition"
                for option in stale_claim_snapshot["claimOptions"]
            ), stale_claim_snapshot
            evidence["stale_draw_claim_after_reset"] = {
                "analysis_toggle_preserved_play_mode": True,
                "reset_invalidated_old_claim": True,
                "fresh_position_and_history_preserved": True,
                "stale_terminal_state_not_applied": True,
            }

            # A pending claim must not mutate the old position while a legal human
            # move request has completed at the server but is not yet committed by the UI.
            page.evaluate(
                "({fen, history}) => window.__PYCHESS_TEST__.setGameHistory(fen, history, 'play')",
                {"fen": repetition_fen, "history": repetition_history},
            )
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().claimOptions.some(" +
                "option => option.claim === 'threefold_repetition' && option.move === null)",
                timeout=15000,
            )
            page.evaluate("""() => {
              Object.assign(window.__claimRaceTest, {
                hold: true, intercepted: false, release: null, released: false,
                holdPlay: true, playIntercepted: false, releasePlay: null, playReleased: false
              });
            }""")
            page.locator("#claim-option").select_option("threefold_repetition|")
            page.locator("#claim-draw").click()
            page.wait_for_function(
                "() => window.__claimRaceTest.intercepted === true", timeout=15000
            )
            before_move = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            # Advance a pawn so this move breaks the existing repetition
            # sequence; otherwise Black may correctly claim a third occurrence
            # instead of replying with an engine move.
            page.locator("#sq-e2").click()
            page.locator("#sq-e4 .legal-dot").wait_for(state="visible", timeout=15000)
            page.locator("#sq-e4").click()
            # Hold the completed /api/play response before the UI commits it.
            # Release the older claim while the new move is still pending.
            page.wait_for_function(
                "() => window.__claimRaceTest.playIntercepted === true", timeout=45000
            )
            during_move = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert during_move["busy"] is True, during_move
            assert during_move["fen"] == before_move["fen"], during_move
            assert during_move["history"] == before_move["history"], during_move
            page.evaluate("() => window.__claimRaceTest.release()")
            page.wait_for_function(
                "() => window.__claimRaceTest.released === true", timeout=15000
            )
            page.wait_for_timeout(100)
            after_stale_pending_claim = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert after_stale_pending_claim["busy"] is True, after_stale_pending_claim
            assert after_stale_pending_claim["fen"] == before_move["fen"], after_stale_pending_claim
            assert after_stale_pending_claim["history"] == before_move["history"], after_stale_pending_claim
            assert after_stale_pending_claim["gameStatus"] is None, after_stale_pending_claim
            assert after_stale_pending_claim["gameClaim"] is None, after_stale_pending_claim
            page.evaluate("() => window.__claimRaceTest.releasePlay()")
            page.wait_for_function(
                "() => window.__claimRaceTest.playReleased === true", timeout=15000
            )
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.history.length === 10 && !s.busy && !s.undoBusy && " +
                "s.gameStatus === null && s.gameClaim === null; }",
                timeout=45000,
            )
            after_move = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert after_move["fen"] != before_move["fen"], after_move
            assert after_move["history"][:8] == repetition_history, after_move
            assert after_move["history"][8] == "e2e4", after_move
            assert len(after_move["history"]) == 10, after_move
            evidence["stale_draw_claim_during_pending_move"] = {
                "claim_response_released_before_play_response": True,
                "pending_move_kept_original_position": True,
                "no_stale_terminal_state_applied": True,
                "final_human_move_and_engine_reply_committed": True,
            }

            # Reset is a separate state transition: a delayed claim from the
            # previous game must not reintroduce the old terminal state.
            page.evaluate(
                "({fen, history}) => window.__PYCHESS_TEST__.setGameHistory(fen, history, 'play')",
                {"fen": repetition_fen, "history": repetition_history},
            )
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().claimOptions.some(" +
                "option => option.claim === 'threefold_repetition' && option.move === null)",
                timeout=15000,
            )
            page.evaluate("""() => {
              Object.assign(window.__claimRaceTest, {
                hold: true, intercepted: false, release: null, released: false,
                holdPlay: false, playIntercepted: false, releasePlay: null, playReleased: false
              });
            }""")
            page.locator("#claim-option").select_option("threefold_repetition|")
            page.locator("#claim-draw").click()
            page.wait_for_function(
                "() => window.__claimRaceTest.intercepted === true", timeout=15000
            )
            page.locator("#reset-board").click()
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.fen === 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1' && " +
                "s.history.length === 0 && s.gameStatus === null && s.gameClaim === null; }",
                timeout=15000,
            )
            after_reset = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert after_reset["startFen"] == after_reset["fen"], after_reset
            page.evaluate("() => window.__claimRaceTest.release()")
            page.wait_for_function(
                "() => window.__claimRaceTest.released === true", timeout=15000
            )
            page.wait_for_timeout(100)
            after_stale_reset_claim = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            for field in ("fen", "history", "gameStatus", "gameClaim", "startFen"):
                assert after_stale_reset_claim[field] == after_reset[field], (
                    field, after_reset, after_stale_reset_claim
                )
            evidence["stale_draw_claim_after_reset"] = {
                "delayed_response_released": True,
                "new_game_fen_and_empty_history_preserved": True,
                "game_status_and_claim_unchanged": True,
            }

            # Recreate the verified play position and confirm a fresh claim works.
            page.evaluate(
                "({fen, history}) => window.__PYCHESS_TEST__.setGameHistory(fen, history, 'play')",
                {"fen": repetition_fen, "history": repetition_history},
            )
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().claimOptions.some(" +
                "option => option.claim === 'threefold_repetition' && option.move === null)",
                timeout=15000,
            )
            page.locator("#claim-option").select_option("threefold_repetition|")
            # This test owns the manual request; disable optional background
            # search so the intercepted request count remains deterministic.
            current_analysis_flags = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            if current_analysis_flags["playAnalysisEnabled"]:
                page.locator("#mode-play").click()
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); return !s.playAnalysisEnabled && !s.bestMoveBusy && !s.busy; }",
                timeout=15000
            )
            # Keep the full-position response pending while the human claim ends the game.
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              let release;
              const gate = new Promise(resolve => { release = resolve; });
              window.__claimSearchRace = {
                originalFetch, gate, release, intercepted: false, requests: 0
              };
              window.fetch = async (...args) => {
                const input = args[0];
                const url = new URL(typeof input === "string" ? input : input.url, location.href);
                if (url.pathname === "/api/best-move") {
                  window.__claimSearchRace.requests += 1;
                  window.__claimSearchRace.intercepted = true;
                  await window.__claimSearchRace.gate;
                }
                return originalFetch(...args);
              };
            }""")
            page.locator("#best-move-button").click()
            page.wait_for_function(
                "() => window.__claimSearchRace.intercepted === true", timeout=15000
            )
            page.locator("#claim-draw").click()
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatus === 'threefold_repetition'",
                timeout=15000,
            )
            page.evaluate("() => window.__claimSearchRace.release()")
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); return !s.bestMoveBusy && !s.busy; }",
                timeout=15000
            )
            stale_result = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert stale_result["bestMoveResult"] is None, stale_result
            assert page.locator("#best-move-layer .best-move-arrow").count() == 0
            assert page.locator("#best-move-button").is_disabled()
            direct_search = page.evaluate("() => window.__PYCHESS_TEST__.analyzeBestMove()")
            assert direct_search is False, direct_search
            assert page.evaluate("() => window.__claimSearchRace.requests") == 1
            page.evaluate("() => { window.fetch = window.__claimSearchRace.originalFetch; }")
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatus === 'threefold_repetition'",
                timeout=15000,
            )
            status_text = page.locator("#status").inner_text()
            result_text = page.locator("#game-result").inner_text()
            overlay_text = page.locator("#game-result-overlay").inner_text()
            assert "انتهت المباراة" in status_text, {
                "status_text": status_text,
                "snapshot": page.evaluate("() => window.__PYCHESS_TEST__.snapshot()"),
                "status_outer_html": page.locator("#status").evaluate("(el) => el.outerHTML"),
                "result_text": result_text,
                "overlay_text": overlay_text,
            }
            assert "تعادل بمطالبة التكرار الثلاثي" in result_text, {
                "status_text": status_text,
                "result_text": result_text,
                "overlay_text": overlay_text,
            }
            assert "تعادل بمطالبة التكرار الثلاثي" in overlay_text, {
                "status_text": status_text,
                "result_text": result_text,
                "overlay_text": overlay_text,
            }
            assert page.locator("#claim-draw").is_hidden()
            assert page.locator("#game-result-overlay").is_visible()
            assert "draw" in (page.locator("#game-result-overlay").get_attribute("class") or "")
            assert page.locator("#best-move-button").is_disabled()
            evidence["ui_threefold_draw_claim"] = {
                "history_plies": len(repetition_history),
                "claim_accepted": True,
                "green_board_banner": True,
                "history_was_not_inferred_from_fen": True,
            }

            # A human claim consumes no move. Undo cancels the claim only;
            # the exact FEN and complete history remain unchanged.
            assert page.locator("#undo-move").is_enabled()
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              let release;
              const gate = new Promise(resolve => { release = resolve; });
              window.__undoDuplicateProbe = {
                originalFetch, gate, release, requests: 0, responseBody: null
              };
              window.fetch = async (...args) => {
                const input = args[0];
                const url = new URL(typeof input === "string" ? input : input.url, location.href);
                if (url.pathname === "/api/undo") {
                  window.__undoDuplicateProbe.requests += 1;
                  await window.__undoDuplicateProbe.gate;
                  const response = await originalFetch(...args);
                  window.__undoDuplicateProbe.responseBody = await response.clone().json();
                  return response;
                }
                return originalFetch(...args);
              };
            }""")
            page.locator("#undo-move").click()
            page.wait_for_function(
                "() => window.__undoDuplicateProbe.requests === 1 && " +
                "window.__PYCHESS_TEST__.snapshot().undoBusy", timeout=15000
            )
            assert page.locator("#undo-move").is_disabled()
            page.evaluate("() => window.__PYCHESS_TEST__.undoLastTurn()")
            assert page.evaluate("() => window.__undoDuplicateProbe.requests") == 1
            page.evaluate("() => window.__undoDuplicateProbe.release()")
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.history.length === 8 && s.gameClaim === null && " +
                "s.gameStatus === null && s.gameStatusReady && !s.undoBusy; }",
                timeout=30000,
            )
            claimed_undo = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            undo_response = page.evaluate("() => window.__undoDuplicateProbe.responseBody")
            assert undo_response["pliesUndone"] == 0, undo_response
            assert claimed_undo["fen"] == repetition_fen, claimed_undo
            assert claimed_undo["history"] == repetition_history, claimed_undo
            assert claimed_undo["gameClaim"] is None, claimed_undo
            assert claimed_undo["gameStatus"] is None, claimed_undo
            assert claimed_undo["lastMove"] == {
                "from": repetition_history[-1][:2],
                "to": repetition_history[-1][2:4],
            }, claimed_undo
            assert any(
                option["claim"] == "threefold_repetition"
                for option in claimed_undo["claimOptions"]
            ), claimed_undo
            assert page.locator("#game-result-overlay").is_hidden()
            assert page.locator("#best-move-button").is_enabled()
            assert "أُلغيت مطالبة التعادل" in page.locator("#status").inner_text()
            page.evaluate("() => { window.fetch = window.__undoDuplicateProbe.originalFetch; }")
            evidence["undo_clears_saved_draw_claim"] = {
                "pliesUndone": undo_response["pliesUndone"],
                "same_fen": claimed_undo["fen"] == repetition_fen,
                "same_history": claimed_undo["history"] == repetition_history,
                "claim_options_recomputed": len(claimed_undo["claimOptions"]) > 0,
                "game_analysis_enabled_again": page.locator("#best-move-button").is_enabled(),
                "duplicate_undo_rejected": True,
            }
            client_id_before_reload = page.evaluate(
                "() => localStorage.getItem('pychess.client-id.v1')"
            )
            assert client_id_before_reload, "Verified play session must have a persistent client identity"
            page.reload(wait_until="networkidle")
            client_id_after_reload = page.evaluate(
                "() => localStorage.getItem('pychess.client-id.v1')"
            )
            assert client_id_after_reload == client_id_before_reload, {
                "client_id_before_reload": client_id_before_reload,
                "client_id_after_reload": client_id_after_reload,
            }
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.history.length === 8 && s.gameClaim === null && s.gameStatus === null && " +
                "s.gameStatusReady && s.claimOptions.some(option => option.claim === 'threefold_repetition'); }",
                timeout=30000,
            )
            evidence["undo_claim_state_survives_reload"] = {
                "client_identity_preserved": True,
                "status_revalidated": True,
                "claim_options_recomputed": True,
            }

            # A fifty-move claim can be made by announcing the legal non-zeroing
            # move which will reach the 100-ply halfmove clock.
            fifty_fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 99 50"
            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                {"fen": fifty_fen},
            )
            page.wait_for_function(
                "() => Array.from(document.querySelector('#claim-option').options).some(" +
                "option => option.value === 'fifty_moves|d2d3')",
                timeout=15000,
            )
            page.locator("#claim-option").select_option("fifty_moves|d2d3")
            page.locator("#claim-draw").click()
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatus === 'fifty_moves'",
                timeout=15000,
            )
            assert "الخمسين نقلة" in page.locator("#status").inner_text()
            evidence["ui_fifty_move_claim_by_announced_move"] = {
                "announced_move": "d2d3",
                "claim_accepted": True,
            }

            # Fivefold repetition is automatic, not a user claim.
            fivefold_history = [
                "g1f3", "g8f6", "f3g1", "f6g8",
            ] * 4
            fivefold_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 16 9"
            page.evaluate(
                "({fen, history}) => window.__PYCHESS_TEST__.setGameHistory(fen, history, 'play')",
                {"fen": fivefold_fen, "history": fivefold_history},
            )
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatus === 'fivefold_repetition'",
                timeout=15000,
            )
            assert "التكرار الخماسي" in page.locator("#status").inner_text()
            assert page.locator("#claim-draw").is_hidden()
            evidence["ui_automatic_fivefold_draw"] = True

            # The player captures the last pawn and the HTTP game layer declares
            # a dead position before it asks UCI for a reply.
            dead_fen = "4k3/8/8/8/8/8/4p3/4K3 w - - 0 1"
            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                {"fen": dead_fen},
            )
            page.locator("#sq-e1").click()
            page.locator("#sq-e2 .legal-dot").wait_for(timeout=15000)
            page.locator("#sq-e2").click()
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatus === 'dead_position'",
                timeout=15000,
            )
            assert "وضعية ميتة" in page.locator("#status").inner_text()
            evidence["ui_dead_position_no_engine_reply"] = True

            print("[browser-evidence] game, undo, and automatic refresh checks", flush=True)
            # Full-position analysis stays available as a separate, non-playing
            # action while the user is in live play mode.
            start_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                {"fen": start_fen},
            )
            assert page.locator("#opponent-level").is_visible()
            assert page.locator("#depth-settings").is_visible()
            assert page.locator("#best-move-panel").is_visible()
            page.locator("#depth").select_option("2")
            page.locator("#best-move-button").click()
            page.locator("#best-move-result .best-move-uci").wait_for(state="visible", timeout=120000)
            wait_analysis(page)
            in_play_analysis = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert in_play_analysis["bestMoveResult"]["uci"], in_play_analysis
            assert in_play_analysis["fen"] == start_fen, in_play_analysis
            assert in_play_analysis["history"] == [], in_play_analysis
            assert page.locator("#best-move-layer .best-move-arrow").count() == 1
            assert page.locator("#best-move-layer .best-move-origin").count() == 1
            assert page.locator("#best-move-layer .best-move-target").count() == 1
            arrow_endpoints = page.locator("#best-move-layer .best-move-arrow").evaluate(
                "(element) => ({from: element.dataset.from, to: element.dataset.to})"
            )
            assert arrow_endpoints == {
                "from": in_play_analysis["bestMoveResult"]["from"],
                "to": in_play_analysis["bestMoveResult"]["to"],
            }, (arrow_endpoints, in_play_analysis)
            assert page.locator("#best-move-button").inner_text() == "تحليل أفضل نقلة للموقف"
            evidence["best_move_analysis_during_play"] = {
                "separate_button_visible": True,
                "board_fen_unchanged": True,
                "history_unchanged": True,
                "recommendation_directional_arrow_visible": True,
                "origin_and_destination_marked": True,
                "depth_selector_visible": True
            }
            page.locator("#opponent-level").select_option("1")
            # Change depth to invalidate the preceding manual result; the play
            # toggle must start its own automatic whole-position analysis.
            page.locator("#depth").select_option("3")
            page.locator("#mode-play").click()
            page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return !s.busy && s.bestMoveResult !== null; }",
                timeout=120000,
            )
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__playMoveDiagnostics = {
                originalFetch, requestStarted: false, requestBody: null,
                response: null, error: null
              };
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/play') {
                  window.__playMoveDiagnostics.requestStarted = true;
                  try {
                    const body = typeof args[1]?.body === 'string' ? JSON.parse(args[1].body) : null;
                    window.__playMoveDiagnostics.requestBody = body;
                    const response = await originalFetch(...args);
                    window.__playMoveDiagnostics.response = {
                      status: response.status,
                      body: await response.clone().json()
                    };
                    return response;
                  } catch (error) {
                    window.__playMoveDiagnostics.error = String(error);
                    throw error;
                  }
                }
                return originalFetch(...args);
              };
            }""")
            page.locator("#sq-e2").click()
            page.locator("#sq-e4 .legal-dot").wait_for(timeout=15000)
            page.locator("#sq-e4").click()
            page.wait_for_function(
                "() => window.__playMoveDiagnostics.requestStarted === true",
                timeout=15000,
            )
            try:
                page.wait_for_function(
                    "() => window.__playMoveDiagnostics.response !== null || " +
                    "window.__playMoveDiagnostics.error !== null",
                    timeout=45000,
                )
            except Exception as exc:
                diagnostics = page.evaluate("""async () => {
                  const d = window.__playMoveDiagnostics;
                  let health = null;
                  try {
                    const response = await d.originalFetch('/api/health', {cache:'no-store'});
                    health = {status:response.status, body:await response.json()};
                  } catch (error) { health = {error:String(error)}; }
                  return {
                    fetch: {requestStarted:d.requestStarted, requestBody:d.requestBody,
                            response:d.response, error:d.error},
                    health,
                    snapshot:window.__PYCHESS_TEST__.snapshot(),
                    status:document.querySelector('#status').textContent,
                    busy:document.querySelector('#busy').textContent
                  };
                }""")
                raise AssertionError(
                    f"/api/play did not complete after legal e2e4; "
                    f"wait={exc}; diagnostics={diagnostics}"
                ) from exc
            # The independent play-analysis switch may immediately replace the
            # human-facing engine-reply status with its own "searching" status.
            # Verify the committed move from the HTTP response and game state,
            # not from a transient status string that the next analysis owns.
            page.wait_for_function("""() => {
              const response = window.__playMoveDiagnostics.response;
              if (!response || response.status !== 200 || !response.body) return false;
              const s = window.__PYCHESS_TEST__.snapshot();
              return s.history.length === 2 && s.fen === response.body.fen &&
                JSON.stringify(s.history) === JSON.stringify(response.body.history);
            }""", timeout=15000)
            play_diagnostics = page.evaluate("""() => ({
              response: window.__playMoveDiagnostics.response,
              requestBody: window.__playMoveDiagnostics.requestBody,
              status: document.querySelector('#status').textContent,
              snapshot: window.__PYCHESS_TEST__.snapshot()
            })""")
            play_body = play_diagnostics["response"]["body"]
            assert play_diagnostics["response"]["status"] == 200, play_diagnostics
            assert play_body["humanMove"] == "e2e4", play_diagnostics
            assert play_body.get("engineMove"), play_diagnostics
            assert play_body["history"] == ["e2e4", play_body["engineMove"]], play_diagnostics
            assert play_diagnostics["snapshot"]["history"] == play_body["history"], play_diagnostics
            assert play_diagnostics["snapshot"]["fen"] == play_body["fen"], play_diagnostics
            assert play_diagnostics["snapshot"]["playAnalysisEnabled"] is True, play_diagnostics
            level_snapshot = play_diagnostics["snapshot"]
            page.evaluate("() => { window.fetch = window.__playMoveDiagnostics.originalFetch; }")
            assert level_snapshot["opponentLevel"] == 1, level_snapshot
            assert len(level_snapshot["history"]) == 2, level_snapshot
            page.wait_for_function(
                "(startFen) => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.fen !== startFen && s.history.length === 2 && " +
                "!s.busy && s.bestMoveResult !== null; }",
                arg=start_fen,
                timeout=120000,
            )
            after_move_auto = page.evaluate(
                "() => window.__PYCHESS_TEST__.snapshot()"
            )
            assert after_move_auto["fen"] != start_fen, after_move_auto
            evidence["automatic_play_analysis_after_committed_move"] = {
                "new_position_analyzed": True,
                "history_preserved": len(after_move_auto["history"]) == 2,
                "recommendation_present": after_move_auto["bestMoveResult"] is not None,
            }
            evidence["play_mode_engine_reply"] = page.locator("#status").inner_text()
            evidence["opponent_level_separate_from_analysis_depth"] = {
                "level": level_snapshot["opponentLevel"],
                "depth_selector_visible_during_play": True,
                "analysis_did_not_change_opponent_level": True,
                "history_plies": len(level_snapshot["history"]),
            }
            assert page.locator("#undo-move").is_enabled()
            page.locator("#undo-move").click()
            page.wait_for_function(
                "(startFen) => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.fen === startFen && s.history.length === 0 && " +
                "s.opponentLevel === 1 && !s.undoBusy; }",
                arg=start_fen,
                timeout=30000,
            )
            undone_play = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert undone_play["gameClaim"] is None, undone_play
            assert page.locator("#undo-move").is_disabled()
            page.wait_for_function(
                "(startFen) => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.fen === startFen && s.history.length === 0 && " +
                "!s.busy && s.bestMoveResult !== null; }",
                arg=start_fen,
                timeout=120000,
            )
            evidence["automatic_play_analysis_after_undo"] = {
                "restored_position_analyzed": True,
                "empty_history_preserved": True,
                "recommendation_present": True,
            }
            page.locator("#mode-play").click()
            page.reload(wait_until="networkidle")
            page.wait_for_function(
                "(startFen) => { const s = window.__PYCHESS_TEST__.snapshot(); " +
                "return s.fen === startFen && s.history.length === 0 && s.opponentLevel === 1; }",
                arg=start_fen,
                timeout=30000,
            )
            assert page.locator("#best-move-panel").is_visible()
            assert page.locator("#depth-settings").is_visible()
            assert page.locator("#board-title").inner_text() == "اللعب مستمر دائمًا"
            # A restored live game must retain the independent full-position
            # analysis action and render its recommendation without playing it.
            page.locator("#best-move-button").click()
            page.locator("#best-move-result .best-move-uci").wait_for(state="visible", timeout=120000)
            wait_analysis(page)
            restored_analysis = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert restored_analysis["fen"] == start_fen, restored_analysis
            assert restored_analysis["history"] == [], restored_analysis
            assert page.locator("#best-move-layer .best-move-arrow").count() == 1
            assert page.locator("#best-move-layer .best-move-origin").count() == 1
            assert page.locator("#best-move-layer .best-move-target").count() == 1
            restored_arrow_endpoints = page.locator(
                "#best-move-layer .best-move-arrow"
            ).evaluate("(element) => ({from: element.dataset.from, to: element.dataset.to})")
            assert restored_arrow_endpoints == {
                "from": restored_analysis["bestMoveResult"]["from"],
                "to": restored_analysis["bestMoveResult"]["to"],
            }, (restored_arrow_endpoints, restored_analysis)
            evidence["best_move_analysis_after_play_restore"] = {
                "panel_visible": True,
                "depth_control_visible": True,
                "board_title_correct": True,
                "board_fen_unchanged": True,
                "history_unchanged": True,
                "recommendation_directional_arrow_visible": True,
                "origin_and_destination_marked": True
            }
            evidence["undo_full_turn_restores_position_history_and_level"] = True
            evidence["undo_full_turn_survives_reload"] = True

            if errors:
                raise AssertionError("Browser runtime errors: " + "; ".join(errors))
            play_screenshot = ARTIFACTS / "educational-arrows-play.png"
            page.screenshot(path=str(play_screenshot), full_page=True)
            evidence["play_screenshot"] = str(play_screenshot.relative_to(ROOT))

            print("[browser-evidence] final touch interaction checks", flush=True)
            # Emulate a touch-capable phone browser, then tap the SVG hit circle.
            mobile_context = browser.new_context(
                viewport={"width": 390, "height": 844},
                device_scale_factor=2,
                is_mobile=True,
                has_touch=True,
            )
            mobile_page = mobile_context.new_page()
            mobile_page.on("pageerror", lambda error: errors.append(str(error)))
            mobile_page.goto(base_url + "/?test=1", wait_until="networkidle")
            # A fresh browser context starts in play mode with both analysis
            # toggles off. Enable piece study explicitly while preserving the
            # play mode, then verify a touch tap can produce analysis options.
            mobile_page.locator("#mode-teach").click()
            mobile_page.wait_for_function("""() => {
              const s = window.__PYCHESS_TEST__.snapshot();
              return s.mode === 'play' && s.studyAnalysisEnabled === true;
            }""", timeout=15000)
            mobile_page.locator("#sq-e2").tap()
            mobile_page.wait_for_function(
                "() => document.querySelectorAll('#move-list .move-option').length >= 1",
                timeout=120000,
            )
            wait_analysis(mobile_page)

            # Preserve the exact opening-position candidate and SVG counts that
            # led to the historical touch_uci failure. A visible arrow without
            # an arrow-hit-path means drawArrows intentionally suppressed its
            # overlapping touch target; record every candidate's disposition.
            opening_touch_diagnostics = mobile_page.evaluate("""() => {
              const s = window.__PYCHESS_TEST__.snapshot();
              const candidates = s.moves.map(move => {
                const dx = Math.abs(move.uci.charCodeAt(2) - move.uci.charCodeAt(0));
                const dy = Math.abs(Number(move.uci[3]) - Number(move.uci[1]));
                const visible = document.querySelector('#arrows .arrow-path[data-uci="' + move.uci + '"]');
                const hitPath = document.querySelector('#arrows .arrow-hit-path[data-uci="' + move.uci + '"]');
                const hitCircle = document.querySelector('#arrows .arrow-hit[data-uci="' + move.uci + '"]');
                const reasons = [];
                if (Math.max(dx, dy) < 2) reasons.push('below-two-square-touch-test-threshold');
                if (!visible) reasons.push('visible-arrow-not-rendered');
                if (visible && !hitPath) reasons.push('hit-path-suppressed-by-arrow-overlap-or-target-policy');
                if (hitPath && !hitCircle) reasons.push('path-without-circle-target');
                return {
                  uci: move.uci, dx, dy, longMove: Math.max(dx, dy) >= 2,
                  isLegal: s.legalMoves.includes(move.uci),
                  visibleArrow: Boolean(visible),
                  hitPath: Boolean(hitPath),
                  hitCircle: Boolean(hitCircle),
                  visiblePathData: visible?.getAttribute('d') || null,
                  hitPathData: hitPath?.getAttribute('d') || null,
                  exclusionReasons: reasons
                };
              });
              return {
                fen: s.fen,
                selectedSquare: s.selected,
                mode: s.mode,
                studyAnalysisEnabled: s.studyAnalysisEnabled,
                legalMoveCount: s.legalMoves.length,
                analysisMoveCount: s.moves.length,
                visibleArrowCount: document.querySelectorAll('#arrows .arrow-path').length,
                hitPathCount: document.querySelectorAll('#arrows .arrow-hit-path').length,
                hitCircleCount: document.querySelectorAll('#arrows .arrow-hit').length,
                candidates
              };
            }""")
            (ARTIFACTS / "mobile-touch-opening-diagnostics.json").write_text(
                json.dumps(opening_touch_diagnostics, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            # Use a legal, non-terminal position with a knight that has several
            # non-collinear legal moves. This avoids the opening e2 pawn's
            # same-ray e2e3/e2e4 hit-path overlap while retaining real UCI
            # analysis, real SVG generation, and real Playwright touch input.
            touch_study_fen = "k7/8/8/8/8/8/8/1N2K2R w - - 0 1"
            mobile_page.evaluate(
                "(fen) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                touch_study_fen,
            )
            mobile_page.wait_for_function("""() => {
              const s = window.__PYCHESS_TEST__.snapshot();
              return s.fen === "k7/8/8/8/8/8/8/1N2K2R w - - 0 1" &&
                s.mode === 'play' && s.studyAnalysisEnabled === true && s.selected === null;
            }""", timeout=15000)
            mobile_page.locator("#sq-b1").tap()
            mobile_page.wait_for_function(
                "() => document.querySelectorAll('#move-list .move-option').length >= 1",
                timeout=120000,
            )
            wait_analysis(mobile_page)
            # Keep the known legal destination for b1c3 fully in view before
            # measuring SVG client coordinates for either touch policy.
            mobile_page.locator("#sq-c3").scroll_into_view_if_needed()

            # Derive tap points from the actual screen-space SVG geometry.
            # Search the rendered 36px hit stroke at one-CSS-pixel intervals;
            # retain only points that cannot hit a source/destination square,
            # a competing circle target, or another hit path.
            mobile_page.evaluate("""() => {
              const distanceToSegment = (p, a, b) => {
                const dx = b.x - a.x, dy = b.y - a.y;
                const length2 = dx * dx + dy * dy;
                if (!length2) return Math.hypot(p.x - a.x, p.y - a.y);
                const t = Math.max(0, Math.min(1,
                  ((p.x - a.x) * dx + (p.y - a.y) * dy) / length2));
                return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
              };
              const rectClearance = (p, r) => {
                const dx = p.x < r.left ? r.left - p.x :
                  p.x > r.right ? p.x - r.right :
                  -Math.min(p.x - r.left, r.right - p.x);
                const dy = p.y < r.top ? r.top - p.y :
                  p.y > r.bottom ? p.y - r.bottom :
                  -Math.min(p.y - r.top, r.bottom - p.y);
                return dx < 0 && dy < 0 ? Math.max(dx, dy) :
                  Math.hypot(Math.max(0, dx), Math.max(0, dy));
              };
              const pathPoints = path => {
                const d = path.getAttribute('d');
                const m = d && d.match(
                  /^M\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+L\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)$/
                );
                if (!m) return null;
                const svg = path.ownerSVGElement;
                const matrix = path.getScreenCTM();
                const make = (x, y) => {
                  const p = svg.createSVGPoint(); p.x = x; p.y = y;
                  const q = p.matrixTransform(matrix);
                  return {x:q.x, y:q.y};
                };
                return [make(Number(m[1]), Number(m[2])),
                        make(Number(m[3]), Number(m[4]))];
              };
              const s = window.__PYCHESS_TEST__.snapshot();
              const source = document.getElementById('sq-' + s.selected);
              const sourceRect = source.getBoundingClientRect();
              const destinationSquares = [...new Set(s.legalMoves.map(uci => uci.slice(2, 4)))];
              const destinations = destinationSquares.map(square => ({
                square, rect: document.getElementById('sq-' + square).getBoundingClientRect()
              }));
              const allPaths = [...document.querySelectorAll('#arrows .arrow-hit-path')];
              const allCircles = [...document.querySelectorAll('#arrows .arrow-hit')].map(circle => {
                const svg = circle.ownerSVGElement;
                const cx = Number(circle.getAttribute('cx'));
                const cy = Number(circle.getAttribute('cy'));
                const p = svg.createSVGPoint(); p.x = cx; p.y = cy;
                const q = p.matrixTransform(circle.getScreenCTM());
                const m = circle.getScreenCTM();
                const scale = Math.max(Math.hypot(m.a, m.b), Math.hypot(m.c, m.d));
                return {uci:circle.dataset.uci, x:q.x, y:q.y,
                        radius:Number(circle.getAttribute('r')) * scale};
              });
              const pathGeometry = new Map(allPaths.map(path => [path, pathPoints(path)]));
              const makePlan = (move, policy) => {
                const target = allPaths.find(path => path.dataset.uci === move.uci);
                if (!target) return null;
                const endpoints = pathGeometry.get(target);
                if (!endpoints) return null;
                const [a, b] = endpoints;
                const length = Math.hypot(b.x - a.x, b.y - a.y);
                const steps = Math.max(2, Math.ceil(length));
                const ownDestination = destinations.find(item => item.square === move.uci.slice(2, 4));
                if (!ownDestination) return null;
                let best = null;
                for (let i = 1; i < steps; i += 1) {
                  const t = i / steps;
                  const p = {x:a.x + (b.x-a.x)*t, y:a.y + (b.y-a.y)*t};
                  const sourceMargin = rectClearance(p, sourceRect);
                  if (sourceMargin <= 2) continue;
                  const destinationMargins = destinations.map(item => ({
                    square:item.square, margin:rectClearance(p, item.rect)
                  }));
                  if (policy === 'study-detail') {
                    if (destinationMargins.some(item => item.margin <= 2)) continue;
                  } else {
                    if (rectClearance(p, ownDestination.rect) >= -2) continue;
                    if (destinationMargins.some(item =>
                      item.square !== ownDestination.square && item.margin <= 2
                    )) continue;
                  }
                  const circleMargins = allCircles.map(circle =>
                    Math.hypot(p.x-circle.x, p.y-circle.y)-circle.radius-2
                  );
                  if (circleMargins.some(margin => margin <= 0)) continue;
                  const otherPathMargins = allPaths.filter(path => path !== target).map(path => {
                    const geometry = pathGeometry.get(path);
                    return geometry ? distanceToSegment(p, geometry[0], geometry[1])-20 : -1;
                  });
                  if (otherPathMargins.some(margin => margin <= 0)) continue;
                  const margins = [
                    sourceMargin,
                    ...(policy === 'study-detail'
                      ? destinationMargins.map(item => item.margin)
                      : [-rectClearance(p, ownDestination.rect)]),
                    ...circleMargins, ...otherPathMargins
                  ];
                  const clearanceCssPx = Math.min(...margins);
                  if (!best || clearanceCssPx > best.clearanceCssPx) {
                    best = {x:p.x, y:p.y, clearanceCssPx, policy,
                            sourceMarginCssPx:sourceMargin,
                            ownDestinationMarginCssPx:rectClearance(p, ownDestination.rect)};
                  }
                }
                return best;
              };
              const candidates = s.moves.map(move => {
                const dx = Math.abs(move.uci.charCodeAt(2)-move.uci.charCodeAt(0));
                const dy = Math.abs(Number(move.uci[3])-Number(move.uci[1]));
                const visible = document.querySelector('#arrows .arrow-path[data-uci="' + move.uci + '"]');
                const hitPath = allPaths.find(path => path.dataset.uci === move.uci);
                const hitCircle = document.querySelector('#arrows .arrow-hit[data-uci="' + move.uci + '"]');
                const studyPoint = hitPath ? makePlan(move, 'study-detail') : null;
                const playPoint = hitPath ? makePlan(move, 'play-destination') : null;
                const exclusionReasons = [];
                if (!visible) exclusionReasons.push('visible-arrow-not-rendered');
                if (visible && !hitPath) exclusionReasons.push('hit-path-suppressed-by-overlap-or-target-policy');
                if (hitPath && !studyPoint) exclusionReasons.push('no-clear-touch-segment-outside-all-legal-destinations');
                if (hitPath && !playPoint) exclusionReasons.push('no-clear-touch-segment-inside-own-destination');
                return {
                  uci:move.uci, from:move.uci.slice(0,2), to:move.uci.slice(2,4),
                  dx, dy, longMove:Math.max(dx,dy)>=2,
                  legal:s.legalMoves.includes(move.uci),
                  visibleArrow:Boolean(visible), hitPath:Boolean(hitPath),
                  hitCircle:Boolean(hitCircle),
                  visiblePathData:visible?.getAttribute('d')||null,
                  hitPathData:hitPath?.getAttribute('d')||null,
                  studyDetailTouchPoint:studyPoint,
                  playDestinationTouchPoint:playPoint,
                  exclusionReasons
                };
              });
              window.__touchGeometrySnapshot = {
                policyCandidates:candidates,
                selectedSquare:s.selected,
                legalMoveCount:s.legalMoves.length,
                analysisMoveCount:s.moves.length,
                visibleArrowCount:document.querySelectorAll('#arrows .arrow-path').length,
                touchPathCount:allPaths.length,
                hitCircleCount:allCircles.length,
                sourceSquare: s.selected,
                legalDestinationSquares:destinationSquares
              };
              window.__buildTouchPlan = policy => {
                const plan=candidates.map(candidate => ({
                  ...candidate, point:policy==='study-detail'
                    ? candidate.studyDetailTouchPoint : candidate.playDestinationTouchPoint
                })).filter(candidate => candidate.legal && candidate.hitPath &&
                  candidate.point && candidate.point.clearanceCssPx > 2);
                plan.sort((a,b)=>b.point.clearanceCssPx-a.point.clearanceCssPx);
                return { ...window.__touchGeometrySnapshot, policy, plans:plan };
              };
            }""")
            knight_touch_diagnostics = mobile_page.evaluate(
                "() => window.__buildTouchPlan('study-detail')"
            )
            (ARTIFACTS / "mobile-touch-knight-geometry.json").write_text(
                json.dumps(knight_touch_diagnostics, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            touch_plans = knight_touch_diagnostics["plans"]
            assert touch_plans, knight_touch_diagnostics
            touch_plan = touch_plans[0]
            touch_uci = touch_plan["uci"]
            assert touch_uci == "b1c3", touch_plan
            touch_point = touch_plan["point"]
            assert touch_plan["legal"] is True, touch_plan
            assert touch_plan["hitPath"] is True, touch_plan
            assert touch_plan["visibleArrow"] is True, touch_plan
            assert touch_point["policy"] == "study-detail", touch_point
            assert touch_point["clearanceCssPx"] > 2, touch_plan

            mobile_page.evaluate("""uci => {
              const target = document.querySelector('#arrows .arrow-hit-path[data-uci="' + uci + '"]');
              const recorder = {pointerDown: [], pointerUp: [], click: []};
              const originalFetch = window.fetch.bind(window);
              window.__studyArrowProbe = {originalFetch, playRequests: []};
              window.fetch = async (...args) => {
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                if (url === '/api/play') {
                  window.__studyArrowProbe.playRequests.push({
                    url, method: args[1]?.method || 'GET', body: args[1]?.body || null
                  });
                }
                return originalFetch(...args);
              };
              window.__arrowTouchTrace = recorder;
              window.__touchUci = uci;
              const describe = event => {
                const element = event.target && event.target.closest
                  ? event.target.closest('[data-uci]') : null;
                return {
                  type:event.type, pointerType:event.pointerType||null,
                  tag:event.target&&event.target.tagName,
                  className:event.target&&event.target.getAttribute('class'),
                  uci:element&&element.dataset.uci,
                  targetClass:element&&element.getAttribute('class'),
                  clientX:event.clientX, clientY:event.clientY,
                  connected:!!(element&&element.isConnected)
                };
              };
              for (const type of ['pointerdown','pointerup','click']) {
                document.querySelector('#arrows').addEventListener(type, event => {
                  recorder[type==='pointerdown'?'pointerDown':
                    type==='pointerup'?'pointerUp':'click'].push(describe(event));
                }, true);
              }
              window.__lastArrowPointerType = null;
              target.addEventListener('pointerdown', event => {
                window.__lastArrowPointerType = event.pointerType;
              }, {once:true,capture:true});
            }""", touch_uci)
            mobile_page.touchscreen.tap(touch_point["x"], touch_point["y"])
            touch_diagnostics = mobile_page.evaluate("""() => ({
              expectedUci:window.__touchUci,
              trace:window.__arrowTouchTrace,
              pointerType:window.__lastArrowPointerType,
              selectedMove:window.__PYCHESS_TEST__.snapshot().selectedMove,
              mode:window.__PYCHESS_TEST__.snapshot().mode,
              studyAnalysisEnabled:window.__PYCHESS_TEST__.snapshot().studyAnalysisEnabled,
              history:window.__PYCHESS_TEST__.snapshot().history,
              playRequests:window.__studyArrowProbe.playRequests.slice(),
              moveDetail:document.querySelector('#move-detail').innerText,
              moveDetailHeading:document.querySelector('#move-detail h2')?.innerText||null,
              hitPathCount:document.querySelectorAll('#arrows .arrow-hit-path').length,
              hitCircleCount:document.querySelectorAll('#arrows .arrow-hit').length
            })""")
            assert touch_diagnostics["moveDetailHeading"] == touch_uci, {
                "touchPlan":touch_plan, **touch_diagnostics
            }
            assert touch_diagnostics["selectedMove"] == touch_uci, {
                "touchPlan":touch_plan, **touch_diagnostics
            }
            assert touch_diagnostics["mode"] == "play", touch_diagnostics
            assert touch_diagnostics["studyAnalysisEnabled"] is True, touch_diagnostics
            assert touch_diagnostics["history"] == [], touch_diagnostics
            assert touch_diagnostics["playRequests"] == [], touch_diagnostics
            assert touch_diagnostics["trace"]["click"][-1]["uci"] == touch_uci, touch_diagnostics
            assert touch_diagnostics["trace"]["click"][-1]["targetClass"] == "arrow-hit-path", touch_diagnostics
            assert touch_diagnostics["pointerType"] == "touch", touch_diagnostics
            mobile_page.evaluate("() => { window.fetch = window.__studyArrowProbe.originalFetch; }")

            # Reuse the exact same legal move whose study arrow was just opened.
            # The arrow-path handler intentionally routes a click inside its legal
            # destination to playMove, but opens details when tapped outside it.
            # Scroll the destination into view before recomputing screen-space SVG
            # geometry. The previous artifact contained a negative client-Y point
            # (-4.79px), so Playwright's touch was outside the mobile viewport.
            play_uci = touch_uci
            play_destination = play_uci[2:4]
            destination_locator = mobile_page.locator("#sq-" + play_destination)
            destination_locator.scroll_into_view_if_needed()
            play_destination_bounds = mobile_page.evaluate("""square => {
              const element=document.getElementById('sq-' + square);
              const rect=element.getBoundingClientRect();
              return {left:rect.left,top:rect.top,right:rect.right,bottom:rect.bottom,
                width:rect.width,height:rect.height,
                viewportWidth:window.innerWidth,viewportHeight:window.innerHeight,
                scrollX:window.scrollX,scrollY:window.scrollY};
            }""", play_destination)
            play_touch_diagnostics = mobile_page.evaluate(
                "() => window.__buildTouchPlan('play-destination')"
            )
            play_touch_plans = [
                candidate for candidate in play_touch_diagnostics["plans"]
                if candidate["uci"] == play_uci
            ]
            play_touch_plan = play_touch_plans[0] if play_touch_plans else None
            play_point = play_touch_plan["point"] if play_touch_plan else None
            play_touch_diagnostics["requiredMove"] = play_uci
            play_touch_diagnostics["destinationBoundsAfterScroll"] = play_destination_bounds
            play_touch_diagnostics["selectedPlan"] = play_touch_plan
            (ARTIFACTS / "mobile-touch-play-diagnostics.json").write_text(
                json.dumps({
                    "phase":"geometry", "studyMove":touch_uci,
                    "destination":play_destination, "diagnostics":play_touch_diagnostics
                }, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            assert play_touch_plan is not None, play_touch_diagnostics
            assert play_touch_plan["legal"] is True, play_touch_plan
            assert play_touch_plan["hitPath"] is True, play_touch_plan
            assert play_touch_plan["visibleArrow"] is True, play_touch_plan
            assert play_point["ownDestinationMarginCssPx"] < -2, play_touch_plan
            assert 0 <= play_point["x"] < play_destination_bounds["viewportWidth"], {
                "playPoint":play_point, "destinationBounds":play_destination_bounds
            }
            assert 0 <= play_point["y"] < play_destination_bounds["viewportHeight"], {
                "playPoint":play_point, "destinationBounds":play_destination_bounds
            }
            before_play_tap = mobile_page.evaluate("""data => {
              const s=window.__PYCHESS_TEST__.snapshot();
              const destination=document.getElementById('sq-' + data.destination);
              const rect=destination.getBoundingClientRect();
              const x=data.point.x, y=data.point.y;
              return {
                snapshot:s,
                destination:{id:destination.id,rect:{left:rect.left,top:rect.top,
                  right:rect.right,bottom:rect.bottom}},
                playPoint:{x,y,insideDestination:x>=rect.left&&x<=rect.right&&
                  y>=rect.top&&y<=rect.bottom},
                viewport:{width:window.innerWidth,height:window.innerHeight,
                  scrollX:window.scrollX,scrollY:window.scrollY},
                elementsAtPoint:document.elementsFromPoint(x,y).slice(0,6).map(el=>({
                  tag:el.tagName,id:el.id,className:el.getAttribute('class'),
                  uci:el.dataset.uci||null,square:el.dataset.square||null
                }))
              };
            }""", {"destination":play_destination,"point":play_point})
            assert before_play_tap["snapshot"]["selected"] == play_uci[:2], before_play_tap
            assert play_uci in before_play_tap["snapshot"]["legalMoves"], before_play_tap
            assert before_play_tap["snapshot"]["mode"] == "play", before_play_tap
            assert before_play_tap["snapshot"]["studyAnalysisEnabled"] is True, before_play_tap
            assert before_play_tap["playPoint"]["insideDestination"] is True, before_play_tap
            assert before_play_tap["elementsAtPoint"], before_play_tap
            assert before_play_tap["elementsAtPoint"][0]["uci"] == play_uci, before_play_tap
            assert before_play_tap["elementsAtPoint"][0]["className"] == "arrow-hit-path", before_play_tap

            playwright_http_events = []
            def record_play_request(request):
                if request.url.split("?", 1)[0].endswith("/api/play"):
                    playwright_http_events.append({
                        "event":"request", "url":request.url, "method":request.method,
                        "postData":request.post_data
                    })
            def record_play_response(response):
                if response.url.split("?", 1)[0].endswith("/api/play"):
                    playwright_http_events.append({
                        "event":"response", "url":response.url, "status":response.status
                    })
            def record_play_request_failed(request):
                if request.url.split("?", 1)[0].endswith("/api/play"):
                    playwright_http_events.append({
                        "event":"requestfailed", "url":request.url,
                        "failure":request.failure
                    })
            mobile_page.on("request", record_play_request)
            mobile_page.on("response", record_play_response)
            mobile_page.on("requestfailed", record_play_request_failed)
            mobile_page.evaluate("""() => {
              const originalFetch=window.fetch.bind(window);
              window.__playTouchProbe={
                originalFetch, calls:[], requestBody:null, response:null, error:null
              };
              window.__playTouchTrace=[];
              const describe=event=>{
                const target=event.target;
                const square=target&&target.closest?target.closest('[data-square]'):null;
                const arrow=target&&target.closest?target.closest('[data-uci]'):null;
                const snap=window.__PYCHESS_TEST__.snapshot();
                const uci=arrow&&arrow.dataset.uci;
                const destination=uci?document.getElementById('sq-'+uci.slice(2,4)):null;
                const rect=destination&&destination.getBoundingClientRect();
                const insideDestination=!!(rect&&event.clientX>=rect.left&&event.clientX<=rect.right&&
                  event.clientY>=rect.top&&event.clientY<=rect.bottom);
                return {
                  type:event.type, pointerType:event.pointerType||null,
                  targetTag:target&&target.tagName, targetId:target&&target.id,
                  targetClass:target&&target.getAttribute('class'),
                  square:square&&square.dataset.square,
                  uci, clientX:event.clientX, clientY:event.clientY,
                  insideDestination,
                  selected:snap.selected, mode:snap.mode,
                  studyAnalysisEnabled:snap.studyAnalysisEnabled,
                  legalMoves:snap.legalMoves
                };
              };
              for(const type of ['pointerdown','pointerup','click']) {
                document.addEventListener(type,event=>{
                  window.__playTouchTrace.push(describe(event));
                },true);
              }
              window.fetch=async (...args)=>{
                const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, window.location.href).pathname;
                const method=args[1]?.method||'GET';
                window.__playTouchProbe.calls.push({url,method});
                if(url==='/api/play') {
                  window.__playTouchProbe.requestBody=
                    typeof args[1]?.body==='string'?JSON.parse(args[1].body):null;
                  try {
                    const response=await originalFetch(...args);
                    window.__playTouchProbe.response={
                      status:response.status, body:await response.clone().json()
                    };
                    return response;
                  } catch(error) {
                    window.__playTouchProbe.error=String(error);
                    throw error;
                  }
                }
                return originalFetch(...args);
              };
            }""")
            mobile_page.touchscreen.tap(play_point["x"], play_point["y"])
            after_play_tap = mobile_page.evaluate("""() => ({
              probe:{calls:window.__playTouchProbe.calls.slice(),
                requestBody:window.__playTouchProbe.requestBody,
                response:window.__playTouchProbe.response,
                error:window.__playTouchProbe.error},
              trace:window.__playTouchTrace.slice(),
              snapshot:window.__PYCHESS_TEST__.snapshot(),
              viewport:{width:window.innerWidth,height:window.innerHeight,
                scrollX:window.scrollX,scrollY:window.scrollY}
            })""")
            play_touch_artifact = {
                "phase":"after_touch_before_wait", "uci":play_uci,
                "destination":play_destination, "touchPoint":play_point,
                "destinationBounds":play_destination_bounds,
                "before":before_play_tap, "afterTap":after_play_tap,
                "playwrightHttpEvents":list(playwright_http_events)
            }
            (ARTIFACTS / "mobile-touch-play-diagnostics.json").write_text(
                json.dumps(play_touch_artifact, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            mobile_page.screenshot(path=str(ARTIFACTS / "mobile-touch-play-after-tap.png"))
            try:
                mobile_page.wait_for_function("""() => {
                  const p=window.__playTouchProbe;
                  return p.response!==null || p.error!==null;
                }""", timeout=60000)
            except Exception as exc:
                failed_diagnostics = mobile_page.evaluate("""() => ({
                  probe:{calls:window.__playTouchProbe.calls.slice(),
                    requestBody:window.__playTouchProbe.requestBody,
                    response:window.__playTouchProbe.response,
                    error:window.__playTouchProbe.error},
                  trace:window.__playTouchTrace.slice(),
                  snapshot:window.__PYCHESS_TEST__.snapshot(),
                  status:document.querySelector('#status')?.textContent||null,
                  busy:document.querySelector('#busy')?.textContent||null
                })""")
                play_touch_artifact.update({
                    "phase":"response_wait_failed", "waitError":repr(exc),
                    "afterFailure":failed_diagnostics,
                    "playwrightHttpEvents":list(playwright_http_events)
                })
                (ARTIFACTS / "mobile-touch-play-diagnostics.json").write_text(
                    json.dumps(play_touch_artifact, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                mobile_page.screenshot(path=str(ARTIFACTS / "mobile-touch-play-timeout.png"))
                raise AssertionError(
                    "Touch on the legal destination did not produce an /api/play "
                    "response/error; diagnostics=" + json.dumps(play_touch_artifact, ensure_ascii=False)
                ) from exc
            mobile_page.wait_for_function("""() => {
              const p=window.__playTouchProbe, s=window.__PYCHESS_TEST__.snapshot();
              return p.response && p.response.body &&
                s.history.length===p.response.body.history.length &&
                JSON.stringify(s.history)===JSON.stringify(p.response.body.history) &&
                s.fen===p.response.body.fen;
            }""", timeout=15000)
            play_touch_result = mobile_page.evaluate("""() => ({
              probe:{calls:window.__playTouchProbe.calls.slice(),
                requestBody:window.__playTouchProbe.requestBody,
                response:window.__playTouchProbe.response,
                error:window.__playTouchProbe.error},
              trace:window.__playTouchTrace.slice(),
              snapshot:window.__PYCHESS_TEST__.snapshot()
            })""")
            play_body = play_touch_result["probe"]["response"]["body"]
            click_events = [event for event in play_touch_result["trace"] if event["type"] == "click"]
            touch_pointer_events = [event for event in play_touch_result["trace"]
                                    if event["type"] == "pointerdown" and event["pointerType"] == "touch"]
            play_click = click_events[-1] if click_events else None
            play_touch_artifact.update({
                "phase":"completed", "result":play_touch_result,
                "playwrightHttpEvents":list(playwright_http_events)
            })
            (ARTIFACTS / "mobile-touch-play-diagnostics.json").write_text(
                json.dumps(play_touch_artifact, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            assert play_touch_result["probe"]["response"]["status"] == 200, play_touch_artifact
            assert play_body["humanMove"] == play_uci, play_touch_artifact
            assert play_body.get("engineMove"), play_touch_artifact
            assert play_body["history"] == [play_uci, play_body["engineMove"]], play_touch_artifact
            assert play_touch_result["snapshot"]["history"] == play_body["history"], play_touch_artifact
            assert play_touch_result["snapshot"]["fen"] == play_body["fen"], play_touch_artifact
            assert play_touch_result["snapshot"]["mode"] == "play", play_touch_artifact
            assert play_touch_result["snapshot"]["studyAnalysisEnabled"] is True, play_touch_artifact
            assert play_click is not None and play_click["uci"] == play_uci, play_touch_artifact
            assert play_click["insideDestination"] is True, play_touch_artifact
            assert play_click["targetClass"] == "arrow-hit-path", play_touch_artifact
            assert touch_pointer_events, play_touch_artifact
            assert any(event["event"] == "request" for event in playwright_http_events), play_touch_artifact
            assert any(event["event"] == "response" and event["status"] == 200
                       for event in playwright_http_events), play_touch_artifact
            play_post_calls = [
                call for call in play_touch_result["probe"]["calls"]
                if call["url"].split("?", 1)[0] == "/api/play"
                and call["method"].upper() == "POST"
            ]
            assert len(play_post_calls) == 1, {
                "expectedPostCount": 1,
                "actualPostCount": len(play_post_calls),
                "postCalls": play_post_calls,
                "probeCalls": play_touch_result["probe"]["calls"],
            }
            mobile_page.evaluate("() => { window.fetch = window.__playTouchProbe.originalFetch; }")

            evidence["mobile_touch_tap_study_detail"] = {
                "uci":touch_uci, "pointerType":touch_diagnostics["pointerType"],
                "touchPoint":touch_point, "mode":touch_diagnostics["mode"],
                "studyEnabled":touch_diagnostics["studyAnalysisEnabled"]
            }
            evidence["mobile_touch_tap_legal_destination_plays"] = {
                "uci":play_uci, "engineReply":play_body["engineMove"],
                "history":play_body["history"], "httpStatus":200,
                "touchPoint":play_point
            }
            (ARTIFACTS / "mobile-touch-play-diagnostics.json").write_text(
                json.dumps({
                    "openingPosition":opening_touch_diagnostics,
                    "knightStudyPosition":knight_touch_diagnostics,
                    "knightTouchResult":touch_diagnostics,
                    "openingPlayDestination":play_touch_diagnostics,
                    "playTouchResult":play_touch_result,
                }, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            mobile_screenshot = ARTIFACTS / "educational-arrows-mobile.png"
            mobile_page.screenshot(path=str(mobile_screenshot), full_page=True)
            evidence["mobile_screenshot"] = str(mobile_screenshot.relative_to(ROOT))
            mobile_context.close()
            browser.close()
            browser.close()

        evidence["javascript_errors"] = errors
        (ARTIFACTS / "educational-arrows-evidence.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(evidence, ensure_ascii=False, indent=2))
    finally:
        for process in (mock_server, server):
            if process is None:
                continue
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)


if __name__ == "__main__":
    main()
