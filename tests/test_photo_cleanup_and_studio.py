"""验证孤儿图片安全清理（不误删 2.0 原图）、studio 非阻塞加载与维护接口。"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ["CLOSET_GATE"] = "off"
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from app import db, photo, studio  # noqa: E402
from app.main import app  # noqa: E402


class PhotoCleanupAndStudioTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        t = Path(self._tmp.name)
        self._orig_db = (db.DATA_DIR, db.IMG_DIR, db.DB_PATH)
        db.DATA_DIR = t
        db.IMG_DIR = t / "images"
        db.DB_PATH = t / "closet.db"
        db.init_db()
        self.client = TestClient(app)

    def tearDown(self):
        db.DATA_DIR, db.IMG_DIR, db.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_orphan_cleanup_preserves_raw_and_recent_previews(self):
        raw = db.IMG_DIR / "111111111111_raw.jpg"
        disp = db.IMG_DIR / "222222222222_display.webp"
        llm = db.IMG_DIR / "222222222222_llm.jpg"
        mask = db.IMG_DIR / "222222222222_mask.png"
        stale_orphan = db.IMG_DIR / "333333333333_display.webp"
        fresh_orphan = db.IMG_DIR / "444444444444_display.webp"
        for p in (raw, disp, llm, mask, stale_orphan, fresh_orphan):
            p.write_bytes(b"img")

        old_ts = time.time() - 7200
        os.utime(raw, (old_ts, old_ts))
        os.utime(stale_orphan, (old_ts, old_ts))

        r = self.client.post(
            "/api/items",
            json={
                "name": "测试外套",
                "slot": "L3",
                "category": "夹克",
                "img_raw": f"/img/{raw.name}",
                "img_display": f"/img/{disp.name}",
                "img_llm": f"/img/{llm.name}",
                "img_mask": f"/img/{mask.name}",
            },
        )
        self.assertEqual(r.status_code, 200)

        dry = self.client.post(
            "/api/maintenance/cleanup",
            json={"dry_run": True, "keep_days": 1, "min_image_age_seconds": 3600},
        )
        self.assertEqual(dry.status_code, 200)
        self.assertEqual(dry.json()["images"]["orphan_count"], 1)

        conn = db.get_conn()
        try:
            res = photo.cleanup_orphan_images(conn, db.IMG_DIR, min_age_seconds=3600, dry_run=False)
        finally:
            conn.close()

        self.assertEqual(res["deleted_count"], 1)
        self.assertTrue(raw.exists(), "2.0 img_raw 必须保留")
        self.assertTrue(disp.exists())
        self.assertTrue(llm.exists())
        self.assertTrue(mask.exists())
        self.assertTrue(fresh_orphan.exists(), "1 小时内的新预览图不应误删")
        self.assertFalse(stale_orphan.exists(), "超过 1 小时的孤儿图应被清理")

    def test_studio_missing_model_is_non_blocking(self):
        missing = Path(self._tmp.name) / "missing_u2netp.onnx"
        orig_env = os.environ.get("CLOSET_STUDIO_MODEL_PATH")
        orig_async = studio.ensure_model_async
        os.environ["CLOSET_STUDIO_MODEL_PATH"] = str(missing)
        studio._STATUS_CACHE["stamp"] = None
        studio.ensure_model_async = lambda: True
        try:
            st = self.client.get("/api/studio/status")
            self.assertEqual(st.status_code, 200)
            self.assertFalse(st.json()["ready"])
            self.assertEqual(st.json()["state_backend"], "sqlite")
            with self.assertRaises(ValueError) as ctx:
                studio._network(allow_sync_download=False)
            self.assertIn("后台下载", str(ctx.exception))
        finally:
            studio.ensure_model_async = orig_async
            studio._STATUS_CACHE["stamp"] = None
            if orig_env is None:
                os.environ.pop("CLOSET_STUDIO_MODEL_PATH", None)
            else:
                os.environ["CLOSET_STUDIO_MODEL_PATH"] = orig_env


if __name__ == "__main__":
    unittest.main()
