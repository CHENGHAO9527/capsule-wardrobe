"""自建套装路由。"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException

from .. import db, outfits, sets
from ..models import SetEvalIn, SetIn, SetUseIn

router = APIRouter()


@router.get("/api/sets")
def api_sets(temp: Optional[float] = None, occasion: Optional[str] = None):
    """我搭的套装。给了 temp 就顺带标出「这个温度下哪些能直接穿」。"""
    conn = db.get_conn()
    try:
        return {
            "sets": sets.all_with_state(conn, temp, occasion),
            "count": conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0],
        }
    finally:
        conn.close()


@router.post("/api/sets/evaluate")
def api_sets_evaluate(payload: SetEvalIn):
    """搭的过程中实时问一句「这样挑能穿吗」。不落库，纯预演。"""
    conn = db.get_conn()
    try:
        items, missing = sets.pick_items(conn, payload.item_ids)
        ev = dict(sets.evaluate(items, payload.occasion))
        ev["items"] = [outfits.public_item(it) for it in items]
        ev["count"] = len(items)
        ev["missing_ids"] = missing
        return ev
    finally:
        conn.close()


@router.post("/api/sets")
def api_sets_create(payload: SetIn):
    """存一套。存下来的必须是能穿的。"""
    conn = db.get_conn()
    try:
        try:
            row = sets.save_set(
                conn, payload.name, payload.item_ids,
                payload.occasion, payload.note,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
        return row
    finally:
        conn.close()


@router.patch("/api/sets/{set_id}")
def api_sets_update(set_id: int, payload: SetIn):
    """只改请求里真的出现过的字段。"""
    sent = payload.model_fields_set
    conn = db.get_conn()
    try:
        try:
            row = sets.save_set(
                conn,
                name=payload.name if "name" in sent else None,
                item_ids=payload.item_ids if "item_ids" in sent else None,
                occasion=payload.occasion if "occasion" in sent else sets.UNSET,
                note=payload.note if "note" in sent else sets.UNSET,
                set_id=set_id,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
        return row
    finally:
        conn.close()


@router.delete("/api/sets/{set_id}")
def api_sets_delete(set_id: int):
    conn = db.get_conn()
    try:
        res = sets.delete_set(conn, set_id)
        if not res.get("ok"):
            raise HTTPException(404, "这套不存在")
        return res
    finally:
        conn.close()


@router.post("/api/sets/{set_id}/use")
def api_sets_use(set_id: int, payload: SetUseIn):
    """今天穿这套（自己搭的）。"""
    conn = db.get_conn()
    try:
        row = sets.get_set(conn, set_id)
        if not row:
            raise HTTPException(404, "这套不存在")
        items = row["items"]
        if not items:
            raise HTTPException(400, "这套里没有单品")
        if not sets.can_wear(items, payload.temp, payload.occasion):
            raise HTTPException(
                400, f"{payload.temp:g}℃ 下穿不了这套 —— 里面的单品属性改过了？")
        oid = outfits.save_outfits(
            conn,
            [{"items": [outfits.public_item(it) for it in items], "score": None}],
            payload.temp, payload.occasion,
        )[0]
        outfits.apply_feedback(conn, oid, "auto_worn")
        sets.mark_used(conn, set_id)
        conn.commit()
        return {"ok": True, "outfit_id": oid, "set_id": set_id,
                "items": len(items), "name": row.get("name")}
    finally:
        conn.close()
