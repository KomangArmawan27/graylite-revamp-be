# 16. Document flow (`docflow_seq`): states and transitions

**Status:** new feature specification. It is **additive**: it adds one module and two endpoints, and changes nothing that already works. Where it differs from earlier docs, this file wins for flow only.

## Scope

**Do not touch anything that already works** (`docs/15`, section 1): existing endpoints, their response bodies, the golden files, and all existing tests stay as they are. The allowed changes are the ones listed here.

**Do not touch** (as before): `app/core/config.py` and `.env` handling, `app/core/db.py`, authentication and authorization (`app/core/security.py`, `app/core/deps.py`, `app/modules/auth/*`, the role matcher), and `app/modules/health/*`.

New code: `app/modules/flow/` (`router.py`, `service.py`, `repository.py`, `schemas.py`) and tests. Reuse the existing cache, error classes, role matcher, session dependencies (`get_db`, `get_db_write`), `timed_query` and the idempotency store. Add only additive router include lines in `app/main.py`.

## 1. How document flow works

Every transaction header has `doctype_id` and `docflow_seq` (its current state). Two system tables describe and drive the flow:

### `System.[Flow.State]`: the states of a document type **[confirmed from the owner's sample]**

| Column | Meaning |
|---|---|
| `state_id` | Row id |
| `doctype_id` | Document type (32 is Sales Order) |
| `docflow_seq` | State number (0 New Entry, 1 Documented, 2 Approved, 3 Canceled, 4 Delivered, 5 Cancel Remaining, 6 Closed, 10 Posted, 255 Void) |
| `flow_state` | Label, sometimes HTML: `<div style='color:red'>New Entry</div>`, or plain text such as `Void` |
| `proc_notify` | A notification procedure name (empty in the sample). Meaning **[unknown]** |
| `state_visible` | Role list (`All`, names). Used to tell users which states they see **[likely]** |
| `state_readwrite` | Role list or `All` / `None`: who may edit a document **while it is in this state** **[likely]** |
| `state_idx` | Display order (1 Documented, 2 Approved, 3 New Entry, 4 Canceled, ...). Sort states by this. |

Example (doctype 32): New Entry, Documented and Approved are read-write for `All`; Canceled, Delivered, Cancel Remaining, Closed, Void and Posted are read-write `None` (read-only).

### `System.[Flow.History]`: one row per transition **[confirmed]**

A transition is made by **inserting** a row. A trigger on this table runs the document type's own stored procedure, and SQL Server does the rest. Columns:

| Column | Meaning |
|---|---|
| `flow_id` | Row id. Not an identity: the old app calls `System.[Utility.ResetID] 'System.[Flow.History]'` immediately before inserting. |
| `doctype_id`, `doc_id` | The document |
| `docflow_prev`, `docflow_next` | From and to state |
| `doc_no`, `gl_no` | Filled by the procedure (document number, ledger number) |
| `flow_processed` | 1 when the trigger finished **[likely]** |
| `update_success`, `update_log`, `flow_result` | Outcome and message written by the procedure **[likely]** |
| `update_time`, `update_user`, `update_ws`, `user_id` | Who and when. The sample `update_user` is `Aline  :: Marketing Manager,Marketing,...` (name, two spaces, `::`, the user's roles), `update_ws` is an IP address, `user_id` the user id. |

Old-app insert, as given by the owner:

```sql
declare @DoctypeID int = 32
declare @DocID int = 2
exec System.[Utility.ResetID] 'System.[Flow.History]'
insert System.[Flow.History] (doctype_id, doc_id, docflow_prev, docflow_next)
values (@DoctypeID, @DocID, 0, 10)
```

Sample: document 132302 (type 33) went 0 to 1, then 1 to 10 (Posted), and `doc_no` `A26110011` appeared during the transition. **A transition can create real accounting and stock effects** (numbers, ledger postings). Test only on staging with test documents.

## 2. What is known and what is not

| Question | Status | Default until answered |
|---|---|---|
| **F1.** Which transitions (from, to) are allowed, and for which roles? `Flow.State` lists states, not edges. A table such as `System.[Flow.Security]` (the grid `Grid.System.Flow.Security` and the portal's "Security Override") probably holds this. | **Unknown** | Offer **no** transitions. `transitionsKnown: false`, `transitions: []`. The POST endpoint returns 501. |
| **F2.** Does `state_visible` hide documents in a state, or only the state as an option? | Unknown | Only affects the options and labels returned here. Do not filter browser rows. |
| **F3.** Is the edit lock `state_readwrite` (per state) or `docflow_seq = 0` (the old project's rule, `docs/06`)? The sample says states 1 and 2 are read-write for `All`, so the two disagree. | **Decision D11** | Keep the current rule (`docflow_seq = 0`). Report both values in the flow response. |
| **F4.** What exactly does `System.[Utility.ResetID]` do, and is it safe under concurrent transitions? | Unknown | Call it exactly as the old app does, under an application lock (see 4.3). |
| **F5.** Who fills `user_id`, `update_user`, `update_ws`: column defaults, the trigger, or the app? | Unknown | Insert them explicitly (see 4.4). Verify with the Profiler trace. |
| **F6.** If the procedure reports failure (`update_success = 0`) without raising an error, is the history row kept? | Unknown | Roll back (no side effects). |
| **F7.** Can `flow_processed` stay 0 (processing in the background)? | Unknown | Treat it as pending (202). |
| **F8.** What is `proc_notify` for, and who calls it? | Unknown | The API never calls it. |
| **F9.** Does the connection need user context for the trigger (for example `SESSION_CONTEXT` or `CONTEXT_INFO`)? | Unknown | None. Check with the trace. |
| **F10.** Do all flow-enabled base tables have `doctype_id` and `docflow_seq`? | Likely | A form whose base table lacks either column has no flow (`404 flow_not_supported`). |

**Best way to settle F1, F4 to F7 and F9:** run SQL Profiler or Extended Events on staging while someone moves a test Sales Order through New Entry, Documented and Approved in the old app, and send the captured statements, plus the definition of `System.[Utility.ResetID]` and a sample of the table that defines allowed transitions.

## 3. Endpoints

Both are addressed by the form's `hdrId` and the record id (`docs/10`). The document type is **read from the record in the database, never from the client**.

### 3.1 `GET /v1/forms/{hdrId}/records/{recordId}/flow`

Read-only. Requires the form's Visible roles.

```json
{
  "doctypeId": 32,
  "docId": 225,
  "current": {
    "seq": 0, "label": "New Entry", "color": "red",
    "canEdit": true,
    "stateAllowsEdit": true
  },
  "states": [
    { "seq": 1, "label": "Documented", "color": "red",  "idx": 1 },
    { "seq": 2, "label": "Approved",   "color": "blue", "idx": 2 },
    { "seq": 0, "label": "New Entry",  "color": "red",  "idx": 3 }
  ],
  "transitionsKnown": false,
  "transitions": [],
  "history": [
    { "flowId": 5064599, "from": 0, "to": 1, "at": "2026-11-05T16:24:34",
      "user": "Aline", "ok": true, "message": null, "docNo": "" }
  ]
}
```

Rules:

- **`current`:** the document's `docflow_seq` and the matching `Flow.State` row. `canEdit` is the **effective** rule the save engine enforces (D11; default `docflow_seq = 0`). `stateAllowsEdit` is the user matching `state_readwrite` for the current state. Both are returned so the app can show why a form is read-only.
- **`states`:** the doctype's states ordered by `state_idx`, **only those whose `state_visible` allows the user**, plus the current state always.
- **Labels:** `flow_state` is parsed into `label` (plain text, tags removed, entities decoded, whitespace collapsed) and `color` (from `color:<value>` in a `style`, restricted to a CSS color name or hex, else `null`). Never return the raw HTML.
- **`transitions`:** states the user may move to from the current state. Empty and `transitionsKnown: false` until F1 is answered (see 4.1).
- **`history`:** the last 20 rows of `Flow.History` for this document, newest first. From `update_user` return **only the user name** (the part before `::`, trimmed). Never return `update_ws` (IP address) or the role list. `ok` is `update_success`; `message` is the cleaned `update_log` for failures, else `null`.
- **Not a flow document:** `404 flow_not_supported` (F10), or `404 not_found` for an unknown record.

States are cached per `doctype_id` with the existing cache (registered, cleared by the refresh endpoint, TTL like other config). History and the current state are never cached.

### 3.2 `POST /v1/forms/{hdrId}/records/{recordId}/flow/transitions`

Body: `{ "from": 0, "to": 1 }`. Optional header `Idempotency-Key` (same rules as create, `docs/12` P0.3).

| Result | When |
|---|---|
| `200` | The transition succeeded: `{ "flowId": ..., "from": 0, "to": 1, "docNo": "A26110011", "flow": { ...same as GET... }, "record": { "header": {...}, "grids": {...}, "schemaVersion": "..." } }`. `record` is the normal full re-read (the app needs the new `doc_no`, `docflow_seq`, totals). |
| `202` | `flow_processed` is still 0 after the insert (F7): `{ "flowId": ..., "status": "pending" }`. The app polls the GET endpoint. |
| `403` `forbidden` | Role not allowed (`details[0].code` `role_not_allowed`, `transition_not_allowed` or `writes_disabled`) |
| `404` | Unknown record, or `flow_not_supported` |
| `409` `conflict` | `details[0].code` `stale_state`: the document's current state is not `from` |
| `422` `invalid_state` | `to` (or `from`) is not a state of this document type |
| `422` `rule_violation` | The database refused the transition (message from `update_log` or the raised error, cleaned) |
| `501` | Transitions are disabled (default, F1) |

## 4. Transition algorithm (when enabled)

Enabled only when **all** hold: `ENABLE_WRITES` is true, the optional setting `getattr(settings, "ENABLE_FLOW_TRANSITIONS", False)` is true, and the allowed-transition rule (F1) is implemented. Until then the endpoint answers 501 and the GET works.

### 4.1 Permission

1. The form's Visible roles allow the user.
2. **Edge rule (F1):** an allowed (`from`, `to`) edge for this doctype exists and the user's roles match its role list. Implement this in one function `allowed_transitions(doctype_id, from_seq, user)`, returning the empty list until the source table is known. Do not offer every state as an option.
3. `to` must exist in `Flow.State` for the doctype, and differ from `from`.

### 4.2 Steps (one transaction on the **write** session, `SET XACT_ABORT ON`)

1. Read the document row under a lock, using the form's base table and id field from config:
   `SELECT doctype_id, docflow_seq FROM <base> WITH (UPDLOCK, ROWLOCK) WHERE [<pk>] = ?`. Missing row is 404. A base table without both columns is `flow_not_supported`.
2. If `docflow_seq` is not `from`, return `409 stale_state` (rollback).
3. Take the application lock, call `System.[Utility.ResetID]`, insert, and read back (4.3 and 4.4).
4. Evaluate the outcome (4.5), then commit or roll back.
5. After commit, re-read the record through the normal read path and build the response.

### 4.3 Serialize `ResetID` plus insert

`flow_id` is not an identity and `ResetID` is a black box (F4), so two parallel transitions could collide. Inside the transaction:

```sql
EXEC sp_getapplock @Resource = 'Flow.History.Insert', @LockMode = 'Exclusive',
                   @LockOwner = 'Transaction', @LockTimeout = 5000;   -- a result below 0 means: 409 conflict, "try again"
EXEC System.[Utility.ResetID] 'System.[Flow.History]';
DECLARE @o TABLE (flow_id INT);
INSERT INTO System.[Flow.History] (<columns>)
OUTPUT INSERTED.flow_id INTO @o
VALUES (<params>);
SELECT flow_id FROM @o;
```

`OUTPUT ... INTO` is required because the table has a trigger (`docs/06`). The lock is released automatically at commit or rollback. Pass `'System.[Flow.History]'` as the literal shown, not a variable from the client.

### 4.4 Columns inserted (F5)

Always: `doctype_id`, `doc_id`, `docflow_prev`, `docflow_next`, taken from the **database row** and the validated `to`, never from the request.

Also, **if the columns exist and are not computed**: `user_id` (`_USERID` from the token), `update_user` (`<user name>  :: <roles joined by comma>`, two spaces before `::`, as in the sample, cut to the column length from the catalog) and `update_ws` (the client IP: first `X-Forwarded-For` hop only when the request came through a configured trusted proxy, otherwise the socket address). The goal is that history shows the **end user**, not the API's SQL login. Confirm against the old app's insert in the trace (F5).

### 4.5 Outcome

Read the inserted row back by `flow_id`: `flow_processed`, `update_success`, `update_log`, `flow_result`, `doc_no`.

| Observation | Result |
|---|---|
| The insert raises an error | Roll back; map it with `map_db_error` (`docs/11`); custom errors become `422 rule_violation` |
| `update_success` is 0 (or the procedure reports failure) | Roll back (F6) and return `422 rule_violation` with the cleaned `update_log` |
| `flow_processed` is 0 | Commit; return `202` |
| Otherwise | Commit; `200` |

Because the trigger runs inside our transaction, a rollback also undoes whatever the procedure did before failing.

## 5. Edit policy hook (decision D11)

`docs/06` says an update or delete requires `docflow_seq = EDIT_LOCK_VALUE` (default 0). The state table suggests another rule: edit while the current state's `state_readwrite` allows the user. **Do not change the save engine now.**

Create one function in the flow module, `effective_edit_allowed(doctype_id, seq, roles)`, used only by the flow GET to compute `canEdit`:

- **Default (D11 = B):** `seq == EDIT_LOCK_VALUE` (the current behavior).
- **If the owner sets D11 = A:** use `state_readwrite` of the document's current state (`All` allows everyone, `None` nobody, otherwise the role matcher). Fall back to B when no `Flow.State` row exists. Then the save and delete engines call this function, in a separate commit, with their own tests.

## 6. Database permissions

Add to the grant generator (`scripts/gen_grants.py`, `docs/09`), for review and manual run:

- **Read login:** `SELECT` on `System.[Flow.State]` and `System.[Flow.History]`.
- **Write login:** `INSERT` and `SELECT` on `System.[Flow.History]`, and `EXECUTE` on `System.[Utility.ResetID]`.

The API never runs `GRANT` itself. Anything the trigger's procedures need is the database's own business and is already granted to the trigger's execution context.

## 7. Errors (additions to `docs/11`)

New codes: `flow_not_supported` (404), `invalid_state` (422). Everything else uses the existing codes with `details[0].code` as listed in 3.2 (`stale_state`, `transition_not_allowed`, `role_not_allowed`, `writes_disabled`). Never return `update_ws`, role lists or raw SQL text.

## 8. Tests

**Fixtures (no database).** Use the nine `Flow.State` rows of doctype 32 from section 1.

1. Label parsing: `<div style='color:red'>New Entry</div>` becomes `New Entry` and `red`; `Void` becomes `Void` and `null`; a style with `url(...)` or `expression(...)` gives `null`; tags and entities are removed.
2. `states` are ordered by `state_idx` and filtered by `state_visible` (`All`, a role list, `None`), and always contain the current state.
3. `stateAllowsEdit` for `All`, `None` and a role list; `canEdit` under D11 = B follows `docflow_seq = 0`.
4. History: `update_user` `Aline  :: Marketing Manager,Marketing` returns only `Aline`; `update_ws` is never returned.
5. `transitions` is empty and `transitionsKnown` false while the allowed-edge source is unknown.
6. Transition request with transitions disabled returns 501; with `ENABLE_WRITES` off returns 403 `writes_disabled`.
7. SQL text and order of statements (applock, `ResetID`, insert with `OUTPUT INTO`, read-back) and that every value is a bound parameter. The `doctype_id` and `from` come from the database, not the body.
8. Outcomes: exception, `update_success = 0`, `flow_processed = 0`, success (rollback or commit as specified).
9. `stale_state`, `invalid_state`, a form without flow columns.

**Live tests (staging only, test documents tagged `[API-TEST]`, after the owner approves).**

| ID | Call | Expect |
|---|---|---|
| FL1 | `GET .../flow` for a new Sales Order | `current.seq` 0, "New Entry", `canEdit` true, states from the table, `transitionsKnown` false |
| FL2 | The same as a user whose role is not in `state_visible` of some state | that state is missing from `states` |
| FL3 | `POST .../flow/transitions` while disabled | 501 |
| FL4 | (Only when enabled and F1 answered) `0` to `1` on a test document | 200; `docflow_seq` 1; `doc_no` assigned; one new history row with the right `user_id` and `update_user`; the browser row's `flow_state` shows "Documented" |
| FL5 | Same request twice with the same `Idempotency-Key` | one transition; the second answer is a replay |
| FL6 | `from` that does not match | 409 `stale_state` |
| FL7 | `to: 999` | 422 `invalid_state` |
| FL8 | A user without the edge permission | 403 `transition_not_allowed` |
| FL9 | Two parallel transitions on two different test documents | both succeed, distinct `flow_id`s, no key collision |
| FL10 | A transition the procedure refuses | 422 `rule_violation`, database unchanged |

**Do not** move a test document to Posted (10), Void (255) or any state that creates ledger or stock entries without the owner's approval, and never touch documents that are not tagged `[API-TEST]`.

## 9. Owner decisions

| # | Decision | Default until decided |
|---|---|---|
| D11 | Edit rule: **A** per-state `state_readwrite`, or **B** `docflow_seq = 0` | **B** (no change) |
| D12 | Provide the source of allowed transitions (sample rows of the table behind "Security Override", probably `System.[Flow.Security]`) | No transitions offered; POST disabled |
| D13 | Provide the definition of `System.[Utility.ResetID]` and a Profiler trace of a transition in the old app | Defaults in section 2 |
| D14 | Approve live transition tests on staging (which documents and which states) | Not run |

## Done when

- `GET .../flow` works for Sales Order (form 129) and returns the shape above, with unit tests passing.
- All existing tests and golden comparisons are unchanged.
- The transition endpoint is implemented behind the switches, returns 501 by default, and its tests pass with mocked database calls.
- D11 to D14 are answered, or their defaults are documented in the PR.
- `docs/05` lists the two endpoints and the new error codes.