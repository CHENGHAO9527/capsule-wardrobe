# -*- coding: utf-8 -*-
"""统一隔离自检入口：先跑 tests/ 单元测试，再跑 scripts/ 全部独立隔离测试脚本。"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / ".runtime"

ISOLATED_SCRIPTS = [
    "scripts/test_photo.py",
    "scripts/test_crop.py",
    "scripts/test_kit.py",
    "scripts/test_wash.py",
    "scripts/test_dislike.py",
    "scripts/test_today_ux.py",
    "scripts/test_warmth.py",
    "scripts/test_sets.py",
    "scripts/test_tags.py",
    "scripts/test_l4i.py",
    "scripts/test_config.py",
    "scripts/test_gate.py",
    "scripts/test_backup.py",
    "scripts/test_lan.py",
    "scripts/test_plan.py",
    "scripts/test_today.py",
]


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if RUNTIME.is_dir():
        old = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{RUNTIME}{os.pathsep}{old}" if old else str(RUNTIME)
    return env


def _run(label: str, cmd: list[str], env: dict[str, str]) -> bool:
    t0 = time.monotonic()
    print(f"\n==> [{label}] {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env)
    dt = time.monotonic() - t0
    ok = proc.returncode == 0
    print(f"<== [{label}] {'PASS' if ok else f'FAIL({proc.returncode})'} ({dt:.1f}s)", flush=True)
    return ok


def main() -> int:
    env = _env()
    failed: list[str] = []

    if not _run("unittest", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], env):
        failed.append("tests/ (unittest)")

    for rel in ISOLATED_SCRIPTS:
        if not (ROOT / rel).is_file():
            continue
        if not _run(rel, [sys.executable, rel], env):
            failed.append(rel)

    print("\n" + "=" * 60)
    if failed:
        print(f"FAIL: {len(failed)} 项未通过:")
        for item in failed:
            print(f"  - {item}")
        return 1
    print(f"ALL PASS: unittest + {len(ISOLATED_SCRIPTS)} 个隔离脚本全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
