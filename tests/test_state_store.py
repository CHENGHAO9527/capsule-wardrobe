"""验证 5 个状态模块已收口到 SQLite `settings` 表，并保留 legacy JSON 迁移与测试兼容。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import avoid, db, feel, kit, laundry, prefs, weather  # noqa: E402


class StateStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        t = Path(self._tmp.name)
        self._orig_db = (db.DATA_DIR, db.IMG_DIR, db.DB_PATH)
        db.DATA_DIR = t
        db.IMG_DIR = t / "images"
        db.DB_PATH = t / "closet.db"
        db.init_db()

    def tearDown(self):
        db.DATA_DIR, db.IMG_DIR, db.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_sqlite_single_source_roundtrip(self):
        prefs.save({"comfort": 24.5})
        laundry.wash(11)
        kit.set_kit("杭州", "2026-11-23", 2, [11, 12], [{"date": "2026-11-23", "temp": 18}])
        avoid.add(99)
        feel._write({"events": [{"verdict": "cold", "ids": [11]}]})

        conn = db.get_conn()
        try:
            keys = {
                r["key"]: json.loads(r["value"])
                for r in conn.execute("SELECT key, value FROM settings").fetchall()
            }
        finally:
            conn.close()

        self.assertEqual(keys["state:prefs"]["comfort"], 24.5)
        self.assertEqual(keys["state:laundry"]["ids"], [11])
        self.assertTrue(keys["state:kit"]["active"])
        self.assertEqual(keys["state:avoid"]["ids"], [99])
        self.assertEqual(len(keys["state:feel"]["events"]), 1)

        self.assertEqual(prefs.comfort(), 24.5)
        self.assertEqual(laundry.ids(), {11})
        self.assertEqual(kit.ids(), {11, 12})
        self.assertEqual(avoid.ids(), {99})
        self.assertEqual(len(feel.events()), 1)

    def test_legacy_json_auto_migration_and_patch_compat(self):
        # 模拟 monkey-patch CONFIG_PATH（旧测试脚本场景）：只写临时文件，不写 SQLite
        p_tmp = Path(self._tmp.name) / "patched_laundry.json"
        orig = laundry.CONFIG_PATH
        try:
            laundry.CONFIG_PATH = p_tmp
            laundry.wash(7)
            self.assertEqual(json.loads(p_tmp.read_text(encoding="utf-8"))["ids"], [7])
            self.assertEqual(laundry.ids(), {7})
        finally:
            laundry.CONFIG_PATH = orig

        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'state:laundry'"
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNone(row)

    def test_weather_sqlite_migration_and_roundtrip(self):
        # 1) 测试 weather.CONFIG_PATH 指向默认路径时，自动把 data/weather.json 迁入 SQLite
        legacy = db.DATA_DIR / "weather.json"
        legacy.write_text(
            json.dumps({
                "config": {"city": "上海", "lat": 31.23, "lon": 121.47, "bias": "avg"},
                "cache": {"days": [{"date": "2026-11-29", "temp": 18}]},
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        orig_cfg_path = weather.CONFIG_PATH
        orig_default = weather._DEFAULT_CONFIG_PATH
        try:
            weather.CONFIG_PATH = legacy
            weather._DEFAULT_CONFIG_PATH = legacy
            cfg = weather.load_config()
            self.assertEqual(cfg["city"], "上海")
            weather.save_config({"bias": "pm"})
            self.assertEqual(weather.load_config()["bias"], "pm")
        finally:
            weather.CONFIG_PATH = orig_cfg_path
            weather._DEFAULT_CONFIG_PATH = orig_default

        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'state:weather'"
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(row)
        stored = json.loads(row["value"])
        self.assertEqual(stored["config"]["city"], "上海")
        self.assertEqual(stored["config"]["bias"], "pm")


if __name__ == "__main__":
    unittest.main()
