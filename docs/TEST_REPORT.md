# Verification report

## Result summary

**Executed:** 10 automated tests passed using the explicitly selected SQLite fallback and deterministic planner; one test used a mocked DeepSeek HTTP response. The suite included a running Uvicorn service with real HTTP requests. Python source compilation and JavaScript syntax checks passed. These are genuine test results, but they do not establish that all requested features are implemented or production-ready.

**Blocked:** DuckDB was not installed and the package installation attempt could not obtain it. The live DeepSeek model discovery request failed with `ConnectError: Temporary failure in name resolution` before authentication or inference could be verified. Chromium navigation to the local application was denied (`net::ERR_BLOCKED_BY_ADMINISTRATOR`). No successful browser screenshots or full browser E2E result are claimed. Remote database credentials/endpoints were not available. No real large-file or load benchmark was executed.

## Coverage matrix

| Requirement | Implementation | Verification |
|---|---|---|
| Excel upload, multiple sheets and profiling | Streamed upload and typed staging tables | PASS: SQLite API and live HTTP |
| Real DuckDB snapshot/query | Default adapter and batch ingestion | BLOCKED: dependency unavailable |
| One-sheet dashboard | Independent widget queries | PASS: API and HTTP, local planner |
| Multiple independent sheets | No implicit joins | PASS: API |
| Explicit JOIN | One equality N:1 or 1:1 per query | PASS: API, sum reconciliation |
| Unsafe/duplicate JOIN | Exact grouped-count gate | PASS: API, rejects new version |
| Plan before build | Persisted revisions, evidence and explicit approval | PASS: API; browser unverified |
| Plan revisions / superseded approval | Old revisions rejected | PASS: API |
| Chat changes saved dashboard | Same dashboard ID, revision history | PASS: API, limited mock planning |
| Visual plan and dashboard preview | Five tabs, actual bounded preview | IMPLEMENTED; browser blocked |
| Chat interface and upload control | Left canvas / right chat | IMPLEMENTED; browser blocked |
| Widget editing | Add/edit/hide/delete/reorder/full-width | PASS: API addition, hide; other browser interactions unverified |
| SUM/AVG/MIN/MAX/COUNT/COUNT DISTINCT/FIRST/LAST | Restricted DSL, explicit ordering | PASS: API, expected outputs |
| Simple widget filter | Parameterized comparison | PASS: API |
| Date grain / chart rendering | Month and SVG/aggregate table | IMPLEMENTED; browser and engine-specific behavior unverified |
| Dataset version upload and rename | Immutable snapshots and display labels | PASS: API |
| Switch historical/latest data | Version-aware query | PASS: 650 vs 1,300 |
| Strict schema validation | Sheet/column contract | PASS: bad schema rejected |
| Historical profiling | Row count/null drift warnings | IMPLEMENTED; not separately stress-tested |
| Preserve last good snapshot | Reject invalid replacement | PASS: API |
| Save/reopen dashboard | Catalog persistence and library | PASS: API persistence; browser blocked |
| Share dashboard | Local viewer grant and dataset permission | PASS: unauthorized denial, authorized query, edit denied |
| Metadata notes | Generate mock draft, edit/accept, revision history | PASS: API |
| DeepSeek HTTP integration | Server adapter, structured response, egress flag | PASS: mocked response only; live test blocked |
| Metadata graph | Dataset/table/column and usage/candidate edges | PASS: API graph evidence; browser graph unverified |
| Trino/Starburst/Databricks | Connection, schema sync, basic queries | PASS: mocked adapter boundary and notes preservation; live adapters unverified; remote JOIN blocked |
| Source allowlist | Restrict configured hosts | PASS: API denial |
| Audit log | Resource and query events | PASS: API |
| Million-row capacity | Bounded streaming design | NOT TESTED: no performance guarantee |
| Enterprise SSO, fine-grained RBAC/RLS/CLS, Vault | Target architecture, not implemented | NOT IMPLEMENTED |
| Advanced drag/resize, cross-filter, drill-down, pivot, raw detail pagination | Target architecture, not implemented | NOT IMPLEMENTED |
| Async progress jobs, distributed deployment, persistent approval workflows | Target architecture, not implemented | NOT IMPLEMENTED |
| Complex joins, UNION, cross-source federation, full lineage | Target architecture, not implemented | NOT IMPLEMENTED |

## Executed commands

```text
python -m compileall -q app
node --check web/app.js
PYTHONPATH=. pytest -q tests/test_api.py tests/test_live_http.py
..........                                                               [100%]
10 passed in 2.68s
```

## Blocked browser test

```text
PYTHONPATH=. pytest -q tests/test_browser.py
Page.goto: net::ERR_BLOCKED_BY_ADMINISTRATOR
```

The test is delivered unchanged as an actual browser verification target. The build environment could not navigate even a localhost test page. Run it on a machine where local browser navigation is permitted.

## Expected synthetic values

Day 1: 4 Sales rows, sum 650, 3 unique customers, first amount 100, last amount 50, average 162.5, min 50, max 300, East region sum 400. Customer join preserves all four sales and sum 650. Day 2 doubles sales amounts to 1,300. Bad schema and duplicate right-key versions are rejected while the last good snapshot remains active.

## Remaining acceptance checklist

Run the entire test suite with DuckDB enabled; run the browser suite; run `scripts/live_check.py` with a rotated API key and approved synthetic data egress; add real remote connector smoke tests; run large-file benchmarks with representative workbook shapes; complete enterprise security and deployment review. Do not declare full acceptance until these gates and remaining feature requirements have been addressed.
