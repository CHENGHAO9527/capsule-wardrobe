"""验证换季收纳（放入衣橱 stored / 取出 in_wardrobe）批量状态接口与今日推荐过滤。"""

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


class StorageStatusTest(unittest.TestCase):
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

        self.ids = []
        for item in (
            {"name": "夏装白T恤", "slot": "L1", "category": "T恤", "temp_min": 18, "temp_max": 35, "warmth": 1},
            {"name": "夏装短裤", "slot": "L4", "category": "短裤", "temp_min": 20, "temp_max": 38},
            {"name": "百搭运动鞋", "slot": "L5", "category": "运动鞋", "temp_min": 0, "temp_max": 35},
        ):
            r = self.client.post("/api/items", json=item)
            self.assertEqual(r.status_code, 200)
            self.ids.append(r.json()["id"])

    def tearDown(self):
        db.DATA_DIR, db.IMG_DIR, db.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_store_and_restore_batch(self):
        # 初始状态可搭
        r0 = self.client.get("/api/today?temp=25&save=0&use_llm=false")
        self.assertEqual(r0.status_code, 200)
        self.assertFalse(r0.json()["empty"])

        # 非法状态被拒绝
        bad = self.client.post("/api/items/status", json={"item_ids": self.ids, "status": "invalid_xyz"})
        self.assertEqual(bad.status_code, 400)

        # 全部放入衣橱（stored）
        st = self.client.post("/api/items/status", json={"item_ids": self.ids, "status": "stored"})
        self.assertEqual(st.status_code, 200)
        self.assertEqual(st.json()["count"], 3)
        self.assertEqual(st.json()["status"], "stored")

        # 今日推荐应提示 all_stored
        r1 = self.client.get("/api/today?temp=25&save=0&use_llm=false")
        self.assertEqual(r1.status_code, 200)
        b1 = r1.json()
        self.assertTrue(b1["empty"])
        self.assertEqual(b1["reason"], "all_stored")
        self.assertEqual(b1["n_stored"], 3)

        # 全部取出（in_wardrobe）
        un = self.client.post("/api/items/status", json={"item_ids": self.ids, "status": "in_wardrobe"})
        self.assertEqual(un.status_code, 200)
        self.assertEqual(un.json()["count"], 3)

        # 恢复正常搭配
        r2 = self.client.get("/api/today?temp=25&save=0&use_llm=false")
        self.assertEqual(r2.status_code, 200)
        self.assertFalse(r2.json()["empty"])


if __name__ == "__main__":
    unittest.main()
