# -*- coding: utf-8 -*-
"""单日候选池生成：按「上衣栈 × 核心 × 命中必带」去重与保位。"""

from __future__ import annotations

from collections import defaultdict
import random
from typing import Iterable, Optional

from .. import outfits as rec
from ..engine import graph, rules
from .common import ENUM_LIMIT, POOL_MAX_LOOKS, VARIANTS_PER_LOOK, _look, _warm_short


def _day_pool(closet, temp: float, occasion: Optional[str], weights: dict,
              worn: dict, seed: Optional[int] = 0,
              limit: int = ENUM_LIMIT,
              max_looks: int = POOL_MAX_LOOKS,
              per_look: int = VARIANTS_PER_LOOK,
              score_temp: Optional[float] = None,
              must: Optional[Iterable[int]] = None) -> dict:
    """这一天的候选池：**按「看起来是不是同一套」去重**（上衣 × 下装 × 鞋）。"""
    comfort = getattr(closet, "comfort", None)
    cm = getattr(closet, "commute", "drive")
    thermal = getattr(closet, "thermal_underlayer", False)
    st = float(temp) if score_temp is None else float(score_temp)
    must_set = {int(i) for i in (must or ())}
    cores, variants = closet.core_and_variant(temp, occasion)
    rng = random.Random(seed)
    best: dict[tuple, tuple[float, dict, list[dict]]] = {}

    def hook(p: list[dict]) -> None:
        s = rec.score_outfit(
            p, st, occasion, weights, worn, set(), rng,
            commute=cm, comfort=comfort,
        )
        hit = frozenset(int(x["id"]) for x in p) & must_set if must_set else frozenset()
        k = (_look({"items": p}), graph.core_of(p), hit)
        cur = best.get(k)
        if cur is None or s["score"] > cur[0]:
            best[k] = (s["score"], s, list(p))

    closet.count_paths(temp, occasion, path_hook=hook, limit=limit)

    per: dict[tuple, list] = defaultdict(list)
    for (look, core_k, hit), row in best.items():
        per[(look, hit)].append(row)

    ranked = sorted(per.items(), key=lambda kv: (
        -max(r[0] for r in kv[1]),
        str(kv[0][0])))
    order = [k for k, _rows in ranked]

    if must_set:
        def _grp_gap(k: tuple) -> float:
            return _warm_short({"items": per[k][0][2]}, temp, comfort, commute=cm)

        keep: list[tuple] = []
        for mid in sorted(must_set):
            cands = [k for k in order if mid in k[1] and k not in keep]
            if not cands:
                continue
            keep.append(min(cands, key=lambda k: (_grp_gap(k),
                                                 -max(r[0] for r in per[k]))))
        keep_set = set(keep)
        order = keep + [k for k in order if k not in keep_set]

    picked: list[dict] = []
    for _k in order[:max_looks]:
        rows = per[_k]
        rows.sort(key=lambda r: -r[0])
        seen_l4: set = set()
        head: list = []
        tail: list = []
        for row in rows:
            key_l4 = tuple(sorted(int(it["id"]) for it in (row[2] or [])
                                  if it.get("slot") == "L4"))
            if key_l4 in seen_l4:
                tail.append(row)
            else:
                seen_l4.add(key_l4)
                head.append(row)
        for sc, s, p in (head + tail)[:per_look]:
            notes = list(s["cons"][:2])
            if cm == "bike":
                summary = rules.bike_layer_summary(p)
                if summary:
                    notes.insert(0, "三层分工：" + summary)
            if rules.needs_thermal_underlayer(p, temp, thermal):
                notes.insert(0, "偏冷，长裤里面记得配条秋裤")
            reason = rec.make_reason(p, s, st, occasion)
            if cm == "ebike" and temp <= rules.EBIKE_WIND_LINE and reason.endswith("）"):
                reason = reason[:-1] + "，电瓶车防风）"
            elif cm == "bike" and reason.endswith("）"):
                reason = reason[:-1] + ("，自行车三层）" if temp <= rules.BIKE_WIND_LINE else "，骑行透气）")
            picked.append({
                "score": sc,
                "path": p,
                "items": [rec.public_item(it) for it in p],
                "reason": reason,
                "notes": notes[:3],
            })

    return {"outfits": picked, "cores": cores, "variants": variants}
