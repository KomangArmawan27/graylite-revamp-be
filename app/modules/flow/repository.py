import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import (
    Conflict,
    FlowNotSupported,
    NotFound,
    RuleViolation,
    StaleState,
    clean_raiserror_message,
)
from app.shared.catalog import get_table_catalog

_flow_states_cache: dict[int, tuple[float, list[dict[str, Any]]]] = {}


def clear_flow_states_cache():
    _flow_states_cache.clear()


class FlowRepository:
    def get_flow_states(self, db: Session, doctype_id: int) -> list[dict[str, Any]]:
        now = time.time()
        if doctype_id in _flow_states_cache:
            cached_time, states = _flow_states_cache[doctype_id]
            if now - cached_time < settings.CONFIG_CACHE_TTL_SEC:
                return states

        sql = """
        SELECT state_id, doctype_id, docflow_seq, flow_state, proc_notify, state_visible, state_readwrite, state_idx
        FROM [System].[Flow.State]
        WHERE doctype_id = :doctype_id
        ORDER BY state_idx
        """
        try:
            rows = db.execute(text(sql), {"doctype_id": doctype_id}).mappings().all()
            states = [dict(r) for r in rows]
            _flow_states_cache[doctype_id] = (now, states)
            return states
        except Exception:
            return []

    def get_flow_history(self, db: Session, doctype_id: int, doc_id: Any) -> list[dict[str, Any]]:
        sql = """
        SELECT TOP 20 flow_id, doctype_id, doc_id, docflow_prev, docflow_next, doc_no, gl_no, flow_processed, update_success, update_log, flow_result, update_time, update_user, update_ws, user_id
        FROM [System].[Flow.History]
        WHERE doctype_id = :doctype_id AND doc_id = :doc_id
        ORDER BY flow_id DESC
        """
        try:
            rows = db.execute(text(sql), {"doctype_id": doctype_id, "doc_id": doc_id}).mappings().all()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_document_flow_record(self, db: Session, base_table: str, pk_field: str, record_id: Any) -> dict[str, Any]:
        catalog = get_table_catalog(db, base_table)
        col_names = {c["name"].lower() for c in catalog}
        if "doctype_id" not in col_names or "docflow_seq" not in col_names:
            raise FlowNotSupported("Flow not supported for this document type (missing doctype_id or docflow_seq)")

        if not base_table.lower().startswith("select"):
            query = f"SELECT doctype_id, docflow_seq FROM {base_table} WHERE [{pk_field}] = :id"
        else:
            query = f"SELECT doctype_id, docflow_seq FROM ({base_table}) x WHERE x.[{pk_field}] = :id"

        row = db.execute(text(query), {"id": record_id}).mappings().first()
        if not row:
            raise NotFound("Record not found")
        return dict(row)

    def execute_transition(
        self,
        db: Session,
        base_table: str,
        pk_field: str,
        record_id: Any,
        from_seq: int,
        to_seq: int,
        user_id: int,
        update_user: str,
        update_ws: str,
    ) -> dict[str, Any]:
        lock_sql = f"SELECT doctype_id, docflow_seq FROM {base_table} WITH (UPDLOCK, ROWLOCK) WHERE [{pk_field}] = :id"
        doc_row = db.execute(text(lock_sql), {"id": record_id}).mappings().first()
        if not doc_row:
            raise NotFound("Record not found")

        doctype_id = doc_row["doctype_id"]
        current_seq = doc_row["docflow_seq"]

        if current_seq != from_seq:
            raise StaleState("Document state has changed (stale state)")

        lock_res = db.execute(
            text("EXEC sp_getapplock @Resource = 'Flow.History.Insert', @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 5000")
        ).scalar()
        if lock_res is not None and int(lock_res) < 0:
            raise Conflict("Could not acquire lock for flow transition, please try again")

        db.execute(text("EXEC System.[Utility.ResetID] 'System.[Flow.History]'"))

        insert_sql = """
        DECLARE @o TABLE (flow_id INT);
        INSERT INTO System.[Flow.History] (doctype_id, doc_id, docflow_prev, docflow_next, user_id, update_user, update_ws)
        OUTPUT INSERTED.flow_id INTO @o
        VALUES (:doctype_id, :doc_id, :docflow_prev, :docflow_next, :user_id, :update_user, :update_ws);
        SELECT flow_id FROM @o;
        """
        flow_id = db.execute(
            text(insert_sql),
            {
                "doctype_id": doctype_id,
                "doc_id": record_id,
                "docflow_prev": from_seq,
                "docflow_next": to_seq,
                "user_id": user_id,
                "update_user": update_user,
                "update_ws": update_ws,
            },
        ).scalar()

        if not flow_id:
            raise RuleViolation("Failed to insert history record")

        read_back_sql = """
        SELECT flow_processed, update_success, update_log, flow_result, doc_no
        FROM System.[Flow.History]
        WHERE flow_id = :flow_id
        """
        history_row = db.execute(text(read_back_sql), {"flow_id": flow_id}).mappings().first()
        if not history_row:
            raise RuleViolation("Transition history record could not be read back")

        flow_processed = history_row["flow_processed"]
        update_success = history_row["update_success"]
        update_log = history_row["update_log"]
        doc_no = history_row["doc_no"] or ""

        if update_success is not None and int(update_success) == 0:
            msg = clean_raiserror_message(str(update_log or "Rule violation"))
            raise RuleViolation(msg)

        is_pending = flow_processed is not None and int(flow_processed) == 0

        return {
            "flow_id": flow_id,
            "doctype_id": doctype_id,
            "doc_no": doc_no,
            "is_pending": is_pending,
        }
