"""单品 CRUD、衣橱体检与买前模拟路由。"""

from __future__ import annotations

import json
from datetime import date
from typing import Optional

from fastapi import APIRouter, Body, HTTPException

from .. import db, dupes, feel, outfits, prefs
from ..catalog import STATUSES
from ..engine import graph, prebuy
from ..models import ItemIn, PrebuyIn, StatusBatchIn, insert_item, update_item

router = APIRouter()


@router.get("/api/items")
def api_items(stage: Optional[str] = None, slot: Optional[str] = None):
    sql = "SELECT * FROM items WHERE 1=1"
    params: list = []
    if stage:
        sql += " AND stage = ?"
        params.append(stage)
    if slot:
        sql += " AND slot = ?"
        params.append(slot)
    sql += " ORDER BY slot, id"
    conn = db.get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


@router.post("/api/items")
def api_create_item(payload: ItemIn):
    conn = db.get_conn()
    try:
        new_id = insert_item(conn, payload.model_dump())
        conn.commit()
        row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


@router.post("/api/items/bulk")
def api_create_items_bulk(payload: list[ItemIn] = Body(...)):
    """批量入库 —— 录入页的「全部入库」走这里。

    逐条插入，单条出错不影响其余：返回 {created: [...], failed: [{index, error}]}。
    不做整体事务回滚，因为用户此时已经排好队，回滚掉全部比丢一条更糟。
    """
    created, failed = [], []
    conn = db.get_conn()
    try:
        for i, item in enumerate(payload):
            try:
                with conn:
                    new_id = insert_item(conn, item.model_dump())
                created.append(new_id)
            except Exception as exc:
                failed.append({"index": i, "name": item.name, "error": str(exc)})
    finally:
        conn.close()
    return {"created": created, "failed": failed, "count": len(created)}


@router.patch("/api/items/{item_id}")
def api_patch_item(item_id: int, payload: dict = Body(...)):
    conn = db.get_conn()
    try:
        if not conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone():
            raise HTTPException(404, "单品不存在")
        update_item(conn, item_id, payload)
        conn.commit()
        return dict(conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone())
    finally:
        conn.close()


@router.post("/api/items/status")
def api_batch_status(payload: StatusBatchIn):
    """批量修改在库单品状态（如换季放入衣橱 stored / 取出 in_wardrobe）。"""
    if payload.status not in STATUSES:
        raise HTTPException(400, "无效的状态")
    ids = list(dict.fromkeys(int(x) for x in payload.item_ids if int(x) > 0))
    if not ids:
        return {"ok": True, "count": 0, "status": payload.status}
    conn = db.get_conn()
    try:
        ph = ",".join("?" * len(ids))
        with conn:
            cur = conn.execute(
                f"UPDATE items SET status = ?, updated_at = datetime('now','localtime') "
                f"WHERE stage = 'owned' AND id IN ({ph})",
                [payload.status, *ids],
            )
        return {"ok": True, "count": cur.rowcount, "status": payload.status}
    finally:
        conn.close()


@router.delete("/api/items/{item_id}")
def api_delete_item(item_id: int):
    """删单品。

    **不要退回到裸的 `DELETE FROM items`** —— outfit_items.item_id 在老库上没有
    ON DELETE 子句，配上 PRAGMA foreign_keys=ON 会撞外键，于是前端"点了没反应"。
    真正的清理逻辑在 db.delete_item()，测试脚本调的是同一个函数。
    """
    conn = db.get_conn()
    try:
        r = db.delete_item(conn, item_id)
    finally:
        conn.close()
    if not r.get("ok"):
        raise HTTPException(404, "单品不存在")
    return r


@router.post("/api/items/{item_id}/promote")
def api_promote(item_id: int):
    """候选件 → 在库件。买下之后调这个。"""
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404, "单品不存在")
        conn.execute(
            "UPDATE items SET stage='owned', decision='bought', "
            "decided_at=?, status='in_wardrobe', "
            "updated_at=datetime('now','localtime') WHERE id = ?",
            (date.today().isoformat(), item_id),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.post("/api/items/{item_id}/reject")
def api_reject(item_id: int):
    conn = db.get_conn()
    try:
        conn.execute(
            "UPDATE items SET decision='rejected', decided_at=?, "
            "updated_at=datetime('now','localtime') WHERE id = ?",
            (date.today().isoformat(), item_id),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.post("/api/items/{item_id}/wear")
def api_wear(item_id: int, day: Optional[str] = None):
    day = day or date.today().isoformat()
    conn = db.get_conn()
    try:
        conn.execute("INSERT INTO wear_log (item_id, date) VALUES (?, ?)", (item_id, day))
        conn.execute(
            "UPDATE items SET wear_count = (SELECT COUNT(*) FROM wear_log WHERE item_id = ?) "
            "WHERE id = ?", (item_id, item_id),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.get("/api/duplicates")
def api_duplicates():
    """疑似重复录入的件。

    只读，**不自动删** —— 删衣服不可逆，同款不同色也很常见，得人来拍板。
    判据在 app/dupes.py，命令行脚本用的是同一个函数。
    """
    conn = db.get_conn()
    try:
        items = db.load_items(conn, "owned")
    finally:
        conn.close()
    return {"pairs": dupes.find(items)}


@router.get("/api/stats")
def api_stats(temp: int = 20, occasion: Optional[str] = None, detail: bool = False):
    conn = db.get_conn()
    try:
        items = db.load_items(conn, "owned")
        rejected_counts = outfits.dislike_counts(conn)
    finally:
        conn.close()

    if not items:
        return {
            "empty": True, "temp": temp, "n_items": 0, "n_cores": 0, "n_variants": 0,
            "n_outfits": 0, "efficiency": 0, "density": 0,
            "islands": [], "inactive": [], "hinges": [],
        }

    closet = graph.Closet(
        items, comfort=prefs.comfort(),
        thermal_underlayer=prefs.thermal_underlayer(),
    )
    st = graph.wardrobe_stats(closet, temp, occasion)

    def brief(it: dict) -> dict:
        return {
            "id": it["id"], "name": it["name"], "slot": it["slot"],
            "category": it.get("category"), "color_main": it.get("color_main"),
            "color_hex": it.get("color_hex"), "img_display": it.get("img_display"),
            "thickness": it.get("thickness"),
            "temp_min": it.get("temp_min"), "temp_max": it.get("temp_max"),
        }

    result = {
        "empty": False,
        "temp": temp,
        "occasion": occasion,
        **{k: v for k, v in st.items() if k not in ("islands", "inactive")},
        "islands": [brief(it) for it in st["islands"]],
        "inactive": [brief(it) for it in st["inactive"]],
    }

    if detail:
        result["hinges"] = graph.hinge_ranking(closet, temp, occasion)
        cw = []
        for it in items:
            wc = it.get("wear_count") or 0
            price = it.get("purchase_price")
            cw.append({
                "id": it["id"], "name": it["name"], "wear_count": wc,
                "price": price,
                "cpw": round(price / wc, 1) if (price and wc) else None,
                "participations": 0,
            })
        counts = graph.participating_counts(closet, temp, occasion)
        for row in cw:
            row["participations"] = counts.get(row["id"], 0)
        cw.sort(key=lambda r: (r["cpw"] is None, r["cpw"] or 0))
        result["cpw_ranking"] = cw

        base_n = closet.count_cores(temp, occasion)
        disliked = []
        for it in items:
            n = rejected_counts.get(int(it["id"]), 0)
            if n <= 0:
                continue
            disliked.append({
                "id": int(it["id"]), "name": it["name"], "slot": it["slot"],
                "category": it.get("category"), "reject_count": n,
                "delta_n": graph.delta_n(closet, it, temp, occasion, base_n),
            })
        disliked.sort(key=lambda r: (-r["reject_count"], r["delta_n"]))
        result["disliked"] = disliked
        result["dislike_threshold"] = outfits.DISLIKE_ELIMINATE_HINT

        flags = feel.garment_flags()
        by_id = {int(it["id"]): it for it in items}
        result["feel_flags"] = [
            {
                "id": i, "name": by_id[i]["name"], "slot": by_id[i].get("slot"),
                "warmth": by_id[i].get("warmth"),
                "cold": t["cold"], "hot": t["hot"],
            }
            for i, t in sorted(flags.items(), key=lambda kv: -(kv[1]["cold"] + kv[1]["hot"]))
            if i in by_id
        ]
        result["comfort"] = prefs.comfort()
        dep = graph.dependency_analysis(closet, temp, occasion, rejected_counts)
        result["dependencies"] = dep
        result["gaps"] = graph.gap_analysis(closet, temp, occasion, dep["items"])
    return result


@router.get("/api/efficiency-curve")
def api_curve(occasion: Optional[str] = None):
    """各温度带的核心组合数与效率，用于看季节差异。"""
    conn = db.get_conn()
    try:
        items = db.load_items(conn, "owned")
    finally:
        conn.close()
    if not items:
        return []
    closet = graph.Closet(
        items, comfort=prefs.comfort(),
        thermal_underlayer=prefs.thermal_underlayer(),
    )
    n = max(1, len(items))
    out = []
    for t in graph.TEMP_BANDS:
        cores, variants = closet.core_and_variant(t, occasion)
        cap = closet.core_capacity(t)
        out.append({
            "temp": t, "n_outfits": cores, "n_cores": cores,
            "n_variants": variants, "core_capacity": cap,
            "efficiency": round(cores / n, 2),
            "density": round(cores / cap, 3) if cap else 0.0,
            "layers": len(graph.layers_for_temp(t)),
        })
    return out


@router.post("/api/prebuy/{item_id}")
def api_prebuy(item_id: int, payload: PrebuyIn = PrebuyIn()):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404, "候选件不存在")
        candidate = dict(row)
        if candidate["stage"] != "candidate":
            raise HTTPException(400, "该单品不是候选件（stage 必须为 candidate）")
        owned = db.load_items(conn, "owned")

        if not owned:
            return {"error": "衣橱还是空的，先把常穿的衣服录进来（至少 10 件）才能算模拟。"}

        result = prebuy.evaluate(
            candidate, owned,
            temp=payload.temp,
            occasion=payload.occasion,
        )
        result["owned_count"] = len(owned)

        if payload.save and "error" not in result:
            conn.execute(
                "INSERT INTO prebuy_evals (candidate_id, batch_id, base_n, with_n, delta_n,"
                " revived_count, revival_ids, partner_ids, conflict_ids, seasons,"
                " replace_rate, replace_ids, hole_flag, verdict, verdict_text)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    item_id, candidate.get("eval_batch_id"), result["base_n"], result["with_n"],
                    result["delta_n"], result["revived_count"],
                    json.dumps(result["revival_ids"]),
                    json.dumps([p["id"] for p in result["partners"]]),
                    json.dumps([c["id"] for c in result["conflicts"]]),
                    json.dumps(result["seasons"], ensure_ascii=False),
                    result["replace_rate"], json.dumps(result["replace_ids"]),
                    1 if result["hole_flag"] else 0,
                    result["verdict"], result["verdict_text"],
                ),
            )
            conn.commit()
        return result
    finally:
        conn.close()


@router.get("/api/prebuy/batch/{batch_id}")
def api_prebuy_batch(batch_id: int):
    """同批候选横向对比。"""
    conn = db.get_conn()
    try:
        cands = [dict(r) for r in conn.execute(
            "SELECT * FROM items WHERE eval_batch_id = ? AND stage = 'candidate'",
            (batch_id,),
        ).fetchall()]
        owned = db.load_items(conn, "owned")
        if not cands or not owned:
            return {"batch_id": batch_id, "candidates": []}
        rows = []
        for c in cands:
            r = prebuy.evaluate(c, owned)
            rows.append({
                "id": c["id"], "name": c["name"],
                "color_main": c.get("color_main"), "color_hex": c.get("color_hex"),
                "price": c.get("purchase_price"),
                "delta_n": r.get("delta_n"), "revived_count": r.get("revived_count"),
                "replace_rate": r.get("replace_rate"), "season_count": r.get("season_count"),
                "seasons": r.get("seasons"), "hole_flag": r.get("hole_flag"),
                "verdict": r.get("verdict"), "verdict_text": r.get("verdict_text"),
            })
        rows.sort(key=lambda r: (-(r["delta_n"] or 0), r["replace_rate"] or 0))
        return {"batch_id": batch_id, "candidates": rows, "best": rows[0]["id"] if rows else None}
    finally:
        conn.close()
