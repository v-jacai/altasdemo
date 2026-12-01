"""Fast Chromium smoke test for the local demo shell."""

import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright


ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_browser_workflow():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    url = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "ATLAS_ENGINE": os.environ.get("ATLAS_BROWSER_ENGINE", "sqlite"),
        "ATLAS_AI_MODE": "mock",
        "ATLAS_DATA": tempfile.mkdtemp(prefix="atlas-browser-"),
        "ATLAS_USERS": "admin:atlas-demo,viewer:viewer-demo",
        "ATLAS_DEMO_MODE": "true",
    }
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("HTTP service failed to start")

        with sync_playwright() as playwright:
            executable = os.environ.get("CHROMIUM_PATH", "/usr/bin/chromium")
            browser = playwright.chromium.launch(
                executable_path=executable if pathlib.Path(executable).exists() else None,
                headless=True,
                args=["--no-sandbox"],
            )
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            expect(page.get_by_text("Turn data into decisions")).to_be_visible()

            page.locator("#chat-file").set_input_files(ROOT / "samples" / "sales_day1.xlsx")
            page.locator("#chat-upload").click()
            expect(page.get_by_text("Workbook imported:", exact=False)).to_be_visible(timeout=15000)
            page.locator("#prompt").fill("Build a dashboard using Sales. Show amount by region.")
            page.locator("#send").click()
            expect(page.locator("#build")).to_be_enabled(timeout=15000)
            page.locator("#build").click()
            expect(page.get_by_text("Dashboard built from the approved plan.", exact=False)).to_be_visible(timeout=15000)

            page.locator('nav button[data-page="metadata"]').click()
            expect(page.get_by_text("Governance workspace", exact=True)).to_be_visible()
            expect(page.get_by_text("Data catalog", exact=True)).to_be_visible()
            expect(page.get_by_text("Relationship map", exact=True)).to_be_visible()
            page.locator("#view-as").select_option("business")
            expect(page.locator("#session")).to_contain_text("Business user")
            assert not page.locator('nav button[data-page="sources"]').is_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
