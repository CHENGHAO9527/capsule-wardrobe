# -*- coding: utf-8 -*-
"""旅行试删（少带件）与打包清单生成。"""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Optional

from ..engine import rules
from .common import SLOT_LABEL, SLOT_ORDER, WEAR_CAP, _l1_need, _l2_need
from .solver import _assign_l1, _l1_domain


def _can_serve(by_id: dict, temps: list[float], items: set[int],
               occasion: Optional[str] = None,
               base_ok: Optional[list] = None,
               cap_gate: bool = True,
               comfort: Optional[float] = None,
               commute: str = "drive",
               thermal_underlayer: bool = False) -> bool:
    """只带 `items` 这些衣服，这几天还能不能每天各一套、而且穿得住。"""
    subset = [by_id[i] for i in sorted(items) if i in by_id]
    if not subset:
        return False

    cap = max(1, int(WEAR_CAP.get("L1", 2)))
    n_l1 = sum(1 for it in subset if it["slot"] == "L1")

    domains: list = [
        _l1_domain(subset, t, occasion, comfort, commute=commute,
                   thermal_underlayer=thermal_underlayer) or None
        for t in temps
    ]
    if base_ok is not None:
        for i, d in enumerate(domains):
            if d is None and i < len(base_ok) and base_ok[i]:
                return False
    serve_days = [d for d in domains if d]
    if not serve_days:
        return True
    if not cap_gate:
        return True
    if n_l1 * cap < len(serve_days):
        return False
    return _assign_l1(domains, cap)


def _keep_floor(slot: str, n_days: int, coldest: Optional[float] = None,
                comfort: Optional[float] = None,
                base_warmth: float = 0.0) -> int:
    """常识下限：有些东西再省也不该省。"""
    if slot == "L1":
        return _l1_need(n_days)
    if slot == "L2":
        return _l2_need(n_days)
    if slot == "L4":
        return 2 if n_days >= 4 else 1
    if slot == "L5":
        return 1
    if slot == "TOP":
        if coldest is None:
            return 0
        need = rules.comfort_of(comfort) - float(coldest)
        return 1 if need > base_warmth else 0
    return 0


def _l1_warmths(by_id: dict, pool) -> list[float]:
    """这批件里内搭的保暖值列表。"""
    out: list[float] = []
    for iid in pool:
        it = by_id.get(int(iid)) or {}
        if it.get("slot") == "L1":
            out.append(rules.warmth(it))
    return out


def _toppers_warm_enough(by_id: dict, pool, coldest: Optional[float]) -> int:
    """这批件里，最冷那天真的穿得上的中间层/外层有几件。"""
    if coldest is None:
        return 0
    n = 0
    for iid in pool:
        it = by_id.get(int(iid)) or {}
        if it.get("slot") in ("L2", "L3") and rules.item_temp_ok(it, float(coldest)):
            n += 1
    return n


def shrink(by_id: dict, temps: list[float], items: set[int],
           used_days: Optional[dict] = None,
           occasion: Optional[str] = None,
           max_rounds: int = 4,
           warms: Optional[list[float]] = None,
           protect: Optional[set] = None,
           comfort: Optional[float] = None,
           commute: str = "drive",
           thermal_underlayer: bool = False) -> tuple[set[int], list[int]]:
    """逐件试删：能从打包清单里拿掉的就拿掉。"""
    items = set(int(i) for i in items)
    used_days = used_days or {}
    protect = {int(i) for i in (protect or set())}
    n_days = len(temps)
    coldest = min(warms or temps) if (warms or temps) else None
    dropped: list[int] = []

    def slot_of(iid: int) -> str:
        return str((by_id.get(iid) or {}).get("slot") or "")

    base: dict[str, int] = defaultdict(int)
    for iid in items:
        base[slot_of(iid)] += 1
    floors = {
        "L1": min(_keep_floor("L1", n_days), base["L1"]),
        "L2": min(_keep_floor("L2", n_days), base["L2"]),
        "L4": min(_keep_floor("L4", n_days), base["L4"]),
        "L5": min(_keep_floor("L5", n_days), base["L5"]),
        "TOP": min(_keep_floor("TOP", n_days, coldest, comfort,
                               max(_l1_warmths(by_id, items), default=0.0)),
                   _toppers_warm_enough(by_id, items, coldest)),
    }

    def floor_ok(pool: set[int]) -> bool:
        cnt: dict[str, int] = defaultdict(int)
        for iid in pool:
            cnt[slot_of(iid)] += 1
        if (cnt["L1"] < floors["L1"] or cnt["L2"] < floors["L2"]
                or cnt["L4"] < floors["L4"] or cnt["L5"] < floors["L5"]):
            return False
        if _toppers_warm_enough(by_id, pool, coldest) < floors["TOP"]:
            return False
        return True

    def order(u: set[int]) -> list[int]:
        return sorted(u, key=lambda i: (len(used_days.get(i) or []), i))

    judge = list(warms) if warms else list(temps)
    _base_sub = [by_id[i] for i in sorted(items) if i in by_id]
    base_ok = [
        bool(_l1_domain(_base_sub, t, occasion, comfort, commute=commute,
                        thermal_underlayer=thermal_underlayer))
        for t in judge
    ]
    _cap = max(1, int(WEAR_CAP.get("L1", 2)))
    _n_l1 = sum(1 for iid in items if slot_of(iid) == "L1")
    cap_gate = _n_l1 * _cap >= sum(1 for d in base_ok if d)

    for _ in range(max_rounds):
        changed = False
        for iid in order(items):
            if iid in protect:
                continue
            trial = items - {iid}
            if not trial:
                continue
            if not floor_ok(trial):
                continue
            if _can_serve(by_id, judge, trial, occasion, comfort=comfort,
                          base_ok=base_ok, cap_gate=cap_gate,
                          commute=commute, thermal_underlayer=thermal_underlayer):
                items = trial
                dropped.append(iid)
                changed = True
        if not changed:
            break
    return items, dropped


def _packing(closet, item_days: dict[int, list[str]],
             extra_ids: Optional[Iterable[int]] = None) -> tuple[list[dict], list[dict]]:
    """打包清单 = 排布里穿过的每一件 + 必带但未穿上的「备着」件。"""
    by_id = {int(it["id"]): it for it in closet.items}
    rows = []
    seen: set[int] = set()
    for iid, ds in item_days.items():
        it = by_id.get(int(iid))
        if not it:
            continue
        seen.add(int(iid))
        rows.append({
            "id": int(iid), "name": it.get("name"), "slot": it.get("slot"),
            "category": it.get("category"), "color_main": it.get("color_main"),
            "color_hex": it.get("color_hex"), "is_neutral": it.get("is_neutral"),
            "img_display": it.get("img_display"),
            "days": ds, "wear_count": len(ds),
        })
    for iid in (extra_ids or ()):
        iid = int(iid)
        if iid in seen:
            continue
        it = by_id.get(iid)
        if not it:
            continue
        seen.add(iid)
        rows.append({
            "id": iid, "name": it.get("name"), "slot": it.get("slot"),
            "category": it.get("category"), "color_main": it.get("color_main"),
            "color_hex": it.get("color_hex"), "is_neutral": it.get("is_neutral"),
            "img_display": it.get("img_display"),
            "days": [], "wear_count": 0, "must_only": True,
        })
    rows.sort(key=lambda r: (SLOT_ORDER.index(r["slot"]) if r["slot"] in SLOT_ORDER else 9,
                             -r["wear_count"], r.get("name") or ""))
    groups = []
    for slot in SLOT_ORDER:
        g = [r for r in rows if r["slot"] == slot]
        if g:
            groups.append({"slot": slot, "name": SLOT_LABEL.get(slot, slot), "items": g})
    return rows, groups
