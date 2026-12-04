"""验证上传体积上限与口令门防爆破限流。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from app import db, gate  # noqa: E402
from app.main import app  # noqa: E402


class SecurityAndLimitsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        t = Path(self._tmp.name)
        self._orig_db = (db.DATA_DIR, db.IMG_DIR, db.DB_PATH)
        db.DATA_DIR = t
        db.IMG_DIR = t / "images"
        db.DB_PATH = t / "closet.db"
        db.init_db()
        gate.reset_rate_limit()
        self._orig_gate_env = (
            os.environ.get("CLOSET_GATE"),
            os.environ.get("CLOSET_PASSWORD"),
        )

    def tearDown(self):
        os.environ.pop("CLOSET_GATE", None)
        os.environ.pop("CLOSET_PASSWORD", None)
        g_off, g_pw = self._orig_gate_env
        if g_off is not None:
            os.environ["CLOSET_GATE"] = g_off
        if g_pw is not None:
            os.environ["CLOSET_PASSWORD"] = g_pw
        gate.reset_rate_limit()
        db.DATA_DIR, db.IMG_DIR, db.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_upload_rejects_oversized_payload(self):
        os.environ["CLOSET_GATE"] = "off"
        client = TestClient(app)
        oversized = b"0" * (20 * 1024 * 1024 + 64)
        res = client.post(
            "/api/upload",
            files={"file": ("huge.jpg", oversized, "image/jpeg")},
        )
        self.assertEqual(res.status_code, 413)

    def test_gate_login_rate_limit_and_reset(self):
        os.environ.pop("CLOSET_GATE", None)
        os.environ["CLOSET_PASSWORD"] = "correct-pw-123"
        orig_delay = gate._FAIL_DELAY
        gate._FAIL_DELAY = 0.0
        try:
            client = TestClient(app)
            for _ in range(gate._RATE_MAX_PER_IP):
                r = client.post(
                    "/login",
                    data={"password": "wrong", "next": "/"},
                    follow_redirects=False,
                )
                self.assertEqual(r.status_code, 200)

            blocked = client.post(
                "/login",
                data={"password": "correct-pw-123", "next": "/"},
                follow_redirects=False,
            )
            self.assertEqual(blocked.status_code, 429)
            self.assertIn("Retry-After", blocked.headers)

            gate.reset_rate_limit()
            ok = client.post(
                "/login",
                data={"password": "correct-pw-123", "next": "/"},
                follow_redirects=False,
            )
            self.assertEqual(ok.status_code, 303)
        finally:
            gate._FAIL_DELAY = orig_delay


if __name__ == "__main__":
    unittest.main()
