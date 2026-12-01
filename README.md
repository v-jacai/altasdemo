# Atlas Studio

**Plan first. Build on approval. Refresh without rebuilding.**

Atlas Studio is a runnable local prototype of a governed, conversational data analysis platform. It separates data ingestion and execution from AI planning and dashboard rendering. All source, UI text, prompts and documentation are in English.

## Quick start (Python 3.11+)

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python run.py
```

Open **http://127.0.0.1:8000**. The local launcher opens directly into the workspace with a **View as** switcher for Admin and Business user; no login screen is needed for the demo. The launcher binds only to localhost. This demo mode is not an enterprise authentication service and must be disabled before non-local use.

DuckDB is the default data engine. The separate SQLite mode is explicitly intended for local testing when DuckDB is unavailable; it is not a substitute for production DuckDB verification:

```bash
python -m pip install fastapi uvicorn python-multipart openpyxl httpx
python run.py --engine sqlite
```

Do not reuse the same data directory across engines if you want a clean test environment. Each uploaded snapshot records its own physical engine.

## Try the workflow

1. In Studio, upload `samples/sales_day1.xlsx` in the chat panel. It contains Sales, Customers, and Inventory sheets.
2. Enter `Build a dashboard using Sales. Show amount by region.` The default local planner is deterministic, not an LLM.
3. Inspect Overview, Data model, Widgets, Preview, and Validation. Press **Start building** only after review. No dashboard is created before approval.
4. The Sales sum is **650**. Edit the dashboard and add a KPI on `Sales.customer_id` with `COUNT_DISTINCT` (result: **3**). Widgets can be hidden, deleted, reordered or widened; edits are saved and validated on the server.
5. Upload `samples/sales_day2.xlsx` through Data versions. The Sales sum becomes **1,300**. Switch back to the first version to see **650**.
6. Upload `samples/sales_bad_schema.xlsx`. The invalid version must not become active.
7. Create a separate plan with `Join Sales.customer_id = Customers.customer_id and show amount by country.` The joined sum is **650** on day 1. Upload `samples/sales_duplicate_key.xlsx` to that dataset to see the relationship publication gate reject it.
8. Open Metadata, select Sales, and generate, edit and accept Notes. Explore the Graph, or share the dashboard with `viewer` after explicitly granting dataset access. The recipient can view but cannot edit the dashboard.

## Enable DeepSeek

Copy `.env.example` to `.env` (never commit this file). Configure a new API key locally; do not put it in code or a browser request.

```dotenv
ATLAS_AI_MODE=deepseek
ATLAS_ALLOW_REMOTE_AI=true
DEEPSEEK_API_KEY=YOUR_NEW_KEY
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
```

Model ID is configurable; check that your account exposes the configured model. Restart `python run.py`. The AI adapter sends the user's request and authorized table/column metadata (including approved notes and profile counts), not the entire workbook or raw records. Only enable external AI after your organization approves that data egress. Prompts themselves can contain sensitive information. No external provider is invoked in mock mode.

The original API credential is deliberately not included. Rotate any credential previously shared in a chat or other untrusted channel.

## Automated verification

```bash
python -m pip install -r requirements-test.txt
python -m playwright install chromium
# Real DuckDB application tests (requires DuckDB installed)
# macOS/Linux
ATLAS_ENGINE=duckdb ATLAS_HTTP_ENGINE=duckdb ATLAS_BROWSER_ENGINE=duckdb python -m pytest -q tests
# PowerShell: set $env:ATLAS_ENGINE='duckdb', $env:ATLAS_HTTP_ENGINE='duckdb', $env:ATLAS_BROWSER_ENGINE='duckdb' separately, then run pytest.

# Opt-in live provider + DuckDB test (requires the .env setup above)
python scripts/live_check.py
```

For isolated local fallback tests:

```bash
python -m pytest -q tests/test_api.py tests/test_live_http.py
python -m pytest -q tests/test_browser.py
```

The browser test launches Chromium and Uvicorn, exercises the actual UI, and saves screenshots to `docs/`. Set `CHROMIUM_PATH` if using a custom Chromium executable. Tests use synthetic data and temporary catalogs. The live provider test is opt-in because it makes billable API calls.

## Remote database connectors

Install `requirements-connectors.txt`. Set `ATLAS_ALLOWED_REMOTE_HOSTS` to a comma-separated host allowlist and define a secret reference such as `ATLAS_SOURCE_TRINO_TOKEN` in the environment. Open Connections, create a Trino, Starburst or Databricks connection, test it, and synchronize an explicitly scoped catalog/schema. The connector can retrieve metadata and execute supported single-table read queries. Actual remote integration requires a reachable server and valid credentials. Remote cross-table joins and sharing via a common service credential are deliberately blocked in this prototype; implement per-user authorization before enabling them.

## Documentation

- [Full design specification](docs/DESIGN.md)
- [Requirements and verification matrix](docs/TEST_REPORT.md)
- [Planner system prompt](prompts/planner.md)

## Important release status

This is a local functional prototype, not a fully certified production platform. The current verification includes real DuckDB ingestion/querying, live DeepSeek `deepseek-v4-pro` API coverage (10 iterations), and the complete browser workflow (10 iterations) covering Excel upload, plan approval, preview, build, version switching, AI/manual widgets, joins, metadata, graph, connections and audit. Remote database integrations, large-scale benchmarks and enterprise security certification remain unverified. The default runtime remains DuckDB; it will not silently fall back to SQLite.
"# altasdemo" 
