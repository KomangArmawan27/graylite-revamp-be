import hashlib
import json
import re
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.cache import InFlight, Replay, idempotency_store
from app.core.db import get_db, get_db_write
from app.core.deps import get_current_user
from app.core.errors import AppError
from app.modules.flow.schemas import FlowResponse, TransitionRequest
from app.modules.flow.service import FlowService

router = APIRouter(prefix="/forms", tags=["flow"])
flow_service = FlowService()


@router.get("/{hdrId}/records/{recordId}/flow", response_model=FlowResponse)
def get_document_flow(
    hdrId: int,
    recordId: Any,
    db: Session = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
):
    return flow_service.get_flow_detail(db, hdrId, recordId, user)


@router.post("/{hdrId}/records/{recordId}/flow/transitions")
def post_document_transition(
    hdrId: int,
    recordId: Any,
    payload: TransitionRequest,
    request: Request,
    db: Session = Depends(get_db_write),
    user: dict[str, Any] = Depends(get_current_user),
):
    idempotency_key = request.headers.get("Idempotency-Key")
    body_hash = ""
    user_id = user.get("id", 1)
    route_path = request.url.path

    if idempotency_key:
        if not re.match(r"^[A-Za-z0-9_-]{8,64}$", idempotency_key):
            raise AppError(status_code=400, code="bad_request", message="Invalid idempotency key format")
        body_bytes = json.dumps(payload.model_dump(), sort_keys=True, default=str).encode("utf-8")
        body_hash = hashlib.sha256(body_bytes).hexdigest()

        res = idempotency_store.begin(idempotency_key, user_id, route_path, body_hash)
        if isinstance(res, Replay):
            headers = {**res.headers, "Idempotent-Replay": "true", "X-Request-Id": getattr(request.state, "request_id", "unknown")}
            return Response(content=res.body, status_code=res.status, media_type="application/json", headers=headers)
        elif res == "conflict_body":
            raise AppError(status_code=409, code="key_reused", message="Idempotency key reused with different request body", details=[{"code": "key_reused"}])
        elif isinstance(res, InFlight):
            raise AppError(status_code=409, code="in_progress", message="Request with this idempotency key is already in progress", details=[{"code": "in_progress"}])

    resp_data = flow_service.execute_transition_flow(
        db, hdrId, recordId, payload.from_seq, payload.to_seq, user, request
    )

    status_code = 202 if isinstance(resp_data, dict) and resp_data.get("status") == "pending" else 200

    if idempotency_key:
        resp_body = json.dumps(resp_data, default=str).encode("utf-8")
        idempotency_store.finish(idempotency_key, user_id, route_path, body_hash, status_code, resp_body, {"Content-Type": "application/json"})

    if status_code == 202:
        return Response(content=json.dumps(resp_data, default=str), status_code=202, media_type="application/json")

    return resp_data
