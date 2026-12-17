from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.cache import TTLCache
from app.core.timing import timed_query

_catalog_cache: TTLCache[list[dict[str, Any]]] = TTLCache("catalog", 600.0, maxsize=512)


def get_table_catalog(db: Session, table_name: str) -> list[dict[str, Any]]:
    def _load() -> list[dict[str, Any]]:
        sql = """
        SELECT c.name,
               t.name AS type_name,
               c.max_length, c.precision, c.scale,
               c.is_nullable, c.is_identity, c.is_computed,
               OBJECT_DEFINITION(c.default_object_id) AS default_definition
        FROM sys.columns c
        JOIN sys.types t ON t.user_type_id = c.user_type_id
        WHERE c.object_id = OBJECT_ID(:table_name);
        """
        try:
            with timed_query("catalog", table_name, sql) as qm:
                result = db.execute(text(sql), {"table_name": table_name})
                columns = [
                    {
                        "name": row[0],
                        "type_name": row[1],
                        "max_length": row[2],
                        "precision": row[3],
                        "scale": row[4],
                        "is_nullable": bool(row[5]),
                        "is_identity": bool(row[6]),
                        "is_computed": bool(row[7]),
                        "default_definition": row[8],
                    }
                    for row in result
                ]
                qm["rows"] = len(columns)
            return columns
        except Exception:  # noqa: BLE001
            return []

    return _catalog_cache.get_or_load(table_name, _load)


def clear_catalog_cache():
    _catalog_cache.clear()
