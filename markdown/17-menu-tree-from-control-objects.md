# 17. Menu tree from `System.[Control.Objects]`

**Status:** new feature specification. It is **additive**: one new module and one new endpoint. Where it differs from earlier docs, this file wins for the new endpoint only.

## Scope

**Do not touch anything that already works** (`docs/15`, section 1). In particular `GET /v1/menu` (the flat menu built from `Form.Headers`, `docs/10`) stays exactly as it is, byte for byte, and its golden file must keep passing. Existing endpoints, response bodies, golden files and tests stay as they are.

**Do not touch** (as before): `app/core/config.py` and `.env` handling, `app/core/db.py`, authentication and authorization (`app/core/security.py`, `app/core/deps.py`, `app/modules/auth/*`, the role matcher), and `app/modules/health/*`.

Allowed:

- New module `app/modules/navigation/` (`router.py`, `service.py`, `repository.py`, `schemas.py`) and tests.
- One **additive** function in `meta` that resolves screen codes to their header info (section 4). Do not change the behavior of existing `meta` functions.
- An additive router include line in `app/main.py`.
- Additive lint checks (section 8) and one additive line in `scripts/gen_grants.py` (`SELECT` on the new table).

## 1. The source table

`System.[Control.Objects]` holds the **menu of the old application** as a tree. It is **role based**: there is no user column, so "the menu for each user" means "the menu for the user's roles".

| Column | Meaning |
|---|---|
| `object_id` | Node id |
| `object_parent` | Parent node id. `0` means a top-level node (a module). |
| `object_caption` | Label. The value `-` is a separator. |
| `object_command` | The screen to open: a `Form.Headers.hdr_code` such as `Browser.Sales.Invoice`, `Form.Sales.Order.Pending`, `GridSA.Preset.Inventory.Item.Class` or `Module.Accounting.General.Ledger`. Empty means a **folder**. |
| `object_display` | Display text, often with a leading pipe: `\| General Ledger`. Meaning **[unknown]** (a title for the opened tab or page?). |
| `object_visible` | Role list: `All`, `None`, or names such as `General,Accounting`. See `docs/07`. |
| `object_strid` | A hierarchical code (`B`, `B02`, `P1101`, `P3102`): module letter plus position. Used for ordering **[likely]**. |
| `object_icon` | A path of the old web app: `../../images/sales.png`. Only top-level nodes have one in the sample. |
| `object_shortcut` | A short code such as `SO`. Many rows contain the **text** `NULL`. |

What the sample shows:

- Top-level nodes: Sales (1), Accounting (14), Purchasing (32), Inventory (34), Report (44), Implementation (46).
- Some parents are missing from the sample (110, 111, 37, 40). The sample is partial; the real table has them.
- `object_visible` of `None` hides a node from everyone (for example "Pending Sales Order" and all `Module.*` entries).
- A node can have several roles plus `All` (`All,General,Accounting`): `All` wins.
- Table and column names: use `[System].[Control.Objects]` and confirm them with `scripts/check_db.py`.

## 2. The endpoint

`GET /v1/menu/tree`

- Authenticated, read-only, read login. No query parameters in this version.
- It returns the tree **filtered for the current user's roles**, with every `object_command` resolved to a screen where possible.
- If the table cannot be read: `500 config_error` (`docs/11`). Do **not** silently fall back to `GET /v1/menu`; the app chooses which menu to use.

### Response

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
      "iconKey": "sales",
      "shortcut": null,
      "children": [
        {
          "id": 6,
          "type": "screen",
          "caption": "Sales Invoice",
          "title": null,
          "iconKey": null,
          "shortcut": null,
          "command": "Browser.Sales.Invoice",
          "hdrId": 140,
          "screenType": "browser",
          "detailHdrId": 141,
          "supported": true,
          "reason": null
        }
      ]
    }
  ]
}
```

(The `hdrId` values above are illustrative.)

Node fields:

| Field | Rule |
|---|---|
| `id` | `object_id` |
| `type` | `folder` (no command), `screen` (has a command), or `separator` (caption `-`) |
| `caption` | `object_caption` through the existing `clean_caption()` (tags removed, spaces collapsed, trimmed). If empty on a screen, use the command without its first segment, dots replaced by spaces |
| `title` | `object_display` cleaned: remove a leading `|`, trim, collapse spaces, tags removed; `null` if empty |
| `iconKey` | The file name of `object_icon` without folders and extension, lower case (`../../images/accounting5.png` becomes `accounting5`); `null` if empty. **Never return the path.** |
| `shortcut` | `object_shortcut` trimmed; `null` if empty or the text `NULL` (any case) |
| `children` | Present on folders (possibly empty after filtering, but empty folders are removed, see 3.3) |
| screen only: `command` | The trimmed `object_command` |
| screen only: `hdrId` | The screen's `hdr_id`, or `null` if it does not resolve |
| screen only: `screenType` | `Form.Headers.hdr_type` in lower case, with `detail` returned as `form`, `reportsti` as `report`; `null` if unresolved |
| screen only: `detailHdrId` | For a browser: the form it opens (same value as in `GET /v1/menu`); otherwise `null` |
| screen only: `supported` | `true` only if the **app can open it today**; see 4.2 |
| screen only: `reason` | `null` when supported; otherwise `unsupported_type` or `unknown_screen` |

`count` is the number of **screen** nodes in the returned tree.

## 3. Building the tree

Implement as small pure functions in `service.py` so they can be tested without a database.

### 3.1 Parse and link

1. Read all rows once (`SELECT` of the nine columns), cache the **unfiltered** rows for the existing config TTL (`CONFIG_CACHE_TTL_SEC`, default 60, registered with the cache registry so the refresh endpoint clears it).
2. Index by `object_id`; group children by `object_parent`.
3. **Orphans:** a node whose parent id does not exist and is not `0` is **dropped** and counted in a warning log with its id (the lint check in section 8 reports it).
4. **Cycles and depth:** walk with a visited set; a node that would repeat is dropped (warning). Maximum depth 6.

### 3.2 Visibility for the current user

A node is **visible** when **all** of these hold:

1. Its own `object_visible` allows the user (the existing role matcher: exact names, `All` allows everyone, `None` or an empty or unparseable value denies; `docs/07`).
2. **Every ancestor is visible** (a child never appears under a hidden folder).
3. For a `screen` that resolves to a known screen: the screen's own Visible roles (`hdr_level` from `Form.Headers`) also allow the user. Otherwise tapping it would be a `403`.

### 3.3 Pruning and separators

- A **folder** with no visible descendant **screens** is removed. (A folder with a command is a screen, not a folder.)
- A `separator` is kept only between two visible siblings: no leading, trailing or consecutive separators.

### 3.4 Order

Siblings are ordered by `object_strid` using a **natural, case-insensitive** comparison (`P3101` before `P3102`, `B02` before `B11`), then by `object_id`. This is the default; it can be changed in one place (one constant and one function) once the owner confirms the old app's order (see decision U1).

## 4. Resolving `object_command`

### 4.1 Lookup

Add one function to `meta` (additive):

```python
def resolve_screens(codes: set[str]) -> dict[str, ScreenRef]
# ScreenRef: hdr_id, hdr_type, hdr_level, detail_hdr_id (browsers only)
```

- Compare **trimmed, case-insensitive** codes (the codes in `Form.Headers` can contain leading spaces).
- Use the cached config; one lookup for the whole tree, never one query per node.
- A code that is not found gives `hdrId: null`, `supported: false`, `reason: "unknown_screen"`, and a warning log (screen code only).

### 4.2 What is `supported`

`supported` means the **front end can open this screen type today**. It is one constant:

```python
SUPPORTED_MENU_SCREEN_TYPES = {"browser"}
```

| Type | `supported` | `reason` |
|---|---|---|
| `browser` | true | null |
| `form` (for example `Form.Sales.Order.Pending`) | false | `unsupported_type`. A form without a record needs a defined entry behavior (unknown, decision U6) |
| `grid` (`GridSA.*`) | false | `unsupported_type` |
| `module` (`Module.*`, PHP routes), `report`, others | false | `unsupported_type` |
| not found | false | `unknown_screen` |

Unsupported screens are **still returned** (the app can show them disabled or hide them). They are only removed when the user fails a visibility rule in 3.2.

## 5. HTTP behavior

- `200` with the body above.
- The response is per user (roles), so it must **not** be shared between users. If the performance headers of `docs/12` P2.3 exist, add the same `ETag` (menu version plus roles hash), `Cache-Control: private, max-age=0, must-revalidate` and `Vary: Authorization`. If they do not exist yet, add nothing here.
- Errors use the envelope in `docs/11`: `401` (existing auth), `500 config_error` when the table cannot be read or a row is unusable beyond repair.

## 6. Database permissions

Add to `scripts/gen_grants.py` (for review and manual run, `docs/09`): `SELECT` on `[System].[Control.Objects]` for the read login. The API never runs `GRANT`.

## 7. Tests

**Unit fixtures (no database).** Use the 33 sample rows from the owner as `control_objects_sample.json`, plus a small `form_headers_for_menu.json` with the screens needed (a browser with a `dtl_code`, a form, a `GridSA`, a `Module`, and a screen with a leading space in its code).

1. **Tree:** roots are the nodes with parent `0`; children are nested; the orphans (parents 110, 111, 37, 40) are dropped and counted.
2. **Roles:** user `General` sees Sales (1), Sales Invoice (6, `All`), and not Pending Sales Order (4, `None`); a user with only `Purchasing` sees Purchasing (32) and Supplier Database (33, `All`) but **not** Sales or its children, even though Sales Invoice is `All` (the parent is hidden).
3. **`All` among names:** `All,General,Accounting` allows any role. Exact names: `Accounting` does not match `Accounting Manager`.
4. **Pruning:** a folder whose children are all hidden is removed (for example "Sales Order", id 3, with no children in the sample); a folder with at least one visible screen stays.
5. **Separators:** the `-` row (id 51) is kept only between visible siblings.
6. **Cleaning:** `object_display` `| General Ledger` gives `General Ledger`; `object_shortcut` text `NULL` gives `null`, `SO` stays; `../../images/accounting5.png` gives `accounting5`; an empty icon gives `null`; the path never appears in the response.
7. **Resolution:** `Browser.Sales.Invoice` resolves with trimming and different case; `Module.Accounting.General.Ledger` gives `unsupported_type`; an unknown code gives `unknown_screen`; a browser carries `detailHdrId`; the screen-level `hdr_level` hides a screen the menu role allowed.
8. **Order:** `P3101` before `P3102` (ids 26 and 25) and `B02`, `B03`, `B11` in that order; ties by `object_id`.
9. **Safety:** a parent cycle and a chain deeper than 6 do not loop forever.
10. **Regression:** `GET /v1/menu` still equals its golden file exactly.

**Live checks (staging, read-only).**

| ID | Call | Expect |
|---|---|---|
| MT1 | `GET /v1/menu/tree` as the General user | 200; a nested tree; `count` equals the number of screen nodes; no node has `object_icon` paths; all `supported` screens are browsers |
| MT2 | The same as a user with a narrow role | A smaller tree; no folder without screens; no child under a hidden parent |
| MT3 | Every `hdrId` in the tree | Opening `GET /v1/meta/browser/{hdrId}` for supported screens returns 200 (no 403) |
| MT4 | `GET /v1/menu` | Unchanged |
| MT5 | Without a token | 401 |
| MT6 | After editing a row in the table | The change appears after the cache TTL, or after `POST /v1/admin/cache/refresh` |

## 8. Lint checks (additive, in the existing config linter)

| Check | Level |
|---|---|
| A parent id that does not exist | warning |
| A cycle or a depth above 6 | error |
| `object_command` not found in `Form.Headers` | warning |
| `object_command` of an unsupported type that is visible to someone | info |
| Two siblings with the same `object_strid` | warning |
| A role name in `object_visible` that is not in `System.[User.Level]` (`Acc_Mgr` style aliases) | warning |
| A folder (no command) with no children at all | info |

## 9. Unknowns and defaults

| # | Question | Default until answered |
|---|---|---|
| U1 | Order of siblings: `object_strid` or `object_id`? (They agree in most places but not for ids 25 and 26 under node 111, where the strid order puts Management before Purchasing; and the top-level modules would differ.) | Natural order of `object_strid`, then `object_id` |
| U2 | Does the old app hide children under a hidden parent, and remove empty folders? | Yes to both (3.2 and 3.3) |
| U3 | What is `object_display` for (tab title, page header)? | Returned cleaned as `title`; the front end may ignore it |
| U4 | What does `object_shortcut` do (a quick-open code)? | Returned as `shortcut`; the front end may use it for search |
| U5 | Orphans: drop or promote to the top level? | Drop (and lint) |
| U6 | How should a menu entry that points to a `Form.*` screen open (for example "Pending Sales Order")? | `supported: false` |
| U7 | Icons: the old images are not available to the new app | The front end maps `iconKey` to its own icons; unknown keys get a default icon |
| U8 | Is the menu really per role only (no per-user rows)? | Yes, the table has no user column |

## Done when

- `GET /v1/menu/tree` returns the specified tree for the General user and for a narrow-role user on staging.
- All unit tests above pass and all existing tests and golden comparisons are unchanged (`GET /v1/menu` byte-identical).
- The linter reports the new checks; the grants script includes the new table.
- `docs/05` lists the endpoint and the response shape.