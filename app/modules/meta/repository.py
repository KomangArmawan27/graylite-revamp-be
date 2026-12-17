import hashlib
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.cache import TTLCache
from app.core.config import settings
from app.core.timing import timed_query
from app.shared.params import strip_trailing_order_by

_browser_cols_cache: TTLCache[list[dict[str, Any]]] = TTLCache(
    "meta.browser_columns", lambda: settings.CONFIG_CACHE_TTL_SEC, maxsize=512
)
_form_details_cache: TTLCache[list[dict[str, Any]]] = TTLCache(
    "meta.form_details", lambda: settings.CONFIG_CACHE_TTL_SEC, maxsize=512
)
_grid_cols_cache: TTLCache[list[dict[str, Any]]] = TTLCache(
    "meta.grid_columns", lambda: settings.CONFIG_CACHE_TTL_SEC, maxsize=512
)
_variables_cache: TTLCache[list[dict[str, Any]]] = TTLCache(
    "meta.variables", lambda: settings.CONFIG_CACHE_TTL_SEC, maxsize=512
)
_commands_cache: TTLCache[list[dict[str, Any]]] = TTLCache(
    "meta.commands", lambda: settings.CONFIG_CACHE_TTL_SEC, maxsize=512
)
_inferred_cols_cache: TTLCache[list[dict[str, Any]]] = TTLCache(
    "meta.inferred_columns", 600.0, maxsize=256
)


def clear_meta_repo_caches() -> None:
    _browser_cols_cache.clear()
    _form_details_cache.clear()
    _grid_cols_cache.clear()
    _variables_cache.clear()
    _commands_cache.clear()
    _inferred_cols_cache.clear()


class MetaRepository:
    def get_header_by_code(self, db: Session, code: str) -> dict[str, Any] | None:
        sql = "SELECT * FROM [System].[Form.Headers] WHERE hdr_code = :code"
        with timed_query("meta.header_by_code", code, sql):
            res = db.execute(text(sql), {"code": code}).mappings().first()
        return dict(res) if res else None

    def get_screen_by_id(self, db: Session, hdr_id: int) -> dict[str, Any] | None:
        sql = """
        SELECT h.hdr_id, LTRIM(RTRIM(h.hdr_code)) AS hdr_code, LTRIM(RTRIM(h.hdr_cap)) AS hdr_cap,
               h.hdr_type, h.hdr_level, h.dtl_code, h.hdr_basetable, h.hdr_expr, h.doc_header
        FROM [System].[Form.Headers] h
        WHERE h.hdr_id = :hdr_id
        """
        with timed_query("meta.screen_by_id", hdr_id, sql):
            res = db.execute(text(sql), {"hdr_id": hdr_id}).mappings().first()
        return dict(res) if res else None

    def list_screens(self, db: Session) -> list[dict[str, Any]]:
        sql = """
        SELECT h.hdr_id, LTRIM(RTRIM(h.hdr_code)) AS hdr_code, LTRIM(RTRIM(h.hdr_cap)) AS hdr_cap,
               h.hdr_type, h.hdr_level,
               CASE WHEN LEN(LTRIM(RTRIM(ISNULL(h.hdr_expr, '')))) > 0 THEN 1 ELSE 0 END AS has_expr,
               d.hdr_id AS detail_hdr_id,
               h.dtl_code, h.doc_header
        FROM [System].[Form.Headers] h
        LEFT JOIN [System].[Form.Headers] d
               ON LTRIM(RTRIM(d.hdr_code)) = LTRIM(RTRIM(h.dtl_code))
        """
        with timed_query("meta.list_screens", "all", sql) as qm:
            rows = db.execute(text(sql)).mappings().all()
            qm["rows"] = len(rows)
        return [dict(r) for r in rows]

    def get_browser_columns(self, db: Session, hdr_id: int) -> list[dict[str, Any]]:
        def _load() -> list[dict[str, Any]]:
            sql = "SELECT * FROM [System].[Form.Browsers] WHERE hdr_id = :hdr_id ORDER BY col_order"
            with timed_query("meta.browser_columns", hdr_id, sql) as qm:
                rows = db.execute(text(sql), {"hdr_id": hdr_id}).mappings().all()
                qm["rows"] = len(rows)
            return [dict(r) for r in rows]

        return _browser_cols_cache.get_or_load(hdr_id, _load)

    def get_form_details(self, db: Session, hdr_id: int) -> list[dict[str, Any]]:
        def _load() -> list[dict[str, Any]]:
            sql = "SELECT * FROM [System].[Form.Details] WHERE hdr_id = :hdr_id ORDER BY col_order"
            with timed_query("meta.form_details", hdr_id, sql) as qm:
                rows = db.execute(text(sql), {"hdr_id": hdr_id}).mappings().all()
                qm["rows"] = len(rows)
            return [dict(r) for r in rows]

        return _form_details_cache.get_or_load(hdr_id, _load)

    def get_grid_columns(self, db: Session, hdr_id: int) -> list[dict[str, Any]]:
        def _load() -> list[dict[str, Any]]:
            sql = "SELECT * FROM [System].[Form.Grids] WHERE hdr_id = :hdr_id ORDER BY col_order"
            with timed_query("meta.grid_columns", hdr_id, sql) as qm:
                rows = db.execute(text(sql), {"hdr_id": hdr_id}).mappings().all()
                qm["rows"] = len(rows)
            return [dict(r) for r in rows]

        return _grid_cols_cache.get_or_load(hdr_id, _load)

    def get_variables(self, db: Session, hdr_id: int) -> list[dict[str, Any]]:
        def _load() -> list[dict[str, Any]]:
            sql = "SELECT * FROM [System].[Form.Variables] WHERE hdr_id = :hdr_id ORDER BY var_order"
            with timed_query("meta.variables", hdr_id, sql) as qm:
                rows = db.execute(text(sql), {"hdr_id": hdr_id}).mappings().all()
                qm["rows"] = len(rows)
            return [dict(r) for r in rows]

        return _variables_cache.get_or_load(hdr_id, _load)

    def get_commands(self, db: Session, hdr_id: int) -> list[dict[str, Any]]:
        def _load() -> list[dict[str, Any]]:
            sql = "SELECT * FROM [System].[Form.Commands] WHERE hdr_id = :hdr_id ORDER BY cmd_order"
            with timed_query("meta.commands", hdr_id, sql) as qm:
                rows = db.execute(text(sql), {"hdr_id": hdr_id}).mappings().all()
                qm["rows"] = len(rows)
            return [dict(r) for r in rows]

        return _commands_cache.get_or_load(hdr_id, _load)

    def infer_columns_from_query(self, db: Session, expr: str) -> list[dict[str, Any]]:
        inner = strip_trailing_order_by(expr)
        expr_key = hashlib.sha1(inner.encode("utf-8")).hexdigest()

        def _load() -> list[dict[str, Any]]:
            sql = f"SELECT TOP 0 * FROM ({inner}) x"
            try:
                with timed_query("meta.infer_columns", expr_key[:8], sql):
                    cursor = db.connection().exec_driver_sql(sql)
                    keys = cursor.keys()
                cols = []
                for idx, k in enumerate(keys):
                    cols.append({
                        "col_id": idx + 1,
                        "col_order": idx + 1,
                        "col_name": k,
                        "col_cap": k.replace("_", " ").title(),
                        "col_type": "text",
                        "col_scale": 0,
                        "col_width": 100,
                        "col_hide": False,
                        "col_key": 1 if idx == 0 else 0,
                        "col_readonly": True,
                    })
                return cols
            except Exception:  # noqa: BLE001
                return []

        return _inferred_cols_cache.get_or_load(expr_key, _load)
