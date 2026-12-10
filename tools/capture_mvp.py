#!/usr/bin/env python3
"""Run the local MVP with a real UCI search and save independent browser evidence."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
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




def persistence_init_script(active_raw=None, recovery_raw=None, legacy_raw=None, fault=""):
    seed_lines = []
    for key, value in (
        ("pychess.game.v2", active_raw),
        ("pychess.game.recovery.v1", recovery_raw),
        ("pychess.game.v1", legacy_raw),
    ):
        if value is not None:
            seed_lines.append(
                "nativeSet.call(localStorage, " + json.dumps(key) + ", " + json.dumps(value) + ");"
            )
    seed = "\n".join(seed_lines)
    return f"""(() => {{
      const nativeGet = Storage.prototype.getItem;
      const nativeSet = Storage.prototype.setItem;
      if (nativeGet.call(sessionStorage, '__pychess_persist_seeded') !== '1') {{
        {seed}
        nativeSet.call(sessionStorage, '__pychess_persist_seeded', '1');
      }}
      nativeSet.call(sessionStorage, '__pychess_persist_fault', {json.dumps(fault)});

      Storage.prototype.getItem = function(key) {{
        const activeFault = nativeGet.call(sessionStorage, '__pychess_persist_fault');
        if (activeFault === 'active-read' && key === 'pychess.game.v2') {{
          throw new DOMException('active storage unavailable', 'SecurityError');
        }}
        if (activeFault === 'recovery-read' && key === 'pychess.game.recovery.v1') {{
          throw new DOMException('recovery storage unavailable', 'SecurityError');
        }}
        if (activeFault === 'legacy-read' && key === 'pychess.game.v1') {{
          throw new DOMException('legacy storage unavailable', 'SecurityError');
        }}
        if ((activeFault === 'active-readback' || activeFault === 'active-readback-error') &&
            key === 'pychess.game.v2' &&
            nativeGet.call(sessionStorage, '__pychess_active_written') === '1') {{
          if (activeFault === 'active-readback-error') {{
            throw new DOMException('read-back denied', 'SecurityError');
          }}
          return '{{"readback":"mismatch"}}';
        }}
        return nativeGet.call(this, key);
      }};

      Storage.prototype.setItem = function(key, value) {{
        const activeFault = nativeGet.call(sessionStorage, '__pychess_persist_fault');
        if (activeFault === 'active-write' && key === 'pychess.game.v2') {{
          throw new DOMException('quota reached', 'QuotaExceededError');
        }}
        if (activeFault === 'active-write-error' && key === 'pychess.game.v2') {{
          throw new DOMException('active storage denied', 'SecurityError');
        }}
        if (activeFault === 'recovery-write' && key === 'pychess.game.recovery.v1') {{
          throw new DOMException('storage denied', 'SecurityError');
        }}
        const result = nativeSet.call(this, key, value);
        if ((activeFault === 'active-readback' || activeFault === 'active-readback-error') && key === 'pychess.game.v2') {{
          nativeSet.call(sessionStorage, '__pychess_active_written', '1');
        }}
        return result;
      }};

      const nativeFetch = window.fetch.bind(window);
      window.fetch = async (input, init = {{}}) => {{
        const url = typeof input === 'string' ? input : input.url;
        const activeFault = nativeGet.call(sessionStorage, '__pychess_persist_fault');
        if (url === '/api/status') {{
          if (activeFault === 'status-500') {{
            return new Response(JSON.stringify({{error:'temporary server failure'}}), {{
              status:500, headers:{{'Content-Type':'application/json'}}
            }});
          }}
          if (activeFault === 'status-502') {{
            return new Response(JSON.stringify({{error:'engine unavailable during game validation'}}), {{
              status:502, headers:{{'Content-Type':'application/json'}}
            }});
          }}
          if (activeFault === 'status-504') {{
            return new Response(JSON.stringify({{error:'status timeout'}}), {{
              status:504, headers:{{'Content-Type':'application/json'}}
            }});
          }}
          if (activeFault === 'status-timeout') {{
            throw new DOMException('simulated request timeout', 'TimeoutError');
          }}
          if (activeFault === 'network-error') {{
            throw new TypeError('simulated network disconnect');
          }}
          if (activeFault === 'stale-first' &&
              nativeGet.call(sessionStorage, '__pychess_status_held') !== '1') {{
            nativeSet.call(sessionStorage, '__pychess_status_held', '1');
            return new Promise(resolve => {{
              window.__releaseOldStatus = () => resolve(new Response(
                JSON.stringify({{error:'late invalid response'}}),
                {{status:400, headers:{{'Content-Type':'application/json'}}}}
              ));
            }});
          }}
        }}
        if (url === '/api/play' && activeFault === 'play-502') {{
          return new Response(JSON.stringify({{error:'engine unavailable'}}), {{
            status:502, headers:{{'Content-Type':'application/json'}}
          }});
        }}
        return nativeFetch(input, init);
      }};

      window.__persistenceTest = Object.freeze({{
        setFault(value) {{
          nativeSet.call(sessionStorage, '__pychess_persist_fault', value || '');
        }},
        raw(key) {{
          return nativeGet.call(localStorage, key);
        }}
      }});
    }})();"""


def main():
    port = int(os.environ.get("PCHESS_PORT", "8765"))
    base_url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [sys.executable, "-m", "educational_arrows.server", "--port", str(port)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    errors = []
    evidence = {
        "event_sha": os.environ.get("PYCHESS_EVENT_SHA") or os.environ.get("GITHUB_SHA"),
        "pr_head_sha": os.environ.get("PYCHESS_PR_HEAD_SHA") or None,
        "pr_merge_sha": os.environ.get("PYCHESS_PR_MERGE_SHA") or None,
        "checked_out_sha": os.environ.get("PYCHESS_CHECKED_OUT_SHA") or None,
        "pr_number": os.environ.get("PYCHESS_PR_NUMBER") or None,
        "pr_metadata_source": os.environ.get("PYCHESS_PR_METADATA_SOURCE") or None,
        "commit_sha": os.environ.get("PYCHESS_CHECKED_OUT_SHA") or os.environ.get("GITHUB_SHA"),
    }
    try:
        wait_for_server(base_url + "/api/health", server)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1050}, device_scale_factor=1)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base_url + "/?test=1", wait_until="networkidle")

            # Exact board-square parity and accessible row/grid structure.
            colors = page.evaluate("""() => Object.fromEntries(
              ['a1','h1','a8','h8'].map(s => [s, document.querySelector('#sq-' + s).classList.contains('dark')])
            )""")
            assert colors == {"a1": True, "h1": False, "a8": False, "h8": True}, colors
            assert page.locator("#board > [role=row]").count() == 8
            assert page.locator("#board [role=gridcell]").count() == 64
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
            assert migrated["mode"] == "play", migrated
            assert migrated["history"] == ["g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1", "f6g8"], migrated
            assert migrated["gameStatus"] == "threefold_repetition", migrated
            assert migrated["gameClaim"]["claim"] == "threefold_repetition", migrated
            assert migration_page.locator("#game-moves li").count() == 4
            legacy_backup = migration_page.evaluate("() => localStorage.getItem('pychess.game.v1')")
            migrated_v2 = migration_page.evaluate("() => JSON.parse(localStorage.getItem('pychess.game.v2'))")
            assert legacy_backup, "Migration deleted the v1 recovery copy"
            assert migrated_v2["gameStatus"] == "threefold_repetition", migrated_v2
            migration_page.reload(wait_until="networkidle")
            migrated_again = migration_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert migrated_again["gameStatus"] == "threefold_repetition", migrated_again
            assert migrated_again["gameClaim"]["claim"] == "threefold_repetition", migrated_again
            # A claimed terminal game cannot accept another move after reload.
            migration_page.locator("#sq-e2").click()
            claimed_after_click = migration_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert claimed_after_click["fen"] == migrated_again["fen"], claimed_after_click
            assert claimed_after_click["history"] == migrated_again["history"], claimed_after_click
            assert claimed_after_click["gameStatus"] == "threefold_repetition", claimed_after_click
            evidence["v1_migration"] = {
                "history": migrated["history"],
                "reload_status": migrated_again["gameStatus"],
                "play_blocked_after_reload": True,
                "game_status": migrated["gameStatus"],
                "legacy_copy_retained": True,
                "v2_claim_persisted": True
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
            assert invalid_claim_snapshot["gameStatus"] == "threefold_repetition", invalid_claim_snapshot
            assert invalid_claim_snapshot["gameClaim"] == {"claim": "threefold_repetition", "move": None}, invalid_claim_snapshot
            assert invalid_claim_snapshot["history"] == [], invalid_claim_snapshot
            invalid_claim_raw = invalid_claim_page.evaluate("() => localStorage.getItem('pychess.game.v2')")
            assert json.loads(invalid_claim_raw)["gameClaim"]["claim"] == "threefold_repetition"
            evidence["v2_unverified_claim_locked_without_erasing_result"] = True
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
            assert invalid_terminal_snapshot["gameStatus"] == "fivefold_repetition", invalid_terminal_snapshot
            assert invalid_terminal_snapshot["history"] == [], invalid_terminal_snapshot
            invalid_terminal_raw = invalid_terminal_page.evaluate("() => localStorage.getItem('pychess.game.v2')")
            assert json.loads(invalid_terminal_raw)["gameStatus"] == "fivefold_repetition"
            evidence["v2_unverified_automatic_result_locked_without_erasing_result"] = True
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
            v2_page.locator("#mode-play").click()
            assert v2_page.evaluate("() => window.__PYCHESS_TEST__.snapshot().mode") == "teach"
            evidence["v2_missing_history_recovery"] = {
                "fen_preserved": True,
                "mode": "teach",
                "play_blocked": True
            }
            v2_context.close()

            # Persistence fault injection uses the browser's actual Storage API.
            # These checks inspect raw localStorage bytes after each operation.
            START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPP1PPP/RNBQKBNR w KQkq - 0 1"
            seed_record = {
                "fen": START_FEN,
                "mode": "play",
                "lastMove": None,
                "history": [],
                "startFen": START_FEN,
                "gameStatus": None,
                "gameClaim": None,
                "playHistoryUnavailable": False,
                "restoredFromRecovery": False,
                "restoreNotice": None,
            }
            seed_raw = json.dumps(seed_record, separators=(",", ":"), ensure_ascii=False)

            # QuotaExceededError writing the active slot leaves the active game
            # and the recovery copy unchanged.
            quota_context = browser.new_context()
            quota_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=seed_raw, fault="active-write"
            ))
            quota_page = quota_context.new_page()
            quota_page.goto(base_url + "/?test=1", wait_until="networkidle")
            quota_page.locator("#depth").select_option("2")
            quota_page.locator("#sq-d2").click()
            quota_page.locator("#sq-d4 .legal-dot").wait_for(timeout=30000)
            quota_page.locator("#sq-d4").click()
            quota_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); "
                "return s.storageNotice && s.storageNotice.includes('write-active'); }",
                timeout=120000,
            )
            quota_snapshot = quota_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            quota_storage = quota_page.evaluate("""() => ({
              active: window.__persistenceTest.raw('pychess.game.v2'),
              recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
            })""")
            assert quota_snapshot["fen"] != START_FEN and len(quota_snapshot["history"]) == 2, quota_snapshot
            assert quota_snapshot["gameVerified"] is True, quota_snapshot
            assert "write-active" in quota_snapshot["storageNotice"], quota_snapshot
            assert quota_storage == {"active": seed_raw, "recovery": seed_raw}, quota_storage
            evidence["storage_quota_exceeded_active_write_preserved_last_good"] = True
            quota_page.reload(wait_until="networkidle")
            quota_after_reload = quota_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            quota_after_reload_raw = quota_page.evaluate("""() => ({
              active: window.__persistenceTest.raw('pychess.game.v2'),
              recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
            })""")
            assert quota_after_reload["fen"] == START_FEN, quota_after_reload
            assert quota_after_reload["history"] == [], quota_after_reload
            assert quota_after_reload_raw == {"active": seed_raw, "recovery": seed_raw}, quota_after_reload_raw
            evidence["storage_quota_failure_survives_page_reload"] = True
            quota_context.close()

            # SecurityError from the active setItem path must also preserve
            # the active bytes and the previous recovery snapshot.
            active_security_context = browser.new_context()
            active_security_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=seed_raw, fault="active-write-error"
            ))
            active_security_page = active_security_context.new_page()
            active_security_page.goto(base_url + "/?test=1", wait_until="networkidle")
            active_security_page.locator("#depth").select_option("2")
            active_security_page.locator("#sq-d2").click()
            active_security_page.locator("#sq-d4 .legal-dot").wait_for(timeout=30000)
            active_security_page.locator("#sq-d4").click()
            active_security_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); "
                "return s.storageNotice && s.storageNotice.includes('write-active'); }",
                timeout=120000,
            )
            active_security_snapshot = active_security_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            active_security_storage = active_security_page.evaluate("""() => ({
              active: window.__persistenceTest.raw('pychess.game.v2'),
              recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
            })""")
            assert active_security_snapshot["gameVerified"] is True, active_security_snapshot
            assert len(active_security_snapshot["history"]) == 2, active_security_snapshot
            assert "write-active" in active_security_snapshot["storageNotice"], active_security_snapshot
            assert active_security_storage == {"active": seed_raw, "recovery": seed_raw}, active_security_storage
            evidence["storage_security_error_active_write_preserves_last_good"] = True
            active_security_context.close()

            # SecurityError on recovery write must prevent the active slot
            # from being replaced.
            recovery_write_context = browser.new_context()
            recovery_write_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=None, fault="recovery-write"
            ))
            recovery_write_page = recovery_write_context.new_page()
            recovery_write_page.goto(base_url + "/?test=1", wait_until="networkidle")
            recovery_write_snapshot = recovery_write_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            recovery_write_storage = recovery_write_page.evaluate("""() => ({
              active: window.__persistenceTest.raw('pychess.game.v2'),
              recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
            })""")
            assert recovery_write_snapshot["gameVerified"] is True, recovery_write_snapshot
            assert "write-recovery" in recovery_write_snapshot["storageNotice"], recovery_write_snapshot
            assert recovery_write_storage == {"active": seed_raw, "recovery": None}, recovery_write_storage
            evidence["storage_security_error_recovery_write_blocks_active_write"] = True
            recovery_write_context.close()

            # An active read failure is not treated as an empty slot. The
            # verified recovery copy is displayed, while the unknown active
            # key is left untouched.
            active_read_context = browser.new_context()
            active_read_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=seed_raw, fault="active-read"
            ))
            active_read_page = active_read_context.new_page()
            active_read_page.goto(base_url + "/?test=1", wait_until="networkidle")
            active_read_snapshot = active_read_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            active_read_storage = active_read_page.evaluate("""() => ({
              active: window.__persistenceTest.raw('pychess.game.v2'),
              recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
            })""")
            assert active_read_snapshot["fen"] == START_FEN, active_read_snapshot
            assert active_read_snapshot["gameVerified"] is True, active_read_snapshot
            assert "preserve-active" in active_read_snapshot["storageNotice"], active_read_snapshot
            assert active_read_storage == {"active": seed_raw, "recovery": seed_raw}, active_read_storage
            evidence["storage_active_read_security_error_uses_recovery_without_overwrite"] = True
            active_read_context.close()

            # A recovery read failure blocks all writes even though the active
            # record itself was readable and the server validated its history.
            recovery_read_context = browser.new_context()
            recovery_read_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=seed_raw, fault="recovery-read"
            ))
            recovery_read_page = recovery_read_context.new_page()
            recovery_read_page.goto(base_url + "/?test=1", wait_until="networkidle")
            recovery_read_snapshot = recovery_read_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            recovery_read_storage = recovery_read_page.evaluate("""() => ({
              active: window.__persistenceTest.raw('pychess.game.v2'),
              recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
            })""")
            assert recovery_read_snapshot["gameVerified"] is True, recovery_read_snapshot
            assert "read-recovery" in recovery_read_snapshot["storageNotice"], recovery_read_snapshot
            assert recovery_read_storage == {"active": seed_raw, "recovery": seed_raw}, recovery_read_storage
            evidence["storage_recovery_read_security_error_does_not_replace_active"] = True
            recovery_read_context.close()

            # After an active write, a deliberately mismatching read-back must
            # not replace the last server-verified recovery record.
            readback_context = browser.new_context()
            readback_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=seed_raw
            ))
            readback_page = readback_context.new_page()
            readback_page.goto(base_url + "/?test=1", wait_until="networkidle")
            readback_page.evaluate("() => window.__persistenceTest.setFault('active-readback')")
            readback_page.locator("#sq-d2").click()
            readback_page.locator("#sq-d4 .legal-dot").wait_for(timeout=30000)
            readback_page.locator("#sq-d4").click()
            readback_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); "
                "return s.history && s.history.length === 2 && s.storageNotice; }",
                timeout=120000,
            )
            readback_snapshot = readback_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            readback_storage = readback_page.evaluate("""() => ({
              active: JSON.parse(window.__persistenceTest.raw('pychess.game.v2')),
              recovery: JSON.parse(window.__persistenceTest.raw('pychess.game.recovery.v1'))
            })""")
            assert len(readback_snapshot["history"]) == 2, readback_snapshot
            assert readback_snapshot["storageNotice"], readback_snapshot
            assert readback_storage["active"]["history"] != [], readback_storage
            assert readback_storage["recovery"]["history"] == [], readback_storage
            assert readback_storage["recovery"]["fen"] == START_FEN, readback_storage
            evidence["storage_readback_mismatch_keeps_previous_recovery"] = True
            readback_context.close()

            # A getItem SecurityError after a successful setItem is distinct
            # from a wrong read-back value but must preserve the same recovery.
            readback_error_context = browser.new_context()
            readback_error_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=seed_raw, fault="active-readback-error"
            ))
            readback_error_page = readback_error_context.new_page()
            readback_error_page.goto(base_url + "/?test=1", wait_until="networkidle")
            readback_error_page.locator("#sq-d2").click()
            readback_error_page.locator("#sq-d4 .legal-dot").wait_for(timeout=30000)
            readback_error_page.locator("#sq-d4").click()
            readback_error_page.wait_for_function(
                "() => { const s = window.__PYCHESS_TEST__.snapshot(); "
                "return s.history && s.history.length === 2 && s.storageNotice; }",
                timeout=120000,
            )
            readback_error_snapshot = readback_error_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            readback_error_storage = readback_error_page.evaluate("""() => ({
              active: JSON.parse(window.__persistenceTest.raw('pychess.game.v2')),
              recovery: JSON.parse(window.__persistenceTest.raw('pychess.game.recovery.v1'))
            })""")
            assert readback_error_snapshot["history"] and len(readback_error_snapshot["history"]) == 2, readback_error_snapshot
            assert "read-back" in readback_error_snapshot["storageNotice"], readback_error_snapshot
            assert readback_error_storage["active"]["history"] != [], readback_error_storage
            assert readback_error_storage["recovery"]["history"] == [], readback_error_storage
            assert readback_error_storage["recovery"]["fen"] == START_FEN, readback_error_storage
            evidence["storage_readback_security_error_keeps_previous_recovery"] = True
            readback_error_context.close()

            # Corrupt JSON and a legal-looking but illegal UCI history are
            # preserved byte-for-byte. A structurally sound recovery record is
            # independently revalidated before becoming the active game.
            illegal_history_raw = json.dumps({
                **seed_record,
                "history": ["e2e5"],
            }, separators=(",", ":"))
            for case_name, bad_active in (
                ("malformed-json", "{broken-json"),
                ("json-null", "null"),
                ("illegal-history", illegal_history_raw),
            ):
                fallback_context = browser.new_context()
                fallback_context.add_init_script(persistence_init_script(
                    active_raw=bad_active, recovery_raw=seed_raw
                ))
                fallback_page = fallback_context.new_page()
                fallback_page.goto(base_url + "/?test=1", wait_until="networkidle")
                fallback_page.wait_for_function(
                    "() => window.__PYCHESS_TEST__.snapshot().gameVerified === true",
                    timeout=30000,
                )
                fallback_snapshot = fallback_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                fallback_storage = fallback_page.evaluate("""() => ({
                  active: JSON.parse(window.__persistenceTest.raw('pychess.game.v2')),
                  recovery: JSON.parse(window.__persistenceTest.raw('pychess.game.recovery.v1')),
                  corrupt: window.__persistenceTest.raw('pychess.game.corrupt.v1')
                })""")
                assert fallback_snapshot["fen"] == START_FEN, fallback_snapshot
                assert fallback_snapshot["history"] == [], fallback_snapshot
                assert fallback_storage["corrupt"] == bad_active, fallback_storage
                assert fallback_storage["active"]["history"] == [], fallback_storage
                assert fallback_storage["recovery"]["history"] == [], fallback_storage
                fallback_page.reload(wait_until="networkidle")
                fallback_again = fallback_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                assert fallback_again["gameVerified"] is True, fallback_again
                assert fallback_again["restoredFromRecovery"] is True, fallback_again
                assert "نسخة الاسترداد السابقة" in (fallback_again["restoreNotice"] or ""), fallback_again
                evidence["recovery_fallback_" + case_name] = True
                evidence["recovery_provenance_survives_reload_" + case_name] = True
                fallback_context.close()

            # Failure to read the legacy key is not interpreted as absence
            # and does not delete the old Android/Web record.
            legacy_raw = json.dumps({
                "fen": START_FEN,
                "mode": "play",
                "lastMove": {"from": "e2", "to": "e4"},
            }, separators=(",", ":"))
            legacy_read_context = browser.new_context()
            legacy_read_context.add_init_script(persistence_init_script(
                legacy_raw=legacy_raw, fault="legacy-read"
            ))
            legacy_read_page = legacy_read_context.new_page()
            legacy_read_page.goto(base_url + "/?test=1", wait_until="networkidle")
            legacy_read_snapshot = legacy_read_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            legacy_read_storage = legacy_read_page.evaluate("""() => ({
              v1: window.__persistenceTest.raw('pychess.game.v1'),
              v2: window.__persistenceTest.raw('pychess.game.v2')
            })""")
            assert legacy_read_snapshot["gameVerified"] is False, legacy_read_snapshot
            assert "تعذر الوصول إلى سجل الإصدار القديم" in (legacy_read_snapshot["restoreNotice"] or ""), legacy_read_snapshot
            assert legacy_read_storage == {"v1": legacy_raw, "v2": None}, legacy_read_storage
            evidence["storage_legacy_read_failure_keeps_v1"] = True
            legacy_read_context.close()

            # HTTP 500/504 and a disconnected fetch are service failures, not
            # data corruption. They do not change the exact stored bytes.
            for fault_name in ("status-500", "status-502", "status-504", "status-timeout", "network-error"):
                service_context = browser.new_context()
                service_context.add_init_script(persistence_init_script(
                    active_raw=seed_raw, recovery_raw=seed_raw, fault=fault_name
                ))
                service_page = service_context.new_page()
                service_page.goto(base_url + "/?test=1", wait_until="networkidle")
                service_snapshot = service_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                service_storage = service_page.evaluate("""() => ({
                  active: window.__persistenceTest.raw('pychess.game.v2'),
                  recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
                })""")
                assert service_snapshot["gameVerified"] is False, service_snapshot
                assert service_snapshot["fen"] == START_FEN and service_snapshot["history"] == [], service_snapshot
                assert service_storage == {"active": seed_raw, "recovery": seed_raw}, service_storage
                service_page.evaluate("() => window.__persistenceTest.setFault('')")
                service_page.locator("#mode-play").click()
                service_page.wait_for_function(
                    "() => window.__PYCHESS_TEST__.snapshot().gameVerified === true",
                    timeout=30000,
                )
                retried_snapshot = service_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                assert retried_snapshot["gameVerified"] is True, retried_snapshot
                assert retried_snapshot["history"] == [], retried_snapshot
                evidence["transient_" + fault_name + "_retry_succeeded_without_data_loss"] = True

                # A failed engine play response must also leave the current
                # move, FEN and both storage records unchanged.
                service_page.evaluate("() => window.__persistenceTest.setFault('play-502')")
                service_page.locator("#sq-d2").click()
                service_page.locator("#sq-d4 .legal-dot").wait_for(timeout=30000)
                service_page.locator("#sq-d4").click()
                service_page.wait_for_function(
                    "() => document.querySelector('#status').textContent.includes('engine unavailable')",
                    timeout=30000,
                )
                engine_snapshot = service_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                engine_storage = service_page.evaluate("""() => ({
                  active: window.__persistenceTest.raw('pychess.game.v2'),
                  recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
                })""")
                assert engine_snapshot["fen"] == START_FEN and engine_snapshot["history"] == [], engine_snapshot
                assert engine_storage == {"active": seed_raw, "recovery": seed_raw}, engine_storage
                evidence["engine_502_keeps_previous_game_memory_and_storage_" + fault_name] = True
                service_context.close()

            # Cancel a held /api/status request while it is executing. Its
            # eventual 400 response must not lock the current game or rewrite
            # either storage key. A later explicit retry should still succeed.
            cancel_context = browser.new_context()
            cancel_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=seed_raw, fault="stale-first"
            ))
            cancel_page = cancel_context.new_page()
            cancel_page.goto(base_url + "/?test=1", wait_until="domcontentloaded")
            cancel_page.wait_for_function(
                "() => sessionStorage.getItem('__pychess_status_held') === '1'",
                timeout=15000,
            )
            cancel_page.evaluate("() => window.__PYCHESS_TEST__.cancelPending()")
            cancel_page.evaluate("() => window.__releaseOldStatus()")
            cancel_page.wait_for_timeout(200)
            cancelled_snapshot = cancel_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            cancelled_storage = cancel_page.evaluate("""() => ({
              active: window.__persistenceTest.raw('pychess.game.v2'),
              recovery: window.__persistenceTest.raw('pychess.game.recovery.v1')
            })""")
            assert cancelled_snapshot["gameVerified"] is False, cancelled_snapshot
            assert cancelled_snapshot["mode"] == "play", cancelled_snapshot
            assert cancelled_snapshot["fen"] == START_FEN and cancelled_snapshot["history"] == [], cancelled_snapshot
            assert cancelled_storage == {"active": seed_raw, "recovery": seed_raw}, cancelled_storage
            cancel_page.evaluate("() => window.__persistenceTest.setFault('')")
            cancel_page.locator("#mode-play").click()
            cancel_page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameVerified === true",
                timeout=30000,
            )
            cancel_retry = cancel_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert cancel_retry["gameVerified"] is True, cancel_retry
            evidence["cancelled_status_request_preserves_game_and_retry_succeeds"] = True
            cancel_context.close()

            # A late 400 response from an older request must not lock or modify
            # the state already accepted by a newer successful request.
            stale_context = browser.new_context()
            stale_context.add_init_script(persistence_init_script(
                active_raw=seed_raw, recovery_raw=seed_raw, fault="stale-first"
            ))
            stale_page = stale_context.new_page()
            stale_page.goto(base_url + "/?test=1", wait_until="domcontentloaded")
            stale_page.wait_for_function(
                "() => sessionStorage.getItem('__pychess_status_held') === '1'",
                timeout=15000,
            )
            stale_page.evaluate("() => window.__persistenceTest.setFault('')")
            stale_page.locator("#mode-play").click()
            stale_page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameVerified === true",
                timeout=30000,
            )
            fresh_snapshot = stale_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert fresh_snapshot["gameVerified"] is True, fresh_snapshot
            stale_page.evaluate("() => window.__releaseOldStatus()")
            stale_page.wait_for_timeout(200)
            after_stale_snapshot = stale_page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            after_stale_storage = stale_page.evaluate("""() => ({
              active: JSON.parse(window.__persistenceTest.raw('pychess.game.v2')),
              recovery: JSON.parse(window.__persistenceTest.raw('pychess.game.recovery.v1'))
            })""")
            assert after_stale_snapshot["gameVerified"] is True, after_stale_snapshot
            assert after_stale_snapshot["mode"] == "play", after_stale_snapshot
            assert after_stale_storage["active"]["history"] == [], after_stale_storage
            assert after_stale_storage["recovery"]["history"] == [], after_stale_storage
            evidence["stale_validation_response_ignored"] = True
            stale_context.close()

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
            assert page.locator("#best-move-layer .best-move-path").count() == 1
            assert page.locator("#arrows .arrow-path").count() == 0

            # A user can cancel the full-position request; a delayed request
            # must not publish a stale move, PV, score, or arrow after cancellation.
            page.evaluate("""() => {
              const original = window.fetch.bind(window);
              window.__bestMoveCancelTest = {
                original, hold: true, intercepted: false, released: null, cancelPosted: false
              };
              window.fetch = async (...args) => {
                const url = typeof args[0] === 'string' ? args[0] : args[0].url;
                if (url === '/api/best-move' && window.__bestMoveCancelTest.hold) {
                  window.__bestMoveCancelTest.hold = false;
                  window.__bestMoveCancelTest.intercepted = true;
                  await new Promise(resolve => {
                    window.__bestMoveCancelTest.released = resolve;
                  });
                }
                const response = await original(...args);
                if (url === '/api/cancel') window.__bestMoveCancelTest.cancelPosted = true;
                return response;
              };
            }""")
            page.locator("#best-move-button").click()
            page.wait_for_function(
                "() => window.__bestMoveCancelTest.intercepted === true", timeout=10000
            )
            assert page.locator("#best-move-button").inner_text() == "إلغاء تحليل أفضل نقلة"
            page.locator("#best-move-button").click()
            page.wait_for_function(
                "() => window.__bestMoveCancelTest.cancelPosted === true", timeout=10000
            )
            page.evaluate("""() => {
              const test = window.__bestMoveCancelTest;
              if (test.released) test.released();
              window.fetch = test.original;
            }""")
            page.wait_for_timeout(200)
            cancelled_snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert cancelled_snapshot["bestMoveResult"] is None, cancelled_snapshot
            assert page.locator("#best-move-layer .best-move-path").count() == 0
            assert page.locator("#best-move-button").inner_text() == "تحليل أفضل نقلة للموقف"
            evidence["best_move_cancelled_without_stale_render"] = True

            page.locator("#sq-e2").click()
            page.wait_for_function("() => document.querySelectorAll('#move-list .move-option').length >= 1", timeout=120000)
            wait_analysis(page)
            page.locator("#best-move-button").click()
            page.locator("#best-move-result .best-move-uci").wait_for(state="visible", timeout=120000)
            wait_analysis(page)
            page.locator("#toggle-arrows").click()
            assert page.locator("#arrow-layer").is_visible()
            assert page.locator("#best-move-layer .best-move-path").count() == 1
            assert page.locator("#arrows").is_hidden()
            page.locator("#toggle-arrows").click()
            evidence["best_move_full_position"] = best_position
            evidence["best_move_arrow_independent"] = True

            # Real PyChess UCI search for e2 pawn moves.
            page.locator("#sq-e2").click()
            page.wait_for_function("() => document.querySelectorAll('#move-list .move-option').length >= 1", timeout=120000)
            wait_analysis(page)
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
            arrow = page.locator('#arrows .arrow-hit[data-uci="' + clickable + '"]')
            arrow.click()  # Use the native pointer action without bypassing hit testing.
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
            page.locator("#mode-play").click()
            assert page.evaluate("window.__PYCHESS_TEST__.snapshot().mode") == "play"
            assert page.locator("#toggle-arrows").is_hidden()
            arrow_debug = page.evaluate("""() => {
              const layer = document.querySelector("#arrow-layer");
              const snapshot = window.__PYCHESS_TEST__.snapshot();
              return {
                mode: snapshot.mode,
                style: layer && layer.getAttribute("style"),
                display: layer && getComputedStyle(layer).display,
                visibility: layer && getComputedStyle(layer).visibility,
                ariaHidden: layer && layer.getAttribute("aria-hidden"),
                svgVisibility: layer && layer.getAttribute("visibility")
              };
            }""")
            assert page.locator("#arrow-layer").is_hidden(), arrow_debug
            page.locator("#reset-board").click()
            page.locator("#mode-teach").click()
            assert page.locator("#toggle-arrows").inner_text() == "إخفاء الأسهم"
            evidence["toggle_mode_reset_consistent"] = True

            # Hold a completed real-UCI result until after mode change.
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__delayNextAnalysis = true;
              window.__analysisResponseCaptured = false;
              window.__releaseDelayedAnalysis = null;
              window.fetch = async (...args) => {
                const response = await originalFetch(...args);
                const url = typeof args[0] === 'string' ? args[0] : args[0].url;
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
            page.locator("#mode-play").click()
            page.evaluate("() => window.__releaseDelayedAnalysis && window.__releaseDelayedAnalysis()")
            page.wait_for_timeout(250)
            assert page.locator("#arrows .arrow-path").count() == 0
            assert "اختر قطعة بيضاء ثم مربعًا قانونيًا" in page.locator("#move-list").inner_text()
            evidence["stale_response"] = "Late completed real-UCI response did not repopulate arrows or overwrite play mode."

            # A delayed analysis response must not undo a Reset after it was completed.
            page.reload(wait_until="networkidle")
            # The previous scenario deliberately persisted play mode across reload;
            # switch back to teaching mode so the next square selection starts /api/analyze.
            page.locator("#mode-teach").click()
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__delayNextAnalysis = true;
              window.__analysisResponseCaptured = false;
              window.__releaseDelayedAnalysis = null;
              window.fetch = async (...args) => {
                const response = await originalFetch(...args);
                const url = typeof args[0] === 'string' ? args[0] : args[0].url;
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

            # Force deterministic out-of-order responses for A/B. The older
            # request's cancel and body are released after the newer B response.
            def install_ordered_fetch():
                page.evaluate("""() => {
                  const originalFetch = window.fetch.bind(window);
                  window.__pendingAnalyzes = [];
                  window.__pendingCancels = [];
                  window.fetch = (input, init = {}) => {
                    const url = typeof input === 'string' ? input : input.url;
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
                page.locator("#sq-e2").click()
                page.wait_for_function("() => window.__pendingAnalyzes.length === 1")
                a = page.evaluate("() => window.__pendingAnalyzes[0].body.requestId")
                # Invoke the normal piece-selection handler while A is pending.
                # The UI click layer blocks extra clicks while busy; this controlled
                # hook verifies request identity and cancellation ordering itself.
                page.evaluate("() => { void window.__PYCHESS_TEST__.selectPiece('d2'); }")
                page.wait_for_function("() => window.__pendingAnalyzes.length === 2")
                b = page.evaluate("() => window.__pendingAnalyzes[1].body.requestId")
                assert a != b
                return a, b
            def release_analysis(index):
                page.evaluate("(i) => window.__pendingAnalyzes[i].resolve()", index)
            def release_cancel():
                page.evaluate("() => window.__pendingCancels.forEach(item => item.resolve())")
            def assert_b_still_current():
                snapshot = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
                assert snapshot["selected"] == "d2", snapshot
                assert snapshot["mode"] == "teach", snapshot
                assert snapshot["selectedMove"] == "d2d4", snapshot
                assert page.locator("#move-detail h2").inner_text() == "d2d4"
                assert page.locator("#move-count").inner_text() == "2"
                assert page.locator("#arrows .arrow-path").count() == 2
                assert page.locator("#busy").is_hidden()
            page.reload(wait_until="networkidle")
            install_ordered_fetch()
            a_id, b_id = begin_ab()
            assert b_id > a_id
            # B reaches the UI first; A then arrives late; finally cancel(A) arrives.
            release_analysis(1)
            page.wait_for_function("() => document.querySelector('#move-detail h2').textContent === 'd2d4'")
            release_analysis(0)
            page.wait_for_timeout(100)
            release_cancel()
            page.wait_for_timeout(100)
            assert_b_still_current()
            evidence["request_order_B_then_A_then_cancel_A"] = {
                "request_a": a_id, "request_b": b_id,
                "rendered_after_all_arrivals": "d2d4",
                "newer_request_preserved": True,
            }

            # Repeat with cancel(A) delivered before the delayed A response.
            page.reload(wait_until="networkidle")
            install_ordered_fetch()
            a_id2, b_id2 = begin_ab()
            assert b_id2 > a_id2
            release_cancel()
            release_analysis(1)
            page.wait_for_function("() => document.querySelector('#move-detail h2').textContent === 'd2d4'")
            release_analysis(0)
            page.wait_for_timeout(150)
            assert_b_still_current()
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
                const url = typeof input === 'string' ? input : input.url;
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
                    fen,
                    startFen: fen,
                    history: ['e2e4', 'b8c6'],
                    claimOptions: [],
                    engineMove:'b8c6',
                    status,
                    message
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
            page.locator("#sq-g7").click()
            page.wait_for_function("() => document.querySelector('#status').textContent.includes('كش مات')", timeout=15000)
            evidence["checkmate_message"] = page.locator("#status").inner_text()

            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                {"fen": "k7/8/2K5/1Q6/8/8/8/8 w - - 0 1"},
            )
            page.locator("#sq-b5").click()
            page.locator("#sq-b6 .legal-dot").wait_for(timeout=15000)
            page.locator("#sq-b6").click()
            page.wait_for_function("() => document.querySelector('#status').textContent.includes('جمود')", timeout=15000)
            evidence["stalemate_message"] = page.locator("#status").inner_text()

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
            page.locator("#claim-option").select_option("threefold_repetition|")
            page.locator("#claim-draw").click()
            page.wait_for_function(
                "() => window.__PYCHESS_TEST__.snapshot().gameStatus === 'threefold_repetition'",
                timeout=15000,
            )
            assert "التكرار الثلاثي" in page.locator("#status").inner_text()
            assert page.locator("#claim-draw").is_hidden()
            evidence["ui_threefold_draw_claim"] = {
                "history_plies": len(repetition_history),
                "claim_accepted": True,
                "history_was_not_inferred_from_fen": True,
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

            # Return to the ordinary start position and verify an actual engine reply.
            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'play')",
                {"fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"},
            )
            page.locator("#sq-e2").click()
            page.locator("#sq-e4 .legal-dot").wait_for(timeout=15000)
            page.locator("#sq-e4").click()
            page.wait_for_function(
                "() => document.querySelector('#status').textContent.includes('رد المحرك')",
                timeout=120000,
            )
            evidence["play_mode_engine_reply"] = page.locator("#status").inner_text()

            if errors:
                raise AssertionError("Browser runtime errors: " + "; ".join(errors))
            play_screenshot = ARTIFACTS / "educational-arrows-play.png"
            page.screenshot(path=str(play_screenshot), full_page=True)
            evidence["play_screenshot"] = str(play_screenshot.relative_to(ROOT))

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
            mobile_page.locator("#sq-e2").tap()
            mobile_page.wait_for_function(
                "() => document.querySelectorAll('#move-list .move-option').length >= 1",
                timeout=120000,
            )
            wait_analysis(mobile_page)
            touch_uci = mobile_page.evaluate("""() => {
              const moves = window.__PYCHESS_TEST__.snapshot().moves;
              return moves.find(move => document.querySelector(
                '#arrows .arrow-hit[data-uci="' + move.uci + '"]'
              ))?.uci || null;
            }""")
            assert touch_uci, "No naturally tappable move target in touch browser"
            mobile_page.evaluate("""uci => {
              const target = document.querySelector('#arrows .arrow-hit[data-uci="' + uci + '"]');
              window.__lastArrowPointerType = null;
              target.addEventListener('pointerdown', event => {
                window.__lastArrowPointerType = event.pointerType;
              }, {once: true, capture: true});
            }""", touch_uci)
            mobile_page.locator('#arrows .arrow-hit[data-uci="' + touch_uci + '"]').tap()
            assert mobile_page.locator("#move-detail h2").inner_text() == touch_uci
            pointer_type = mobile_page.evaluate("() => window.__lastArrowPointerType")
            assert pointer_type == "touch", pointer_type
            evidence["mobile_touch_tap"] = {
                "uci": touch_uci,
                "pointer_type": pointer_type,
                "viewport": {"width": 390, "height": 844},
                "device_scale_factor": 2,
                "selected_detail": mobile_page.locator("#move-detail h2").inner_text(),
            }
            mobile_screenshot = ARTIFACTS / "educational-arrows-mobile.png"
            mobile_page.screenshot(path=str(mobile_screenshot), full_page=True)
            evidence["mobile_screenshot"] = str(mobile_screenshot.relative_to(ROOT))
            mobile_context.close()
            browser.close()

        evidence["javascript_errors"] = errors
        (ARTIFACTS / "educational-arrows-evidence.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(evidence, ensure_ascii=False, indent=2))
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=2)


if __name__ == "__main__":
    main()
