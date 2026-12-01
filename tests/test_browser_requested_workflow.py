"""Browser E2E coverage for the requested Atlas Studio workflow."""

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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def submit_prompt(page, prompt):
    page.locator("#prompt").fill(prompt)
    page.locator("#send").click()
    expect(page.locator(".chatlog .msg").last).to_contain_text("Plan revision", timeout=30000)


def ensure_buildable(page, clarification):
    for _ in range(3):
        if page.locator("#build").is_enabled():
            return
        page.get_by_role("button", name="Validation", exact=True).click()
        submit_prompt(page, clarification)
        if page.locator("#build").is_enabled():
            return
    page.get_by_role("button", name="Validation", exact=True).click()
    raise AssertionError("Live AI clarification did not produce a buildable plan:\n" + page.locator(".canvas").inner_text())


def assert_chart_values(page, expected):
    titles = page.locator(".widget svg title")
    for value in expected:
        expect(titles.filter(has_text=value)).to_have_count(1, timeout=15000)
    actual = titles.all_text_contents()
    assert set(expected).issubset(actual), (actual, expected)


def test_requested_dashboard_workflow():
    requested_ai_mode = os.environ.get("ATLAS_REQUESTED_AI_MODE", "mock")
    if requested_ai_mode == "deepseek":
        from run import load_env

        load_env()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    url = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "ATLAS_ENGINE": os.environ.get("ATLAS_BROWSER_ENGINE", "duckdb"),
        "ATLAS_AI_MODE": requested_ai_mode,
        "ATLAS_ALLOW_REMOTE_AI": os.environ.get("ATLAS_ALLOW_REMOTE_AI", "false"),
        "ATLAS_DEMO_MODE": "true",
        "ATLAS_DATA": tempfile.mkdtemp(prefix="atlas-requested-browser-"),
        "ATLAS_USERS": "admin:atlas-demo,viewer:viewer-demo",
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

            day1 = ROOT / "samples" / "sales_day1.xlsx"
            day2 = ROOT / "samples" / "sales_day2.xlsx"

            # One Excel workbook -> one-sheet dashboard, with plan review and build.
            page.locator("#chat-file").set_input_files(day1)
            page.locator("#chat-upload").click()
            expect(page.get_by_text("Workbook imported:", exact=False)).to_be_visible(timeout=15000)
            submit_prompt(page, "Build a dashboard using Sales. Create a bar chart of GBP amount by region; Sales amount is single-currency GBP.")
            ensure_buildable(
                page,
                "Build the Sales dashboard with a bar chart showing amount by region. The amount is a single-currency GBP measure; proceed without additional clarification.",
            )
            expect(page.locator("#build")).to_be_enabled(timeout=15000)
            page.get_by_role("button", name="Data model", exact=True).click()
            expect(page.get_by_text("No joins requested.", exact=False)).to_be_visible()
            page.get_by_role("button", name="Preview", exact=True).click()
            assert_chart_values(page, ["East: 400", "West: 200", "North: 50"])
            page.locator("#build").click()
            expect(page.get_by_text("Dashboard built from the approved plan.", exact=False)).to_be_visible(timeout=15000)
            assert_chart_values(page, ["East: 400", "West: 200", "North: 50"])

            # Updated workbook -> latest visualization, then historical selection by filename.
            page.locator("#version-file").set_input_files(day2)
            page.locator("#version-upload").click()
            assert_chart_values(page, ["East: 800", "West: 400", "North: 100"])
            option_texts = page.locator("#version-picker option").all_text_contents()
            assert any("sales_day1" in text for text in option_texts)
            assert any("sales_day2" in text for text in option_texts)
            old_version = page.locator("#version-picker option").filter(has_text="sales_day1").get_attribute("value")
            new_version = page.locator("#version-picker option").filter(has_text="sales_day2").get_attribute("value")
            assert old_version and new_version and old_version != new_version
            page.locator("#version-picker").select_option(old_version)
            assert_chart_values(page, ["East: 400", "West: 200", "North: 50"])
            page.locator("#version-picker").select_option(new_version)
            assert_chart_values(page, ["East: 800", "West: 400", "North: 100"])

            # AI-assisted dashboard edit -> approve the revised plan and visualize it.
            submit_prompt(page, "Add an Inventory quantity KPI. Existing Sales amount is single-currency GBP.")
            ensure_buildable(
                page,
                "Add an Inventory quantity KPI and keep the existing widgets. The amount is a single-currency GBP measure; proceed without additional clarification.",
            )
            expect(page.locator("#build")).to_be_enabled(timeout=15000)
            page.get_by_role("button", name="Widgets", exact=True).click()
            expect(page.locator(".item").filter(has_text="Inventory").first).to_be_visible()
            page.locator("#build").click()
            expect(page.get_by_text("Dashboard built from the approved plan.", exact=False)).to_be_visible(timeout=15000)
            expect(page.locator(".widget").filter(has_text="Inventory").locator(".value").first).to_have_text("30")

            # Manual settings -> add and validate a new widget.
            page.locator("#toggle-edit").click()
            page.locator("#add-widget").click()
            page.locator("#w-title").fill("Manual sales average")
            page.locator("#w-table").select_option("Sales")
            page.locator("#w-field").select_option("amount")
            page.locator("#w-agg").select_option("AVG")
            page.locator("#w-save").click()
            expect(page.locator(".widget").filter(has_text="Manual sales average").locator(".value")).to_have_text("325")

            # New workbook remains selectable by the displayed filename.
            page.locator("#version-picker").select_option(old_version)
            expect(page.locator(".widget").filter(has_text="Manual sales average").locator(".value")).to_have_text("162.5")
            page.locator("#version-picker").select_option(new_version)
            expect(page.locator(".widget").filter(has_text="Manual sales average").locator(".value")).to_have_text("325")

            # Create a second, complex dashboard with an explicit two-sheet join.
            page.locator("#new-work").click()
            expect(page.get_by_text("Turn data into decisions")).to_be_visible()
            dataset_id = page.locator("#dataset-picker option").nth(1).get_attribute("value")
            assert dataset_id
            page.locator("#dataset-picker").select_option(dataset_id)
            expect(page.locator(".context-chip").filter(has_text="sales_day1")).to_be_visible(timeout=15000)
            submit_prompt(
                page,
                "Join Sales.customer_id = Customers.customer_id and create a bar chart of GBP amount by country. Sales amount is single-currency GBP.",
            )
            ensure_buildable(
                page,
                "Join Sales.customer_id = Customers.customer_id and create a bar chart of amount by country using a LEFT JOIN. Sales amount is a single-currency GBP measure; proceed without additional clarification.",
            )
            expect(page.locator("#build")).to_be_enabled(timeout=15000)
            page.get_by_role("button", name="Data model", exact=True).click()
            assert page.get_by_text("LEFT JOIN", exact=True).count() >= 1
            assert page.get_by_text("Sales.customer_id → Customers.customer_id", exact=False).count() >= 1
            page.get_by_role("button", name="Preview", exact=True).click()
            assert page.locator(".widget").filter(has_text="JOIN Customers").count() >= 1
            assert_chart_values(page, ["UK: 800", "US: 400", "FR: 100"])
            page.locator("#build").click()
            expect(page.get_by_text("Dashboard built from the approved plan.", exact=False)).to_be_visible(timeout=15000)
            assert page.locator(".widget").filter(has_text="JOIN Customers").count() >= 1
            assert_chart_values(page, ["UK: 800", "US: 400", "FR: 100"])

            # Admin metadata management and relationship visualization.
            page.locator('nav button[data-page="metadata"]').click()
            expect(page.get_by_text("Governance workspace", exact=True)).to_be_visible()
            expect(page.get_by_text("Data catalog", exact=True)).to_be_visible()
            expect(page.get_by_text("Relationship map", exact=True)).to_be_visible()
            page.locator('[data-note-table="Sales"][data-note-column="amount"]').click()
            for _ in range(3):
                page.locator("#note-generate").click()
                try:
                    expect(page.locator("#note-text")).not_to_have_value("", timeout=30000)
                    break
                except AssertionError:
                    continue
            else:
                raise AssertionError("Live AI note generation remained empty after three retries")
            page.locator("#note-text").fill("Approved sales amount definition")
            page.locator("#note-accept").click()
            expect(page.get_by_text("Approved sales amount definition", exact=True)).to_be_visible(timeout=15000)

            expect(page.locator("g[data-node]").first).to_be_visible()
            assert page.locator("line").count() >= 1
            nodes = page.locator("g[data-node]")
            sales_node = next(
                i for i in range(nodes.count()) if (nodes.nth(i).text_content() or "").strip().startswith("Sales")
            )
            nodes.nth(sales_node).click()
            expect(page.locator("#node-detail")).to_contain_text("Sales")
            expect(page.locator("#node-detail")).to_contain_text("customer_id")

            page.locator("#view-as").select_option("business")
            expect(page.locator("#session")).to_contain_text("Business user")
            page.locator("#view-as").select_option("admin")
            expect(page.locator("#session")).to_contain_text("Admin")

            page.locator('nav button[data-page="sources"]').click()
            expect(page.get_by_text("Connections", exact=True)).to_be_visible()
            page.locator('nav button[data-page="audit"]').click()
            expect(page.get_by_text("Audit log", exact=True)).to_be_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
