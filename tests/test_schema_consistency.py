"""验证 Single Source of Truth：models、schema.sql、graph 指纹与路由表一致性。"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import models  # noqa: E402
from app.engine import graph  # noqa: E402
from app.main import app  # noqa: E402


def _schema_items_columns() -> set[str]:
    sql = (ROOT / "app" / "schema.sql").read_text(encoding="utf-8")
    start = sql.find("CREATE TABLE IF NOT EXISTS items")
    end = sql.find("\n);", start)
    body = sql[start:end]
    cols: set[str] = set()
    for line in body.splitlines()[1:]:
        s = line.strip()
        if not s or s.startswith("--") or s.startswith("CHECK") or s.startswith("CREATE"):
            continue
        m = re.match(r"^([a-z_][a-z0-9_]*)\s+", s)
        if m:
            cols.add(m.group(1))
    return cols


class SchemaConsistencyTest(unittest.TestCase):
    def test_item_fields_in_schema(self):
        cols = _schema_items_columns()
        missing = [f for f in models.ITEM_FIELDS if f not in cols]
        self.assertEqual(missing, [], f"ITEM_FIELDS 有字段不在 schema.sql: {missing}")

    def test_fingerprint_fields_consistent(self):
        cols = _schema_items_columns()
        missing = [f for f in models.FINGERPRINT_FIELDS if f not in cols]
        self.assertEqual(missing, [])
        self.assertEqual(graph._FP_FIELDS, models.FINGERPRINT_FIELDS)

    def test_routes_registered(self):
        paths = {getattr(r, "path", None) for r in app.routes}
        expected = {
            "/api/ping", "/api/meta", "/api/prefs",
            "/api/items", "/api/items/{item_id}", "/api/stats", "/api/prebuy/{item_id}",
            "/api/today", "/api/today/feedback", "/api/feel",
            "/api/kit", "/api/laundry", "/api/avoid",
            "/api/plan", "/api/sets",
            "/api/upload", "/api/photos/prepare", "/api/vision/config",
            "/api/studio/status", "/api/maintenance/cleanup", "/api/backup",
            "/", "/today", "/wardrobe", "/settings", "/plan", "/sets", "/prebuy", "/stats",
        }
        self.assertTrue(expected.issubset(paths), f"缺少路由: {sorted(expected - paths)}")


if __name__ == "__main__":
    unittest.main()
