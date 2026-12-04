"""验证「围绕某件搭」与「洗了」交互及时间轴口径一致。"""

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
from app import avoid, db, laundry  # noqa: E402
from app.main import app  # noqa: E402
from app.routes import today as today_routes  # noqa: E402


class AnchorWashTest(unittest.TestCase):
    def setUp(self):
        today_routes.clear_today_cache()
        self._tmp = tempfile.TemporaryDirectory()
        t = Path(self._tmp.name)
        self._orig_db = (db.DATA_DIR, db.IMG_DIR, db.DB_PATH)
        self._orig_laundry = (laundry.DATA_DIR, laundry.CONFIG_PATH, laundry._DEFAULT_CONFIG_PATH)
        self._orig_avoid = (avoid.DATA_DIR, avoid.CONFIG_PATH, avoid._DEFAULT_CONFIG_PATH)

        db.DATA_DIR = t
        db.IMG_DIR = t / "images"
        db.DB_PATH = t / "closet.db"
        db.init_db()

        laundry.DATA_DIR = t
        laundry.CONFIG_PATH = t / "laundry.json"
        laundry._DEFAULT_CONFIG_PATH = t / "laundry.json"

        avoid.DATA_DIR = t
        avoid.CONFIG_PATH = t / "avoid.json"
        avoid._DEFAULT_CONFIG_PATH = t / "avoid.json"

        self.client = TestClient(app)
        self.ids = {}
        for item in (
            {"name": "白T恤", "slot": "L1", "category": "T恤", "color_main": "白", "color_hex": "#F5F5F0", "is_neutral": 1, "temp_min": 10, "temp_max": 35, "warmth": 2},
            {"name": "黑牛仔裤", "slot": "L4", "category": "牛仔裤", "color_main": "黑", "color_hex": "#1C1C1A", "is_neutral": 1, "temp_min": 5, "temp_max": 32},
            {"name": "卡其休闲裤", "slot": "L4", "category": "直筒裤", "color_main": "卡其", "color_hex": "#C3A87B", "is_neutral": 1, "temp_min": 5, "temp_max": 32},
            {"name": "小白鞋", "slot": "L5", "category": "运动鞋", "color_main": "白", "color_hex": "#F5F5F0", "is_neutral": 1, "temp_min": 0, "temp_max": 35},
        ):
            r = self.client.post("/api/items", json=item)
            self.assertEqual(r.status_code, 200)
            self.ids[item["name"]] = r.json()["id"]

    def tearDown(self):
        laundry.clear()
        avoid.clear()
        db.DATA_DIR, db.IMG_DIR, db.DB_PATH = self._orig_db
        laundry.DATA_DIR, laundry.CONFIG_PATH, laundry._DEFAULT_CONFIG_PATH = self._orig_laundry
        avoid.DATA_DIR, avoid.CONFIG_PATH, avoid._DEFAULT_CONFIG_PATH = self._orig_avoid
        self._tmp.cleanup()

    def test_anchor_plus_wash_companion_and_anchor_itself(self):
        aid = self.ids["白T恤"]
        pants_a = self.ids["黑牛仔裤"]

        # 围绕白T恤，共有 2 套（黑牛仔裤 + 卡其休闲裤）
        r0 = self.client.get(f"/api/today?temp=22&anchor={aid}&save=0&use_llm=false")
        self.assertEqual(r0.status_code, 200)
        self.assertEqual(r0.json()["cores"], 2)

        # 把配角黑牛仔裤点「洗了」→ 必须从围绕白T恤的推荐里立刻消失，只剩 1 套
        w1 = self.client.post("/api/laundry", json={"item_id": pants_a, "washed": True})
        self.assertEqual(w1.status_code, 200)
        r1 = self.client.get(f"/api/today?temp=22&anchor={aid}&save=0&use_llm=false")
        self.assertEqual(r1.status_code, 200)
        b1 = r1.json()
        self.assertFalse(b1["empty"])
        self.assertEqual(b1["cores"], 1)
        all_out_ids = {it["id"] for o in b1["outfits"] for it in o["items"]}
        self.assertIn(aid, all_out_ids)
        self.assertNotIn(pants_a, all_out_ids)

        # 把正在围绕的白T恤本身点「洗了」→ 返回 anchor_empty 且提示 kind='washed'（不能误报 missing），并带回 washed 列表
        w2 = self.client.post("/api/laundry", json={"item_id": aid, "washed": True})
        self.assertEqual(w2.status_code, 200)
        r2 = self.client.get(f"/api/today?temp=22&anchor={aid}&save=0&use_llm=false")
        self.assertEqual(r2.status_code, 200)
        b2 = r2.json()
        self.assertTrue(b2["empty"])
        self.assertEqual(b2["reason"], "anchor_empty")
        self.assertEqual(b2["anchor_hint"]["kind"], "washed")
        self.assertEqual({x["id"] for x in b2["washed"]}, {aid, pants_a})


if __name__ == "__main__":
    unittest.main()
