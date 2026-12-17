# Graylite Frontend Remaining Features & Live Backend Alignment Guide

**Audience:** Frontend engineers (`graylite-fe` — Vue 3, TypeScript, Vite, Tailwind CSS v4, TanStack Query, Pinia, Zod)
**Companion to:** [frontend-state-and-api-contract.md](./frontend-state-and-api-contract.md)
**Backend source of truth:** `graylite-be` (FastAPI `/v1`, verified against live codebase)
**Rule:** Keep the renderer **100% metadata-driven** — zero hardcoded screen IDs, table names, or column names in application code.

---

## 1. Executive Gap Matrix (Backend Live vs. Frontend State)

| Priority | Area | Backend Status (`graylite-be`) | Frontend Status (`graylite-fe`) | Action Required in FE |
|---|---|---|---|---|
| **P0** | Contract Mismatches (6 items) | Live | Mismatched in Zod / API paths / `errors.ts` | Fix paths, schemas, and error code mappings before live cutover |
| **P1** | Delete Records (Browser + Form) | Live (`DELETE /v1/browsers/{hdrId}/rows/{rowId}` & `DELETE /v1/forms/{hdrId}/records/{recordId}`) | Not built | Add delete buttons, confirmation modals, draft/cache cleanup |
| **P1** | Enable Document Flow (`VITE_FEATURE_FLOW`) | `GET .../flow` live (`transitionsKnown: true` + real `transitions[]` from `[System].[Flow.Logic]`) & `POST .../transitions` live when `ENABLE_FLOW_TRANSITIONS=true` | Built, flag OFF | Fix `flow_not_supported` & `200` schema, then enable `VITE_FEATURE_FLOW=true` |
| **P1** | Enable Toolbar Commands (`VITE_FEATURE_COMMANDS`) | Live (`POST /v1/screens/{hdrId}/commands/{cmdId}/run`) with `RAISERROR` rollback & `422 rule_violation` | Built, flag OFF | Verify error codes, then enable `VITE_FEATURE_COMMANDS=true` |
| **P2** | Standalone Grid Viewer (`/g/:hdrId`) | Live (`GET /v1/meta/grid/{hdrId}`, `GET /v1/grids/{hdrId}/rows`) | Not built | Build generic read-only `GridPage.vue` + route `/g/:hdrId` |
| **P2** | Admin Diagnostics & Health (`/admin`) | Live (`GET /v1/admin/lint`, `GET /v1/admin/metrics`, `POST /v1/admin/cache/refresh`, `GET /health/db`) | Not built | Build Admin-only diagnostics page & backend cache refresh button |
| **P2** | HTTP Caching (`ETag`/`304`), `GZip`, `Server-Timing`, `includeTotal`, `defaultExpression` | Live on all `/v1/meta/*`, `/v1/menu`, `/v1/menu/tree`, `/v1/browsers/*/rows` | Partial / unused | Wire `defaultExpression`, optional `includeTotal`, `Server-Timing` dev HUD, CORS headers |
| **Blocked on BE** | Reports (`openReport`), Static `combobox` options | Not yet enabled on BE | Handled safely | Leave as-is until BE confirms |

---

## 2. Phase A — P0 Contract Alignment Fixes (Do First!)

These **6 concrete mismatches** exist between `frontend-state-and-api-contract.md` and the live `graylite-be` implementation. Fixing these first avoids silent Zod failures and broken reload/picker/flow flows when pointing `graylite-fe` at a live server.

### A1. Auth `/me` Path, Missing `name`, and Refresh Token Rotation
- **Mismatch:**
  - `graylite-fe` calls `GET /v1/me` expecting `{ id, login, name, roles? }` (required `name`).
  - `graylite-be` mounts **`GET /v1/auth/me`** (there is no `/v1/me` route) and returns:
    ```json
    {
      "id": 29,
      "login": "komang",
      "roles": ["General"],
      "ccId": 1,
      "divId": null,
      "wareId": 1,
      "sid": "83cde687-af3c-4768-8570-1424f0686d39"
    }
    ```
  - `POST /v1/auth/refresh` now **rotates** `refreshToken` and reloads live `roles`/`ccId`/`divId`/`wareId` from SQL Server on every refresh.
  - Access tokens carry `"typ": "access"` and refresh tokens carry `"typ": "refresh"` (swapping them returns `401 unauthorized`).
  - `POST /v1/auth/logout` immediately revokes `sid` on the backend (`401 unauthorized` on subsequent calls with that token).
- **FE Changes Required:**
  1. Change `authApi.me()` path from `/me` → **`/auth/me`**.
  2. Update `MeResponseSchema` in Zod so `name` is optional (`name: z.string().optional()`), falling back to `user.name ?? cachedName ?? user.login` for UI display.
  3. On `POST /v1/auth/refresh`, **always overwrite** `localStorage.graylite_refresh_token` when `response.refreshToken` is present (so rotated refresh tokens are persisted).

### A2. Form Meta `tabs[].name` Key
- **Mismatch:** `frontend-state-and-api-contract.md` documents `tabs[].caption?`, whereas `GET /v1/meta/form/{hdrId}` actually returns:
  ```json
  {
    "tabs": [
      { "name": "General", "fields": [ ... ] }
    ]
  }
  ```
- **FE Changes Required:** Read tab title via `tab.caption ?? tab.name ?? 'General'` in `TabMetaSchema` and `FormPage.vue`.

### A3. Field Options Response Shape (`GET /v1/forms/{hdrId}/fields/{name}/options`)
- **Mismatch:**
  - `graylite-fe` currently expects `Array<{ value, label }>` or `{ items: [...] }`.
  - `graylite-be` returns:
    ```json
    {
      "options": [
        { "id": 1, "name": "Cash" }
      ]
    }
    ```
  - The backend also forwards any non-`_` query parameters from the request into `::Param::` placeholders inside `comboquery`/`xcomboquery`.
- **FE Changes Required:**
  1. Update `FieldOptionsSchema` to accept `{ options: z.array(z.record(z.unknown())) }` in addition to `{ items: ... }` and bare arrays.
  2. Normalize raw SQL option rows into `{ value, label }`:
     - If row has `value` & `label`, use them directly.
     - Otherwise map the first column key to `value` and the second column key (or first if single-column) to `label`.
  3. *(Note)* For static `col_uitype = "combobox"`, the backend currently returns `{"options": []}`; keep fallback text/empty handling graceful.

### A4. Picker Rows Pagination (`GET /v1/pickers/{hdrId}/rows`)
- **Mismatch:**
  - `graylite-fe` sends `cursor?` + `pageSize=50` and expects `{ items, pageSize, hasMore, nextCursor }`.
  - `graylite-be` accepts **`page`** (1-based integer, `>= 1`), **`pageSize`** (default `30`, max `100`), **`q?`**, plus any extra context query parameters (e.g., `WareID=1`) for `::Param::` binding, and returns:
    ```json
    {
      "items": [ { "item_id": 10, "item_no": "ITM-01", "item_desc": "Widget", "trans_price": "55000.00" } ]
    }
    ```
- **FE Changes Required:**
  1. Send `page` (1, 2, 3…) instead of `cursor` (or support both: use `nextCursor` if backend returns one, otherwise increment `page` while `items.length === pageSize`).
  2. Clamp FE requested `pageSize` to `<= 100` (e.g. `50`).
  3. Update `PickerRowsResponseSchema` so `pageSize`, `hasMore`, and `nextCursor` are optional (`hasMore = res.hasMore ?? res.items.length === requestedPageSize`).

### A5. Flow Transition `200 OK` Response Shape
- **Mismatch:**
  - `graylite-fe` expects `{ status: "done", message?, record?, flow? }`.
  - `graylite-be` `POST /v1/forms/{hdrId}/records/{recordId}/flow/transitions` returns:
    - **`200 OK`:**
      ```json
      {
        "flowId": 5064600,
        "from": 0,
        "to": 1,
        "docNo": "SO-2026-225",
        "flow": { "...FlowResponse..." },
        "record": { "header": {}, "grids": {}, "schemaVersion": "..." }
      }
      ```
    - **`202 Accepted`:**
      ```json
      { "flowId": 5064600, "status": "pending" }
      ```
- **FE Changes Required:** Update `TransitionResponseSchema` to treat HTTP `200` as completed whether or not `status: "done"` is present, replacing local form state with `res.record` and flow cache with `res.flow` (when returned). Treat HTTP `202` (or `res.status === "pending"`) as async polling trigger.

### A6. Extended Error Code Mapping (`src/api/errors.ts`)
`graylite-be` emits several specific **top-level `error.code`** values (and `details[].code` values) that should be handled explicitly in `src/api/errors.ts`:

| HTTP | `error.code` (top-level) | `details[0].code` | Required FE Behavior |
|---:|---|---|---|
| `409` | `in_progress` *(or `conflict`)* | `in_progress` | Wait **2 seconds** and retry **once** with the exact same `Idempotency-Key` |
| `409` | `key_reused` *(or `conflict`)* | `key_reused` | Regenerate `Idempotency-Key` or show conflict banner |
| `409` | `stale_state` *(or `conflict`)* | `stale_state` | Refetch `GET .../flow` and warn user document state changed |
| `404` | `flow_not_supported` | — | **Not an error for the user** — hide Flow banner/history cleanly (master-data forms without `docflow_seq` / `doctype_id`) |
| `403` | `writes_disabled` *(or `forbidden`)* | `writes_disabled` | Show `"Saving/deleting is turned off on this server."` |
| `403` | `role_not_allowed` *(or `forbidden`)* | `role_not_allowed` | Show `"You do not have permission for this action."` |
| `403` | `transition_not_allowed` | — | Show `"This status transition is not allowed."` and reload flow |
| `403` | `forbidden` | `no_detail_form` / `no_referencing_browser` | Show `"This screen does not support adding or deleting records."` |
| `403` | `forbidden` | `grid_readonly` | Show `"Line items in this section cannot be modified."` |
| `422` | `validation_failed` | `unknown_field` / `unknown_grid` | Show validation dialog with copyable `requestId` (indicates stale client payload/meta) |

---

## 3. Phase B — Delete Records (Browser Row Delete & Form Record Delete)

Both delete endpoints are live on `graylite-be` and share the same transactional engine (`WITH (UPDLOCK, ROWLOCK)`, `docflow_seq == 0` check on flow tables, master-data support when `docflow_seq` is absent, child `saveWithForm` grid deletion, header deletion, and `map_db_error()` mapping).

### B1. Endpoint Contracts

#### 1. Browser Row Delete (Recommended on `/b/:hdrId`)
`DELETE /v1/browsers/{hdrId}/rows/{rowId}`
- **Headers:** `Authorization: Bearer <accessToken>`
- **Server Checks:** `ENABLE_WRITES` & `ENABLE_DELETE`, `hdr_type == "BROWSER"`, browser `hdr_level`, `dtl_code` present, browser `doc_header` (`canRemove`), and linked detail form `hdr_level`.
- **Success Response (`200 OK`):**
  ```json
  {
    "rowId": "235",
    "recordId": "235",
    "detailHdrId": 129,
    "deleted": true
  }
  ```

#### 2. Form Record Delete (Recommended on `/f/:hdrId/:recordId`)
`DELETE /v1/forms/{hdrId}/records/{recordId}`
- **Headers:** `Authorization: Bearer <accessToken>`
- **Server Checks:** `ENABLE_WRITES` & `ENABLE_DELETE`, `can_remove` (at least one pointing browser allows user's roles via `hdr_level` + `doc_header`), form `hdr_level`, `docflow_seq == 0`.
- **Success Response (`200 OK`):**
  ```json
  {
    "recordId": "235",
    "deleted": true
  }
  ```

### B2. Zod Schemas (`src/api/schemas/delete.ts`)

```ts
import { z } from 'zod'

export const BrowserDeleteResponseSchema = z.object({
  rowId: z.union([z.string(), z.number()]),
  recordId: z.union([z.string(), z.number()]),
  detailHdrId: z.number(),
  deleted: z.literal(true),
}).passthrough()

export const FormDeleteResponseSchema = z.object({
  recordId: z.union([z.string(), z.number()]),
  deleted: z.literal(true),
}).passthrough()
```

### B3. Frontend UX & State Rules

1. **Visibility / Enablement:**
   - **On Browser (`/b/:hdrId`):** Show row Delete action (desktop row action menu / mobile card overflow action) **only when** `browserMeta.canRemove === true && browserMeta.detailHdrId != null`.
     - If row has `docflow_seq != null && Number(row.docflow_seq) !== 0`, disable the Delete button with tooltip `"Document is already in flow"`.
   - **On Form (`/f/:hdrId/:recordId`):** Show Delete button in the form toolbar **only when**:
     - Record already exists (`recordId != null`, not on `/new`), AND
     - User has delete permission (e.g. carried from parent browser's `canRemove`, or enabled when `formMeta.canSave` and backend enforces `403` fail-closed), AND
     - Document is editable (`flow.current.canEdit` when `VITE_FEATURE_FLOW=true`, else `header.docflow_seq == null || Number(header.docflow_seq) === 0`).
2. **Confirmation Modal (Mandatory):**
   - Never delete on a single tap. Prompt: `"Delete <displayTitle>?"` with `"This will permanently remove the record and its line items."`, secondary `"Cancel"` and destructive `"Delete"` buttons.
   - Disable confirm button while mutation is pending (never auto-retry `DELETE`).
3. **Post-Delete Side Effects:**
   - Remove any saved IndexedDB draft for `(detailHdrId, recordId)`.
   - Invalidate TanStack Query caches:
     - `['browser-rows', browserHdrId]` (and `['browser-rows']` prefix so list refreshes cleanly)
     - Remove `['form-record', detailHdrId, String(recordId)]` and `['form-flow', detailHdrId, String(recordId)]`.
   - On Form page: show success toast `"Record deleted"` and navigate back (`router.replace('/b/' + returnBrowserHdrId)` or `router.back()`).
   - On Browser page: show success toast `"Record deleted"` and refetch browser rows.
4. **Error Handling:**
   - `403 writes_disabled` → toast `"Deleting is turned off on this server."`
   - `403 role_not_allowed` / `no_detail_form` → toast `"You do not have permission to delete this record."`
   - `409 conflict` → modal/toast `"This document is locked or referenced by another record and cannot be deleted."` (refetch row/flow).
   - `404 not_found` → toast `"Record was already deleted."` and invalidate browser list.

---

## 4. Phase C — Standalone Grid Viewer (`/g/:hdrId`)

Backend endpoints are already live for standalone grid screens (`GridSA.*` or standalone `GRID` headers).

### C1. Endpoint Contracts

#### `GET /v1/meta/grid/{hdrId}`
- Supports `ETag` / `If-None-Match` (`304 Not Modified`).
- Returns the exact same `GridMeta` schema already parsed by `graylite-fe` inside `FormMeta.grids`:
  ```json
  {
    "hdrId": 132,
    "code": "Grid.Sales.Order.Detail",
    "caption": "Sales Item",
    "rowKey": "trans_id",
    "parentField": "doc_id",
    "rowNumberField": "trans_idx",
    "canAddRemove": true,
    "saveWithForm": true,
    "columns": [ ... ],
    "variables": [ ... ]
  }
  ```

#### `GET /v1/grids/{hdrId}/rows`
- **Query Params:** `parentId?` (optional; filters by the grid's configured `parentField` dynamically).
- **Response (`200 OK`):**
  ```json
  {
    "items": [ { "trans_id": 1, "doc_id": 225, "item_no": "ITM-01", "trans_qty": "2.00" } ]
  }
  ```

### C2. Frontend Implementation Spec
- **Route:** `/g/:hdrId` (optional query `?parentId=...`) → `GridPage.vue`.
- **Rendering:** Reuse the existing `GridTable` / mobile `GridCardList` column formatting (`money`, `number`, `date`, `boolean`, `scale`, `hidden`) in **read-only mode** (standalone grid writes are not yet exposed on the backend).
- **Empty & Error States:** Standard loading skeleton, empty state, and `403`/`404 wrong_screen_type` error view with `requestId`.
- **Navigation Note:** Currently `GET /v1/menu/tree` marks `screenType: "grid"` with `supported: false, reason: "unsupported_type"`. Once `GridPage.vue` ships, backend can add `"grid"` to `SUPPORTED_MENU_SCREEN_TYPES` to make standalone grids directly clickable from the sidebar.

---

## 5. Phase D — Enabling Document Flow & Toolbar Commands

Both UI modules are **already built** in `graylite-fe` behind feature flags (`VITE_FEATURE_FLOW=false`, `VITE_FEATURE_COMMANDS=false`). Here is what to verify and adjust before turning them **ON**.

### D1. Document Flow (`VITE_FEATURE_FLOW=true`)
- **What is live today on `graylite-be`:**
  - `GET /v1/forms/{hdrId}/records/{recordId}/flow` is **fully functional**: returns real `current` (`seq`, `label`, `color`, `canEdit`, `stateAllowsEdit`), role-filtered `states`, **`transitionsKnown: true` with real allowed `transitions[]` from `[System].[Flow.Logic]`** (parsed plain `label`, optional `color`, `locksDocument`), and last 20 `history` entries.
  - `POST /v1/forms/{hdrId}/records/{recordId}/flow/transitions` is **fully wired** behind `ENABLE_WRITES=true` + `ENABLE_FLOW_TRANSITIONS=true`: validates target state (`422 invalid_state`), enforces `[System].[Flow.Logic]` edge + `seq_privilege` (`403 transition_not_allowed`), locks via `UPDLOCK`/`sp_getapplock`, inserts into `[System].[Flow.History]` (`flow_result = 0`), rolls back on `update_success = 0` (`422 rule_violation`), and returns `200` (`{ flowId, from, to, docNo, flow, record }`) or `202` (`{ flowId, status: "pending" }`).
  - **Example (Sales Order `doctype_id = 32`):** Real configured transitions are `0 → 10` (`Posting`, `locksDocument: true`), `10 → 255` (`batal`), and `10 → 0` (`Revise`).
- **Required FE Adjustments before flipping flag ON:**
  1. **Master-data forms return `404 flow_not_supported`:** On forms whose base table lacks `doctype_id` or `docflow_seq` (e.g., Customer/Item master), `GET .../flow` returns `404` with `error.code === "flow_not_supported"`.
     - Treat `flow_not_supported` as **"no workflow on this form"**: do NOT show an error banner, do NOT retry, hide the Flow card/history, and allow editing normally based on `formMeta.canSave`!
  2. Apply **A5** (`200 OK` transition shape without `status: "done"`) and **A6** (top-level `stale_state`, `transition_not_allowed`, `writes_disabled`).

### D2. Toolbar Commands (`VITE_FEATURE_COMMANDS=true`)
- **What is live today on `graylite-be`:**
  - `POST /v1/screens/{hdrId}/commands/{cmdId}/run` executes configured `EXEC` / `SELECT` commands in a transaction, parses whitelisted action outputs (`refresh`, `save`, `alert`), and **rolls back & maps SQL `RAISERROR` (`>= 50000`) to `422 rule_violation`**.
- **Required FE Verification before flipping flag ON:**
  1. Confirm `cmd.confirm` dialog triggers when `cmd.confirm` is a non-empty string (`""` or `null` = run directly without modal).
  2. Confirm `422 rule_violation` displays `error.message` verbatim in a modal without losing unsaved form edits.
  3. Confirm `403 writes_disabled` / `role_not_allowed` show friendly error toasts and never auto-retry.

---

## 6. Phase E — Admin Diagnostics & Health Dashboard (`/admin`)

The backend exposes 3 **Admin-only** operational endpoints (enforced server-side via `require_roles("Admin")`, returning `403` for non-Admin users) plus 2 health endpoints.

### E1. Endpoint Contracts

#### 1. `GET /v1/admin/lint` (Admin role)
Checks `[System].[Control.Objects]` integrity (orphans, cycles, depth > 6, duplicate `object_strid`, unknown screen codes/roles, empty folders) **and** detects multi-statement SQL Server table-valued functions (`type = 'TF'`) in browser expressions.
```json
{
  "reports": [
    { "level": "warning", "message": "Multi-statement TVF [Sales].[Order.Browser] (type=TF) referenced by browser(s): Browser.Sales.Order(128)" }
  ]
}
```

#### 2. `GET /v1/admin/metrics` (Admin role)
Returns live in-memory latency percentiles, cache efficiency, status distribution, slow queries (> 1000 ms), and SQLAlchemy connection pool status:
```json
{
  "windowSize": 240,
  "slowQueries": 2,
  "statusCounts": { "200": 210, "304": 25, "404": 5 },
  "cache": {
    "meta.browser_columns": { "hits": 84, "misses": 3 },
    "meta.screen_single": { "hits": 150, "misses": 5 }
  },
  "routes": {
    "GET /v1/browsers/{hdrId}/rows": { "count": 42, "p50Ms": 145.2, "p95Ms": 410.8, "dbP95Ms": 398.1 }
  },
  "pools": {
    "read": "Pool size: 5  Connections in pool: 2 Current Overflow: -3 Current Checked out connections: 0",
    "write": "Pool size: 5  Connections in pool: 1 Current Overflow: -4 Current Checked out connections: 0"
  }
}
```

#### 3. `POST /v1/admin/cache/refresh` (Admin role)
Clears all backend single-flight TTL caches (`Form.*`, `sys.columns`, `Control.Objects`, `Flow.State`).
```json
{
  "ok": true,
  "message": "Cache cleared",
  "cachesCleared": 11
}
```

#### 4. `GET /health` & `GET /health/db` (Public — note base path is `/`, NOT `/v1`)
- `GET /health` → `200 { "status": "ok" }`
- `GET /health/db` → `200 { "status": "ok", "database": "connected" }` or `503 { "status": "error", "database": "unavailable" }`

### E2. Frontend UI Spec (`AdminPage.vue`, Route `/admin`)
- **Route Guard:** Visible in user menu/sidebar **only when** `authStore.user?.roles?.some(r => r.toLowerCase() === 'admin')`. Navigating directly as non-Admin redirects or displays `403`.
- **Sections:**
  1. **System Health & Cache Controls:** Shows DB connection badge (`GET /health/db`) + **"Refresh Config Cache"** button (`POST /v1/admin/cache/refresh` → on success, also calls `queryClient.invalidateQueries()` for `menu`, `menu-tree`, and `meta` queries and shows toast `"Cleared N backend caches"`).
  2. **Performance Metrics Table (`GET /v1/admin/metrics`):** Route table sorted by `p95Ms` descending (`route`, `count`, `p50Ms`, `p95Ms`, `dbP95Ms`), Cache hit-rate summary cards (`hits / (hits + misses)`), slow query badge, and read/write pool status strings.
  3. **Config Linter (`GET /v1/admin/lint`):** Filterable list grouped by `level` (`error` red, `warning` amber, `info` slate) with refresh button.
- *(Note on Vite dev proxy)* If calling `/health/db` from the SPA, also proxy `/health` → `VITE_DEV_API_TARGET` in `vite.config.ts` (and reverse proxy in prod).

---

## 7. Phase F — HTTP Caching, Compression & Browser Enhancements

### F1. `ETag` / `If-None-Match` (`304`) & `GZip`
- Backend now sends:
  - `ETag: W/"<version>-<rolesHash>"`
  - `Cache-Control: private, max-age=0, must-revalidate`
  - `Vary: Authorization`
  - `Content-Encoding: gzip` (for responses >= 1024 bytes when `Accept-Encoding: gzip` is sent)
  - `Server-Timing: db;dur=<ms>, total;dur=<ms>` on **every** response
- **FE Integration:**
  1. Native browser `fetch` automatically caches responses with `ETag` + `Cache-Control: private, max-age=0, must-revalidate` and sends `If-None-Match` on revalidation, turning `304` back into a `200` with cached body transparently — **do not** add `cache: 'no-store'` to meta/menu `fetch` calls!
  2. In `CORS` deployments (non-same-origin), ensure reverse proxy/FastAPI exposes `X-Request-Id`, `Idempotent-Replay`, `ETag`, and `Server-Timing`.
  3. *(Optional Dev Utility)* Parse `Server-Timing` in dev mode (`import.meta.env.DEV`) to show DB vs. total latency in a subtle developer footer or console debug log.

### F2. Browser `filters[].defaultExpression` Fallback
- On `GET /v1/meta/browser/{hdrId}`, if server-side default evaluation fails for a filter, the backend returns:
  ```json
  {
    "name": "ADate",
    "label": "Date From",
    "type": "date",
    "default": null,
    "defaultExpression": "FDOM(TODAY())",
    "required": true,
    "hidden": false
  }
  ```
- **FE Enhancement:** Extend `FilterMetaSchema` with `defaultExpression: z.string().nullable().optional()`. When `filter.default == null && filter.defaultExpression`, pass `filter.defaultExpression` through `lib/expr` as a fallback before leaving the filter empty.

### F3. Optional Browser `includeTotal=true`
- `GET /v1/browsers/{hdrId}/rows?includeTotal=true` returns `"total": <number>` representing the full filtered row count across all pages (cursor-independent).
- **FE Guideline:** Keep `includeTotal` **omitted by default** on initial load and infinite scroll (to avoid running `SELECT COUNT(*)` on every page). Only send `includeTotal=true` on page 1 if a screen/toolbar explicitly requests a total counter badge, and never re-send it on cursor page 2+.

---

## 8. Explicitly Not Yet Built on Backend (Do Not Overbuild in FE)

| Feature | Current Backend Behavior | FE Action |
|---|---|---|
| **Reports (`openReport`)** | No `/v1/reports/*` endpoint yet | Keep `"Reports are not available yet."` toast |
| **Static `combobox` options** | `GET .../fields/{name}/options` returns `{"options": []}` for `combobox` (works for `comboquery`/`xcomboquery`) | Keep graceful empty/fallback handling |

---

## 9. Recommended Implementation Order & Acceptance Checklist

### Order of Execution in `graylite-fe`
1. **PR 1 — Phase A (P0 Contract Alignment):** Fix `/v1/auth/me`, refresh token rotation, `tabs[].name`, `fields/{name}/options` `{ options }`, picker `page` pagination, flow `200` schema, and extended `errors.ts` codes. *(Unblocks live staging end-to-end testing!)*
2. **PR 2 — Phase B (Delete Records):** Implement `DELETE /v1/browsers/{hdrId}/rows/{rowId}` + `DELETE /v1/forms/{hdrId}/records/{recordId}`, confirmation dialogs, draft/cache invalidation, and `canRemove` UI rules.
3. **PR 3 — Phase D (Flip Flow & Commands Flags):** Handle `404 flow_not_supported` cleanly on master-data forms, verify `RAISERROR` → `422 rule_violation`, and enable `VITE_FEATURE_FLOW=true` & `VITE_FEATURE_COMMANDS=true` in staging `.env`.
4. **PR 4 — Phase C & F (Standalone Grids + Caching/Filter Enhancements):** Add `/g/:hdrId` `GridPage.vue`, `defaultExpression` fallback, and ensure `fetch` allows conditional `ETag`/`304` caching.
5. **PR 5 — Phase E (Admin Diagnostics `/admin`):** Add Admin-only `/admin` page for Lint, Metrics, Cache Refresh, and DB Health.

### Acceptance Test Checklist (Vitest + MSW & Playwright)
- [ ] **Auth reload:** Page reload with `refreshToken` calls `POST /v1/auth/refresh` (persisting rotated `refreshToken`) → `GET /v1/auth/me` (without requiring `name`) → stays logged in.
- [ ] **Logout:** `POST /v1/auth/logout` clears local session; stale token gets `401` and routes to `/login`.
- [ ] **Form tabs & combos:** Form with `tabs[].name` renders tab headers; `comboquery` returning `{"options": [...]}` populates select dropdown.
- [ ] **Picker paging:** Scrolling picker increments `page=2` (not `cursor`) and stops when `items.length < pageSize`.
- [ ] **Browser delete:** Row delete calls `DELETE /v1/browsers/{hdrId}/rows/{rowId}`, removes draft, refetches browser list; `canRemove: false` hides button; `409` shows locked message; `403 writes_disabled` shows server-disabled message.
- [ ] **Form delete:** Form delete calls `DELETE /v1/forms/{hdrId}/records/{recordId}`, clears IndexedDB draft, invalidates browser cache, and navigates back to browser.
- [ ] **Flow on master data:** Opening a form where `GET .../flow` returns `404 flow_not_supported` hides the flow banner without showing any error and leaves form editable.
- [ ] **Flow on transactional doc:** `GET .../flow` with `transitionsKnown: false` renders current state badge + history timeline with no transition buttons.
- [ ] **Commands:** Running a command that returns `422 rule_violation` opens error dialog with server message while preserving unsaved edits.
- [ ] **Idempotency retry:** Top-level `409` with `error.code === "in_progress"` waits 2s and retries once with the same `Idempotency-Key`.
- [ ] **Standalone grid:** Navigating to `/g/{hdrId}` renders `GET /v1/meta/grid/{hdrId}` columns and `GET /v1/grids/{hdrId}/rows` items.
- [ ] **Admin page:** Non-Admin user cannot see `/admin` menu item and gets `403` if calling admin endpoints; Admin user sees Lint, Metrics, Pool status, DB health, and can click "Refresh Config Cache".
