"""今日推荐、反馈学习、体感反馈、时间轴、随身清单与洗衣篮路由。"""

from __future__ import annotations

from collections import OrderedDict
import copy
from datetime import date, timedelta
import time
from typing import Optional

from fastapi import APIRouter, HTTPException

from .. import avoid, db, feel, kit, laundry, outfits, prefs, sets, vision, weather
from ..engine import graph
from ..models import FeedbackIn, FeelIn, KitIn, LaundryIn

router = APIRouter()

_WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

_TODAY_CACHE: "OrderedDict[tuple, tuple[float, dict]]" = OrderedDict()
_TODAY_CACHE_MAX = 64
_TODAY_CACHE_TTL = 6 * 3600

_TIMELINE_CACHE: "OrderedDict[tuple, tuple[float, dict]]" = OrderedDict()
_TIMELINE_CACHE_MAX = 32
_TIMELINE_CACHE_TTL = 1800


def clear_today_cache() -> None:
    _TODAY_CACHE.clear()
    _TIMELINE_CACHE.clear()


def _cache_get(cache: OrderedDict, key: tuple, ttl: int):
    hit = cache.get(key)
    if not hit:
        return None
    ts, val = hit
    if (time.monotonic() - ts) > ttl:
        cache.pop(key, None)
        return None
    cache.move_to_end(key)
    return copy.deepcopy(val)


def _cache_set(cache: OrderedDict, key: tuple, val: dict, max_size: int) -> None:
    cache[key] = (time.monotonic(), copy.deepcopy(val))
    cache.move_to_end(key)
    while len(cache) > max_size:
        cache.popitem(last=False)


def _nearest_workable_temp(closet, temp: float, occasion: Optional[str]) -> Optional[int]:
    """当前温度出不了搭配时，找一个最近能出的温度。"""
    for d in range(1, 41):
        for cand in (temp - d, temp + d):
            if not (-10 <= cand <= 40):
                continue
            if closet.count_paths(cand, occasion, limit=1) > 0:
                return int(cand)
    return None


def _anchor_hint(closet, item_id: int, temp: float,
                 occasion: Optional[str]) -> dict:
    """「围绕这件搭」搭不出来时，说清是**哪一头卡住**的。"""
    it = next((x for x in closet.items if int(x["id"]) == int(item_id)), None)
    if not it:
        return {"kind": "missing"}
    cover = True
    try:
        tmin, tmax = it.get("temp_min"), it.get("temp_max")
        if tmin is not None and tmax is not None:
            cover = float(tmin) <= float(temp) <= float(tmax)
    except (TypeError, ValueError):
        cover = True
    if not cover:
        return {"kind": "temp", "temp_min": it.get("temp_min"),
                "temp_max": it.get("temp_max")}
    return {"kind": "pair", "slot": it.get("slot")}


def _resolve_outfit_id(
    conn,
    outfit_id: Optional[int],
    items: Optional[list[dict]],
    temp: float,
    occasion: Optional[str],
    score: Optional[float],
) -> int:
    """若传入 outfit_id 则校验存在性；否则按传入单品即时落库一条搭配。"""
    if outfit_id is not None:
        if not conn.execute("SELECT 1 FROM outfits WHERE id = ?", (int(outfit_id),)).fetchone():
            raise HTTPException(404, "搭配不存在")
        return int(outfit_id)

    if not items:
        raise HTTPException(400, "缺少搭配标识或单品列表")

    cleaned: list[dict] = []
    seen: set[int] = set()
    for entry in items:
        if not isinstance(entry, dict) or entry.get("id") is None:
            continue
        try:
            iid = int(entry["id"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, "单品编号无效") from exc
        if iid in seen:
            continue
        seen.add(iid)
        cleaned.append({"id": iid, "slot": str(entry.get("slot") or "")})

    if not cleaned:
        raise HTTPException(400, "缺少有效的单品列表")

    ph = ",".join("?" * len(cleaned))
    rows = conn.execute(
        f"SELECT id, slot FROM items WHERE id IN ({ph})",
        tuple(c["id"] for c in cleaned),
    ).fetchall()
    db_slots = {int(r["id"]): str(r["slot"]) for r in rows}
    if len(db_slots) != len(cleaned):
        raise HTTPException(404, "搭配里包含已不存在的单品")

    for c in cleaned:
        if not c["slot"]:
            c["slot"] = db_slots[c["id"]]

    oid = outfits.save_single_outfit(
        conn,
        cleaned,
        temp,
        occasion=occasion,
        score=score,
    )
    conn.commit()
    return oid


@router.get("/api/today")
def api_today(temp: float = 20, occasion: Optional[str] = None, n: int = 3,
              seed: Optional[int] = None, exclude: str = "",
              exclude_sets: str = "",
              anchor: Optional[int] = None,
              commute: Optional[str] = None,
              save: bool = True, use_llm: bool = True,
              include_washed: bool = False):
    """今天的几套。"""
    eff_commute = (
        prefs.normalize_commute(commute, prefs.commute())
        if commute else prefs.commute()
    )
    eff_thermal = prefs.thermal_underlayer()
    eff_dryer = prefs.dryer_auto_clear()
    base_prefs = {
        "commute": eff_commute,
        "thermal_underlayer": eff_thermal,
        "dryer_auto_clear": eff_dryer,
    }
    conn = db.get_conn()
    try:
        all_items = db.load_items(conn, "owned")

        washed_ids = laundry.ids() & {int(it["id"]) for it in all_items}
        washed = [{"id": int(it["id"]), "name": it["name"], "slot": it["slot"]}
                  for it in all_items if int(it["id"]) in washed_ids]
        eff_washed = set() if include_washed else washed_ids
        items = [it for it in all_items if int(it["id"]) not in eff_washed]

        have_ids = {int(it["id"]) for it in all_items}
        eff_avoid = set() if include_washed else (avoid.ids() & have_ids)
        before_avoid = list(items)
        if eff_avoid:
            items = [it for it in items if int(it["id"]) not in eff_avoid]
        avoided = [{"id": int(it["id"]), "name": it["name"], "slot": it["slot"]}
                   for it in all_items if int(it["id"]) in eff_avoid]

        if not all_items:
            n_stored = conn.execute(
                "SELECT COUNT(*) FROM items WHERE stage = 'owned' AND status = 'stored'"
            ).fetchone()[0]
            if n_stored > 0:
                return {"empty": True, "reason": "all_stored", "n_items": 0,
                        "n_stored": int(n_stored),
                        "temp": temp, "occasion": occasion, "outfits": [],
                        "washed": [], "n_washed": 0, **base_prefs}
            return {"empty": True, "reason": "no_items", "n_items": 0,
                    "temp": temp, "occasion": occasion, "outfits": [],
                    "washed": [], "n_washed": 0, **base_prefs}

        kitk = kit.load()
        kit_info = None
        before_kit = list(items)
        if kitk and not include_washed:
            kit_ids = {int(x) for x in kitk["item_ids"]} & {int(it["id"]) for it in all_items}
            items = [it for it in items if int(it["id"]) in kit_ids]
            kit_info = {"label": kitk["label"], "start": kitk["start"], "end": kitk["end"],
                        "n_items": len(kit_ids), "total": len(kitk["item_ids"])}

        if not items:
            if eff_avoid and before_avoid:
                return {"empty": True, "reason": "all_disliked", "n_items": len(all_items),
                        "temp": temp, "occasion": occasion, "outfits": [],
                        "washed": washed, "n_washed": len(washed),
                        "avoided": avoided, "kit": kit_info, **base_prefs}
            if kit_info and before_kit:
                return {"empty": True, "reason": "kit_empty", "n_items": len(all_items),
                        "temp": temp, "occasion": occasion, "outfits": [],
                        "washed": washed, "n_washed": len(washed), "kit": kit_info, **base_prefs}
            return {"empty": True, "reason": "all_washed", "n_items": len(all_items),
                    "temp": temp, "occasion": occasion, "outfits": [],
                    "washed": washed, "n_washed": len(washed), **base_prefs}

        closet = graph.Closet(
            items,
            comfort=prefs.comfort(),
            commute=eff_commute,
            thermal_underlayer=eff_thermal,
        )
        weights = outfits.load_weights(conn)
        worn = outfits.recent_wear_map(conn)
        avoid_learned = outfits.recent_reject_ids(conn)
        for x in (exclude or "").split(","):
            x = x.strip()
            if x.isdigit():
                avoid_learned.add(int(x))

        exc_sets: list[set[int]] = []
        for grp in (exclude_sets or "").split("|"):
            got = {int(x) for x in grp.split("-") if x.strip().isdigit()}
            if got:
                exc_sets.append(got)

        cache_key = None
        if not save and seed is None and not exclude and not exclude_sets:
            vcfg = vision.load_config()
            vision_sig = (
                bool(vcfg.get("enabled")),
                str(vcfg.get("model") or ""),
                str(vcfg.get("base_url") or ""),
            )
            weights_sig = (
                tuple(sorted(weights["item"].items())),
                tuple(sorted(weights["pair"].items())),
            )
            worn_sig = tuple(sorted(worn.items()))
            sets_sig = tuple(
                (r["id"], r["updated_at"])
                for r in conn.execute("SELECT id, updated_at FROM sets ORDER BY id").fetchall()
            )
            kit_ids_sig = tuple(sorted(int(x) for x in kitk["item_ids"])) if (kitk and not include_washed) else ()
            cache_key = (
                date.today().isoformat(),
                closet._fp,
                closet.comfort,
                eff_commute,
                eff_thermal,
                round(float(temp), 1),
                occasion or "",
                int(n),
                anchor,
                bool(include_washed),
                bool(use_llm),
                vision_sig,
                tuple(sorted(washed_ids)),
                tuple(sorted(eff_avoid)),
                kit_ids_sig,
                weights_sig,
                sets_sig,
                worn_sig,
                tuple(sorted(avoid_learned)),
            )
            cached = _cache_get(_TODAY_CACHE, cache_key, _TODAY_CACHE_TTL)
            if cached is not None:
                return cached

        res = outfits.recommend(
            closet, temp, occasion, weights, worn,
            avoid_ids=avoid_learned, n=max(1, min(6, n)), seed=seed,
            exclude_sets=exc_sets, anchor_id=anchor,
        )

        if res.get("anchor_empty"):
            aid = int(anchor)
            nm = next((str(it["name"]) for it in all_items
                       if int(it["id"]) == aid), "这件")
            if aid in eff_washed:
                hint = {"kind": "washed"}
            elif aid in eff_avoid:
                hint = {"kind": "disliked"}
            else:
                hint = _anchor_hint(closet, aid, temp, occasion)
            out_anchor = {"empty": True, "reason": "anchor_empty", "n_items": len(all_items),
                          "temp": temp, "occasion": occasion, "outfits": [],
                          "washed": washed, "n_washed": len(washed),
                          "avoided": avoided, "kit": kit_info,
                          "anchor": {"id": aid, "name": nm},
                          "anchor_hint": hint, **base_prefs}
            if cache_key is not None:
                _cache_set(_TODAY_CACHE, cache_key, out_anchor, _TODAY_CACHE_MAX)
            return out_anchor

        if not res["outfits"]:
            diag = closet.diagnose(temp, occasion)
            diag["nearest_temp"] = _nearest_workable_temp(closet, temp, occasion)
            if kit_info:
                miss = [l["name"] for l in (diag.get("layers") or [])
                        if l.get("required") and not l.get("eligible")]
                diag["hint"] = (
                    f"旅行模式：只从这 {kit_info['n_items']} 件里挑 —— "
                    + (f"清单里没有「{'」「'.join(miss)}」，" if miss else "")
                    + "这个温度下排不出完整的一套。退出旅行模式就能用整个衣橱。"
                )
                diag["kit_missing"] = miss
            out_empty = {"empty": True, "reason": "no_legal_outfit", "n_items": len(all_items),
                         "temp": temp, "occasion": occasion,
                         "candidates": res["candidates"], "outfits": [],
                         "washed": washed, "n_washed": len(washed),
                         "kit": kit_info,
                         "diag": diag, **base_prefs}
            if cache_key is not None:
                _cache_set(_TODAY_CACHE, cache_key, out_empty, _TODAY_CACHE_MAX)
            return out_empty

        llm_used, llm_error = False, ""
        if use_llm:
            r = vision.rank_outfits(res["outfits"], temp, occasion)
            llm_used, llm_error = bool(r.get("used")), str(r.get("error") or "")

        if save:
            ids = outfits.save_outfits(conn, res["outfits"], temp, occasion)
            conn.commit()
            for o, oid in zip(res["outfits"], ids):
                o["outfit_id"] = oid

        out_res = {
            "empty": False,
            "temp": temp,
            "occasion": occasion,
            "n_items": len(all_items),
            **base_prefs,
            "washed": washed,
            "n_washed": len(washed),
            "avoided": avoided,
            "kit": kit_info,
            "cores": res["cores"],
            "variants": res["variants"],
            "exhausted": bool(res.get("exhausted")),
            "anchor": ({"id": int(anchor),
                        "name": next((str(it["name"]) for it in all_items
                                      if int(it["id"]) == int(anchor)), "")}
                       if anchor is not None else None),
            "candidates": res["candidates"],
            "truncated": res.get("truncated", False),
            "llm_used": llm_used,
            "llm_error": llm_error,
            "sets": [sets.to_outfit(s, temp, occasion)
                     for s in sets.usable_at(conn, temp, occasion)],
            "outfits": res["outfits"],
            "inactive": [{"id": it["id"], "name": it["name"], "slot": it["slot"],
                          "category": it.get("category"),
                          "temp_min": it.get("temp_min"), "temp_max": it.get("temp_max")}
                         for it in graph.inactive_now(closet, temp, occasion)],
        }
        if cache_key is not None:
            _cache_set(_TODAY_CACHE, cache_key, out_res, _TODAY_CACHE_MAX)
        return out_res
    finally:
        conn.close()


@router.post("/api/today/feedback")
def api_today_feedback(payload: FeedbackIn):
    """滑动反馈。支持直接传 outfit_id，也支持未落库搭配按需即时落库。"""
    conn = db.get_conn()
    try:
        oid = _resolve_outfit_id(
            conn,
            payload.outfit_id,
            payload.items,
            20.0 if payload.temp is None else payload.temp,
            payload.occasion,
            payload.score,
        )
        try:
            res = outfits.apply_feedback(conn, oid, payload.gesture)
            res["outfit_id"] = oid
            return res
        except ValueError as e:
            raise HTTPException(400, str(e))
    finally:
        conn.close()


@router.post("/api/feel")
def api_feel(payload: FeelIn):
    """穿完之后的体感：偏冷 / 偏热。支持按需即时落库搭配。"""
    conn = db.get_conn()
    try:
        oid = _resolve_outfit_id(
            conn,
            payload.outfit_id,
            payload.items,
            payload.temp,
            payload.occasion,
            payload.score,
        )
        try:
            out = feel.record(conn, payload.verdict, oid, payload.temp)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True, "outfit_id": oid, **out}
    finally:
        conn.close()


@router.post("/api/feel/reset")
def api_feel_reset():
    """把舒适线放回默认（学歪了要能一键回去）。"""
    return {"ok": True, "comfort": feel.reset_comfort()}


@router.post("/api/items/{item_id}/dislike")
def api_item_dislike(item_id: int):
    """「不喜欢」**这一件衣服** → **立刻从今天的搭配里消失**。"""
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT name FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404, "这件衣服不存在")
        out = outfits.dislike_item(conn, item_id)
        avoid.add(item_id)
        kk = kit.remove_item(item_id)
        return {"ok": True, "id": int(item_id), "name": row["name"],
                "dislike_n": out["dislike_n"],
                "hint_at": outfits.DISLIKE_ELIMINATE_HINT,
                "kit": kk}
    finally:
        conn.close()


@router.get("/api/avoid")
def api_avoid_get():
    """今天"不喜欢"掉的件（可以逐件恢复）。"""
    conn = db.get_conn()
    try:
        ids = avoid.ids()
        rows = [{"id": int(r["id"]), "name": r["name"], "slot": r["slot"]}
                for r in conn.execute(
                    "SELECT id, name, slot FROM items WHERE id IN (%s)"
                    % ",".join("?" * len(ids)), tuple(ids)).fetchall()] if ids else []
        return {"ids": sorted(ids), "items": rows}
    finally:
        conn.close()


@router.delete("/api/avoid/{item_id}")
def api_avoid_remove(item_id: int):
    """把一件放回今日候选（"不喜欢"是可以反悔的）。"""
    return {"ok": True, "ids": sorted(avoid.remove(item_id))}


@router.get("/api/timeline")
def api_timeline(days: int = 7, occasion: Optional[str] = None,
                 commute: Optional[str] = None):
    """从现在开始的时间轴：今天 + 未来几天，每天能不能穿出搭配。"""
    days = max(1, min(14, int(days or 7)))
    fc = weather.forecast(days=days)
    if not fc.get("ok"):
        return {"ok": False, "need_city": bool(fc.get("need_city")),
                "stale": bool(fc.get("stale")), "reason": fc.get("reason") or "",
                "city": fc.get("city") or "", "days": []}

    conn = db.get_conn()
    try:
        all_items = db.load_items(conn, "owned")
    finally:
        conn.close()

    if not all_items:
        return {"ok": True, "empty": True, "city": fc.get("city") or "",
                "label": fc.get("label") or "", "stale": bool(fc.get("stale")),
                "days": []}

    have_ids = {int(it["id"]) for it in all_items}
    washed_ids = laundry.ids() & have_ids
    avoid_ids = avoid.ids() & have_ids
    items = [it for it in all_items
             if int(it["id"]) not in washed_ids and int(it["id"]) not in avoid_ids]

    eff_commute = (
        prefs.normalize_commute(commute, prefs.commute())
        if commute else prefs.commute()
    )
    eff_thermal = prefs.thermal_underlayer()
    closet = graph.Closet(
        items,
        comfort=prefs.comfort(),
        commute=eff_commute,
        thermal_underlayer=eff_thermal,
    )
    today_iso = date.today().isoformat()
    tomorrow_iso = (date.today() + timedelta(days=1)).isoformat()

    weather_sig = tuple((d.get("date"), d.get("temp")) for d in (fc.get("days") or [])[:days])
    tl_key = (
        today_iso,
        closet._fp,
        closet.comfort,
        eff_commute,
        eff_thermal,
        days,
        occasion or "",
        weather_sig,
        bool(fc.get("stale")),
        str(fc.get("city") or ""),
        tuple(sorted(washed_ids)),
        tuple(sorted(avoid_ids)),
    )
    tl_cached = _cache_get(_TIMELINE_CACHE, tl_key, _TIMELINE_CACHE_TTL)
    if tl_cached is not None:
        return tl_cached

    rows = []
    for d in fc.get("days") or []:
        iso = d.get("date")
        temp = d.get("temp")
        if not iso or temp is None:
            continue
        try:
            wd = _WEEKDAY_CN[date.fromisoformat(iso).weekday()]
        except ValueError:
            wd = ""
        n = closet.count_cores(temp, occasion)
        rows.append({
            "date": iso, "weekday": wd, "temp": temp,
            "tmin": d.get("tmin"), "tmax": d.get("tmax"),
            "text": d.get("text") or "", "wet": bool(d.get("wet")),
            "n_cores": n, "wearable": n > 0,
            "is_today": iso == today_iso, "is_tomorrow": iso == tomorrow_iso,
        })
        if len(rows) >= days:
            break

    tl_res = {"ok": True, "empty": False, "stale": bool(fc.get("stale")),
              "city": fc.get("city") or "", "label": fc.get("label") or "",
              "today": today_iso, "occasion": occasion, "days": rows}
    _cache_set(_TIMELINE_CACHE, tl_key, tl_res, _TIMELINE_CACHE_MAX)
    return tl_res


@router.get("/api/today/history")
def api_today_history(days: int = 14):
    """最近穿过什么 —— 首页用它提示"这套上周三穿过"。"""
    conn = db.get_conn()
    try:
        rows = conn.execute(
            "SELECT w.date, i.id, i.name, i.slot, i.img_display "
            "FROM wear_log w JOIN items i ON i.id = w.item_id "
            "WHERE w.date >= date('now','localtime', ?) "
            "ORDER BY w.date DESC, i.slot",
            (f"-{int(days)} day",),
        ).fetchall()
        by_date: dict[str, list] = {}
        for r in rows:
            by_date.setdefault(r["date"], []).append(
                {"id": r["id"], "name": r["name"], "slot": r["slot"],
                 "img_display": r["img_display"]})
        return {"days": days, "count": len(rows),
                "by_date": [{"date": d, "items": v} for d, v in by_date.items()]}
    finally:
        conn.close()


@router.get("/api/today/stats")
def api_today_stats():
    """学习进度：收了哪些反馈、哪些件在降权。给「它在慢慢懂我」一个可见的证据。"""
    conn = db.get_conn()
    try:
        gestures = {r["gesture"]: r["n"] for r in conn.execute(
            "SELECT gesture, COUNT(*) n FROM feedback GROUP BY gesture").fetchall()}
        down = [{"id": r["item_id"], "name": r["name"], "posterior": round(r["p"], 2)}
                for r in conn.execute(
                    "SELECT w.item_id, i.name, w.alpha/(w.alpha+w.beta) AS p "
                    "FROM w_item w JOIN items i ON i.id = w.item_id "
                    "WHERE (w.alpha + w.beta) > 2 AND w.alpha/(w.alpha+w.beta) < 0.45 "
                    "ORDER BY p").fetchall()]
        up = [{"id": r["item_id"], "name": r["name"], "posterior": round(r["p"], 2)}
              for r in conn.execute(
                  "SELECT w.item_id, i.name, w.alpha/(w.alpha+w.beta) AS p "
                  "FROM w_item w JOIN items i ON i.id = w.item_id "
                  "WHERE (w.alpha + w.beta) > 2 AND w.alpha/(w.alpha+w.beta) > 0.6 "
                  "ORDER BY p DESC").fetchall()]
        return {"gestures": gestures, "total": sum(gestures.values()),
                "down": down[:8], "up": up[:8],
                "conflicts": [{"a": r["a"], "b": r["b"]} for r in conn.execute(
                    "SELECT ia.name a, ib.name b FROM w_pair p "
                    "JOIN items ia ON ia.id = p.item_a_id "
                    "JOIN items ib ON ib.id = p.item_b_id "
                    "WHERE (p.alpha + p.beta) > 2 AND p.alpha/(p.alpha+p.beta) < 0.4 "
                    "ORDER BY p.alpha/(p.alpha+p.beta)").fetchall()][:6]}
    finally:
        conn.close()


@router.get("/api/kit")
def api_kit_get():
    """当前随身清单。没开旅行模式时 active=False。"""
    k = kit.load()
    if not k:
        return {"active": False}
    conn = db.get_conn()
    try:
        have = {int(r["id"]) for r in conn.execute(
            "SELECT id FROM items WHERE stage='owned'").fetchall()}
    finally:
        conn.close()
    live = [i for i in k["item_ids"] if int(i) in have]
    return {"active": True, "label": k["label"], "start": k["start"], "end": k["end"],
            "item_ids": live, "n_items": len(live),
            "missing": len(k["item_ids"]) - len(live)}


@router.post("/api/kit")
def api_kit_set(payload: KitIn):
    """开一趟旅行模式。清单会被裁到"当前衣橱里真实存在的那几件"。"""
    conn = db.get_conn()
    try:
        have = {int(r["id"]) for r in conn.execute(
            "SELECT id FROM items WHERE stage='owned'").fetchall()}
    finally:
        conn.close()
    ids = [int(i) for i in payload.item_ids if int(i) in have]
    if not ids:
        raise HTTPException(400, "这份清单里的衣服在当前衣橱里一件都找不到")
    k = kit.set_kit(payload.label, payload.start, payload.n_days, ids, payload.temps)
    return {"ok": True, "label": k["label"], "start": k["start"], "end": k["end"],
            "n_items": len(ids)}


@router.delete("/api/kit")
def api_kit_clear():
    """退出旅行模式（回到完整衣橱）。"""
    kit.clear()
    return {"ok": True, "active": False}


@router.post("/api/laundry")
def api_laundry(payload: LaundryIn):
    """洗了 / 放回一件衣服。"""
    ids = (laundry.wash(payload.item_id) if payload.washed
           else laundry.restore(payload.item_id))
    return {"ok": True, "washed_ids": sorted(ids)}


@router.post("/api/laundry/reset")
def api_laundry_reset():
    """全部放回。界面上那个「恢复」按钮。"""
    return {"ok": True, "washed_ids": sorted(laundry.clear())}
