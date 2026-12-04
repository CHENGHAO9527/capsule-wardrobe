"""预下载并校验人像/衣物前景抠图模型（u2netp.onnx），适合云端部署前运行。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import studio  # noqa: E402


def main() -> int:
    status = studio.model_status()
    if status["ready"]:
        print(f"OK: 模型已就绪 -> {status['path']} ({status['size_bytes']} bytes)")
        return 0
    print(f"正在下载抠图模型 -> {status['path']}")
    path = studio.download_model(timeout=90)
    print(f"OK: 下载并校验完成 -> {path} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
