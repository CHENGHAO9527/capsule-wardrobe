"""验证烘干机次日放回、分层新鲜度、骑车防风/风冷与秋裤默认放宽。"""

from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["CLOSET_GATE"] = "off"
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from app import db, laundry, outfits, prefs  # noqa: E402
from app.engine import graph, rules  # noqa: E402
from app.main import app  # noqa: E402
from app.routes import today as today_routes  # noqa: E402


class PersonalRulesTest(unittest.TestCase):
    def setUp(self):
        today_routes.clear_today_cache()
        graph._CORE_CACHE.clear()
        self._tmp = tempfile.TemporaryDirectory()
        t = Path(self._tmp.name)
        self._orig_db = (db.DATA_DIR, db.IMG_DIR, db.DB_PATH)
        self._orig_laundry = (laundry.DATA_DIR, laundry.CONFIG_PATH, laundry._DEFAULT_CONFIG_PATH)
        self._orig_prefs = (prefs.DATA_DIR, prefs.CONFIG_PATH, prefs._DEFAULT_CONFIG_PATH)

        db.DATA_DIR = t
        db.IMG_DIR = t / "images"
        db.DB_PATH = t / "closet.db"
        db.init_db()

        laundry.DATA_DIR = t
        laundry.CONFIG_PATH = t / "laundry.json"
        laundry._DEFAULT_CONFIG_PATH = t / "laundry.json"

        prefs.DATA_DIR = t
        prefs.CONFIG_PATH = t / "prefs.json"
        prefs._DEFAULT_CONFIG_PATH = t / "prefs.json"

        self.client = TestClient(app)

    def tearDown(self):
        db.DATA_DIR, db.IMG_DIR, db.DB_PATH = self._orig_db
        laundry.DATA_DIR, laundry.CONFIG_PATH, laundry._DEFAULT_CONFIG_PATH = self._orig_laundry
        prefs.DATA_DIR, prefs.CONFIG_PATH, prefs._DEFAULT_CONFIG_PATH = self._orig_prefs
        self._tmp.cleanup()

    def test_dryer_auto_clear_next_day_and_legacy_compat(self):
        laundry.wash(11)
        self.assertEqual(laundry.ids(), {11})
        # 同一天仍在篮子里
        self.assertEqual(laundry.ids(today="2099-01-01"), set())

        # 关闭烘干机模式后，跨天也不清空
        prefs.save({"dryer_auto_clear": False})
        self.assertEqual(laundry.ids(today="2099-01-01"), {11})

        # 不带 day 字段的旧 JSON 不应被误清
        prefs.save({"dryer_auto_clear": True})
        conn = db.get_conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                ("state:laundry", json.dumps({"ids": [22, 33]})),
            )
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(laundry.ids(today="2099-01-01"), {22, 33})

    def test_layered_freshness_penalties(self):
        l1 = {"id": 1, "name": "白T", "slot": "L1", "is_neutral": 1, "formality": 2, "thickness": 2}
        l2 = {"id": 2, "name": "灰卫衣", "slot": "L2", "is_neutral": 1, "formality": 2, "thickness": 3}
        l3 = {"id": 3, "name": "黑夹克", "slot": "L3", "is_neutral": 1, "formality": 3, "thickness": 4}
        l4 = {"id": 4, "name": "牛仔裤", "slot": "L4", "is_neutral": 1, "formality": 2, "thickness": 3}
        l5 = {"id": 5, "name": "运动鞋", "slot": "L5", "is_neutral": 1, "formality": 2, "thickness": 2}
        weights = {"item": {}, "pair": {}}

        s_clean = outfits.score_outfit([l1, l2, l3, l4, l5], 15, None, weights, {}, set(), random.Random(0))
        # L1 昨天穿重扣 -18，其余层轻扣（L2 -2, L3 -2, L4 -4, L5 -2）
        s_l1 = outfits.score_outfit([l1, l2, l3, l4, l5], 15, None, weights, {1: 1}, set(), random.Random(0))
        self.assertAlmostEqual(s_clean["score"] - s_l1["score"], 18.0, places=2)
        self.assertTrue(any("贴身层" in c for c in s_l1["cons"]))

        # L1 隔 3 天烘干回来不再扣分
        s_l1_d3 = outfits.score_outfit([l1, l2, l3, l4, l5], 15, None, weights, {1: 3}, set(), random.Random(0))
        self.assertAlmostEqual(s_clean["score"] - s_l1_d3["score"], 0.0, places=2)

        # L3 外套昨天穿过只轻扣 2 分，且不报刚穿过
        s_l3 = outfits.score_outfit([l1, l2, l3, l4, l5], 15, None, weights, {3: 1}, set(), random.Random(0))
        self.assertAlmostEqual(s_clean["score"] - s_l3["score"], 2.0, places=2)
        self.assertFalse(any("刚穿过" in c or "贴身层" in c for c in s_l3["cons"]))

    def test_ebike_bike_drive_three_way_and_thermal_underlayer(self):
        for item in (
            {"name": "白T恤", "slot": "L1", "category": "T恤", "is_neutral": 1, "temp_min": 15, "temp_max": 35, "warmth": 2, "thickness": 2},
            {"name": "纯棉卫衣", "slot": "L2", "category": "卫衣", "is_neutral": 1, "temp_min": 5, "temp_max": 22, "warmth": 8, "thickness": 3, "material": "棉"},
            {"name": "长裤", "slot": "L4", "category": "阔腿裤", "is_neutral": 1, "temp_min": 10, "temp_max": 30, "thickness": 3, "length_band": "长", "material": "混纺"},
            {"name": "亚麻裤", "slot": "L4", "category": "阔腿裤", "is_neutral": 1, "temp_min": 18, "temp_max": 35, "thickness": 2, "length_band": "长", "material": "亚麻"},
            {"name": "短裤", "slot": "L4", "category": "短裤", "is_neutral": 1, "temp_min": 22, "temp_max": 38, "thickness": 2, "length_band": "短", "material": "棉"},
            {"name": "运动鞋", "slot": "L5", "category": "运动鞋", "is_neutral": 1, "temp_min": -5, "temp_max": 35, "thickness": 2},
            {"name": "工装靴", "slot": "L5", "category": "靴子", "is_neutral": 1, "temp_min": -5, "temp_max": 20, "thickness": 4},
        ):
            r = self.client.post("/api/items", json=item)
            self.assertEqual(r.status_code, 200)

        # 15℃ 没有防风外层：电瓶车（含旧值 ride 兼容）和自行车均报错 no_windproof，开车模式可以穿纯棉卫衣
        ebike_no_outer = self.client.get("/api/today?temp=15&commute=ride&save=0&use_llm=false").json()
        self.assertTrue(ebike_no_outer["empty"])
        self.assertEqual(ebike_no_outer["commute"], "ebike")
        self.assertEqual(ebike_no_outer["diag"]["kind"], "no_windproof")

        bike_no_outer = self.client.get("/api/today?temp=15&commute=bike&save=0&use_llm=false").json()
        self.assertTrue(bike_no_outer["empty"])
        self.assertEqual(bike_no_outer["diag"]["kind"], "no_windproof")

        drive_ok = self.client.get("/api/today?temp=15&commute=drive&save=0&use_llm=false").json()
        self.assertFalse(drive_ok["empty"])

        # 17℃ 无防风壳时：自行车模式（≤16℃ 才强要求）不拦，且因产热 +3℃(等效20℃) 允许单穿白T(2)
        bike_17 = self.client.get("/api/today?temp=17&commute=bike&save=0&use_llm=false").json()
        self.assertFalse(bike_17["empty"])

        # 加入透气防风壳「三合一冲锋衣」和闷汗「黑色皮质夹克」
        self.client.post("/api/items", json={
            "name": "三合一冲锋衣", "slot": "L3", "category": "夹克", "is_neutral": 1,
            "temp_min": -5, "temp_max": 18, "warmth": 4, "thickness": 3, "material": "化纤",
        })
        self.client.post("/api/items", json={
            "name": "黑色皮质夹克", "slot": "L3", "category": "皮衣", "is_neutral": 1,
            "temp_min": 5, "temp_max": 20, "warmth": 5, "thickness": 4, "material": "皮革",
        })

        # 15℃ 自行车（单程 10 km，等效 18℃，需要 4℃ 保暖）：
        # 自动选 散热层(白T 2) + 防风层(三合一冲锋衣 4) = 6 >= 4，不硬塞卫衣，且选运动鞋、不扣阔腿裤分
        bike_15 = self.client.get("/api/today?temp=15&commute=bike&save=0&use_llm=false&seed=1").json()
        self.assertFalse(bike_15["empty"])
        top1_names = {it["name"] for it in bike_15["outfits"][0]["items"]}
        self.assertIn("三合一冲锋衣", top1_names)
        self.assertIn("运动鞋", top1_names)
        self.assertIn("长裤", top1_names)
        self.assertNotIn("黑色皮质夹克", top1_names)
        self.assertNotIn("纯棉卫衣", top1_names)
        self.assertIn("自行车三层", bike_15["outfits"][0]["reason"])
        self.assertTrue(any("三层分工" in n for n in bike_15["outfits"][0]["notes"]))
        self.assertFalse(any("卷链条" in n for n in bike_15["outfits"][0]["notes"]))

        # 9℃ 自行车（等效 12℃，需要 10℃ 保暖）：自动切入完整三层 散热层(白T 2)+保温层(卫衣 8)+防风层(冲锋衣 4)
        # 同时长裤(原下限10℃)靠默认秋裤放宽可在 9℃ 穿并提醒配秋裤
        bike_9 = self.client.get("/api/today?temp=9&commute=bike&save=0&use_llm=false&seed=1").json()
        self.assertFalse(bike_9["empty"])
        bike_9_names = {it["name"] for it in bike_9["outfits"][0]["items"]}
        self.assertEqual(bike_9_names, {"白T恤", "纯棉卫衣", "三合一冲锋衣", "长裤", "运动鞋"})
        self.assertTrue(any("秋裤" in n for n in bike_9["outfits"][0]["notes"]))

        # 2℃ 电瓶车配羽绒服，检查秋裤放宽与非长裤排除
        self.client.post("/api/items", json={
            "name": "防风羽绒服", "slot": "L3", "category": "羽绒服", "is_neutral": 1,
            "temp_min": -15, "temp_max": 18, "warmth": 14, "thickness": 5, "material": "羽绒",
        })
        ebike_cold = self.client.get("/api/today?temp=2&commute=ebike&save=0&use_llm=false").json()
        self.assertFalse(ebike_cold["empty"])
        cold_names = {it["name"] for it in ebike_cold["outfits"][0]["items"]}
        self.assertIn("防风羽绒服", cold_names)
        self.assertIn("长裤", cold_names)
        self.assertNotIn("亚麻裤", cold_names)
        self.assertNotIn("短裤", cold_names)
        self.assertTrue(any("秋裤" in n for n in ebike_cold["outfits"][0]["notes"]))
        self.assertIn("电瓶车防风", ebike_cold["outfits"][0]["reason"])

        # 关闭秋裤放宽后，2℃ 时 10℃ 下限的长裤也不可穿
        self.client.post("/api/prefs", json={"thermal_underlayer": False})
        ebike_no_thermal = self.client.get("/api/today?temp=2&commute=ebike&save=0&use_llm=false").json()
        self.assertTrue(ebike_no_thermal["empty"])

    def test_week_plan_syncs_commute_and_notes(self):
        for item in (
            {"name": "白T恤", "slot": "L1", "category": "T恤", "is_neutral": 1, "temp_min": 15, "temp_max": 35, "warmth": 2, "thickness": 2},
            {"name": "灰T恤", "slot": "L1", "category": "T恤", "is_neutral": 1, "temp_min": 15, "temp_max": 35, "warmth": 2, "thickness": 2},
            {"name": "黑T恤", "slot": "L1", "category": "T恤", "is_neutral": 1, "temp_min": 15, "temp_max": 35, "warmth": 2, "thickness": 2},
            {"name": "纯棉卫衣", "slot": "L2", "category": "卫衣", "is_neutral": 1, "temp_min": 5, "temp_max": 22, "warmth": 6, "thickness": 3, "material": "棉"},
            {"name": "三合一冲锋衣", "slot": "L3", "category": "夹克", "is_neutral": 1, "temp_min": -5, "temp_max": 18, "warmth": 5, "thickness": 3, "material": "化纤"},
            {"name": "长裤", "slot": "L4", "category": "阔腿裤", "is_neutral": 1, "temp_min": 10, "temp_max": 30, "thickness": 3, "length_band": "长", "material": "混纺"},
            {"name": "牛仔裤", "slot": "L4", "category": "牛仔裤", "is_neutral": 1, "temp_min": 5, "temp_max": 30, "thickness": 3, "length_band": "长", "material": "牛仔"},
            {"name": "运动鞋", "slot": "L5", "category": "运动鞋", "is_neutral": 1, "temp_min": -5, "temp_max": 35, "thickness": 2},
        ):
            r = self.client.post("/api/items", json=item)
            self.assertEqual(r.status_code, 200)

        days = [{"date": f"2026-11-{10 + i:02d}", "temp": 15, "tmin": 12} for i in range(4)]

        # 自行车三层：默认有 冲锋衣 + 运动鞋，带三层分工和电瓶车一致的防风口径
        r_bike = self.client.post("/api/plan", json={
            "mode": "week", "days": days, "commute": "bike", "use_llm": False,
        })
        self.assertEqual(r_bike.status_code, 200)
        b = r_bike.json()
        self.assertEqual(b["commute"], "bike")
        self.assertEqual(b["n_planned"], 4)
        for d in b["days"]:
            names = {it["name"] for it in d["outfit"]["items"]}
            self.assertIn("三合一冲锋衣", names)
            self.assertTrue(any("三层分工" in n for n in d["outfit"]["notes"]))
            self.assertIn("自行车三层", d["outfit"]["reason"])

        # 电瓶车防风：带「电瓶车防风」原因，且冷天自动选到能扛住 -3℃ 风冷的组合
        r_ebike = self.client.post("/api/plan", json={
            "mode": "week", "days": days, "commute": "ebike", "use_llm": False,
        })
        self.assertEqual(r_ebike.status_code, 200)
        eb = r_ebike.json()
        self.assertEqual(eb["commute"], "ebike")
        self.assertIn("电瓶车防风", eb["days"][0]["outfit"]["reason"])

        # 9℃（tmin=9）长裤(temp_min=10)靠秋裤放宽入围时，一周卡片也带秋裤提示
        cold_days = [{"date": "2026-11-20", "temp": 9, "tmin": 9}]
        r_cold = self.client.post("/api/plan", json={
            "mode": "week", "days": cold_days, "commute": "bike", "use_llm": False,
        })
        self.assertEqual(r_cold.status_code, 200)
        cd = r_cold.json()["days"][0]["outfit"]
        if any(it["name"] == "长裤" for it in cd["items"]):
            self.assertTrue(any("秋裤" in n for n in cd["notes"]))


if __name__ == "__main__":
    unittest.main()
