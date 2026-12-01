# Verification report

## Result summary

**Executed:** Real DuckDB ingestion and query checks passed. Live DeepSeek `deepseek-v4-pro` planning, joins, version switching, validation gates and AI notes passed for 10 iterations. The complete browser workflow passed for 10 iterations with real DeepSeek calls, real Excel uploads and real DuckDB queries. A visible Safari walkthrough also completed the same product path and the admin metadata, graph, connections and audit surfaces. Python source compilation and JavaScript syntax checks passed.

**Not verified:** Remote database credentials/endpoints were not available, so Trino, Starburst and Databricks connectivity/synchronization could not be tested against real systems. No real large-file or concurrency benchmark was executed. Enterprise SSO, fine-grained policy enforcement and production deployment certification remain out of scope for this prototype.

## Coverage matrix

| Requirement | Implementation | Verification |
|---|---|---|
| Excel upload, multiple sheets and profiling | Streamed upload and typed staging tables | PASS: SQLite API and live HTTP |
| Real DuckDB snapshot/query | Default adapter and batch ingestion | PASS: live API and browser workflows |
| One-sheet dashboard | Independent widget queries | PASS: API and HTTP, local planner |
| Multiple independent sheets | No implicit joins | PASS: API |
| Explicit JOIN | One equality N:1 or 1:1 per query | PASS: API, sum reconciliation |
| Unsafe/duplicate JOIN | Exact grouped-count gate | PASS: API, rejects new version |
| Plan before build | Persisted revisions, evidence and explicit approval | PASS: API; browser unverified |
| Plan revisions / superseded approval | Old revisions rejected | PASS: API |
| Chat changes saved dashboard | Same dashboard ID, revision history | PASS: API, limited mock planning |
| Visual plan and dashboard preview | Five tabs, actual bounded preview | PASS: live browser workflow |
| Chat interface and upload control | Left canvas / right chat | PASS: live browser workflow |
| Widget editing | Add/edit/hide/delete/reorder/full-width | PASS: API addition, hide; other browser interactions unverified |
| SUM/AVG/MIN/MAX/COUNT/COUNT DISTINCT/FIRST/LAST | Restricted DSL, explicit ordering | PASS: API, expected outputs |
| Simple widget filter | Parameterized comparison | PASS: API |
| Date grain / chart rendering | Month and SVG/aggregate table | PASS: live browser chart rendering; date-grain stress coverage remains |
| Dataset version upload and rename | Immutable snapshots and display labels | PASS: API |
| Switch historical/latest data | Version-aware query | PASS: 650 vs 1,300 |
| Strict schema validation | Sheet/column contract | PASS: bad schema rejected |
| Historical profiling | Row count/null drift warnings | IMPLEMENTED; not separately stress-tested |
| Preserve last good snapshot | Reject invalid replacement | PASS: API |
| Save/reopen dashboard | Catalog persistence and library | PASS: API persistence; browser blocked |
| Share dashboard | Local viewer grant and dataset permission | PASS: unauthorized denial, authorized query, edit denied |
| Metadata notes | Generate mock draft, edit/accept, revision history | PASS: API |
| DeepSeek HTTP integration | Server adapter, structured response, egress flag | PASS: live DeepSeek v4-pro, 10 iterations |
| Metadata graph | Dataset/table/column and usage/candidate edges | PASS: live API, browser and visible Safari walkthrough |
| Trino/Starburst/Databricks | Connection, schema sync, basic queries | UNVERIFIED: no real endpoint or credential configured; remote JOIN remains blocked |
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

## Live browser verification

The requested workflow is covered by `tests/test_browser_requested_workflow.py` and passed ten consecutive iterations with `ATLAS_REQUESTED_AI_MODE=deepseek`, `ATLAS_ALLOW_REMOTE_AI=true`, `ATLAS_BROWSER_ENGINE=duckdb` and `DEEPSEEK_MODEL=deepseek-v4-pro`. The visible Safari walkthrough additionally verified the same flow interactively.

## Expected synthetic values

Day 1: 4 Sales rows, sum 650, 3 unique customers, first amount 100, last amount 50, average 162.5, min 50, max 300, East region sum 400. Customer join preserves all four sales and sum 650. Day 2 doubles sales amounts to 1,300. Bad schema and duplicate right-key versions are rejected while the last good snapshot remains active.

## Remaining acceptance checklist

Add real remote connector smoke tests; run large-file/concurrency benchmarks with representative workbook shapes; rotate the live provider key before external sharing; and complete enterprise security and deployment review. Do not declare production certification until these gates and the remaining feature requirements have been addressed.
