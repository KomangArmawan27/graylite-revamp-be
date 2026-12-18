# Graylite BE (`erp-api`)

A **metadata-driven FastAPI backend** (Python 3.11+, SQLAlchemy 2.0, `pyodbc`) that exposes an existing legacy SQL Server ERP database to modern web and mobile frontends (`graylite-fe` / Flutter) without modifying the underlying ERP schema.

---

## Core Design Principles

- **Zero per-screen code:** Browsers, forms, embedded/standalone grids, pickers, filters, toolbar commands, navigation trees, and document flow state machines are driven dynamically from SQL Server `[System].*` metadata tables (`[System].[Form.*]`, `[System].[Control.Objects]`, `[System].[Flow.*]`).
- **Database as source of truth:** The legacy ERP app and this API run side-by-side against the same SQL Server database. No schema migrations or ERP ORM models are used.
- **Fail-closed security & SQL safety:**
  - Server-side role checks on every protected endpoint.
  - All SQL values use bound parameters (`?` / `:param`); identifiers are validated against metadata/catalog (`sys.columns`) and bracket-quoted.
  - All mutating endpoints are gated behind explicit `.env` safety switches (`ENABLE_WRITES`, `ENABLE_DELETE`, `ENABLE_FLOW_TRANSITIONS`), all defaulting to `false`.
- **Built for remote SQL Server latency:** Lazy DB sessions, connect-time `SET LOCK_TIMEOUT`, thread-safe single-flight TTL config caches, batched `fast_executemany` grid inserts, HTTP `ETag` / `304 Not Modified`, `GZip` compression, and `Server-Timing` latency headers.

---

## Tech Stack & Prerequisites

- **Runtime:** Python 3.11+
- **Web Framework:** FastAPI + Uvicorn (`uvicorn[standard]`)
- **Database:** SQLAlchemy 2.0 (synchronous) + `pyodbc` + **Microsoft ODBC Driver 18 for SQL Server**
- **Validation & Settings:** Pydantic v2 + `pydantic-settings`
- **Auth:** `PyJWT[crypto]` (RS256 in production; HS256 dev fallback) + `argon2-cffi`
- **Dev Tooling:** `pytest`, `httpx`, `ruff`

---

## Project Structure

```text
graylite-be/
├── app/
│   ├── main.py                  # FastAPI entrypoint, CORS, GZip, logging, router mounts
│   ├── core/                    # Config, dual DB engines, JWT security, RBAC deps,
│   │                            # errors, pagination, TTL/idempotency caches, timing, metrics
│   ├── shared/                  # ::Param:: binder, roles matcher, sys.columns catalog,
│   │                            # type/value normalizer, AST expression evaluator
│   └── modules/
│       ├── health/              # GET /health, GET /health/db
│       ├── auth/                # Login, token refresh (with rotation), logout, /auth/me
│       ├── menu/                # Flat browser menu (GET /v1/menu)
│       ├── navigation/          # Hierarchical Control.Objects tree (GET /v1/menu/tree)
│       ├── meta/                # Screen metadata loader, schemaVersion & layout heuristics
│       ├── browser/             # Keyset-paged list queries & browser row deletion
│       ├── form/                # New defaults, full record read, transactional CRUD & options
│       ├── grid/                # Standalone grid row queries
│       ├── picker/              # Lookup/picker search & pagination
│       ├── command/             # Whitelisted toolbar command execution
│       ├── flow/                # Document flow states, Flow.Logic transitions & history
│       └── admin/               # Admin-only config linter, metrics & cache refresh
├── tests/                       # Unit, regression, performance & golden integration tests
├── scripts/                     # DB connectivity check (check_db.py) & SQL grant generator
├── sql/                         # SQL permission scripts & proposals
├── markdown/                    # Architecture specs, API contracts & FE handoff notes
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
└── .env.example
```

---

## Quick Start

### 1. Local Development (`.venv`)

```bash
# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate        # Linux / macOS
# .venv\Scripts\Activate.ps1     # Windows PowerShell

# Install dependencies (including dev tools)
pip install -e ".[dev]"

# Create .env from template and fill in SQL Server credentials
cp .env.example .env

# Verify SQL Server connectivity
python scripts/check_db.py

# Start the API server
uvicorn app.main:app --reload --port 8000
```

### 2. Docker

The `Dockerfile` includes `msodbcsql18` (Microsoft ODBC Driver 18 for SQL Server):

```bash
cp .env.example .env
# Edit .env with your SQL Server connection details
docker compose up --build
```

### 3. Interactive API Docs

Once running, open:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`
- OpenAPI JSON: `http://localhost:8000/openapi.json`

---

## Configuration & Safety Switches (`.env`)

Copy `.env.example` to `.env` (never commit `.env` or `keys/`).

| Variable | Default | Description |
|---|---|---|
| `ENV` | `dev` | Environment (`dev`, `test`, `local`, `staging`, `prod`). Outside `dev`/`test`/`local`, RS256 PEM keys are strictly required. |
| `DB_HOST`, `DB_PORT`, `DB_NAME` | `""`, `1433`, `""` | SQL Server host, port, and database name. |
| `DB_USER`, `DB_PASSWORD` | `""` | Read-only SQL login used by `get_db`. |
| `DB_WRITE_USER`, `DB_WRITE_PASSWORD` | falls back to read user | Write SQL login used by `get_db_write`. |
| `DB_DRIVER` | `ODBC Driver 18 for SQL Server` | ODBC driver name. |
| `DB_ENCRYPT`, `DB_TRUST_SERVER_CERT` | `yes`, `yes` | ODBC TLS encryption settings. |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_RECYCLE_SECONDS` | `5`, `5`, `1800` | Per-worker SQLAlchemy pool configuration. |
| `QUERY_TIMEOUT_SEC` | `30` | Applied as `SET LOCK_TIMEOUT` once per new DB connection. |
| `CONFIG_CACHE_TTL_SEC` | `60` | TTL (seconds) for `[System].*` metadata & flow caches (`sys.columns` uses `600s`). |
| `ENABLE_WRITES` | `false` | Master switch for `POST`/`PUT`/`DELETE` forms, commands, and flow transitions. |
| `ENABLE_DELETE` | `false` | Required (in addition to `ENABLE_WRITES=true`) to enable record deletion. |
| `ENABLE_FLOW_TRANSITIONS` | `false` | Required (in addition to `ENABLE_WRITES=true`) to execute `POST .../flow/transitions`. |
| `EDIT_LOCK_FIELD`, `EDIT_LOCK_VALUE` | `docflow_seq`, `0` | Edit/delete lock rule for flow-enabled tables (skipped automatically on master-data tables without `docflow_seq`). |
| `JWT_PRIVATE_KEY_PATH`, `JWT_PUBLIC_KEY_PATH` | `./keys/jwt_*.pem` | RS256 key paths for signing and verifying JWTs. |
| `JWT_ACCESS_TTL_MIN`, `JWT_REFRESH_TTL_DAYS` | `30`, `14` | Access and refresh token lifetimes. |
| `CORS_ORIGINS` | `""` | Comma-separated allowed browser origins (leave empty if served behind a same-origin reverse proxy). |
| `TRUSTED_PROXY` | `false` | When `true`, reads client IP from `X-Forwarded-For` for flow audit logging. |

### Production / Live Database Checklist

Before pointing `.env` at a live production database:
1. Start with `ENABLE_WRITES=false`, `ENABLE_DELETE=false`, and `ENABLE_FLOW_TRANSITIONS=false` during read-only verification.
2. Use a strict `SELECT`-only SQL Server login for `DB_USER` (see `scripts/gen_grants.py` for recommended grants).
3. Generate and configure real RS256 PEM keys (`JWT_PRIVATE_KEY_PATH` / `JWT_PUBLIC_KEY_PATH`) when running with `ENV=prod`.
4. Never run live write test scripts (`scripts/run_real_tests*.py`) against production.

---

## API Endpoints Overview

### Health
| Method & Path | Auth | Description |
|---|---|---|
| `GET /health` | Public | Service liveness check (`200 {"status": "ok"}`) |
| `GET /health/db` | Public | Database connectivity check (`200` connected / `503` unavailable) |

### Authentication
| Method & Path | Auth | Description |
|---|---|---|
| `POST /v1/auth/login` | Public | Authenticate against `[System].[User.Management]` and issue access + refresh JWTs |
| `POST /v1/auth/refresh` | Refresh JWT | Rotate refresh token and issue fresh access token with live DB roles |
| `POST /v1/auth/logout` | Access JWT | Revoke current session (`sid`) immediately |
| `GET /v1/auth/me` | Access JWT | Return authenticated user claims (`id`, `login`, `roles`, `ccId`, `divId`, `wareId`, `sid`) |

### Navigation & Metadata *(All support `ETag` / `If-None-Match` → `304 Not Modified`)*
| Method & Path | Auth | Description |
|---|---|---|
| `GET /v1/menu` | Access JWT | Flat role-filtered browser menu from `[System].[Form.Headers]` |
| `GET /v1/menu/tree` | Access JWT | Hierarchical role-filtered menu tree from `[System].[Control.Objects]` |
| `GET /v1/meta/browser/{hdrId}` | Access JWT | Browser columns, evaluated filter defaults, mobile layout hints, permissions & commands |
| `GET /v1/meta/form/{hdrId}` | Access JWT | Form tabs, fields, embedded grids, variables, `schemaVersion` & commands |
| `GET /v1/meta/grid/{hdrId}` | Access JWT | Standalone grid column & variable metadata |
| `GET /v1/meta/picker/{hdrId}` | Access JWT | Picker column metadata |

### Data, CRUD & Commands
| Method & Path | Auth | Description |
|---|---|---|
| `GET /v1/browsers/{hdrId}/rows` | Access JWT | Keyset-paginated rows with filters, `q` search, validated `sort`, and optional `includeTotal=true` |
| `DELETE /v1/browsers/{hdrId}/rows/{rowId}` | Access JWT | Delete a row by browser `hdrId` & `rowId` (checks `canRemove`, locks & deletes child grids + header) |
| `GET /v1/forms/{hdrId}/new` | Access JWT | Blank record pre-populated with evaluated field defaults & empty grid keys |
| `GET /v1/forms/{hdrId}/records/{recordId}` | Access JWT | Full document header + child grid rows |
| `POST /v1/forms/{hdrId}/records` | Access JWT | Transactional create (header + batched child grids, `schemaVersion` check, `Idempotency-Key` replay) |
| `PUT /v1/forms/{hdrId}/records/{recordId}` | Access JWT | Transactional update with `UPDLOCK, ROWLOCK`, edit-lock check, and grid upsert/delete |
| `DELETE /v1/forms/{hdrId}/records/{recordId}` | Access JWT | Transactional delete (child grids + header) |
| `GET /v1/forms/{hdrId}/fields/{name}/options` | Access JWT | Lookup options for `comboquery` / `xcomboquery` fields (supports `::Param::` binding) |
| `GET /v1/grids/{hdrId}/rows` | Access JWT | Standalone grid rows (optional `parentId` filtered by dynamic `parentField`) |
| `GET /v1/pickers/{hdrId}/rows` | Access JWT | Paginated picker rows (`q`, `page`, `pageSize <= 100`, extra context params) |
| `POST /v1/screens/{hdrId}/commands/{cmdId}/run` | Access JWT | Execute configured toolbar `EXEC`/`SELECT` commands and return whitelisted actions (`refresh`, `save`, `alert`) |

### Document Flow
| Method & Path | Auth | Description |
|---|---|---|
| `GET /v1/forms/{hdrId}/records/{recordId}/flow` | Access JWT | Current state, visible states, live allowed transitions from `[System].[Flow.Logic]`, and last 20 history items |
| `POST /v1/forms/{hdrId}/records/{recordId}/flow/transitions` | Access JWT | Execute validated flow transition via `sp_getapplock`, `ResetID`, and `[System].[Flow.History]` (`200` / `202 pending`) |

### Admin Diagnostics *(Requires `Admin` Role)*
| Method & Path | Auth | Description |
|---|---|---|
| `GET /v1/admin/lint` | Admin JWT | Lint `[System].[Control.Objects]` tree integrity and detect multi-statement TVFs (`type='TF'`) |
| `GET /v1/admin/metrics` | Admin JWT | Route `p50`/`p95`/`dbP95` latencies, cache hit/miss counts, slow query count & DB pool status |
| `POST /v1/admin/cache/refresh` | Admin JWT | Clear all in-process single-flight TTL caches |

### Standard Response Headers & Error Envelope

- Every response includes `X-Request-Id` and `Server-Timing: db;dur=<ms>, total;dur=<ms>`.
- Large JSON responses (`>= 1024` bytes) are compressed via `GZipMiddleware`.
- All errors follow a consistent JSON envelope without leaking raw SQL/ODBC internals:
  ```json
  {
    "error": {
      "code": "validation_failed",
      "message": "Invalid payload",
      "requestId": "c1f2a9e07b3d4e55",
      "details": []
    }
  }
  ```

---

## Testing & Linting

```bash
# Run offline unit, regression & performance tests (no SQL Server required)
PYTHONPATH=. .venv/bin/pytest -m "not integration" -v

# Run live SQL Server golden snapshot tests (requires staging DB in .env)
PYTHONPATH=. .venv/bin/pytest tests/test_golden.py -v

# Lint code with ruff
.venv/bin/ruff check app/ tests/
```

---

## Documentation Index

- **Architecture & Specifications:** See `markdown/` (`01-overview.md` through `17-menu-tree-from-control-objects.md` and `AGENTS.md`).
- **Frontend Integration & Handoff Guides:**
  - [markdown/fe-notes/frontend-state-and-api-contract.md](markdown/fe-notes/frontend-state-and-api-contract.md)
  - [markdown/fe-notes/frontend-remaining-features-guide.md](markdown/fe-notes/frontend-remaining-features-guide.md)
- **Database Grant Template:** Run `python scripts/gen_grants.py` to print recommended SQL Server `GRANT` statements.
