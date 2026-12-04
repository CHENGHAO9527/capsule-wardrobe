# -*- coding: utf-8 -*-
"""行程提示、模型总结与多天排布主入口 build_plan。"""

from __future__ import annotations

from typing import Iterable, Optional

from ..engine import graph
from .common import (
    MODE_TRIP,
    MODE_WEEK,
    POOL_MAX_LOOKS,
    WEAR_CAP,
    _cand_items,
    _core,
    _l1_need,
    _look,
    _temp_of,
    _warm_of,
    weekday_of,
)
from .pool import _day_pool
from .shrink import _packing, shrink
from .solver import (
    REPEAT_WARN_MARK,
    _drop_l1_repeat,
    _greedy,
    _is_l1_repeat,
    _l1_issues,
    _recount_item_days,
    _repair_l1,
)


def _tips(plan_days: list[dict], rows: list[dict], mode: str,
          dropped: list[int], closet,
          must: Optional[set] = None, must_left: Optional[set] = None) -> list[str]:
    tips: list[str] = []
    temps = [d["temp"] for d in plan_days if d.get("temp") is not None]
    los = [d["tmin"] for d in plan_days if d.get("tmin") is not None]
    his = [d["tmax"] for d in plan_days if d.get("tmax") is not None]
    planned = [d for d in plan_days if d.get("outfit")]

    segs: list[str] = []
    for d in plan_days:
        s = d.get("seg")
        if s and (not segs or segs[-1] != s):
            segs.append(str(s))
    if len(segs) >= 2:
        tips.append(f"这趟分 {len(segs)} 段（{' → '.join(segs)}）—— "
                    f"但**箱子只有一份**：清单是按整趟行程一起算的，"
                    f"冷的那段叠穿、热的那段脱掉，用的是同一批衣服。")

    if must:
        by_id = {int(it["id"]): (it.get("name") or "") for it in closet.items}
        left = sorted(int(i) for i in (must_left or ()))
        used = sorted(int(i) for i in must if int(i) not in set(left))
        head = f"必带 {len(must)} 件"
        if used and left:
            tips.append(
                f"{head}：{'、'.join(by_id.get(i, '') for i in used)} "
                f"排进了这几天的穿搭；"
                f"{'、'.join(by_id.get(i, '') for i in left)} "
                f"这几天的搭配排不进它，照样放进箱子备着。")
        elif used:
            tips.append(f"{head}都排进穿搭了 —— "
                        f"{'、'.join(by_id.get(i, '') for i in used)}。")
        else:
            tips.append(
                f"{head}：{'、'.join(by_id.get(i, '') for i in left)} "
                f"这几天的温度都穿不上它，但还是给你塞进箱子了 —— "
                f"你要带的，就不替你省。")

    toppers = [r for r in rows if r["slot"] in ("L2", "L3")]
    top_names = "、".join(str(r.get("name") or "") for r in toppers[:2])

    if temps:
        lo_t = min(los) if los else min(temps)
        hi_t = max(his) if his else max(temps)
        if toppers and hi_t - lo_t >= 12:
            tips.append(f"行程里最冷 {lo_t}℃、最暖 {hi_t}℃，差 {hi_t - lo_t} 度 —— "
                        f"{top_names} 要选能随时脱、随手搭在胳膊上的穿法。")
        elif toppers and hi_t - lo_t >= 6:
            tips.append(f"一天里 {lo_t}~{hi_t}℃，{top_names} 一件就够应付 —— "
                        f"早晚套上，中午脱下来（**穿几层是按当天最冷那会儿算的**）。")
        elif not toppers and lo_t <= 17:
            tips.append(f"行程里最冷 {lo_t}℃，但这趟清单里没有能加的那一层"
                        f"（中间层 / 外套）—— 那几天只能靠单件内搭。"
                        f"怕冷就添一件扛得住 {lo_t}℃ 的薄外套。")
        if lo_t <= 5:
            if toppers:
                tips.append(f"最低 {lo_t}℃，外层要够厚 —— 只看这一条，别的都可以将就。")
            else:
                tips.append(f"最低 {lo_t}℃，而清单里没有能扛这个温度的外层 —— "
                            f"这一趟会很冷，先别急着定。")
        if hi_t >= 28:
            tips.append(f"最高 {hi_t}℃，内搭多带一件换洗最实用"
                        f"（这个温度用不上外套）。")

    wet = [d for d in plan_days if d.get("wet")]
    if wet:
        names = "、".join(str(d.get("weekday") or d.get("date")) for d in wet[:4])
        tips.append(f"{len(wet)} 天下雨（{names}）—— 带伞，鞋别挑浅色和麂皮的。")

    looks = [_look(d["outfit"]) for d in planned]
    n_looks = len(set(looks))

    if mode == MODE_TRIP and rows:
        n_days = len(planned)
        uses = sum(r["wear_count"] for r in rows)
        tips.append(f"带 {len(rows)} 件，{n_days} 天里上衣不重样 {n_looks} 天 —— "
                    f"平均每件出场 {round(uses / len(rows), 1)} 次。")
        once = [r for r in rows if r["wear_count"] == 1]
        if once and n_days > 3:
            tips.append(f"{len(once)} 件只出场一次（"
                        f"{'、'.join(r['name'] for r in once[:4])}"
                        f"{'…' if len(once) > 4 else ''}）—— 逐件试过拿掉，"
                        f"拿掉就凑不齐这几天的搭配，否则它们不会留在清单里。")
        n_l1 = sum(1 for r in rows if r["slot"] == "L1")
        tips.append(f"内搭带了 {n_l1} 件（{n_days} 天至少要 {_l1_need(n_days)} 件）—— "
                    f"一件最多穿 {WEAR_CAP['L1']} 天，且不连穿两天。")
    elif rows:
        msg = f"这 {len(planned)} 天用到 {len(rows)} 件衣服，上衣不重样 {n_looks} 天"
        once = [r for r in rows if r["wear_count"] == 1]
        if once and len(planned) > 3:
            msg += f"，其中 {len(once)} 件只出现一次"
        tips.append(msg + "。")

    if dropped:
        tips.append(f"试删掉了 {len(dropped)} 件：不带它们，这趟照样每天穿得不一样。")

    if len(planned) < len(plan_days):
        tips.append(f"有 {len(plan_days) - len(planned)} 天排不出搭配 —— "
                    f"不是没衣服，是那个温度下缺一个层位的合格单品。")

    dup = len(looks) - n_looks
    if dup:
        tips.append(f"有 {dup} 天跟别的天是同一件上衣（只换了裤子/鞋，那不算换了穿搭）——"
                    f" 这 {len(planned)} 天里只上过 {n_looks} 件上衣，"
                    f"想天天不一样就得再添上衣。")
    return tips


def _summary(plan_days: list[dict], rows: list[dict], mode: str) -> str:
    """给模型写的一句话总结（可选，失败静默）。"""
    from .. import vision
    body = []
    for d in plan_days:
        if not d.get("outfit"):
            continue
        items = "、".join(it.get("name") or "?" for it in d["outfit"]["items"])
        body.append(f"{d.get('weekday') or d.get('date')} {d.get('temp')}℃"
                    f"{' ' + d['text'] if d.get('text') else ''}：{items}")
    if len(body) < 2:
        return ""
    return vision.summarize_plan(body, rows, mode)


def build_plan(closet, days: list[dict], occasion: Optional[str] = None,
               weights: Optional[dict] = None, worn: Optional[dict] = None,
               mode: str = MODE_WEEK, seed: Optional[int] = 0,
               pool_size: int = POOL_MAX_LOOKS,
               use_llm: bool = True,
               must_ids: Optional[Iterable[int]] = None) -> dict:
    """排出多天的穿搭计划。

    执行顺序（HANDOVER #5 不可颠倒）：
      1. 每天各取候选池（_day_pool）
      2. 贪心排布（_greedy）
      3. 先回头修贴身层（_repair_l1）
      4. 旅行模式：逐件试删（shrink）→ 若有精简则重排
      5. 重排后再修一次贴身层（_repair_l1）并复核（_l1_issues）
    """
    mode = MODE_TRIP if mode == MODE_TRIP else MODE_WEEK
    weights = weights or {"item": {}, "pair": {}}
    worn = worn or {}
    days = [dict(d) for d in (days or []) if d]
    if not days:
        return {"ok": False, "reason": "没有可排的日期。", "days": [], "packing": [],
                "packing_groups": [], "tips": [], "warnings": []}

    have = {int(it["id"]) for it in closet.items}
    must = {int(i) for i in (must_ids or ())} & have
    comfort = getattr(closet, "comfort", None)
    commute = getattr(closet, "commute", "drive")
    thermal = getattr(closet, "thermal_underlayer", False)

    temps = [_temp_of(d) for d in days]
    warms = [_warm_of(d) for d in days]
    keys = [str(d.get("date") or "") for d in days]

    # ── 1. 每天各取候选池 ──
    pools: list[list[dict]] = []
    for i, d in enumerate(days):
        res = _day_pool(closet, warms[i], occasion, weights, worn, seed,
                        max_looks=pool_size, score_temp=temps[i], must=must)
        pools.append(res["outfits"])
        d["_cores"] = res["cores"]
        d["_variants"] = res["variants"]

    empty_days = [i for i, p in enumerate(pools) if not p]

    # ── 2. 贪心排一遍 ──
    g = _greedy(pools, temps, warms, keys, must, comfort=comfort, commute=commute)
    warns = list(g["warns"])
    cur_pools = pools

    # ── 3. 先修贴身层，再谈少带件 ──
    if _repair_l1(cur_pools, g["chosen"], keys, warms, comfort=comfort, commute=commute):
        g["item_days"] = _recount_item_days(g["chosen"], keys)
        warns = _drop_l1_repeat(warns)

    # ── 4. 旅行：逐件试删 + 按精简后衣橱重排 ──
    dropped: list[int] = []
    if mode == MODE_TRIP:
        used = {int(i) for i in g["item_days"]}
        if used:
            by_id = {int(it["id"]): it for it in closet.items}
            kept, dropped = shrink(by_id, temps, used, g["item_days"], occasion,
                                   warms=warms, protect=must, comfort=comfort,
                                   commute=commute, thermal_underlayer=thermal)
            if kept != used:
                sub = graph.Closet([by_id[i] for i in sorted(kept) if i in by_id],
                                   comfort=comfort, commute=commute,
                                   thermal_underlayer=thermal)
                pools2 = []
                for i, d in enumerate(days):
                    r2 = _day_pool(sub, warms[i], occasion, weights, worn, seed,
                                   max_looks=pool_size, score_temp=temps[i], must=must)
                    pools2.append(r2["outfits"])
                g2 = _greedy(pools2, temps, warms, keys, must, comfort=comfort, commute=commute)
                if (sum(1 for c in g2["chosen"] if c)
                        >= sum(1 for c in g["chosen"] if c)):
                    g = g2
                    cur_pools = pools2
                    warns = [w for w in warns if REPEAT_WARN_MARK not in w]
                    warns = list(dict.fromkeys(warns + list(g2["warns"])))
                else:
                    dropped = []

    # ── 5. 重排后再修一次贴身层并复核 ──
    if _repair_l1(cur_pools, g["chosen"], keys, warms, comfort=comfort, commute=commute):
        g["item_days"] = _recount_item_days(g["chosen"], keys)
        warns = _drop_l1_repeat(warns)

    issues = _l1_issues(g["chosen"])
    if issues and not any(_is_l1_repeat(w) for w in warns):
        n_ok = sum(1 for c in g["chosen"] if c)
        worst = max(issues.values(), key=lambda x: x[0])
        _avail = len({int(_it["id"]) for _pl in cur_pools for _c in _pl
                      for _it in _cand_items(_c) if _it.get("slot") == "L1"})
        _need_ok = _l1_need(n_ok)
        if _avail and _avail < _need_ok:
            warns.append(
                f"贴身层轮不过来：{len(issues)} 件内搭穿超了（最多的一件穿了 "
                f"{worst[0]} 天{'、还连穿了' if worst[1] else ''}）—— "
                f"{n_ok} 天要有 {_need_ok} 件才轮得开，而这个温度下能当内搭的"
                f"只有 {_avail} 件（其余标了「只能单穿」，一叠层就穿不上）。"
                f"想不重样，去「改字段」把标签改掉，或者再添两件。")
        else:
            warns.append(
                f"贴身层轮不过来：{len(issues)} 件内搭穿超了（最多的一件穿了 "
                f"{worst[0]} 天{'、还连穿了' if worst[1] else ''}）—— "
                f"{n_ok} 天至少要有 {_need_ok} 件内搭，而且每天都得留得出别的选择。")

    chosen = g["chosen"]
    item_days = g["item_days"]
    must_left = {int(i) for i in (g.get("must_left") or set())}
    rows, groups = _packing(closet, item_days, extra_ids=must_left)

    plan_days: list[dict] = []
    for i, d in enumerate(days):
        pick = chosen[i]
        plan_days.append({
            "date": d.get("date"), "weekday": d.get("weekday") or weekday_of(d.get("date")),
            "temp": d.get("temp"), "temp_am": d.get("temp_am"), "temp_pm": d.get("temp_pm"),
            "tmin": d.get("tmin"), "tmax": d.get("tmax"),
            "text": d.get("text") or "", "code": d.get("code"),
            "wet": bool(d.get("wet")), "precip": d.get("precip"),
            "seg": d.get("seg"),
            "cores": d.get("_cores"), "variants": d.get("_variants"),
            "outfit": pick,
            "empty_reason": None if pick else ("no_legal_outfit" if i in empty_days else "no_pick"),
        })

    planned = [d for d in plan_days if d["outfit"]]
    looks = [_look(d["outfit"]) for d in planned]
    worn_ids = {int(i) for i in item_days}
    tips = _tips(plan_days, rows, mode, dropped, closet,
                 must=must, must_left=must_left)
    summary = _summary(plan_days, rows, mode) if use_llm else ""

    def _name(i: int) -> str:
        return next((str(x.get("name") or "") for x in closet.items
                     if int(x["id"]) == int(i)), "")

    return {
        "ok": True, "mode": mode, "occasion": occasion,
        "commute": commute,
        "days": plan_days,
        "packing": rows,
        "packing_groups": groups,
        "n_days": len(plan_days), "n_planned": len(planned),
        "n_items": len(rows),
        "n_looks": len(set(looks)),
        "n_cores": len({_core(d["outfit"]) for d in planned}),
        "l1_cap": int(WEAR_CAP.get("L1", 2)),
        "l1_need": _l1_need(len(planned)),
        "must_ids": sorted(must),
        "must_used": sorted(must & worn_ids),
        "must_used_names": [_name(i) for i in sorted(must & worn_ids)],
        "must_backup": sorted(must_left),
        "must_backup_names": [_name(i) for i in sorted(must_left)],
        "dropped_count": len(dropped),
        "dropped": [r for r in (
            {"id": i, "name": _name(i)} for i in dropped)],
        "warnings": warns,
        "tips": tips,
        "summary": summary,
        "summary_used": bool(summary),
    }
