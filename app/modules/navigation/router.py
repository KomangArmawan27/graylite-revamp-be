import hashlib
import json

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user
from app.modules.navigation.schemas import MenuTreeResponse
from app.modules.navigation.service import NavigationService, compute_roles_hash

router = APIRouter(prefix="/menu", tags=["navigation"])
navigation_service = NavigationService()

@router.get("/tree", response_model=MenuTreeResponse)
def get_menu_tree(response: Response, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):  # noqa: B008
    user_roles = user.get("roles", [])
    data = navigation_service.get_menu_tree(db, user_roles)

    roles_hash = compute_roles_hash(user_roles)
    body_json = json.dumps(data, sort_keys=True)
    body_hash = hashlib.sha1(body_json.encode("utf-8")).hexdigest()[:8]
    etag = f'W/"tree-{body_hash}-{roles_hash}"'

    response.headers["Cache-Control"] = "private, max-age=0, must-revalidate"
    response.headers["Vary"] = "Authorization"
    response.headers["ETag"] = etag

    return data
