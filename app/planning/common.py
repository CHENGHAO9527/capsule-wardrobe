# -*- coding: utf-8 -*-
"""多天排布公共常量与口径辅助函数。"""

from __future__ import annotations

from datetime import date
from typing import Optional

from ..engine import graph, rules

SLOT_ORDER = ["L1", "L2", "L3", "L4I", "L4", "L5", "ACC"]
SLOT_LABEL = graph.SLOT_LABEL

MODE_WEEK = "week"
MODE_TRIP = "trip"

# 上装层 —— "换上衣才算换穿搭"就是在这三层上判断的。
TOP_LAYERS = ("L1", "L2", "L3")

L2_WEAR_CAP = 4          # 中间层重复上限（下面的表和 `_l2_need` 共用，防漂移）
WEAR_CAP_BY_CAT: dict[str, int] = {
    # L1 内搭：一天一换的量级
    "T恤": 2, "衬衫": 2, "薄针织": 2, "吊带": 2, "Polo衫": 2,
    # L2 中间层：比内搭能多穿一天 —— 卫衣不会穿一天就洗
    "厚衬衫": L2_WEAR_CAP, "卫衣": L2_WEAR_CAP, "毛衣": L2_WEAR_CAP,
    "针织开衫": L2_WEAR_CAP, "马甲": L2_WEAR_CAP,
}

# 取不到品类时的层位回落。
# ⚠️ **L3 故意不在这里** —— 外套连着穿不设上限，那正是"少带件"想要的结果。
WEAR_CAP: dict[str, int] = {"L1": 2}

# 不能连着两天穿同一件的层。同样只到贴身层：卫衣、外套、裤子连着穿两天太正常了。
NO_ADJACENT = ("L1",)

POOL_MAX_LOOKS = 24
VARIANTS_PER_LOOK = 3
ENUM_LIMIT = 6000

_WEEKDAY = ["一", "二", "三", "四", "五", "六", "日"]


def wear_cap(it: dict) -> int:
    """这件**最多穿几天**。**0 = 不限**（外套类）。"""
    cat = str(it.get("category") or "")
    if cat in WEAR_CAP_BY_CAT:
        return int(WEAR_CAP_BY_CAT[cat])
    return int(WEAR_CAP.get(str(it.get("slot") or ""), 0))


def weekday_of(date_str) -> str:
    try:
        d = date.fromisoformat(str(date_str)[:10])
    except (TypeError, ValueError):
        return ""
    return "周" + _WEEKDAY[d.weekday()]


def _ids(o: dict) -> list[int]:
    return [int(it["id"]) for it in (o.get("items") or [])]


def _core(o: dict) -> tuple:
    """一套搭配的核心 = 最外层上装 × 下装 × 鞋。"""
    return graph.core_of(o.get("items") or [])


def _look(o: dict) -> tuple:
    """一套搭配的「上衣栈」—— 判断"是不是换了穿搭"就用它。"""
    ids = [int(it["id"]) for it in (o.get("items") or [])
           if it.get("slot") in TOP_LAYERS]
    return tuple(sorted(ids))


def _cand_items(cand: dict) -> list[dict]:
    """候选里**带完整字段**的那份单品 —— 引擎判"暖不暖"必须用这份。"""
    return cand.get("path") or cand.get("items") or []


def _warm_short(cand: dict, warm: float,
                comfort: Optional[float] = None,
                commute: str = "drive") -> float:
    """这套上装在 `warm` 下**还差几度保暖**（0 = 够暖，含通勤风冷/产热修正）。"""
    tops = [it for it in _cand_items(cand)
            if it.get("slot") in TOP_LAYERS]
    eff_warm = float(warm) + rules.temp_adjust(warm, commute)
    need = rules.comfort_of(comfort) - eff_warm
    return max(0.0, need - rules.stack_warmth(tops))


def _bottoms(o: dict) -> tuple:
    """下装 + 鞋的组合 —— 在家排一周时用它让裤子和鞋也轮着穿。"""
    ids = [int(it["id"]) for it in (o.get("items") or [])
           if it.get("slot") in ("L4", "L5")]
    return tuple(sorted(ids))


def _layer_need(n_days: int, cap: int) -> int:
    """N 天要穿得住，这一层最少要几件（一件最多穿 `cap` 天）。"""
    cap = max(1, int(cap))
    return -(-max(0, int(n_days)) // cap)


def _l1_need(n_days: int) -> int:
    """N 天要穿得住，最少要几件内搭（一件最多穿 2 天）。"""
    return _layer_need(n_days, max(1, int(WEAR_CAP.get("L1", 2))))


def _l2_need(n_days: int) -> int:
    """N 天要穿得住，最少要几件中间层。"""
    return _layer_need(n_days, L2_WEAR_CAP)


def _temp_of(d: dict, default: float = 20.0) -> float:
    """这一天"出门那会儿"的温度。"""
    try:
        return float(d.get("temp"))
    except (TypeError, ValueError):
        return default


def _warm_of(d: dict, default: float = 20.0) -> float:
    """这一天"该按几度穿够"—— **用当天最低温**，不是平均也不是最高。"""
    for key in ("tmin", "temp"):
        v = d.get(key)
        if v is None:
            continue
        try:
            return float(v)
        except (TypeError, ValueError):
            continue
    return default


def days_from_weather(fc: dict, start: Optional[str] = None,
                      count: Optional[int] = None) -> list[dict]:
    """把 weather.forecast() 的结果转成 build_plan 要的 days。"""
    rows = list(fc.get("days") or [])
    if start:
        s = str(start)[:10]
        rows = [r for r in rows if str(r.get("date") or "")[:10] >= s]
    if count:
        try:
            rows = rows[:max(1, int(count))]
        except (TypeError, ValueError):
            pass
    return [dict(r) for r in rows]
