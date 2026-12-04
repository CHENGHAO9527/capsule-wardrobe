"""多天计划（一周穿搭 / 旅行穿搭）路由。"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter

from .. import db, outfits, plan, prefs, weather
from ..engine import graph
from ..models import PlanIn, PlanSegment

router = APIRouter()


def _plan_weather(payload: PlanIn) -> dict:
    """决定"排哪儿的天气"。目的地不是你设置的城市时，绝不能改配置。"""
    cfg = weather.load_config()
    bias = cfg.get("bias") or "avg"

    if payload.lat is not None and payload.lon is not None:
        same = (cfg.get("lat") is not None and cfg.get("lon") is not None
                and abs(float(cfg["lat"]) - payload.lat) < 0.02
                and abs(float(cfg["lon"]) - payload.lon) < 0.02)
        if not same:
            return weather.forecast_for(payload.lat, payload.lon, days=16,
                                        bias=bias, label=payload.city or "")
    elif payload.city and payload.city != cfg.get("city"):
        hits = weather.search_city(payload.city)
        if not hits:
            return {"ok": False, "days": [],
                    "reason": f"没搜到「{payload.city}」这个城市。"}
        h = hits[0]
        return weather.forecast_for(h["lat"], h["lon"], days=16,
                                    timezone=h["timezone"], bias=bias,
                                    label=h["label"])
    return weather.forecast(days=16)


def _day_axis(start: Optional[str], n: int) -> list[str]:
    """从 `start` 起的连续 n 个日期。算不出来就返回空列表 —— 不编日期。"""
    try:
        d0 = date.fromisoformat(str(start)[:10])
    except (TypeError, ValueError):
        return []
    return [(d0 + timedelta(days=i)).isoformat() for i in range(max(0, int(n)))]


def _plan_weather_segments(segs: list[PlanSegment],
                           default_start: Optional[str] = None) -> dict:
    """分段目的地：每段各取各的天气，再按日期拼成一条时间轴。"""
    cfg = weather.load_config()
    bias = cfg.get("bias") or "avg"
    out: list[dict] = []
    metas: list[dict] = []
    axis: list[str] = []
    missing: list[str] = []
    fetched: dict[tuple, dict] = {}
    cursor: Optional[str] = default_start

    for idx, s in enumerate(segs or []):
        name = str(s.label or s.city or "").strip()
        lat, lon = s.lat, s.lon
        if (lat is None or lon is None) and name:
            hits = weather.search_city(name)
            if not hits:
                return {"ok": False, "days": [], "segments": [], "day_axis": [],
                        "reason": f"没搜到「{name}」这个地方。"}
            lat, lon = hits[0]["lat"], hits[0]["lon"]
            name = str(hits[0].get("label") or name)

        key = ((None, None) if lat is None or lon is None
               else (round(float(lat), 3), round(float(lon), 3)))
        fc = fetched.get(key)
        if fc is None:
            fc = (weather.forecast(days=16) if key == (None, None)
                  else weather.forecast_for(lat, lon, days=16,
                                            bias=bias, label=name))
            fetched[key] = fc
        if not fc.get("ok"):
            return {"ok": False, "days": [], "segments": [], "day_axis": [],
                    "need_city": bool(fc.get("need_city")),
                    "reason": fc.get("reason") or "取不到天气。"}

        want = max(1, int(s.days or 1))
        start = s.start or cursor
        got = plan.days_from_weather(fc, start=start, count=want)
        label = str(fc.get("label") or name or f"第 {idx + 1} 段")
        for d in got:
            d["seg"] = label
        out.extend(got)

        seg_axis = _day_axis(start, want)
        axis.extend(seg_axis)
        if seg_axis:
            cursor = (date.fromisoformat(seg_axis[-1])
                      + timedelta(days=1)).isoformat()
        metas.append({
            "label": label, "days": want, "got": len(got),
            "from": seg_axis[0] if seg_axis else None,
            "to": seg_axis[-1] if seg_axis else None,
        })
        if len(got) < want:
            missing.append(label)

    uniq: list[str] = []
    seen: set[str] = set()
    for d in axis:
        if d not in seen:
            seen.add(d)
            uniq.append(d)

    reason = ""
    if missing:
        last = max((str(d.get("date") or "") for f in fetched.values()
                    for d in (f.get("days") or [])), default="")
        reason = (f"{'、'.join(missing)} 落在预报之外 —— 天气预报最多只到 16 天内，"
                  f"那几天谁也查不到。")
        if last:
            reason += f"目前最远能查到 {last}。"

    return {
        "ok": True,
        "days": out,
        "day_axis": uniq,
        "segments": metas,
        "missing": missing,
        "reason": reason,
        "weather_meta": {
            "segments": metas,
            "label": " + ".join(m["label"] for m in metas),
            "bias": bias,
            "cached": any(bool(f.get("cached")) for f in fetched.values()),
            "stale": any(bool(f.get("stale")) for f in fetched.values()),
            "reason": "；".join(sorted({str(f.get("reason") or "")
                                        for f in fetched.values()} - {""})),
        },
    }


@router.post("/api/plan")
def api_plan(payload: PlanIn):
    """排出多天的穿搭。"""
    conn = db.get_conn()
    try:
        items = db.load_items(conn, "owned")
        weights = outfits.load_weights(conn)
        worn = outfits.recent_wear_map(conn)
    finally:
        conn.close()

    empty = {"days": [], "packing": [], "packing_groups": [], "tips": [], "warnings": []}
    if not items:
        return {"ok": False, "reason": "衣橱里还没有单品，先去录几件。", **empty}

    wmeta = None
    if payload.days:
        days = [dict(d) for d in payload.days]
    elif payload.temps:
        days = [{"date": None, "temp": float(t)} for t in payload.temps]
    elif payload.segments:
        merged = _plan_weather_segments(payload.segments, payload.start)
        if not merged.get("ok"):
            return {"ok": False, "reason": merged.get("reason") or "取不到天气。",
                    "need_city": bool(merged.get("need_city")), **empty}
        days = merged["days"]
        if merged.get("missing"):
            return {
                "ok": False, "need_temps": True,
                "reason": merged["reason"],
                "day_axis": merged["day_axis"],
                "segments": merged["segments"],
                "start": (merged["day_axis"] or [payload.start])[0],
                "n_days": len(merged["day_axis"]) or payload.n_days,
                "days": days,
                "n_items_in_closet": len(items),
                **{k: v for k, v in empty.items() if k != "days"},
            }
        wmeta = merged["weather_meta"]
    else:
        fc = _plan_weather(payload)
        if not fc.get("ok"):
            return {"ok": False, "reason": fc.get("reason") or "取不到天气。",
                    "need_city": bool(fc.get("need_city")), **empty}
        wmeta = {k: fc.get(k) for k in
                 ("city", "label", "stale", "cached", "reason", "bias")}
        days = plan.days_from_weather(fc, start=payload.start, count=payload.n_days)
        if len(days) < payload.n_days:
            until = (fc.get("days") or [{}])[-1].get("date")
            got = len(days)
            reason = (f"你想排的这几天里，只有前 {got} 天有预报（预报到 {until}）。"
                      if got else
                      f"这段时间还没有预报 —— 天气预报最多只到 {until}。")
            return {
                "ok": False, "need_temps": True, "reason": reason,
                "forecast_until": until, "city": fc.get("label") or "",
                "start": payload.start, "n_days": payload.n_days,
                "days": days,
                "n_items_in_closet": len(items),
                **{k: v for k, v in empty.items() if k != "days"},
            }

    eff_commute = (
        prefs.normalize_commute(payload.commute, prefs.commute() if payload.mode != "trip" else "drive")
        if payload.commute
        else ("drive" if payload.mode == "trip" else prefs.commute())
    )
    closet = graph.Closet(
        items, comfort=prefs.comfort(),
        commute=eff_commute,
        thermal_underlayer=prefs.thermal_underlayer(),
    )
    res = plan.build_plan(
        closet, days, occasion=payload.occasion,
        weights=weights, worn=worn, mode=payload.mode,
        seed=payload.seed, use_llm=payload.use_llm,
        must_ids=payload.must_ids,
    )
    res["n_items_in_closet"] = len(items)
    res["commute"] = eff_commute
    if wmeta:
        res["weather_meta"] = wmeta

    if res.get("ok") and not res.get("n_planned"):
        res["diag"] = closet.diagnose(float(days[0].get("temp") or 20), payload.occasion)
    return res


@router.get("/api/plan/week")
def api_plan_week(days: int = 7, occasion: Optional[str] = None,
                  start: Optional[str] = None, mode: str = "week",
                  commute: Optional[str] = None):
    """GET 版，方便直接用浏览器试（?days=7&mode=trip&start=2026-10-01）。"""
    return api_plan(PlanIn(mode=mode, n_days=days, occasion=occasion, start=start, commute=commute))
