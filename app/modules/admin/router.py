from typing import Any
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user
from app.modules.meta.service import clear_meta_cache, MetaService
from app.modules.navigation.repository import NavigationRepository, clear_navigation_cache
from app.shared.catalog import clear_catalog_cache

router = APIRouter(prefix="/admin", tags=["admin"])
meta_service = MetaService()
navigation_repo = NavigationRepository()

def lint_control_objects(db: Session) -> list[dict[str, Any]]:
    reports = []
    try:
        rows = navigation_repo.get_control_objects(db)
    except Exception:
        return reports

    nodes_by_id = {r.get("object_id"): r for r in rows if r.get("object_id") is not None}
    all_ids = set(nodes_by_id.keys())
    
    children_map = {}
    for r in rows:
        obj_id = r.get("object_id")
        parent_id = r.get("object_parent", 0)
        if parent_id != 0 and parent_id not in all_ids:
            reports.append({
                "level": "warning",
                "message": f"Control object id={obj_id} has non-existent parent_id={parent_id}"
            })
        if parent_id not in children_map:
            children_map[parent_id] = []
        children_map[parent_id].append(r)

    def check_cycles_depth(node_id: int, depth: int, visited: set):
        if depth > 6:
            reports.append({
                "level": "error",
                "message": f"Control object tree exceeds maximum depth of 6 at id={node_id}"
            })
            return
        if node_id in visited:
            reports.append({
                "level": "error",
                "message": f"Cycle detected in control object tree at id={node_id}"
            })
            return
        visited.add(node_id)
        for ch in children_map.get(node_id, []):
            check_cycles_depth(ch.get("object_id"), depth + 1, visited.copy())

    for top in children_map.get(0, []):
        check_cycles_depth(top.get("object_id"), 1, set())

    commands = {r.get("object_command").strip() for r in rows if r.get("object_command") and r.get("object_command").strip()}
    resolved = meta_service.resolve_screens(db, commands)

    valid_roles = {"all", "none", "general", "accounting", "purchasing", "inventory", "report", "implementation", "accounting manager", "admin", "acc_mgr"}
    try:
        level_rows = db.execute(text("SELECT DISTINCT level_name FROM [System].[User.Level]")).scalars().all()
        for lr in level_rows:
            if lr:
                valid_roles.add(str(lr).strip().lower())
    except Exception:
        pass

    for p_id, siblings in children_map.items():
        seen_strids = set()
        for sib in siblings:
            s_strid = (sib.get("object_strid") or "").strip()
            if s_strid:
                if s_strid in seen_strids:
                    reports.append({
                        "level": "warning",
                        "message": f"Control object id={sib.get('object_id')}: duplicate object_strid '{s_strid}' among siblings under parent {p_id}"
                    })
                else:
                    seen_strids.add(s_strid)

    for r in rows:
        obj_id = r.get("object_id")
        cmd = (r.get("object_command") or "").strip()
        caption = (r.get("object_caption") or "").strip()

        if cmd:
            ref = resolved.get(cmd)
            if not ref:
                reports.append({
                    "level": "warning",
                    "message": f"Control object id={obj_id}: command '{cmd}' not found in Form.Headers"
                })
            else:
                stype = (ref.get("hdr_type") or "").lower()
                vis = (r.get("object_visible") or "").strip()
                if stype not in {"browser"} and vis.lower() != "none":
                    reports.append({
                        "level": "info",
                        "message": f"Control object id={obj_id}: command '{cmd}' has unsupported type '{stype}' but is visible"
                    })

        vis_raw = (r.get("object_visible") or "").strip()
        if vis_raw and vis_raw.lower() not in {"all", "none"}:
            for role_name in vis_raw.split(","):
                r_trim = role_name.strip()
                if r_trim and r_trim.lower() not in valid_roles:
                    reports.append({
                        "level": "warning",
                        "message": f"Control object id={obj_id}: role name '{r_trim}' in object_visible is not recognized"
                    })

        is_folder = not cmd and caption != "-"
        if is_folder and not children_map.get(obj_id):
            reports.append({
                "level": "info",
                "message": f"Control object id={obj_id}: folder '{caption}' has no children at all"
            })

    return reports

@router.get("/lint")
def lint_config(hdrId: int | None = None, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    reports = lint_control_objects(db)
    return {"reports": reports}

@router.post("/cache/refresh")
def refresh_cache(user: dict = Depends(get_current_user)):
    clear_catalog_cache()
    clear_meta_cache()
    clear_navigation_cache()
    return {"ok": True, "message": "Cache cleared"}
