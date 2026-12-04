"""验证今日推荐按需落库（save=0 不写库，反馈/体感即时建行）与垃圾清理。"""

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
from app import db, outfits, vision  # noqa: E402
from app.main import app  # noqa: E402
from app.routes import today as today_routes  # noqa: E402


class TodayLazySaveTest(unittest.TestCase):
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
            {"name": "白T恤", "slot": "L1", "category": "T恤", "temp_min": 15, "temp_max": 32, "warmth": 2},
            {"name": "黑牛仔裤", "slot": "L4", "category": "牛仔裤", "temp_min": 5, "temp_max": 30},
            {"name": "小白鞋", "slot": "L5", "category": "运动鞋", "temp_min": 0, "temp_max": 35},
        ):
            r = self.client.post("/api/items", json=item)
            self.assertEqual(r.status_code, 200)

    def tearDown(self):
        db.DATA_DIR, db.IMG_DIR, db.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_lazy_save_feedback_feel_and_prune(self):
        r = self.client.get("/api/today?temp=24&save=0&use_llm=false")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertFalse(body["empty"])
        self.assertNotIn("outfit_id", body["outfits"][0])

        conn = db.get_conn()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM outfits").fetchone()[0], 0)
        finally:
            conn.close()

        items_payload = [{"id": it["id"], "slot": it["slot"]} for it in body["outfits"][0]["items"]]
        fb = self.client.post(
            "/api/today/feedback",
            json={"outfit_id": None, "gesture": "auto_worn", "items": items_payload, "temp": 24},
        )
        self.assertEqual(fb.status_code, 200)
        oid = fb.json()["outfit_id"]
        self.assertIsInstance(oid, int)

        fl = self.client.post(
            "/api/feel",
            json={"outfit_id": None, "verdict": "cold", "temp": 24, "items": items_payload},
        )
        self.assertEqual(fl.status_code, 200)
        self.assertEqual(fl.json()["comfort_after"], 22.5)

        # 再制造一条无反馈的临时搭配，验证 prune 只删临时行、保留有反馈和穿过的行
        r2 = self.client.get("/api/today?temp=24&save=1&use_llm=false")
        self.assertEqual(r2.status_code, 200)

        conn = db.get_conn()
        try:
            before = conn.execute("SELECT COUNT(*) FROM outfits").fetchone()[0]
            self.assertEqual(before, 3)
            pruned = outfits.prune_stale_outfits(conn, keep_days=0, dry_run=False)
            self.assertEqual(pruned["deleted_outfits"], 2)
            kept = [row["id"] for row in conn.execute("SELECT id FROM outfits").fetchall()]
            self.assertEqual(kept, [oid])
        finally:
            conn.close()

    def test_today_backend_cache_hits_and_invalidates(self):
        calls = []
        orig_rank = vision.rank_outfits

        def fake_rank(cands, temp, occasion):
            calls.append((temp, occasion))
            return {"used": False, "error": ""}

        vision.rank_outfits = fake_rank
        try:
            r1 = self.client.get("/api/today?temp=24&save=0&use_llm=true")
            r2 = self.client.get("/api/today?temp=24&save=0&use_llm=true")
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(len(calls), 1, "连续相同请求应直接命中后端缓存，不再重复排序")

            # 显式换一批（seed）绕过缓存
            r3 = self.client.get("/api/today?temp=24&save=0&use_llm=true&seed=123")
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(len(calls), 2)

            # 衣橱单品变化后（新增单品改变 closet._fp），缓存自动失效重算
            add = self.client.post(
                "/api/items",
                json={"name": "灰卫衣", "slot": "L2", "category": "卫衣", "temp_min": 10, "temp_max": 26, "warmth": 4},
            )
            self.assertEqual(add.status_code, 200)
            r4 = self.client.get("/api/today?temp=24&save=0&use_llm=true")
            self.assertEqual(r4.status_code, 200)
            self.assertEqual(len(calls), 3)
        finally:
            vision.rank_outfits = orig_rank
            today_routes.clear_today_cache()


if __name__ == "__main__":
    unittest.main()
