import logging
import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError

logger = logging.getLogger("erp-api")

_control_objects_cache: tuple[float, list[dict[str, Any]]] = (0.0, [])

def clear_navigation_cache():
    global _control_objects_cache
    _control_objects_cache = (0.0, [])

class NavigationRepository:
    def get_control_objects(self, db: Session) -> list[dict[str, Any]]:
        global _control_objects_cache
        now = time.time()
        cached_time, rows = _control_objects_cache
        if rows and (now - cached_time < settings.CONFIG_CACHE_TTL_SEC):
            return rows

        sql = """
        SELECT object_id, object_parent, object_caption, object_command,
               object_display, object_visible, object_strid, object_icon, object_shortcut
        FROM [System].[Control.Objects]
        """
        try:
            res = db.execute(text(sql)).mappings().all()
            rows = [dict(r) for r in res]
            _control_objects_cache = (now, rows)
            return rows
        except Exception as e:  # noqa: BLE001
            logger.error(f"Failed to read [System].[Control.Objects]: {e}")
            raise AppError(status_code=500, code="config_error", message="Failed to read control objects table")
