# -*- coding: utf-8 -*-
"""清理无引用的图片文件。

按精确文件名检查 items 表的全部 5 个图片字段（img_raw / img_display / img_llm /
img_mask / img_worn），避免误删 2.0 流程保留的原图或新生成展示图。

**默认只报告，不动文件。** 要真删加 --apply。

    python scripts/clean_orphans.py
    python scripts/clean_orphans.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, photo  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真的删除（默认只报告）")
    ap.add_argument("--db", default=str(ROOT / "data" / "closet.db"))
    ap.add_argument("--min-age", type=int, default=0, help="仅清理超过多少秒未修改的文件（默认 0）")
    args = ap.parse_args()

    if Path(args.db) != db.DB_PATH:
        db.DB_PATH = Path(args.db)

    img_dir = ROOT / "data" / "images"
    if not img_dir.exists():
        print("没有 data/images 目录")
        return 0

    conn = db.get_conn()
    try:
        refs = photo.referenced_image_names(conn)
        files = sorted(p for p in img_dir.iterdir() if p.is_file())
        res = photo.cleanup_orphan_images(
            conn,
            img_dir,
            min_age_seconds=args.min_age,
            dry_run=not args.apply,
        )
    finally:
        conn.close()

    print(f"库里引用的图片文件数：{len(refs)}")
    print(f"图片目录文件总数：{len(files)}，其中可安全清理的无引用文件：{res['orphan_count']}")

    if not res["orphan_count"]:
        print("干净。")
        return 0

    if not args.apply:
        for name in res["files"]:
            sz = (img_dir / name).stat().st_size // 1024
            print(f"  待删 {name}  {sz} KB")
        if res["orphan_count"] > len(res["files"]):
            print(f"  …还有 {res['orphan_count'] - len(res['files'])} 个")
        print(f"预计可释放 {res['orphan_bytes'] // 1024} KB。确认无误后加 --apply 真删。")
        return 0

    print(f"已删除 {res['deleted_count']} 个文件，释放 {res['freed_bytes'] // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
