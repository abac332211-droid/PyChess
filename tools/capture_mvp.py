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
    evidence = {"commit_sha": os.environ.get("GITHUB_SHA")}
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

            # Toggle label, visibility, mode switch, and reset always agree.
            page.locator("#toggle-arrows").click()
            assert page.locator("#toggle-arrows").inner_text() == "إظهار الأسهم"
            assert page.locator("#arrow-layer").is_hidden()
            page.locator("#toggle-arrows").click()
            assert page.locator("#toggle-arrows").inner_text() == "إخفاء الأسهم"
            assert page.locator("#arrow-layer").is_visible()
            page.locator("#mode-play").click()
            assert page.locator("#toggle-arrows").is_hidden()
            assert page.locator("#arrow-layer").is_hidden()
            page.locator("#reset-board").click()
            page.locator("#mode-teach").click()
            assert page.locator("#toggle-arrows").inner_text() == "إخفاء الأسهم"
            evidence["toggle_mode_reset_consistent"] = True

            # Isolate the stale-response scenario from the rendering fixtures above.
            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'teach')",
                {"fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"},
            )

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
            try:
                page.wait_for_function("() => window.__analysisResponseCaptured === true", timeout=30000)
            except Exception as exc:
                debug = page.evaluate("""() => ({
                  snapshot: window.__PYCHESS_TEST__.snapshot(),
                  status: document.querySelector('#status')?.textContent,
                  mode: document.querySelector('#board-title')?.textContent
                })""")
                raise AssertionError(f"Analysis fetch was not captured: {debug}") from exc
            page.locator("#mode-play").click()
            page.evaluate("() => window.__releaseDelayedAnalysis && window.__releaseDelayedAnalysis()")
            page.wait_for_timeout(250)
            assert page.locator("#arrows .arrow-path").count() == 0
            assert "اختر قطعة بيضاء ثم مربعًا قانونيًا" in page.locator("#move-list").inner_text()
            evidence["stale_response"] = "Late completed real-UCI response did not repopulate arrows or overwrite play mode."

            # A delayed analysis response must not undo a Reset after it was completed.
            # The prior scenario deliberately switched to play mode; reload must
            # restore that mode, then the test explicitly returns to teach mode
            # before waiting for the /api/analyze request.
            page.reload(wait_until="networkidle")
            restored_mode = page.evaluate("() => window.__PYCHESS_TEST__.snapshot().mode")
            assert restored_mode == "play", f"Expected persisted play mode after reload, got {restored_mode!r}"
            page.locator("#mode-teach").click()
            teach_mode = page.evaluate("""() => ({
              mode: window.__PYCHESS_TEST__.snapshot().mode,
              savedMode: JSON.parse(localStorage.getItem("pychess.game.v1") || "{}").mode
            })""")
            assert teach_mode == {"mode": "teach", "savedMode": "teach"}, teach_mode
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
                  window.__PYCHESS_TEST__.setPosition(fen, 'play');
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

            # Exercise the actual claim controls in the UI; the server rules
            # are independently covered by Python tests, so this stub isolates
            # the browser's button wiring and request contract.
            page.evaluate("""() => {
              const originalFetch = window.fetch.bind(window);
              window.__drawClaimStub = {originalFetch, request:null};
              window.fetch = (input, init = {}) => {
                const url = typeof input === 'string' ? input : input.url;
                if (url === '/api/game-state') {
                  return Promise.resolve(new Response(JSON.stringify({
                    fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                    startFen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                    moves:[], status:null, message:null, halfmoveClock:0, repetitionCount:3,
                    claimable:{threefold:true,fiftyMove:false},
                    claimMoves:{threefold:[],fiftyMove:[]}
                  }), {status:200, headers:{'Content-Type':'application/json'}}));
                }
                if (url === '/api/claim') {
                  window.__drawClaimStub.request = JSON.parse(init.body || '{}');
                  return Promise.resolve(new Response(JSON.stringify({
                    fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                    startFen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
                    moves:[], status:'threefold_claim', message:'اختبار: تمت المطالبة بالتعادل',
                    halfmoveClock:0, repetitionCount:3,
                    claimable:{threefold:false,fiftyMove:false},
                    claimMoves:{threefold:[],fiftyMove:[]},
                    claim:{kind:'threefold',intendedMove:null}
                  }), {status:200, headers:{'Content-Type':'application/json'}}));
                }
                return originalFetch(input, init);
              };
            }""")
            start_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'teach')",
                {"fen": start_fen},
            )
            page.locator("#mode-play").click()
            page.wait_for_function(
                "() => !window.__PYCHESS_TEST__.snapshot().busy && document.querySelectorAll('#draw-claim-buttons button').length === 1",
                timeout=15000,
            )
            page.locator("#draw-claim-buttons button").click()
            page.wait_for_function(
                "() => document.querySelector('#status').textContent === 'اختبار: تمت المطالبة بالتعادل'",
                timeout=15000,
            )
            claim_request = page.evaluate("() => window.__drawClaimStub.request")
            assert claim_request["kind"] == "threefold", claim_request
            assert claim_request["moves"] == [], claim_request
            assert claim_request["startFen"] == start_fen, claim_request
            assert page.evaluate("() => window.__PYCHESS_TEST__.snapshot().gameStatus") == "threefold_claim"
            evidence["draw_claim_ui"] = {
                "button": "threefold repetition",
                "request_kind": claim_request["kind"],
                "accepted": True,
            }
            page.evaluate("""() => {
              window.fetch = window.__drawClaimStub.originalFetch;
              delete window.__drawClaimStub;
            }""")

            # Return to the ordinary start position and verify an actual engine reply.
            page.evaluate(
                "({fen}) => window.__PYCHESS_TEST__.setPosition(fen, 'teach')",
                {"fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"},
            )
            page.locator("#mode-play").click()
            page.locator("#sq-e2").click()
            page.locator("#sq-e4 .legal-dot").wait_for(timeout=15000)
            page.locator("#sq-e4").click()
            page.wait_for_function(
                "() => document.querySelector('#status').textContent.includes('رد المحرك')",
                timeout=120000,
            )
            evidence["play_mode_engine_reply"] = page.locator("#status").inner_text()

            # The game log is saved locally and is revalidated by the server
            # after a real page reload, not merely kept in transient JS state.
            played = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert len(played["gameMoves"]) == 2, played
            assert played["gameStartFen"] == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
            saved_game = page.evaluate("() => JSON.parse(localStorage.getItem('pychess.game.v1'))")
            assert saved_game["moves"] == played["gameMoves"], saved_game
            saved_fen = played["fen"]
            page.reload(wait_until="networkidle")
            page.locator("#mode-play").click()
            page.wait_for_function(
                """(fen) => {
                  const snapshot = window.__PYCHESS_TEST__.snapshot();
                  return !snapshot.busy && snapshot.fen === fen &&
                    snapshot.gameMoves.length === 2;
                }""",
                arg=saved_fen,
                timeout=15000,
            )
            restored = page.evaluate("() => window.__PYCHESS_TEST__.snapshot()")
            assert restored["gameMoves"] == played["gameMoves"], restored
            assert restored["fen"] == saved_fen, restored
            history_text = page.locator("#game-moves").inner_text()
            assert played["gameMoves"][0] in history_text, history_text
            assert played["gameMoves"][1] in history_text, history_text
            evidence["game_history_survives_reload"] = {
                "moves": restored["gameMoves"],
                "fen_restored": restored["fen"] == saved_fen,
                "server_revalidated": True,
            }

            # Migrate the older Android storage schema {fen, mode, lastMove}
            # without discarding the saved board, and explicitly disclose that
            # its pre-upgrade repetition history was never stored.
            legacy_fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
            page.evaluate(
                """({fen}) => localStorage.setItem('pychess.game.v1', JSON.stringify({
                  fen, mode:'play', lastMove:{from:'e2',to:'e4'}
                }))""",
                {"fen": legacy_fen},
            )
            page.reload(wait_until="networkidle")
            page.locator("#mode-play").click()
            page.wait_for_function(
                """(fen) => {
                  const snapshot = window.__PYCHESS_TEST__.snapshot();
                  return !snapshot.busy && snapshot.fen === fen &&
                    snapshot.gameStartFen === fen && snapshot.gameMoves.length === 0 &&
                    document.querySelector('#status').textContent.includes('سجل النقلات السابق غير متوفر');
                }""",
                arg=legacy_fen,
                timeout=15000,
            )
            migrated = page.evaluate(
                "() => JSON.parse(localStorage.getItem('pychess.game.v1'))"
            )
            assert migrated["fen"] == legacy_fen, migrated
            assert migrated["startFen"] == legacy_fen, migrated
            assert migrated["moves"] == [], migrated
            evidence["legacy_android_game_migrated"] = {
                "fen_preserved": migrated["fen"] == legacy_fen,
                "history_warning_shown": True,
                "repetition_tracking_starts_at_saved_fen": True,
            }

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
