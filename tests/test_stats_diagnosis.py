"""验证衣橱体检的依赖度分析与缺口诊断接口。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["CLOSET_GATE"] = "off"
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from app import db  # noqa: E402
from app.main import app  # noqa: E402
from app.routes import today as today_routes  # noqa: E402


class StatsDiagnosisTest(unittest.TestCase):
    def setUp(self):
        today_routes.clear_today_cache()
        self._tmp = tempfile.TemporaryDirectory()
        t = Path(self._tmp.name)
        self._orig_db = (db.DATA_DIR, db.IMG_DIR, db.DB_PATH)
        db.DATA_DIR = t
        db.IMG_DIR = t / "images"
        db.DB_PATH = t / "closet.db"
        db.init_db()
        self.client = TestClient(app)

        for item in (
            {"name": "百搭白T恤", "slot": "L1", "category": "T恤", "color_main": "白", "color_hex": "#F5F5F0", "is_neutral": 1, "temp_min": 10, "temp_max": 35, "warmth": 2},
            {"name": "黑牛仔裤", "slot": "L4", "category": "牛仔裤", "color_main": "黑", "color_hex": "#1C1C1A", "is_neutral": 1, "temp_min": 5, "temp_max": 32},
            {"name": "卡其休闲裤", "slot": "L4", "category": "直筒裤", "color_main": "卡其", "color_hex": "#C3A87B", "is_neutral": 1, "temp_min": 10, "temp_max": 32},
            {"name": "小白鞋", "slot": "L5", "category": "运动鞋", "color_main": "白", "color_hex": "#F5F5F0", "is_neutral": 1, "temp_min": 0, "temp_max": 35},
            {"name": "夏装吊带", "slot": "L1", "category": "吊带", "color_main": "白", "color_hex": "#F5F5F0", "is_neutral": 1, "temp_min": 26, "temp_max": 38, "warmth": 0},
        ):
            r = self.client.post("/api/items", json=item)
            self.assertEqual(r.status_code, 200)

    def tearDown(self):
        db.DATA_DIR, db.IMG_DIR, db.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_stats_detail_includes_dependencies_and_gaps(self):
        r = self.client.get("/api/stats?temp=20&detail=true")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertFalse(body["empty"])
        self.assertIn("dependencies", body)
        self.assertIn("gaps", body)

        dep = body["dependencies"]
        self.assertEqual(dep["summary"]["total"], 5)
        tiers = {it["name"]: it["tier"] for it in dep["items"]}
        # 只有一双鞋和一件 L1 T恤能穿到 20℃，两者在当前温度都是核心骨干（离不了）
        self.assertEqual(tiers["百搭白T恤"], "core")
        self.assertEqual(tiers["小白鞋"], "core")
        # 夏装吊带在 20℃ 不穿但 30℃ 可穿 → 非本季
        self.assertEqual(tiers["夏装吊带"], "off_season")

        # 没有冬季外套，gaps 应该能检出严冬/深秋缺口以及单点强依赖
        titles = [g["title"] for g in body["gaps"]]
        self.assertTrue(any("严冬" in t or "外套" in t for t in titles))
        self.assertTrue(any("过于依赖" in t for t in titles))

    def test_base_layer_never_outer_and_12c_jacket_not_misclassified(self):
        # 加一件 never_outer 白打底T恤和一件 -5~20℃ 冲锋衣（16℃ 时 2+4=6 >= 22-16=6，可搭出）
        r1 = self.client.post("/api/items", json={
            "name": "纯白打底T恤", "slot": "L1", "category": "T恤",
            "color_main": "白", "color_hex": "#F5F5F0", "is_neutral": 1,
            "temp_min": -5, "temp_max": 35, "warmth": 2, "tags": ["never_outer"],
        })
        r2 = self.client.post("/api/items", json={
            "name": "三合一冲锋衣", "slot": "L3", "category": "夹克",
            "color_main": "黑", "color_hex": "#1C1C1A", "is_neutral": 1,
            "temp_min": -5, "temp_max": 20, "warmth": 4, "formality": 2,
        })
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)

        r = self.client.get("/api/stats?temp=16&detail=true")
        self.assertEqual(r.status_code, 200)
        tiers = {it["name"]: it["tier"] for it in r.json()["dependencies"]["items"]}
        self.assertIn(tiers["纯白打底T恤"], ("core", "regular"))
        self.assertNotEqual(tiers["三合一冲锋衣"], "unused")

    def test_in_season_thin_jacket_is_standby_not_off_season(self):
        # 5~20℃ 皮衣保暖值 5，加最暖内搭 2 = 7 < 14 (22-8=14)，在 8℃ 时属于「今日偏薄 / 暂歇」而非「非本季」
        self.client.post("/api/items", json={
            "name": "黑色皮质夹克", "slot": "L3", "category": "皮衣",
            "color_main": "黑", "color_hex": "#1C1C1A", "is_neutral": 1,
            "temp_min": 5, "temp_max": 20, "warmth": 5, "formality": 3,
        })
        r = self.client.get("/api/stats?temp=8&detail=true")
        self.assertEqual(r.status_code, 200)
        by_name = {it["name"]: it for it in r.json()["dependencies"]["items"]}
        self.assertEqual(by_name["黑色皮质夹克"]["tier"], "standby")
        self.assertFalse(by_name["黑色皮质夹克"]["suggest_store"])
        self.assertEqual(by_name["夏装吊带"]["tier"], "off_season")
        self.assertTrue(by_name["夏装吊带"]["suggest_store"])


if __name__ == "__main__":
    unittest.main()
