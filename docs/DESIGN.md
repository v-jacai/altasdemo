# Atlas Studio — System and Product Design

**Revision:** 1.0 prototype specification  
**Principle:** Plan first, build on approval, refresh without rebuilding.

## 1. Product scope

Atlas provides a conversational analytics workspace for data from Excel and eventually enterprise analytical databases. A user uploads a workbook or selects an existing source, describes an analytical goal, reviews a structured plan, approves it, edits the resulting dashboard, and shares or refreshes it without rebuilding. It must never assume a JOIN merely because multiple tables exist. Each widget can independently select a source table. A cross-table association is only permitted when the user explicitly requests it, and must pass technical and business review.

The local prototype implements the main Excel workflow and connector boundaries. The architecture below specifies both the implementation and the production target; differences are tracked in TEST_REPORT.md.

## 2. Architecture and trust boundaries

```mermaid
flowchart TB
    U[User] --> W[Studio: dashboard canvas and chat]
    U --> M[Metadata explorer and graph]
    W --> A[Authenticated FastAPI API]
    M --> A
    A --> P[Planning and approval service]
    P --> L[DeepSeek adapter or local planner]
    P --> C[Metadata catalog and relationship validator]
    P --> Q[Query DSL compiler and executor]
    A --> D[Dashboard definition and version service]
    A --> I[Excel ingestion and schema validation]
    I --> S[Immutable workbook snapshots]
    I --> C
    Q --> S
    Q --> R[Trino / Starburst / Databricks connectors]
    D --> C
    C --> G[Graph projection]
    A --> T[Audit log]
```

The frontend is a prebuilt, dependency-free ES JavaScript runtime with CSS and SVG charts. This is a deliberate prototype implementation choice instead of Angular/ECharts, to avoid a build-time package dependency in the restricted environment. Production can migrate the same DSL and API to Angular dynamic components, ECharts, a virtualized grid and Cytoscape. AI never writes executable JavaScript or arbitrary SQL.

The backend is a modular Python/FastAPI service. Metadata uses a transactional SQLite catalog for this release, with JSON documents keyed by type and stable object ID. Production should move to PostgreSQL, with normalized relationships, row-level authorization, transactionally consistent resource revisions and indexed search. Excel uses one immutable DuckDB database per uploaded version, with SQLite available only as explicit test mode. A future object store/Parquet layer can replace local snapshot files without changing the client contract.

## 3. User experience

### Studio

- Left: a canvas for plan review or dashboard rendering, with overview, data model, planned widgets, preview and validation tabs.
- Right: conversational assistant, Excel file upload, selected dataset and prompt input.
- Before build, inspect proposed tables, field types, chosen widgets, actual bounded query samples and exact relationship evidence. Excluded sheets are visible. Query values are obtained from the data engine, never invented by the planner.
- Start building requires an explicit action or the chat command `start` / `start building`, with a valid plan revision. Build saves the dashboard and its data service definition.
- Edit mode allows adding, changing, hiding, deleting, moving and widening widgets. Choose table, field, aggregation, grouping, ordering, chart type, filter and chart limit. FIRST/LAST requires a unique, non-null order field. Chart widgets require dimensions. Hidden widgets do not execute through the normal query endpoint.
- Data version selector supports latest/historical snapshots. Uploading another workbook creates a new snapshot, not a new dashboard.
- Library reopens saved dashboards; owner conversation history is reconstructed from persisted plan records. Sharing grants explicit account access to the dashboard and dataset.

### Metadata and graph

A single metadata explorer provides physical names/types, original source comments, distinct and null counts for workbook tables, approved notes, and note editing. AI-generated notes are separate drafts; acceptance creates a versioned record with author and time. Synchronization does not overwrite accepted notes. Graph nodes cover datasets, tables/sheets, columns and dashboards. Edges distinguish containment, discovered candidates, joins used by dashboards, and usage dependencies. The graph overview renders a bounded set of nodes, with column details on selection. A full scalable interactive force graph, graph search, column-level expansion and lineage ingestion are production extensions.

## 4. Data lifecycle and validation

```mermaid
flowchart LR
    F[Workbook upload] --> V[File checks and size caps]
    V --> E[Stream sheets into staged DuckDB]
    E --> C[Schema contract]
    E --> P[Column profiling]
    C --> H[Historical drift checks]
    P --> H
    H --> J[Existing dashboard query / join tests]
    J -->|Pass| A[Publish immutable version]
    J -->|Fail| X[Reject snapshot]
    A --> D[Refresh existing dashboard]
```

The first valid workbook defines the strict schema contract. Subsequent uploads require identical sheet/column sets and compatible types; order may differ. Type inference samples up to 2,000 rows, and every later cell is checked during import. For new versions existing column types are used rather than inferred anew. Nonconforming types fail closed. Headers must be non-empty and unique. Empty worksheets, encrypted archives, oversized uploads and excessive expanded size are rejected. Streaming uses openpyxl read-only mode and 10,000-row insert batches. DuckDB receives batches through a registered pandas relation. Workbook formulas use cached values; Excel is not a calculation engine. Excel leading zeros represented only by number formats and pre-existing precision loss are not reconstructed. The design requires upstream text identifiers and confirmed numerical precision for regulated use.

Profiles record exact row counts, non-null counts, distinct counts, nulls and uniqueness. Historical drift warnings are triggered when row count changes by over 50% or null ratio increases by over 10 percentage points. Strict schema failures and invalid existing widget queries or joins block publication. Warnings are retained on the snapshot. An import parsing exception fails the request rather than publishing invalid data. The previous valid snapshot remains the default.

Dataset ID is stable; snapshot IDs change. Renaming a snapshot changes only its display label. Each snapshot has a file checksum, immutable physical tables, schema/profile, validation evidence and timestamp. Default dashboard queries follow the latest valid snapshot, while the selected version is supplied explicitly by the client. Historical queries cannot access a version from a different dataset.

Production: add typed decimal and unit contracts, configurable required fields, safe schema migration, formula policies, full ingestion job queue/SSE, object storage, virus scanner, archive quotas, retention, atomic file/catalog commits, per-tenant concurrency budgets, multi-worker transactions and cancellation. Validate raw source fidelity and large workbook behavior before deployment.

## 5. Relationship discovery and join policy

Candidate discovery checks identifier-like fields (`id`, `_id`, `_ref`, `_key`) and compatible physical types. The right side must be unique in its profile. A bounded number of candidates are evaluated and a minimum coverage threshold is used for discovery only. Candidates are not automatically inserted into queries. Explicit JOIN requests can use any compatible field, not merely discovered candidates. A proposed join is accepted only if the right key has no duplicate non-null values, at least one left row matches, and the exact expected LEFT JOIN output preserves left row count. Grouped per-key counts avoid materializing an expanded join. Unmatched rows and match rates are displayed.

The prototype supports one same-workbook many-to-one or one-to-one equality join per query. It blocks unsafe many-to-many and one-to-many joins. Composite keys, temporal joins, bridge tables, pre-aggregation, UNION and multi-hop/federated joins are future DSL capabilities and must be modeled and validated rather than automatically guessed. Statistics cannot prove two business identifiers are semantically identical: user approval remains required. The prototype validates cardinality but does not guarantee that a measure's units are comparable; production requires approved metric semantics and reconciliation rules.

## 6. AI planning, revisions and approval

```mermaid
stateDiagram-v2
    [*] --> AwaitingApproval: Valid plan
    [*] --> ReviewRequired: Unresolved questions or validation errors
    ReviewRequired --> AwaitingApproval: Revise and validate
    AwaitingApproval --> Superseded: New revision
    AwaitingApproval --> Built: Explicit approval
    Built --> AwaitingApproval: Plan dashboard modification
```

Planning input: prompt, authorized dataset snapshot, table and column metadata, notes, exact profiles and prior plan if available. Output is a JSON proposal: title, summary, widgets, questions. The platform enforces an explicit JOIN-intent guard and verifies the proposed identifiers and query semantics. It executes bounded previews for actual evidence. A valid plan revision pins the data snapshot and metadata digest. Previous revisions become superseded. Approval includes plan revision and explicit boolean. The server checks that the plan is valid, revalidates queries, records approval hash, user and timestamp, and creates or updates the dashboard. A chat modification of a saved dashboard produces a new plan with the existing widgets as context and updates the same dashboard after approval. The dashboard revision must not change in the meantime.

The deterministic local planner is an intentionally limited demonstration. It matches table and column names, uses common aggregations and supports explicit qualified equality JOIN expressions. The DeepSeek implementation uses a JSON chat-completions request and the English system prompt in `prompts/planner.md`. It does not run an unrestricted agent or expose raw reasoning. Chat shows observable actions, validation evidence and plans. External model output is untrusted; the server validates and rejects invalid queries. Remote AI is disabled unless explicitly enabled. The provider key is server-side environment configuration, never included in the dataset, client, logs or package.

Production: use typed plan output schemas, structured tool calling with a budgeted orchestration loop, metadata search/retrieval, asynchronous task events, idempotency keys, plan diff visualization, approved metric catalog, configurable business rules and additional clarification/repair cycles. Separate notes generation from dashboard generation. Preserve approved metadata versions instead of simply resolving latest notes.

## 7. Dashboard and query contracts

A dashboard holds ID, title, dataset ID, widgets, revision, history, owner, share grants, approved plan/hash and timestamps. Widgets are editable JSON data, not generated code.

```json
{
  "id": "widget-id",
  "title": "Sales by country",
  "kind": "BAR",
  "table": "Sales",
  "field": "amount",
  "agg": "SUM",
  "dimension": "Customers.country",
  "join": {
    "left_table": "Sales",
    "left_column": "customer_id",
    "right_table": "Customers",
    "right_column": "customer_id",
    "type": "LEFT"
  },
  "visible": true,
  "width": "FULL",
  "limit": 20
}
```

Supported widget types: KPI, BAR, LINE, DONUT and aggregated TABLE. Aggregations: COUNT, COUNT_DISTINCT, SUM, AVG, MIN, MAX, FIRST and LAST. Supported simple filter operators: equality, lower bound and upper bound. Grouped queries have bounded result sizes; the chart runtime renders up to 20 plotted categories, whereas aggregate tables can show up to 500 rows. Monthly grain is supported by a date representation transformation. FIRST/LAST ordering must be explicit and unique. Production needs distinct-value lists, pivot, raw detail pagination, cross-filter/drill-down, drag-and-drop/resize, custom style registry, expression compiler, proper typed temporal functions, and additional widget types.

A single universal query endpoint resolves a widget by ID from its saved dashboard, verifies user and dataset access, validates the selected data version, compiles restricted SQL using identifiers from catalog and parameters for filter values, then returns bounded JSON. The database executes the SQL on the server, and the browser receives only the required aggregate rows. No frontend-supplied free-form SQL, database path or connection secret is accepted. Every dashboard has a logical data service endpoint, not a separate physical microservice. The initial local query implementation validates each join on execution; production can cache verified relationships by immutable version and query results by access scope.

## 8. Connector architecture

The connector interface should implement test, catalog/schema/table enumeration, metadata sync, query, statistics and capability discovery. Current adapters implement test/sync/query for Trino and Starburst through the Trino DBAPI and Databricks through its SQL connector. The admin configures a single catalog/schema per source, and the backend reads information schema and best-effort native comments. Approved notes are preserved independently. Connection hosts must be allowlisted and secrets must reference environment variables with an `ATLAS_SOURCE_` prefix. Remote sync creates a live metadata version, not a historical snapshot of remote data. Remote joins and sharing are blocked until enterprise authentication and validation are implemented. Connector credentials, live endpoints and drivers must be supplied to verify each adapter. Enterprise SSO/delegation must preserve native database access controls. Do not use broad service credentials for shared dashboards.

## 9. API inventory

| API | Behavior |
|---|---|
| GET /api/session | Identity and active engine/planner |
| GET/POST /api/datasets | List/create logical datasets |
| GET /api/datasets/{id} | Dataset and snapshots |
| POST /api/datasets/{id}/upload | Import and validate a workbook |
| PATCH /api/datasets/{id}/versions/{vid} | Rename snapshot |
| GET /api/datasets/{id}/metadata | Resolve table/column metadata |
| POST /api/datasets/{id}/notes | Generate or accept notes |
| POST /api/datasets/{id}/relationships | Exact join validation |
| GET/POST /api/plans | List/create proposed plans |
| PATCH /api/plans/{id} | Revise widget selections |
| POST /api/plans/{id}/build | Approve revision and build |
| GET /api/dashboards | Library |
| GET/PATCH /api/dashboards/{id} | Read/edit saved dashboard |
| GET /api/dashboards/{id}/conversation | Owner plan history |
| POST /api/dashboards/{id}/query | Managed widget query |
| POST /api/dashboards/{id}/share | Explicit local access grant |
| GET/POST /api/sources | List/create connection |
| POST /api/sources/{id}/test | Connection test |
| POST /api/sources/{id}/sync | Sync scoped metadata |
| GET /api/graph | Metadata graph projection |
| GET /api/audit | User audit history |

## 10. Security, privacy and governance

Current local scope: HTTP Basic test accounts, resource ownership checks, explicit viewer grants, separate dataset checks, parameterized filters, metadata identifier validation, HTML escaping, restrictive CSP, no raw Excel download endpoint, local host binding, read-only query connections, upload bounds, host allowlist and audit events. A serialized mutation middleware reduces local write races in the single-worker prototype; it is not a substitute for distributed transactions. No genuine enterprise SSO, row/column policy engine, centralized secret vault, immutable audit storage, encrypted object store, CSRF architecture review, revocation UI or security certification is claimed. Never use real regulated data in this prototype without review. Remote AI can receive metadata and prompt content only with explicit data egress approval. Browser-displayed data can be copied; UI controls cannot guarantee prevention.

Production gate: enterprise SSO and per-user identity, roles, dataset and column/row authorization, grants/revocation, restricted sharing, query quotas, secret manager, TLS, data classification, malware scanning, signed audit events, retention/erasure, threat modeling, penetration testing, backup/restore, availability tests, and governance approval. Use PostgreSQL transaction boundaries and durable background queues. Prevent unsafe AI tool invocation and prompt injection by enforcing server policies, not by prompt alone.

## 11. Deployment and performance strategy

Prototype: one localhost FastAPI process, local metadata database, one immutable data file per version. Production: Angular runtime served via gateway, independent ingestion and query workers, AI worker, PostgreSQL catalog, Parquet/object store, cache, policy service, metrics and tracing. Kubernetes/OpenShift deployment should use resource limits, read-only execution and workload isolation. Every dashboard must retain data lineage and independent authorization.

Suggested benchmark targets (not measured): 100k, 1M, 5M and 10M total rows over multiple sheets, 20–100 columns, normal/duplicate/skewed joins, 10/50/100 concurrent viewers, profiling time, import memory/CPU, query p50/p95, storage footprint, and dashboard load. Spreadsheet parsing is usually the expensive stage; serve immutable analytical tables rather than reparsing Excel per widget. Avoid exact all-pairs scans; use name/type and uniqueness pruning, sketches and budgeted candidate validation. Cache results using snapshot, query definition and policy fingerprint. A real DuckDB benchmark is mandatory before committing to million-row latency guarantees.

## 12. Delivery phases and acceptance

1. Local Excel/SQL/dashboard planning loop: delivered with fallback-mode API and HTTP tests. Confirm browser and DuckDB on a supported machine.
2. Live DeepSeek: verify credentials, model availability, structured output, single-table and explicit JOIN prompts, revisions and AI notes with synthetic data.
3. Enterprise connectors: test each configured catalog/schema, metadata/comment sync, read queries and real identity enforcement.
4. Advanced UX and analytics: richer editing, plan diffs, filters, pagination, complex joins, scalable graph and metadata search.
5. Production governance and scale: SSO, policy, approval controls, ingestion queues, secrets, audit, load tests and deployment certification.

See TEST_REPORT.md for the actual execution results, not aspirational acceptance criteria.
