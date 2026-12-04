# -*- coding: utf-8 -*-
"""贪心排布、贴身层可用域回溯求解与修复。"""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Optional

from ..engine import graph, rules
from .common import (
    L2_WEAR_CAP,
    NO_ADJACENT,
    WEAR_CAP,
    _bottoms,
    _cand_items,
    _core,
    _ids,
    _l1_need,
    _l2_need,
    _look,
    _warm_short,
    wear_cap,
)

# 精简过程中缓存 "这批衣服在这个温度下，贴身层有哪几件真能穿"
_DOMAIN_CACHE: dict[tuple, frozenset] = {}
_DOMAIN_CACHE_MAX = 96

# 重复穿提示标记（必须逐字是文案里的子串）
REPEAT_WARN_MARK = "得重复穿"
L1_REPEAT_MARK = "内搭不够换"
L1_REPEAT_MARK_ALT = "内搭得带够"
L2_REPEAT_MARK = "中间层得带够"


def _is_l1_repeat(w: str) -> bool:
    """这句是不是「内搭轮不过来」。`_repair_l1` 修好后只该撤这一类。"""
    return L1_REPEAT_MARK in w or L1_REPEAT_MARK_ALT in w


def _drop_l1_repeat(warns: list[str]) -> list[str]:
    """只撤内搭那句，不动中间层那句。"""
    return [w for w in warns if not _is_l1_repeat(w)]


def _wear_violations(cand: dict, i: int, chosen: list, counts: dict) -> int:
    """这套衣服在第 i 天穿，违反"贴身层穿着规矩"几次。"""
    v = 0
    for it in cand.get("items") or []:
        slot = it.get("slot")
        iid = int(it["id"])
        if slot in NO_ADJACENT:
            for j in (i - 1, i + 1):
                if 0 <= j < len(chosen) and chosen[j]:
                    if any(int(x["id"]) == iid
                           for x in (chosen[j].get("items") or [])
                           if x.get("slot") in NO_ADJACENT):
                        v += 1
        cap = wear_cap(it)
        if cap:
            n = int(counts.get(iid, 0))
            if n >= cap:
                v += 1 + (n - cap)
    return v


def _cost(cand: dict, used_looks: dict, used_cores: dict, used_bottoms: dict,
          item_days: dict, chosen: list, i: int, counts: dict,
          warm: float, must_pending: Optional[set] = None,
          comfort: Optional[float] = None,
          commute: str = "drive") -> tuple:
    """返回 `(保暖缺口, 其余代价)` —— 越小越好。"""
    gap = _warm_short(cand, warm, comfort, commute=commute)
    ids = _ids(cand)
    cost = 0.0

    cost += 60.0 * _wear_violations(cand, i, chosen, counts)

    for _it in cand.get("items") or []:
        _slot = _it.get("slot")
        if _slot in ("L1", "L2"):
            _n = int(counts.get(int(_it["id"]), 0))
            # L1 内搭每天换，L2 秋冬中层可连穿 2~3 天，权重放轻
            cost += (4.0 if _slot == "L1" else 6.0) * _n * _n

    cost += 24.0 * used_looks.get(_look(cand), 0)
    cost += 8.0 * used_cores.get(_core(cand), 0)
    cost += 1.5 * used_bottoms.get(_bottoms(cand), 0)

    for _it in cand.get("items") or []:
        _slot = _it.get("slot")
        if _slot in ("L4", "L5"):
            _n = int(counts.get(int(_it["id"]), 0))
            cost += (2.2 if _slot == "L4" else 1.5) * _n * _n

    cost += 1.5 * len([x for x in ids if x not in item_days])
    cost -= float(cand.get("score") or 0.0) * 0.06

    if must_pending:
        cost -= 30.0 * sum(1 for x in ids if x in must_pending)
    return (gap, cost)


def _greedy(pools: list[list[dict]], temps: list[float], warms: list[float],
            keys: list[str], must: Optional[Iterable[int]] = None,
            comfort: Optional[float] = None,
            commute: str = "drive") -> dict:
    """逐天挑一套，并把"每件衣服被排在第几天"记下来。"""
    n = len(pools)
    order = sorted(range(n), key=lambda i: (len(pools[i]), -abs(warms[i] - 18.0), i))

    _pool_l1 = {int(_it["id"]) for _pl in pools for _c in _pl
                for _it in _cand_items(_c) if _it.get("slot") == "L1"}

    used_looks: dict[tuple, int] = {}
    used_cores: dict[tuple, int] = {}
    used_bottoms: dict[tuple, int] = {}
    item_days: dict[int, list[str]] = defaultdict(list)
    chosen: list = [None] * n
    warns: list[str] = []
    thin_days: list[tuple[int, float, bool]] = []
    repeat_days: list[int] = []
    repeat_caps: set[int] = set()
    must_pending: set[int] = {int(i) for i in (must or ())}

    for i in order:
        opts = pools[i]
        if not opts:
            warns.append(f"第 {i + 1} 天（{temps[i]:g}℃）算不出任何搭配 —— "
                         f"看衣橱体检里缺哪一层。")
            continue
        counts = {k: len(v) for k, v in item_days.items()}
        pick = min(opts, key=lambda c: _cost(c, used_looks, used_cores, used_bottoms,
                                            item_days, chosen, i, counts, warms[i],
                                            must_pending, comfort, commute=commute))
        chosen[i] = pick
        look = _look(pick)
        core = _core(pick)
        bot = _bottoms(pick)
        used_looks[look] = used_looks.get(look, 0) + 1
        used_cores[core] = used_cores.get(core, 0) + 1
        used_bottoms[bot] = used_bottoms.get(bot, 0) + 1
        for iid in _ids(pick):
            item_days[iid].append(keys[i] if i < len(keys) else "")
            must_pending.discard(iid)
        if _wear_violations(pick, i, chosen, counts):
            repeat_days.append(i)
            for _it in _cand_items(pick):
                _c = wear_cap(_it)
                if _c and int(counts.get(int(_it["id"]), 0)) >= _c:
                    repeat_caps.add(_c)
        if _warm_short(pick, warms[i], comfort, commute=commute):
            thin_days.append((i, warms[i],
                              not any(not _warm_short(c, warms[i], comfort, commute=commute)
                                      for c in opts)))

    if repeat_days:
        _n_rep = len(repeat_days)
        if WEAR_CAP["L1"] in repeat_caps:
            _need1 = _l1_need(n)
            if _pool_l1 and len(_pool_l1) < _need1:
                warns.append(
                    f"内搭不够换：这个温度下能当内搭的只有 {len(_pool_l1)} 件"
                    f"（标了「只能单穿」的一叠层就穿不上），"
                    f"而一件最多穿 {WEAR_CAP['L1']} 天、不连穿，"
                    f"{n} 天要 {_need1} 件才轮得开 —— 其中 {_n_rep} 天得重复穿。")
            else:
                warns.append(
                    f"内搭得带够 {_need1} 件"
                    f"（一件最多穿 {WEAR_CAP['L1']} 天、不连穿）"
                    f" —— 其中 {_n_rep} 天得重复穿。")
        if L2_WEAR_CAP in repeat_caps:
            warns.append(
                f"中间层得带够 {_l2_need(n)} 件"
                f"（一件最多穿 {L2_WEAR_CAP} 天） —— 其中 {_n_rep} 天得重复穿。")
        if not repeat_caps:
            warns.append(
                f"内搭得带够 {_l1_need(n)} 件 —— 其中 {_n_rep} 天得重复穿。")

    if thin_days:
        where = "、".join(f"第 {i + 1} 天（最冷 {t:g}℃）" for i, t, _cg in thin_days[:4])
        if len(thin_days) > 4:
            where += " 等"
        if any(cg for _i, _t, cg in thin_days):
            warns.append(f"{where}只排出一件上装 —— 那天偏凉，"
                         f"但你衣橱里能加的那一层（中间层 / 外层）扛不住它，"
                         f"所以只能这么穿。想稳一点就添一件能穿到 "
                         f"{min(t for _i, t, _cg in thin_days):g}℃ 的外套。")
        else:
            warns.append(f"{where}只排出一件上装，偏凉 —— 加一件中间层或外套更稳。")

    return {"chosen": chosen, "used_looks": used_looks, "used_cores": used_cores,
            "item_days": item_days, "thin_days": thin_days,
            "must_left": must_pending,
            "warns": list(dict.fromkeys(warns))}


def _l1_domain(subset: list[dict], temp: float,
               occasion: Optional[str],
               comfort: Optional[float] = None,
               commute: str = "drive",
               thermal_underlayer: bool = False) -> frozenset:
    """只有 `subset` 这些衣服时，在该温度下贴身层真能成套穿出门的 id 集合。"""
    key = (tuple(sorted(int(it["id"]) for it in subset)),
           round(float(temp), 2), occasion or "",
           rules.comfort_of(comfort),
           rules.normalize_commute(commute, "drive"),
           bool(thermal_underlayer))
    hit = _DOMAIN_CACHE.get(key)
    if hit is not None:
        return hit

    out: set[int] = set()
    try:
        sub = graph.Closet(
            subset, comfort=comfort,
            commute=commute,
            thermal_underlayer=thermal_underlayer,
        )
        for it in sub.items:
            if it["slot"] != "L1":
                continue
            if sub.count_paths(temp, occasion, must={"L1": it}, limit=1) > 0:
                out.add(int(it["id"]))
    except Exception:
        out = set()

    res = frozenset(out)
    if len(_DOMAIN_CACHE) > _DOMAIN_CACHE_MAX:
        _DOMAIN_CACHE.clear()
    _DOMAIN_CACHE[key] = res
    return res


def _solve_l1(domains: list, cap: int, budget: int = 20000) -> Optional[list[int]]:
    """按天给贴身层排班：每天挑一件，不连穿、单件不超 cap 天。"""
    n = len(domains)
    if not n:
        return []
    counts: dict[int, int] = defaultdict(int)
    used: list[int] = [0] * n
    nodes = [0]

    def dfs(i: int) -> bool:
        if i == n:
            return True
        nodes[0] += 1
        if nodes[0] > budget:
            return False
        if domains[i] is None:
            return dfs(i + 1)
        prev = used[i - 1] if i else 0
        for iid in sorted(domains[i], key=lambda x: (counts[x], str(x))):
            if iid == prev or counts[iid] >= cap:
                continue
            counts[iid] += 1
            used[i] = iid
            if dfs(i + 1):
                return True
            counts[iid] -= 1
            used[i] = 0
        return False

    return list(used) if dfs(0) else None


def _assign_l1(domains: list, cap: int, budget: int = 20000) -> bool:
    """存在合规贴身层排班则 True。"""
    return _solve_l1(domains, cap, budget) is not None


def _pick_with_l1(pool: list[dict], l1_id: int, chosen: list, day: int,
                  warm: float, comfort: Optional[float] = None,
                  commute: str = "drive") -> Optional[dict]:
    """在当天候选里挑一套「内搭正好是 l1_id」且尽量不破坏保暖与轮换的搭配。"""
    others: dict[tuple, int] = {}
    seen_pairs: dict[tuple, int] = {}
    seen_l45: dict[int, int] = {}
    for j, c in enumerate(chosen):
        if j != day and c:
            k = _look(c)
            others[k] = others.get(k, 0) + 1
            b = _bottoms(c)
            seen_pairs[b] = seen_pairs.get(b, 0) + 1
            for it in c.get("items") or []:
                if it.get("slot") in ("L4", "L5"):
                    iid = int(it["id"])
                    seen_l45[iid] = seen_l45.get(iid, 0) + 1

    def _repeat(c: dict) -> float:
        rep = 1.5 * seen_pairs.get(_bottoms(c), 0)
        for it in c.get("items") or []:
            slot = it.get("slot")
            if slot in ("L4", "L5"):
                n = seen_l45.get(int(it["id"]), 0)
                rep += (2.2 if slot == "L4" else 1.5) * n * n
        return rep

    best, best_key = None, None
    for c in pool or []:
        if not any(it.get("slot") == "L1" and int(it["id"]) == l1_id
                   for it in c.get("items") or []):
            continue
        key = (_warm_short(c, warm, comfort, commute=commute),
               others.get(_look(c), 0), _repeat(c),
               -float(c.get("score") or 0.0))
        if best_key is None or key < best_key:
            best, best_key = c, key
    return best


def _recount_item_days(chosen: list, keys: list[str]) -> dict:
    """按最终排班重算每件单品穿在哪几天。"""
    out: dict[int, list[str]] = defaultdict(list)
    for i, c in enumerate(chosen):
        if not c:
            continue
        for iid in _ids(c):
            out[iid].append(keys[i] if i < len(keys) else "")
    return out


def _l1_issues(chosen: list) -> dict[int, tuple[int, bool]]:
    """复核最终排班里贴身层还剩哪些违规：item_id → (穿了几次, 有没有连穿)。"""
    days: dict[int, list[int]] = defaultdict(list)
    for i, c in enumerate(chosen):
        if not c:
            continue
        for it in c.get("items") or []:
            if it.get("slot") in NO_ADJACENT:
                days[int(it["id"])].append(i)
    cap = max(1, int(WEAR_CAP.get("L1", 2)))
    out: dict[int, tuple[int, bool]] = {}
    for iid, ds in days.items():
        adj = any(b - a == 1 for a, b in zip(ds, ds[1:]))
        if len(ds) > cap or adj:
            out[iid] = (len(ds), adj)
    return out


def _repair_l1(pools: list[list[dict]], chosen: list, keys: list[str],
               warms: list[float], comfort: Optional[float] = None,
               commute: str = "drive") -> int:
    """回头修贴身层：贪心排出来的可能超量，这里定点改掉。返回改了几套。"""
    n = len(chosen)
    if not n:
        return 0
    cap = max(1, int(WEAR_CAP.get("L1", 2)))

    if not _l1_issues(chosen):
        return 0

    domains: list = []
    for i, pool in enumerate(pools):
        warm = warms[i] if i < len(warms) else 20.0
        if not pool:
            domains.append(None)
            continue
        best_gap = min(_warm_short(c, warm, comfort, commute=commute) for c in pool)
        ids = {int(it["id"])
               for c in pool if _warm_short(c, warm, comfort, commute=commute) <= best_gap
               for it in c.get("items") or [] if it.get("slot") == "L1"}
        domains.append(frozenset(ids) or None)
    if not any(domains):
        return 0

    solution = _solve_l1(domains, cap)
    if solution is None:
        return 0

    swaps = 0
    for i, want in enumerate(solution):
        if not want or not chosen[i]:
            continue
        cur = {int(it["id"]) for it in chosen[i]["items"] if it.get("slot") == "L1"}
        if cur == {want}:
            continue
        warm = warms[i] if i < len(warms) else 20.0
        alt = _pick_with_l1(pools[i], want, chosen, i, warm, comfort, commute=commute)
        if alt is None:
            continue
        if _warm_short(alt, warm, comfort, commute=commute) > _warm_short(chosen[i], warm, comfort, commute=commute):
            continue
        chosen[i] = alt
        swaps += 1
    return swaps
