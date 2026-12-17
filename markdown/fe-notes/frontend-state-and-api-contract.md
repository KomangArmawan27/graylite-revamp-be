# Graylite Frontend State & Backend API Contract

**Audience:** FastAPI (`/v1`) backend engineers
**Frontend repository:** `graylite-fe` (Vue 3, TypeScript, Vite, Tailwind CSS v4, TanStack Query, Pinia, Zod)
**Architecture:** 100% metadata-driven generic ERP renderer — **zero hardcoded screen IDs, field names, or column names** in application code. Everything is rendered from backend JSON metadata.

---

## 1. Executive Summary & Current Frontend Status

### Build & Quality State
- **Phases implemented:** Phases 0–5 plus core Phase 6 pilot hardening are implemented against the documented contract and verified with MSW mocks.
- **Verification baseline:**
  - `npm run lint` (`oxlint` + `eslint`, with `vue/no-v-html: error`): **0 errors, 0 warnings**
  - `npm run type-check` (`vue-tsc --build`): **0 errors**
  - `npx vitest run`: **13 test files, 57 tests passing**
  - `npm run build-only`: code-split production build, `102.69 kB` gzipped initial JS entry chunk
  - Playwright E2E flows exist in `e2e/erp.spec.ts` (ready to run against MSW or staging)

### Implemented Capabilities
| Area | Status | Notes for Backend |
|---|---|---|
| Login, Refresh, Logout, `/me` | Implemented | Single-flight 401 refresh + silent refresh bootstrap on page reload |
| Sidebar Navigation (`GET /v1/menu/tree`) | Implemented (default ON with fallback) | Automatically falls back to `GET /v1/menu` for the session on `404`, `405`, `500 config_error`, or Zod failure |
| Browser List (`/b/:hdrId`) | Implemented | Required filter gating, `DateRangeChip`, cursor infinite scroll, debounced `q`, `sort`, cards + desktop table, `detailHdrId: null` read-only |
| Form Create & Update (`/f/:hdrId/new`, `/f/:hdrId/:recordId`) | Implemented | Metadata tabs/widgets, `Decimal` formulas, copy-by-name pickers, embedded grids, payload filtering, `Idempotency-Key`, post-save full state replacement, IndexedDB drafts |
| Combo / Select Options | Implemented | Calls `GET /v1/forms/{hdrId}/fields/{name}/options` for `combobox`, `comboquery`, `xcomboquery` |
| Toolbar Commands | Implemented (**flag OFF by default**) | Behind `VITE_FEATURE_COMMANDS=true` |
| Document Flow & Transitions | Implemented (**flag OFF by default**) | Behind `VITE_FEATURE_FLOW=true`; falls back to interim `docflow_seq !== 0` read-only lock when flag is OFF |
| Delete / Reports / Standalone Grids | **Not built** | Intentionally omitted until backend endpoints exist (`DELETE`, `openReport`, `/v1/grids/*`) |

### Active Feature Flags (`src/config/features.ts`)
| Env Variable | Flag Name | Default | Behavior |
|---|---|---|---|
| `VITE_FEATURE_MENU_TREE` | `menuTree` | `true` (`!== 'false'`) | Tries `GET /v1/menu/tree`, falls back automatically to `GET /v1/menu` on failure |
| `VITE_FEATURE_PICKER_SEARCH` | `pickerSearch` | `true` (`!== 'false'`) | Enables picker search via `GET /v1/pickers/{hdrId}/rows` |
| `VITE_FEATURE_COMMANDS` | `commands` | `false` (`=== 'true'`) | When `false`, command UI is completely absent |
| `VITE_FEATURE_FLOW` | `flow` | `false` (`=== 'true'`) | When `false`, flow banner/history/transitions are absent (uses `docflow_seq !== 0` read-only fallback) |
| `VITE_FEATURE_EDIT_EXISTING` | `editExisting` | `false` (`=== 'true'`) | Defined in config; **note:** currently tapping a browser row with non-null `detailHdrId` navigates directly to `/f/:detailHdrId/:recordId` |
| `VITE_MENU_SHOW_UNSUPPORTED` | `menuShowUnsupported` | `false` (`=== 'true'`) | When `false`, unsupported screens (`supported: false`) are hidden and empty folders/orphan separators are pruned |

---

## 2. Transport, Headers & Session Lifecycle

### Base URL & Proxy
- Frontend calls relative base URL `VITE_API_BASE` (default: `/v1`) with a **30-second timeout** (`src/api/client.ts`).
- In development, Vite proxies `/v1` to `VITE_DEV_API_TARGET` (default `http://127.0.0.1:8000`).
- In production, either serve the SPA and `/v1` on the **same origin** behind a reverse proxy, or configure **CORS** on FastAPI allowing the SPA origin, `Authorization`, `Content-Type`, `Idempotency-Key`, and exposing `X-Request-Id` and `Idempotent-Replay`.

### Headers Used
| Header | Direction | Usage |
|---|---|---|
| `Authorization: Bearer <accessToken>` | FE → BE | Attached to every request except `/v1/auth/refresh` (and `/v1/auth/login` when unauthenticated) |
| `Idempotency-Key: <uuid-v4>` | FE → BE | Sent on `POST /v1/forms/{hdrId}/records`, `PUT /v1/forms/{hdrId}/records/{recordId}`, and `POST .../flow/transitions`. Reused verbatim when retrying the **same** payload; regenerated when payload changes |
| `X-Request-Id` | BE → FE | Read from response header (or `error.requestId` in error envelope) and shown to users as a copyable support ID |
| `Idempotent-Replay: true` | BE → FE | Accepted seamlessly; FE treats replayed response identically to a normal save response |

### Token Storage & 401 Refresh Flow
- **Access token:** held **in memory only** (lost on full page reload).
- **Refresh token:** stored in `localStorage` (`graylite_refresh_token`).
- **Page reload bootstrap:** Before protected routes render, `router.beforeEach` runs `authStore.bootstrapSession()`. If `accessToken` is empty and a `refreshToken` exists, the FE calls `POST /v1/auth/refresh` and then `GET /v1/me`. **Therefore, `/v1/auth/refresh` and `/v1/me` are required for sessions to survive a browser refresh.**
- **Concurrent 401 handling:** Single-flight — multiple simultaneous 401s share **one** `POST /v1/auth/refresh` call. On success, all waiting requests retry once with the new token. On failure, tokens + TanStack Query cache + user drafts + per-user UI `localStorage` keys are cleared and the user is routed to `/login`.
- **Retries:** TanStack Query retries `GET` at most once (never retries `4xx`). Mutations (`POST`/`PUT`) are **never** automatically retried except after a 401 refresh or an explicit `409 conflict` with `details[0].code === "in_progress"` (2s wait, single retry with same `Idempotency-Key`).

---

## 3. Complete Endpoint & Contract Reference

All responses are parsed at the boundary with **Zod** using `.passthrough()` (extra backend fields are preserved and never cause crashes; missing required fields trigger a safe error state).

### 3.1 Authentication

| Endpoint | Request | Expected Response (Zod) | Status |
|---|---|---|---|
| `POST /v1/auth/login` | `{ "login": string, "password": string }` | `{ "accessToken": string, "refreshToken"?: string, "user": { "id": number, "login": string, "name": string, "roles"?: string[] } }` | Documented — needs live verification |
| `POST /v1/auth/refresh` | `{ "refreshToken": string }` | `{ "accessToken": string, "refreshToken"?: string }` | Documented — needs live verification |
| `POST /v1/auth/logout` | `{}` (Bearer header) | Any `2xx` | Documented — needs live verification |
| `GET /v1/me` | Bearer header | `{ "id": number, "login": string, "name": string, "roles"?: string[] }` | Documented — needs live verification |

---

### 3.2 Menu & Sidebar Navigation

#### `GET /v1/menu/tree` (Primary when `menuTree` flag is on)
- **Expected Response:**
  ```json
  {
    "source": "control.objects",
    "count": 12,
    "items": [
      {
        "id": 1,
        "type": "folder",
        "caption": "Sales",
        "title": null,
        "iconKey": "sales5",
        "shortcut": null,
        "children": [
          {
            "id": 6,
            "type": "screen",
            "caption": "Sales Order",
            "title": "Sales Orders Management",
            "iconKey": "sales",
            "shortcut": "SO",
            "command": "Browser.Sales.Order",
            "hdrId": 128,
            "screenType": "browser",
            "detailHdrId": 129,
            "supported": true,
            "reason": null
          },
          { "id": 7, "type": "separator", "caption": "" }
        ]
      }
    ]
  }
  ```
- **Frontend rules:**
  - Server order is preserved (FE does not re-sort).
  - A screen is navigable (`/b/{hdrId}`) **only** when `supported === true && screenType === "browser" && hdrId != null`.
  - Unknown `type` values are dropped gracefully with a dev warning (never crash).
  - `reason` values mapped: `"unsupported_type"` → `"Not available in the web app yet"`, anything else (e.g. `"unknown_screen"`) → `"This screen is not configured"`.
  - `iconKey` is matched by **prefix ignoring trailing digits** (`sales`, `accounting`, `purchasing`, `inventory`, `people`, `schedule`, `bill`, `report`, `implementator`). Never send file paths — keys containing `/`, `\`, or `.` fall back to default icons.
  - Depth is capped at 6 levels with cycle protection.
  - **Automatic session fallback:** If `/v1/menu/tree` returns `404`, `405`, `500` with `code: "config_error"`, `not_implemented`, or fails Zod validation, the FE logs once (dev) and switches to `GET /v1/menu` for the rest of the session without a second duplicate fetch.

#### `GET /v1/menu` (Flat fallback)
- **Expected Response:**
  ```json
  {
    "count": 118,
    "items": [
      {
        "hdrId": 128,
        "code": "Browser.Sales.Order",
        "caption": "Sales Order",
        "type": "browser",
        "module": "Sales",
        "group": null,
        "detailHdrId": 129
      }
    ]
  }
  ```
- Grouped by `module`, then `group` (`null` group items first under module), keeping server order. Repeated captions across groups display `group` as subtitle.

---

### 3.3 Browser (List Screens)

#### `GET /v1/meta/browser/{hdrId}`
- **Expected Response (key fields):**
  ```json
  {
    "hdrId": 128,
    "caption": "Sales Order",
    "schemaVersion": "7f02a18c",
    "rowKey": "doc_id",
    "dateColumn": "doc_date",
    "detailHdrId": 129,
    "canAdd": true,
    "canRemove": true,
    "columns": [
      { "name": "doc_date", "caption": "SO Date", "widget": "text", "type": "date", "hidden": false, "scale": 0, "width": 100 }
    ],
    "filters": [
      { "name": "ADate", "label": "Date From", "type": "date", "default": "2026-01-01", "required": true, "hidden": false }
    ],
    "layout": {
      "title": "doc_no",
      "date": "doc_date",
      "subtitle": "cust_desc",
      "badge": ["flow_state"],
      "metrics": ["doc_total"],
      "details": ["doc_extern"]
    },
    "commands": [
      { "id": 10, "name": "Export", "confirm": null, "order": 1 }
    ]
  }
  ```
- **Frontend expectations & quirks absorbed:**
  - `detailHdrId: null` → strictly read-only browser (no Add button, rows non-clickable).
  - `hidden` accepts `boolean | "" | null | undefined` — **only `true`** hides a column/filter.
  - Column `type` is normalized to: `text | integer | number | money | date | datetime | boolean | image | document` (unknown → `text`).
  - Filter `default`: ISO dates (`yyyy-MM-dd`) are used directly; non-ISO expression strings (e.g. `FDOM(TODAY())`, `EDOM("2026-03-10")`) are evaluated safely in local time via `lib/expr`.
  - If `layout` is `null` or points to non-existent/hidden columns, the FE automatically computes a fallback layout from `visibleColumns`.

#### `GET /v1/browsers/{hdrId}/rows`
- **Query Params sent by FE:**
  - `pageSize=50`
  - `cursor=<nextCursor>` (omitted on page 1)
  - `q=<string>` (max 100 chars, debounced 300 ms, omitted when empty)
  - `sort=<column>:<asc|desc>` (only sent for visible columns of types `text`, `date`, `integer`, `number`, `money`)
  - `<filterName>=<value>` for every non-empty filter (including `hidden: true` filters that have a default)
- **Required filter gating:** FE will **not** call `/rows` until every filter with `required: true` has a non-empty value.
- **Expected Response:**
  ```json
  {
    "items": [
      {
        "doc_id": 225,
        "doc_no": "",
        "doc_date": "2026-03-29",
        "doc_total": "840000.0000",
        "cust_desc": "Acme Corp",
        "flow_state": "<div style='color:red'>New Entry</div>"
      }
    ],
    "pageSize": 50,
    "hasMore": true,
    "nextCursor": "50"
  }
  ```
- **Notes:**
  - Extra unconfigured columns on rows are preserved.
  - Empty `doc_no` renders as `"New entry #<rowKey>"`.
  - `flow_state` HTML is never rendered via `v-html`; it is parsed to `{ text, color }` against an allowlist (`red`, `blue`, `green`, `orange`, `black`, `gray`, `grey`, `purple`, `teal`, or `#rgb`/`#rrggbb`).
  - If the backend returns `code: "invalid_cursor"`, the FE silently clears the infinite query cache and refetches page 1.

---

### 3.4 Forms, Embedded Grids & Saving

#### `GET /v1/meta/form/{hdrId}`
- **Expected Response (key fields):**
  - `hdrId`, `caption`, `schemaVersion`, `idField`, `titleFields[]`, `canSave`, `docHeader`, `journalView`
  - `tabs[]`: `{ caption?, fields[] }`
    - `fields[]`: `{ name?, caption?, widget?, type?, hidden?, readonly?, update?, inlineWithPrevious?, isId?, scale?, width?, pickerHdrId?, pickerCode?, gridHdrId?, gridCode?, saveWithForm?, expression?, text? }`
    - Layout rows (`label`, `hr`, `grid`) may omit `name`/`caption`/`type` and have `hidden: ""` — handled cleanly.
  - `variables[]`: `{ name, kind: "aggregate" | "field" | "passed", gridHdrId?, aggregate?, column?, from? }`
  - `grids`: dictionary keyed by `String(gridHdrId)`:
    - `{ hdrId, caption, rowKey, parentField?, rowNumberField?, canAddRemove?, saveWithForm?, columns[], variables[] }`
  - `commands[]`: `{ id, name, confirm?, order? }`
- **Widgets rendered by FE:** `text`, `textarea`, `integer`, `number`, `money`, `date`, `datetime`, `boolean`, `picker`, `combobox`, `comboquery`, `xcomboquery`, `formula`, `label` (sanitized via DOMPurify), `hr`, `grid`. Unknown widgets fall back safely to read-only text.

#### `GET /v1/forms/{hdrId}/new` & `GET /v1/forms/{hdrId}/records/{recordId}`
- **Expected Response (shared `FormRecord` shape):**
  ```json
  {
    "schemaVersion": "7f02a18c",
    "header": {
      "doc_id": 225,
      "doc_no": "",
      "doc_date": "2026-11-04",
      "cust_id": 1,
      "cust_no": "CUST-001",
      "cust_desc": "Acme Corp",
      "doc_total": "840000.0000",
      "docflow_seq": 0
    },
    "grids": {
      "132": {
        "rows": [
          {
            "trans_id": 1,
            "item_id": 10,
            "item_no": "ITEM-01",
            "item_desc": "Standard Widget",
            "trans_qty": "10",
            "trans_price": "84000.00",
            "trans_total": "840000.00"
          }
        ]
      }
    }
  }
  ```
- **Important for Backend (`B1`):** Please include picker display columns (e.g. `cust_no`, `cust_desc`, `item_no`, `item_desc`) in `GET /records/{id}`, `POST /records`, and `PUT /records/{id}` responses; otherwise opening or saving a record will only have the hidden `*_id` and display blank text in picker inputs.
- **Interim editability rule:** While `VITE_FEATURE_FLOW` is `false`, if an existing record has `header.docflow_seq` present and non-zero, the FE treats the form as **read-only** (`"This document can no longer be edited."`).

#### `POST /v1/forms/{hdrId}/records` (Create) & `PUT /v1/forms/{hdrId}/records/{recordId}` (Update)
- **Headers:** `Authorization: Bearer <token>`, `Idempotency-Key: <uuid-v4>`.
- **Exact Request Payload Rules (`src/lib/payload/index.ts`):**
  ```json
  {
    "schemaVersion": "7f02a18c",
    "header": {
      "doc_date": "2026-11-04",
      "cust_id": 1,
      "doc_remark": "",
      "doc_total": "110000"
    },
    "grids": {
      "132": {
        "rows": [
          {
            "trans_id": 88,
            "item_id": 10,
            "trans_qty": "2",
            "trans_price": "55000",
            "trans_total": "110000"
          }
        ],
        "deleted": [77]
      }
    }
  }
  ```
  - **Included in `header`:** ONLY fields with `update === true` AND `isId !== true` AND `name !== idField` AND `!(readonly === true && widget !== "formula")`.
  - **Explicitly OMITTED from `header`:** `idField` (`doc_id`), `readonly: true` non-formula fields (`doc_no`), `update: false` display fields (`cust_no`, `cust_desc`), unconfigured columns (`docflow_seq`), layout rows.
  - **Included in `grids[gridHdrId]`:** ONLY grids with `saveWithForm === true`.
  - **Included per grid row:**
    - `gridMeta.rowKey` (`trans_id`) ONLY for **existing** rows (omitted on newly added rows).
    - Columns where `update === true` AND `!(readonly === true && widget !== "formula")`.
    - **Explicitly OMITTED per grid row:** `gridMeta.parentField` (`doc_id`) and `gridMeta.rowNumberField` (`trans_seq`) — backend assigns these.
  - **`deleted`:** Array of numeric `rowKey` IDs for removed saved rows; **omitted** when empty.
  - **Value serialization:**
    - `money` / `number` / `Decimal` formula outputs → **canonical numeric strings** (`"55000.5"`, never JS floats).
    - `text` / `textarea` → empty values sent as `""` (not `null`).
    - `number` / `money` / `integer` / `date` / `datetime` → empty values sent as `null`.
    - `date` → local ISO `yyyy-MM-dd`; `boolean` → `true` / `false`.
- **Expected Response:** The **full saved record** in `{ schemaVersion, header, grids }` shape. **The FE completely replaces local form state with the server response** (never merges or recomputes on top of it) and, on create, replaces the URL with `/f/{hdrId}/{saved.header[idField]}`.

#### Client-Side Formula Evaluator (`src/lib/expr/index.ts`)
- Recomputes on input in strict order: **1) Grid row formulas → 2) Grid aggregates & Form variables (`aggregate` + `field`, case-insensitive) → 3) Form formula fields** using `Decimal` (`ROUND_HALF_UP`).
- Supported functions: `TODAY()`, `NOW()`, `DATEADD(n, date)`, `FDOM(date)`, `EDOM(date)`, `YEAR(date)`, `MONTH(date)`, `ISNA(x, fallback)`, `Math.{round,floor,ceil,max,min,abs}`.
- **Unknown functions (`MULTIDISC`, `VATPERCENT`, etc.):** Marked unsupported — the FE preserves the **server-provided value** read-only and shows a `"Server"` hint rather than overwriting it with `null`.

---

### 3.5 Pickers & Combo Options

| Endpoint | Query Params | Expected Response | Notes |
|---|---|---|---|
| `GET /v1/meta/picker/{hdrId}` | — | `{ "hdrId": number, "caption": string, "rowKey"?: string, "columns": ColumnMeta[] }` | FE hides `*_id` columns in picker display while preserving all columns on selection |
| `GET /v1/pickers/{hdrId}/rows` | `q?`, `cursor?`, `pageSize=50` | `{ "items": Row[], "pageSize": number, "hasMore": boolean, "nextCursor": string \| null }` **or** `Row[]` | On selection, FE copies **every matching column name (case-insensitive)** into the target header or grid row (e.g. `cust_id`, `cust_no`, `cust_desc`, `item_id`, `item_no`, `item_desc`, `trans_price`) |
| `GET /v1/forms/{hdrId}/fields/{name}/options` | — | `Array<{ value: string\|number\|boolean\|null, label: string }>` **or** `{ "items": [...] }` | Used by `combobox`, `comboquery`, `xcomboquery` in forms and grid row sheets |

---

### 3.6 Commands (Feature Flag: `VITE_FEATURE_COMMANDS`)

#### `POST /v1/screens/{hdrId}/commands/{cmdId}/run`
- **Request Body:** `{ "values": { ... } }`
  - Populated strictly from `meta.variables` where `kind === "field"` and `!name.startsWith("_")`, reading `header[v.from]` (e.g. `{ "DocID": 225 }`).
  - Commands on forms declaring a `DocID` field variable are disabled until the document is saved (`recordId != null`).
- **Expected Response:**
  ```json
  {
    "ok": true,
    "message": null,
    "actions": [{ "type": "refresh" }],
    "dropped": 0
  }
  ```
- **Action types handled in order:**
  - `refresh` → refetches form record (or browser rows) + flow
  - `save` → triggers form save
  - `alert` → displays `action.message` in dialog
  - `openReport` → shows `"Reports are not available yet."`
  - `openLink` → shows `"This action is not available yet."` (FE never navigates to arbitrary server URLs)
  - Any other `type` → safely ignored.
- **No auto-retry:** On network/timeout errors, FE shows `"The result is unknown. Check the document before trying again."` and never retries automatically.

---

### 3.7 Document Flow (Feature Flag: `VITE_FEATURE_FLOW`)

#### `GET /v1/forms/{hdrId}/records/{recordId}/flow`
- **Expected Response:**
  ```json
  {
    "doctypeId": 32,
    "docId": 225,
    "current": {
      "seq": 0,
      "label": "New Entry",
      "color": "red",
      "canEdit": true,
      "stateAllowsEdit": true
    },
    "states": [
      { "seq": 0, "label": "New Entry", "color": "red", "idx": 0 },
      { "seq": 1, "label": "Documented", "color": "blue", "idx": 1 }
    ],
    "transitionsKnown": true,
    "transitions": [
      { "to": 1, "label": "Document", "confirm": null, "locksDocument": false }
    ],
    "history": [
      {
        "flowId": 5064599,
        "from": 0,
        "to": 1,
        "at": "2026-11-05T16:24:34",
        "user": "Aline",
        "ok": true,
        "message": null,
        "docNo": "SO-2026-225"
      }
    ]
  }
  ```
- **Frontend rules:**
  - `current.canEdit` controls form editability when `VITE_FEATURE_FLOW=true`.
    - `canEdit: false, stateAllowsEdit: true` → `"This document is locked by the current rules."`
    - `canEdit: false, stateAllowsEdit: false` → `"This document can no longer be edited."`
  - Transition buttons render **only** when `transitionsKnown === true && transitions.length > 0` (FE never infers transitions from `states`).
  - Reloaded automatically after every save, command, and transition.

#### `POST /v1/forms/{hdrId}/records/{recordId}/flow/transitions`
- **Headers:** `Idempotency-Key: <uuid-v4>`
- **Request Body:** `{ "from": number, "to": number }` (FE blocks if form has unsaved edits).
- **Expected Responses:**
  - **`200 OK`:** `{ "status": "done", "message"?: string, "record"?: FormRecord, "flow"?: FlowResponse }` — FE replaces form state with `record` (picking up newly generated `doc_no` / totals) and refetches flow.
  - **`202 Accepted`:** `{ "status": "pending" }` — FE shows `"Processing..."` and polls `GET .../flow` every **2 seconds** up to **30 seconds** until `current.seq` changes.
  - **`409 Conflict` (`details[0].code === "stale_state"`):** FE reloads flow and informs user the document state changed.
  - **`422` / `403` / network error:** Shows error message, never auto-retries, reloads flow.

---

## 4. Error Envelope & Code Contract

The frontend switches strictly on `error.code` (never HTTP status text). All errors should return:

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Invalid payload",
    "requestId": "c1f2a9e07b3d4e55",
    "details": [
      {
        "path": "grids.132.rows[2].trans_qty",
        "field": "trans_qty",
        "code": "type_mismatch",
        "problem": "must be a number"
      }
    ]
  }
}
```

### All Handled Error Codes (`src/api/errors.ts`)
| `error.code` | `details[0].code` (optional) | Frontend Behavior |
|---|---|---|
| `unauthorized` | — | Single-flight `POST /v1/auth/refresh`; on failure clears session & routes to `/login` |
| `forbidden` | `writes_disabled` | Displays `"Saving is turned off on this server."` |
| `forbidden` | *(other)* | Displays `"You do not have access."` |
| `not_found` / `wrong_screen_type` | — | Shows Not Found error state |
| `validation_failed` | — | Maps `details[].path` (`header.<field>` or `grids.<gridHdrId>.rows[<idx>].<col>`) directly onto fields, auto-opens the failing grid `RowSheet`, and shows summary toast. Unmapped details open in a dialog |
| `invalid_filter` / `invalid_sort` | — | Shows friendly message with `requestId` |
| `invalid_cursor` | — | Silently clears cursor and refetches browser rows from page 1 |
| `schema_stale` | — | Re-fetches `GET /v1/meta/form/{hdrId}`, preserves user edits for surviving fields, updates `schemaVersion`, displays review banner before next save |
| `conflict` | `in_progress` | Waits **2 seconds** and retries save **once** with the same `Idempotency-Key` |
| `conflict` | `key_reused` | Shows conflict error message |
| `conflict` | `stale_state` | Reloads document flow and warns user state changed |
| `rule_violation` | — | Displays `error.message` verbatim in a modal dialog without clearing form edits |
| `result_too_large` | — | Asks user to narrow filters |
| `config_error` | — | Displays `"This screen is unavailable."` with copyable `requestId` (and triggers `/v1/menu/tree` → flat fallback) |
| `db_unavailable` / `query_timeout` | — | Non-destructive retry banner (keeps already-loaded browser rows visible) |
| `not_implemented` | — | Displays `"This action is not available yet."` |
| `internal_error` / *(unknown)* | — | Generic error message with copyable `requestId` |

---

## 5. Data Format, Safety & Draft Invalidation Rules

1. **Money & Decimals:** Send as **strings** (e.g. `"550000.0000"`, `"0E-17"` is also tolerated). FE parses via `decimal.js`, formats with `scale` and en-US grouping (`550,000.00`), and sends canonical numeric strings back.
2. **Dates & Datetimes:** Send date-only values as ISO `yyyy-MM-dd` (business local date, no timezone offset) and datetimes as `yyyy-MM-ddTHH:mm:ss`. FE displays `dd-MM-yyyy` / `dd-MM-yyyy HH:mm` strictly in local time (no `toISOString()`).
3. **HTML Safety:** `v-html` is banned by ESLint except inside `SafeHtml.vue` (DOMPurify-sanitized `label` fields). Plain text is expected everywhere else; `flow_state` HTML is parsed into `{ text, color }`.
4. **`schemaVersion` Contract:** Sent on every `POST`/`PUT` save and stored with IndexedDB form drafts. If `schemaVersion` changes on the backend, stale local drafts are automatically discarded on form load, and in-flight saves returning `409 schema_stale` trigger a clean metadata reload.

---

## 6. Prioritized Backend Action Checklist (`B1`–`B12`)

### P0 — Required for Live Pilot (End-to-End Create & Browse)
| # | Item | Why FE Needs It | Current FE Workaround |
|---|---|---|---|
| **P0-1** | Verify live `POST /v1/auth/login`, `refresh`, `logout`, `GET /v1/me` response shapes | Required for login and surviving page reloads (`bootstrapSession`) | MSW mocks |
| **P0-2** | Verify `GET /v1/pickers/{hdrId}/rows` (customer `803`, item `804`, etc.) with `q` search & cursor paging | Required to pick customers/items on new documents | MSW mocks |
| **P0-3** | Verify cursor paging (`nextCursor`, `hasMore`), `q`, and `sort` on `GET /v1/browsers/{hdrId}/rows` | Currently only page 1 has been verified against live responses | MSW mocks |
| **B1** | Include picker display columns (`cust_no`, `cust_desc`, `item_no`, `item_desc`) on `GET`, `POST`, and `PUT` form record responses | Without them, picker fields show empty text after save or reload | Works on new pick only; blank after save/reopen |
| **B4** | Same-origin reverse proxy or CORS headers (`Authorization`, `Idempotency-Key`, expose `X-Request-Id`, `Idempotent-Replay`) | Required in staging/production | Vite dev proxy (`VITE_DEV_API_TARGET`) |

### P1 — Required for Existing-Record Edit, Sidebar Tree & Combos
| # | Item | Why FE Needs It | Current FE Workaround |
|---|---|---|---|
| **B3** | Real response samples for `GET` & `PUT /v1/forms/{hdrId}/records/{recordId}` (with grid add/edit/`deleted`) and real `403`/`409`/`422` errors | Needed to replace synthetic fixtures and add Zod contract tests | Synthetic MSW fixtures |
| **B9** | Real `GET /v1/menu/tree` responses (narrow role + general role) | Verify real tree shape against `MenuTreeResponseSchema` | Synthetic fixture + automatic flat `/v1/menu` fallback |
| **B10** | Complete list of real `iconKey` values from `control.objects` | Ensure all top-level modules get intentional icons | Prefix map + default Folder/FileText icon |
| **B11** | Confirm semantics of `title` and `shortcut` in `/v1/menu/tree` | Currently `title` renders as subtitle and `shortcut` as search/Enter exact-match hint | Treated as subtitle & shortcut |
| **P1-1** | Verify `GET /v1/forms/{hdrId}/fields/{name}/options` response shape | Needed for any form using `combobox`/`comboquery`/`xcomboquery` | Accepts both `[{ value, label }]` and `{ items: [...] }` |

### P2 — Required for Phase 5 Flags & Future Capabilities
| # | Item | Why FE Needs It | Current FE Workaround |
|---|---|---|---|
| **P2-1** | Verify `POST /v1/screens/{hdrId}/commands/{cmdId}/run` | Required before enabling `VITE_FEATURE_COMMANDS=true` | Flag OFF by default |
| **P2-2** | Verify `GET .../flow` and `POST .../flow/transitions` (`200`, `202`, `409 stale_state`) | Required before enabling `VITE_FEATURE_FLOW=true` | Flag OFF by default (uses `docflow_seq !== 0` lock) |
| **B2** | Always return boolean for `hidden` (currently `""` on layout rows) | Cleaner schema contract | FE treats only `hidden === true` as hidden |
| **B5** | Report rendering / download endpoint for `openReport` command action | Needed for "Print SO" and similar commands | Shows `"Reports are not available yet."` |
| **B6** | *(Optional)* Type form-level ID fields as `integer` instead of `number` | Cleaner metadata types | FE uses `idField` and `isId` |
| **B7** | Documented `DELETE /v1/forms/{hdrId}/records/{recordId}` endpoint | Required if delete buttons are requested later | Not built |
| **B8** | Filter `default` contract for non-date filter types | Future filter types | Passed through as string |
| **B12** | Formula definitions for `MULTIDISC` and `VATPERCENT` (or keep server-only) | Client-side estimate preview for discounted/taxed totals | FE preserves server value read-only with `"Server"` indicator |
