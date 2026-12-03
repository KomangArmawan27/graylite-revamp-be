from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, Forbidden, NotImplementedYet, RoleNotAllowed, WritesDisabled
from app.modules.flow.repository import FlowRepository
from app.modules.flow.schemas import (
    CurrentState,
    FlowResponse,
    HistoryItem,
    StateItem,
    clean_update_user,
    parse_flow_state,
)
from app.modules.form.router import get_form_record
from app.modules.meta.service import MetaService
from app.shared.roles import allowed

meta_service = MetaService()
flow_repo = FlowRepository()


def allowed_transitions(doctype_id: int, from_seq: int, user_roles: list[str]) -> list[int]:
    # F1 unknown: return empty list until allowed transitions table (e.g. Flow.Security) is known
    return []


class FlowService:
    def effective_edit_allowed(
        self, doctype_id: int, seq: int, user_roles: list[str], states: list[dict[str, Any]]
    ) -> tuple[bool, bool]:
        # D11: Decision on edit lock rule. Default B: seq == EDIT_LOCK_VALUE (0)
        # If D11 = A: use state_readwrite of current state.
        d11_mode = getattr(settings, "D11_MODE", "B").upper()

        can_edit = (seq == settings.EDIT_LOCK_VALUE)

        state_allows_edit = True
        matching_state = next((s for s in states if s.get("docflow_seq") == seq), None)
        if matching_state:
            readwrite = matching_state.get("state_readwrite")
            if readwrite is not None:
                rw_str = str(readwrite).strip()
                if rw_str.lower() in ("none", "false", "0"):
                    state_allows_edit = False
                elif rw_str.lower() in ("all", "true", "1"):
                    state_allows_edit = True
                else:
                    state_allows_edit = allowed(rw_str, user_roles)

        if d11_mode == "A":
            can_edit = state_allows_edit

        return can_edit, state_allows_edit

    def get_flow_detail(
        self, db: Session, hdr_id: int, record_id: Any, user: dict[str, Any]
    ) -> FlowResponse:
        user_roles = user.get("roles", [])
        meta = meta_service.get_form_meta(db, hdr_id, user_roles, user=user)
        header = meta_service.get_screen(db, hdr_id)

        # Check form visible roles
        doc_header = header.get("doc_header")
        if doc_header and not allowed(doc_header, user_roles):
            raise Forbidden("Access denied (form visible roles)")

        base_table = header.get("hdr_basetable") or header.get("hdr_expr")
        if not base_table:
            raise AppError(status_code=404, code="not_found", message="Base table not defined")

        pk_field = meta.get("idField", "id")
        doc_info = flow_repo.get_document_flow_record(db, base_table, pk_field, record_id)
        doctype_id = doc_info["doctype_id"]
        current_seq = doc_info["docflow_seq"]

        states_data = flow_repo.get_flow_states(db, doctype_id)

        # Filter states by state_visible, plus current state always included
        filtered_states: list[StateItem] = []
        current_state_item = None

        for st in states_data:
            seq = st.get("docflow_seq", 0)
            vis = st.get("state_visible")
            is_current = (seq == current_seq)

            vis_allowed = True
            if vis is not None and str(vis).strip():
                vis_allowed = allowed(str(vis), user_roles)

            label, color = parse_flow_state(st.get("flow_state"))
            idx = st.get("state_idx", 0)

            state_item = StateItem(seq=seq, label=label, color=color, idx=idx)

            if is_current:
                current_state_item = state_item

            if (vis_allowed or is_current) and not any(s.seq == seq for s in filtered_states):
                filtered_states.append(state_item)

        # Sort filtered states by state_idx
        filtered_states.sort(key=lambda x: x.idx)

        if not current_state_item:
            # Fallback current state if not found in Flow.State table
            current_state_item = StateItem(seq=current_seq, label=f"State {current_seq}", color=None, idx=0)

        can_edit, state_allows_edit = self.effective_edit_allowed(doctype_id, current_seq, user_roles, states_data)

        current_res = CurrentState(
            seq=current_state_item.seq,
            label=current_state_item.label,
            color=current_state_item.color,
            can_edit=can_edit,
            state_allows_edit=state_allows_edit,
        )

        history_rows = flow_repo.get_flow_history(db, doctype_id, record_id)
        history_items = []
        for h in history_rows:
            raw_user = h.get("update_user")
            clean_user = clean_update_user(raw_user) or "System"
            update_success = h.get("update_success")
            ok_val = update_success is None or int(update_success) == 1
            update_log = h.get("update_log")
            msg = None if ok_val else str(update_log or "").strip()

            history_items.append(
                HistoryItem(
                    flow_id=h.get("flow_id", 0),
                    from_seq=h.get("docflow_prev", 0),
                    to_seq=h.get("docflow_next", 0),
                    at=str(h.get("update_time") or ""),
                    user=clean_user,
                    ok=ok_val,
                    message=msg or None,
                    doc_no=str(h.get("doc_no") or ""),
                )
            )

        return FlowResponse(
            doctype_id=doctype_id,
            doc_id=record_id,
            current=current_res,
            states=filtered_states,
            transitions_known=False,
            transitions=[],
            history=history_items,
        )

    def execute_transition_flow(
        self,
        db: Session,
        hdr_id: int,
        record_id: Any,
        from_seq: int,
        to_seq: int,
        user: dict[str, Any],
        request: Request,
    ) -> Any:
        if not settings.ENABLE_WRITES:
            raise WritesDisabled("Writes are disabled")

        if not getattr(settings, "ENABLE_FLOW_TRANSITIONS", False):
            raise NotImplementedYet("Transitions are disabled (501)")

        user_roles = user.get("roles", [])
        meta = meta_service.get_form_meta(db, hdr_id, user_roles, user=user)
        header = meta_service.get_screen(db, hdr_id)

        doc_header = header.get("doc_header")
        if doc_header and not allowed(doc_header, user_roles):
            raise RoleNotAllowed("Role not allowed for this form")

        # Check allowed transitions (F1)
        allowed_list = allowed_transitions(meta.get("doctypeId", 0), from_seq, user_roles)
        # If transitionsKnown is false / not configured, F1 defaults to 501 or transition not allowed
        if not getattr(settings, "TRANSITIONS_KNOWN", False):
            raise NotImplementedYet("Transitions are disabled")

        if to_seq not in allowed_list:
            raise AppError(status_code=403, code="transition_not_allowed", message="Transition not allowed")

        base_table = header.get("hdr_basetable") or header.get("hdr_expr")
        if not base_table:
            raise AppError(status_code=404, code="not_found", message="Base table not defined")

        pk_field = meta.get("idField", "id")

        # Prepare update_user and update_ws
        user_name = user.get("login") or user.get("name") or "System"
        roles_joined = ",".join(user_roles)
        update_user = f"{user_name}  :: {roles_joined}"  # two spaces before ::

        client_host = request.client.host if request.client else "127.0.0.1"
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded and settings.TRUSTED_PROXY:
            update_ws = forwarded.split(",")[0].strip()
        else:
            update_ws = client_host

        user_id = user.get("id", 1)

        res = flow_repo.execute_transition(
            db, base_table, pk_field, record_id, from_seq, to_seq, user_id, update_user, update_ws
        )

        db.commit()

        if res["is_pending"]:
            return {"flowId": res["flow_id"], "status": "pending"}

        flow_resp = self.get_flow_detail(db, hdr_id, record_id, user)
        record_resp = get_form_record(hdr_id, record_id, db, user)

        return {
            "flowId": res["flow_id"],
            "from": from_seq,
            "to": to_seq,
            "docNo": res["doc_no"],
            "flow": flow_resp.model_dump(by_alias=True),
            "record": record_resp,
        }
