#!/usr/bin/env python3
"""Run the local MVP with a real UCI search and save a browser evidence screenshot."""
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
    for _ in range(90):
        if process.poll() is not None:
            raise RuntimeError("MVP server exited before becoming ready")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(1)
    raise TimeoutError("MVP server did not become ready")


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
    try:
        wait_for_server(base_url + "/api/health", server)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1050}, device_scale_factor=1)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base_url, wait_until="networkidle")
            page.locator("#sq-e2").click()
            page.locator("#move-list .move-option").nth(1).wait_for(timeout=120000)
            page.wait_for_function(
                "() => document.querySelectorAll('#arrows .arrow-path').length === 2",
                timeout=120000,
            )
            page.locator("#busy").wait_for(state="hidden", timeout=15000)
            options = page.locator("#move-list .move-option")
            assert options.count() == 2, f"Expected two legal e2 pawn moves, got {options.count()}"
            options.first.click()
            pv_text = page.locator(".detail-line").inner_text()
            assert pv_text.startswith("e2"), f"Expected PV to start with selected pawn move, got {pv_text}"
            screenshot = ARTIFACTS / "educational-arrows-mvp.png"
            page.screenshot(path=str(screenshot), full_page=True)
            evidence = {
                "position": "start position",
                "selected_piece": "e2",
                "legal_move_count": options.count(),
                "arrows_rendered": page.locator("#arrows .arrow-path").count(),
                "selected_pv": pv_text,
                "selected_score": page.locator(".detail-score").inner_text(),
                "screenshot": str(screenshot.relative_to(ROOT)),
            }

            # Changing the selected piece must replace, not mix, the old arrow set.
            page.locator("#sq-d2").click()
            page.wait_for_function(
                "() => { const p = [...document.querySelectorAll('#arrows .arrow-path')]; "
                "return p.length === 2 && p.every(x => x.dataset.uci.startsWith('d2')); }",
                timeout=120000,
            )
            evidence["second_selection"] = "d2; only d2-origin arrows remained"

            # Exercise ordinary play: white e2-e4 followed by a legal engine reply.
            page.locator("#mode-play").click()
            page.locator("#reset-board").click()
            page.locator("#sq-e2").click()
            page.locator("#sq-e4 .legal-dot").wait_for(timeout=15000)
            page.locator("#sq-e4").click()
            page.wait_for_function(
                "() => document.querySelector('#status').textContent.includes('رد المحرك')",
                timeout=120000,
            )
            evidence["play_mode"] = page.locator("#status").inner_text()
            browser.close()
        if errors:
            raise AssertionError("Browser runtime errors: " + "; ".join(errors))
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
