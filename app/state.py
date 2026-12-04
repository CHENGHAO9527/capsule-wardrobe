"""统一状态读写：把零散 JSON 状态收口进 SQLite `settings` 表（云端单一数据源）。

为什么保留旧 `CONFIG_PATH` 参数和回退分支：
  1. 兼容老机器首次启动：如果 `settings` 表里还没有这个 key，而 `data/*.json`
     还在，读一次老 JSON 并自动写进 `settings` 完成无痛迁移（不删老文件）。
  2. 兼容现有隔离自检脚本（test_kit / test_wash / test_dislike / test_today_ux /
     test_warmth）：它们会 monkey-patch 各模块的 `CONFIG_PATH` 到临时文件；
     只要检测到 `legacy_path != default_path`，就只读写那个临时 JSON，绝不碰真实库。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from . import db

_DEFAULT_DATA_DIR = db.DATA_DIR


def _is_patched(legacy_path: Path, default_path: Path) -> bool:
    try:
        return legacy_path.resolve() != default_path.resolve()
    except OSError:
        return str(legacy_path) != str(default_path)


def _effective_legacy(legacy_path: Path) -> Path:
    """当 db.DATA_DIR 被测试隔离到临时目录时，老 JSON 路径也随 db.DATA_DIR 隔离，避免读到真实用户文件。"""
    try:
        if legacy_path.parent.resolve() == _DEFAULT_DATA_DIR.resolve():
            return db.DATA_DIR / legacy_path.name
    except OSError:
        pass
    return legacy_path


def _read_legacy_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_legacy_file(path: Path, value: Any, *, indent: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=indent),
        encoding="utf-8",
    )


def get_json(
    key: str,
    legacy_path: Path,
    default_path: Path,
    default: Any = None,
) -> Any:
    """读取状态 JSON：patched 测试路径走临时文件；正常路径走 SQLite `settings` 表。"""
    if _is_patched(legacy_path, default_path):
        got = _read_legacy_file(legacy_path)
        return default if got is None else got

    conn: sqlite3.Connection | None = None
    try:
        conn = db.get_conn()
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?",
            (key,),
        ).fetchone()
        if row is not None and row["value"] is not None:
            try:
                return json.loads(row["value"])
            except (TypeError, ValueError):
                return default

        eff_legacy = _effective_legacy(legacy_path)
        if eff_legacy.is_file():
            migrated = _read_legacy_file(eff_legacy)
            if migrated is not None:
                try:
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        (key, json.dumps(migrated, ensure_ascii=False)),
                    )
                    conn.commit()
                except sqlite3.Error:
                    pass
                return migrated
        return default
    except sqlite3.Error:
        got = _read_legacy_file(_effective_legacy(legacy_path))
        return default if got is None else got
    finally:
        if conn is not None:
            conn.close()


def set_json(
    key: str,
    value: Any,
    legacy_path: Path,
    default_path: Path,
    *,
    indent: int | None = None,
) -> None:
    """写入状态 JSON：patched 测试路径写临时文件；正常路径写 SQLite `settings` 表。"""
    if _is_patched(legacy_path, default_path):
        _write_legacy_file(legacy_path, value, indent=indent)
        return

    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, json.dumps(value, ensure_ascii=False)),
        )
        conn.commit()
    except sqlite3.Error:
        # 极端情况（如库尚未 init_db 建表）回退写老 JSON，保证不丢用户操作
        _write_legacy_file(legacy_path, value, indent=indent)
    finally:
        conn.close()
