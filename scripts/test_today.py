# -*- coding: utf-8 -*-
"""今日推荐 + 反馈学习自检（隔离临时库，绝不触碰真实 data/closet.db）。

    python scripts/test_today.py --out today.out.txt
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, outfits  # noqa: E402
from app.engine import graph, rules  # noqa: E402
from app.models import insert_item  # noqa: E402

LINES: list[str] = []


def say(s: str = "") -> None:
    LINES.append(s)


def _seed_fixture_wardrobe(conn) -> None:
    items = [
        # L1 内搭
        {"name": "白色棉质T恤", "slot": "L1", "category": "T恤", "color_main": "白", "color_hex": "#F5F5F2", "is_neutral": 1, "formality": 2, "thickness": 2, "warmth": 1, "temp_min": 15, "temp_max": 34, "collar": "圆领", "sleeve": "短袖", "fit": "合身"},
        {"name": "黑色棉质T恤", "slot": "L1", "category": "T恤", "color_main": "黑", "color_hex": "#222222", "is_neutral": 1, "formality": 2, "thickness": 2, "warmth": 1, "temp_min": 15, "temp_max": 34, "collar": "圆领", "sleeve": "短袖", "fit": "合身"},
        {"name": "浅灰长袖T恤", "slot": "L1", "category": "T恤", "color_main": "灰", "color_hex": "#9E9E9E", "is_neutral": 1, "formality": 2, "thickness": 2, "warmth": 2, "temp_min": 10, "temp_max": 28, "collar": "圆领", "sleeve": "长袖", "fit": "宽松"},
        {"name": "白牛津衬衫", "slot": "L1", "category": "衬衫", "color_main": "白", "color_hex": "#FFFFFF", "is_neutral": 1, "formality": 3, "thickness": 2, "warmth": 2, "temp_min": 12, "temp_max": 30, "collar": "翻领", "sleeve": "长袖", "fit": "合身"},
        {"name": "米白薄针织", "slot": "L1", "category": "薄针织", "color_main": "米白", "color_hex": "#EDE8DC", "is_neutral": 1, "formality": 3, "thickness": 2, "warmth": 2, "temp_min": 12, "temp_max": 26, "collar": "圆领", "sleeve": "长袖", "fit": "合身"},
        # L2 中间层
        {"name": "藏青连帽卫衣", "slot": "L2", "category": "卫衣", "color_main": "藏青", "color_hex": "#1F2E46", "is_neutral": 1, "formality": 2, "thickness": 4, "warmth": 4, "temp_min": 5, "temp_max": 20, "collar": "连帽", "sleeve": "长袖", "fit": "宽松"},
        {"name": "深灰针织套头衫", "slot": "L2", "category": "毛衣", "color_main": "深灰", "color_hex": "#52555A", "is_neutral": 1, "formality": 3, "thickness": 3, "warmth": 4, "temp_min": 5, "temp_max": 18, "collar": "圆领", "sleeve": "长袖", "fit": "宽松"},
        {"name": "深蓝牛仔衬衫", "slot": "L2", "category": "厚衬衫", "color_main": "牛仔蓝", "color_hex": "#3B5978", "is_neutral": 0, "formality": 2, "thickness": 3, "warmth": 3, "temp_min": 10, "temp_max": 24, "collar": "翻领", "sleeve": "长袖", "fit": "宽松"},
        # L3 外层
        {"name": "黑色皮质夹克", "slot": "L3", "category": "皮衣", "color_main": "黑", "color_hex": "#1E1E1E", "is_neutral": 1, "formality": 3, "thickness": 4, "warmth": 6, "temp_min": 2, "temp_max": 22, "collar": "翻领", "sleeve": "长袖", "fit": "宽松"},
        {"name": "卡其通勤风衣", "slot": "L3", "category": "风衣", "color_main": "卡其", "color_hex": "#C2A882", "is_neutral": 1, "formality": 4, "thickness": 4, "warmth": 6, "temp_min": 5, "temp_max": 22, "collar": "翻领", "sleeve": "长袖", "fit": "宽松"},
        {"name": "深灰羊毛大衣", "slot": "L3", "category": "大衣", "color_main": "深灰", "color_hex": "#4A4A4A", "is_neutral": 1, "formality": 4, "thickness": 5, "warmth": 8, "temp_min": 0, "temp_max": 16, "collar": "翻领", "sleeve": "长袖", "fit": "宽松"},
        # L4 下装
        {"name": "浅蓝阔腿牛仔裤", "slot": "L4", "category": "牛仔裤", "color_main": "天蓝", "color_hex": "#6E9BC5", "is_neutral": 0, "formality": 2, "thickness": 3, "warmth": 0, "temp_min": 0, "temp_max": 32},
        {"name": "深灰西装长裤", "slot": "L4", "category": "西裤", "color_main": "深灰", "color_hex": "#4E5156", "is_neutral": 1, "formality": 3, "thickness": 3, "warmth": 0, "temp_min": 0, "temp_max": 30},
        {"name": "灰色宽松运动裤", "slot": "L4", "category": "运动裤", "color_main": "灰", "color_hex": "#8D9094", "is_neutral": 1, "formality": 1, "thickness": 3, "warmth": 0, "temp_min": 2, "temp_max": 28},
        {"name": "卡其直筒休闲裤", "slot": "L4", "category": "休闲裤", "color_main": "卡其", "color_hex": "#B79E7A", "is_neutral": 1, "formality": 3, "thickness": 2, "warmth": 0, "temp_min": 10, "temp_max": 34},
        # L5 鞋
        {"name": "米白拼接运动鞋", "slot": "L5", "category": "运动鞋", "color_main": "米白", "color_hex": "#EAE6DD", "is_neutral": 1, "formality": 2, "thickness": 2, "warmth": 0, "temp_min": 0, "temp_max": 34},
        {"name": "灰白网面运动鞋", "slot": "L5", "category": "运动鞋", "color_main": "灰白", "color_hex": "#D8DADC", "is_neutral": 1, "formality": 2, "thickness": 2, "warmth": 0, "temp_min": 5, "temp_max": 35},
        {"name": "黑色德比皮鞋", "slot": "L5", "category": "皮鞋", "color_main": "黑", "color_hex": "#1C1C1C", "is_neutral": 1, "formality": 4, "thickness": 3, "warmth": 0, "temp_min": 0, "temp_max": 30},
    ]
    for it in items:
        insert_item(conn, it)
    conn.commit()


def _outermost_top_id(full_items: list[dict]) -> int | None:
    tops = [it for it in full_items if it.get("slot") in rules.TOP_SLOTS]
    if not tops:
        return None
    outer = max(tops, key=lambda it: rules.LAYER_ORDER.index(it["slot"]))
    return int(outer["id"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    args = ap.parse_args()

    orig_data, orig_db, orig_img = db.DATA_DIR, db.DB_PATH, db.IMG_DIR
    fails = 0
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        db.DATA_DIR = td
        db.DB_PATH = td / "closet.db"
        db.IMG_DIR = td / "images"
        db.init_db()

        conn = db.get_conn()
        try:
            _seed_fixture_wardrobe(conn)
            items = db.load_items(conn, "owned")
            say(f"隔离测试衣橱单品 {len(items)} 件")

            closet = graph.Closet(items)
            by_id = {it["id"]: it for it in items}
            weights = outfits.load_weights(conn)
            worn = outfits.recent_wear_map(conn)

            for temp, occ in ((20, "通勤"), (8, "通勤"), (16, None), (22, None), (30, "休闲")):
                res = outfits.recommend(closet, temp, occ, weights, worn, n=3, seed=7)
                say()
                say(f"══ {temp}℃ {occ or '不限'} ══  核心组合 {res['cores']} 个"
                    f"（叠穿变体 {res['variants']} 套），选出 {len(res['outfits'])} 套")

                if not res["outfits"]:
                    d = closet.diagnose(temp, occ)
                    if d["kind"] in ("missing_layer", "too_cold"):
                        say(f"  （{temp}℃ 组合不出搭配 —— {d['kind']}：{d['hint']}）")
                    else:
                        fails += 1
                        say(f"  FAIL 这个温度排不出来，但原因说不清：{d['kind']} / {d['hint']}")
                    continue

                seen_sets = []
                for i, o in enumerate(res["outfits"], 1):
                    ids = [it["id"] for it in o["items"]]
                    full_items = [by_id[iid] for iid in ids]
                    names = " ＋ ".join(it["name"] for it in o["items"])
                    say(f"  {i}. [{o['score']} 分] {names}")
                    say(f"     {o['reason']}")
                    for n in o.get("notes") or []:
                        say(f"     ! {n}")

                    err = graph.rules.outfit_ok(full_items, temp, occ, comfort=closet.comfort)
                    if err:
                        fails += 1
                        say(f"     FAIL 这套居然不合法：{err}")
                    if len(set(ids)) != len(ids):
                        fails += 1
                        say("     FAIL 同一件出现了两次")

                    # 按 26℃ 穿衣法则口径：只比最外层上装 + L4/L5/L4I 的温度上限，
                    # 下限只校验直接暴露在外的 L4/L5。
                    outer_top_id = _outermost_top_id(full_items)
                    for full in full_items:
                        slot = full.get("slot")
                        tmax, tmin = full.get("temp_max"), full.get("temp_min")
                        if (slot in ("L4", "L5", "L4I") or int(full["id"]) == outer_top_id):
                            if tmax is not None and tmax < temp:
                                fails += 1
                                say(f"     FAIL「{full['name']}」最高只到 {tmax}℃，"
                                    f"不该作为最外层/暴露层出现在 {temp}℃")
                        if slot in ("L4", "L5") and tmin is not None and tmin > temp:
                            fails += 1
                            say(f"     FAIL「{full['name']}」最低 {tmin}℃，"
                                f"不该出现在 {temp}℃")

                    for prev in seen_sets:
                        inter = len(set(ids) & set(prev))
                        if inter > len(ids) - 2:
                            fails += 1
                            say(f"     FAIL 与上一套只差 {len(ids) - inter} 件，太像了")
                    seen_sets.append(ids)

            # ── 空态必须能自证 ──
            say()
            say("══ 空态诊断（算不出搭配时，要说清卡在哪一层）══")
            for temp in (0, -8, 40):
                n = closet.count_cores(temp)
                d = closet.diagnose(temp)
                say(f"  {temp}℃ → {n} 套 · {d['kind']} · 叠层上限 {d['max_stack']}")
                say(f"     {d['hint']}")
                for l in d["layers"]:
                    flag = "必需" if l["required"] else "可选"
                    say(f"       {l['name']:<4} {flag}  合格 {l['eligible']}/{l['pool']}")
                if n == 0 and not d["hint"]:
                    fails += 1
                    say("     FAIL 空态没有给出诊断")
                if n > 0 and d["kind"] == "missing_layer":
                    fails += 1
                    say("     FAIL 有搭配却报告缺层")

            # ── 反馈学习闭环（全部在临时库完成）──
            say()
            say("══ 反馈学习闭环 ══")
            res = outfits.recommend(closet, 20, "通勤", weights, worn, n=1, seed=7)
            if not res["outfits"]:
                fails += 1
                say("  FAIL 20℃ 通勤没有搭配，无法验证反馈闭环")
            else:
                o = res["outfits"][0]
                ids = outfits.save_outfits(conn, [o], 20, "通勤")
                oid = ids[0]
                conn.commit()

                before = o["score"]
                before_w = outfits.load_weights(conn)
                targets = [it["id"] for it in o["items"]]
                b0 = [round(before_w["item"].get(i, 0.5), 3) for i in targets]

                say(f"  被否掉的这套（outfit_id={oid}，{before} 分）："
                    + " ＋ ".join(it["name"] for it in o["items"]))
                say(f"  反馈前权重的后验均值：{b0}")

                outfits.apply_feedback(conn, oid, "rejected")

                after_w = outfits.load_weights(conn)
                a0 = [round(after_w["item"].get(i, 0.5), 3) for i in targets]
                say(f"  反馈后权重的后验均值：{a0}")
                if all(a < b for a, b in zip(a0, b0)):
                    say("  ok   所有单品权重都下降了（拒绝 → beta +1）")
                else:
                    fails += 1
                    say("  FAIL 权重没下降")

                res2 = outfits.recommend(closet, 20, "通勤", after_w, worn, n=3, seed=7)
                if res2["outfits"]:
                    top = res2["outfits"][0]
                    same = {it["id"] for it in top["items"]} == set(targets)
                    say(f"  重新推荐第 1 名：{top['score']} 分，"
                        f"{'还是被否的那一套' if same else '＋'.join(it['name'] for it in top['items'])}")
                    rejected_back = next((x for x in res2["outfits"]
                                          if {it["id"] for it in x["items"]} == set(targets)), None)
                    if same:
                        fails += 1
                        say("  FAIL 被否的组合还排第一")
                    elif rejected_back is not None:
                        say(f"  ok   被否的组合掉到第 {res2['outfits'].index(rejected_back) + 1} 名，"
                            f"分数 {rejected_back['score']} < {before}")
                    else:
                        say("  ok   被否的组合直接被挤出前三")
                else:
                    fails += 1
                    say("  FAIL 反馈之后推荐不出任何搭配")
        finally:
            conn.close()
            db.DATA_DIR, db.DB_PATH, db.IMG_DIR = orig_data, orig_db, orig_img

    say()
    say("=" * 58)
    say(f"失败项：{fails}" + ("  全部通过" if fails == 0 else "  ← 需要修"))

    text = "\r\n".join(LINES)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"written: {args.out}  ({fails} failures)")
    else:
        print(text)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
