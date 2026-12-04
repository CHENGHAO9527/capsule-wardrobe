"""Local foreground segmentation for consistent wardrobe photos."""
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
from threading import Lock, Thread
from urllib.request import urlopen
from uuid import uuid4

from PIL import Image

BACKGROUND = "#f1efeb"
MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
EXPECTED_SHA256 = "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8"
MODEL_DIR = Path(__file__).resolve().parents[1] / "data" / "photo-models"
MODEL_LOCK = Lock()
_DOWNLOAD_LOCK = Lock()
_DOWNLOAD_STATE = {"running": False, "error": ""}
_STATUS_CACHE: dict[str, object] = {"stamp": None, "ready": False, "size": 0}


def model_path() -> Path:
    custom = (os.environ.get("CLOSET_STUDIO_MODEL_PATH") or "").strip()
    if custom:
        return Path(custom)
    return MODEL_DIR / "u2netp.onnx"


def _candidate_urls() -> list[str]:
    raw = (os.environ.get("CLOSET_STUDIO_MODEL_URL") or "").strip()
    urls = [u.strip() for u in raw.split(",") if u.strip()] if raw else []
    if MODEL_URL not in urls:
        urls.append(MODEL_URL)
    return urls


def _verify_model_file(path: Path) -> tuple[bool, int]:
    try:
        st = path.stat()
    except OSError:
        return False, 0
    stamp = (str(path), st.st_mtime_ns, st.st_size)
    if _STATUS_CACHE["stamp"] == stamp:
        return bool(_STATUS_CACHE["ready"]), int(_STATUS_CACHE["size"])
    try:
        data = path.read_bytes()
    except OSError:
        return False, 0
    ready = sha256(data).hexdigest() == EXPECTED_SHA256
    _STATUS_CACHE["stamp"] = stamp
    _STATUS_CACHE["ready"] = ready
    _STATUS_CACHE["size"] = len(data)
    return ready, len(data)


def model_status() -> dict:
    path = model_path()
    ready, size_bytes = _verify_model_file(path)
    with _DOWNLOAD_LOCK:
        downloading = bool(_DOWNLOAD_STATE["running"])
        error = str(_DOWNLOAD_STATE["error"] or "")
    return {
        "ready": ready,
        "path": str(path),
        "size_bytes": size_bytes,
        "downloading": downloading,
        "error": error,
    }


def download_model(timeout: int = 60) -> Path:
    path = model_path()
    ready, _ = _verify_model_file(path)
    if ready:
        return path

    last_err = "下载失败，请检查网络后重试。"
    data = b""
    for url in _candidate_urls():
        try:
            with urlopen(url, timeout=timeout) as response:
                data = response.read(6_000_000)
        except OSError as exc:
            last_err = f"下载失败（{exc}），请检查网络后重试。"
            continue
        if sha256(data).hexdigest() == EXPECTED_SHA256:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(f".{uuid4().hex}.tmp")
            try:
                temporary.write_bytes(data)
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
            _STATUS_CACHE["stamp"] = None
            _verify_model_file(path)
            return path
        last_err = "抠图模型下载不完整，请重试。"
    raise ValueError(last_err)


def ensure_model_async() -> bool:
    """后台异步预下载模型，避免在请求线程里阻塞。"""
    ready, _ = _verify_model_file(model_path())
    if ready:
        return False
    with _DOWNLOAD_LOCK:
        if _DOWNLOAD_STATE["running"]:
            return False
        _DOWNLOAD_STATE["running"] = True
        _DOWNLOAD_STATE["error"] = ""

    def _worker():
        err = ""
        try:
            download_model(timeout=60)
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
        finally:
            with _DOWNLOAD_LOCK:
                _DOWNLOAD_STATE["running"] = False
                _DOWNLOAD_STATE["error"] = err

    Thread(target=_worker, daemon=True, name="studio-model-download").start()
    return True


@lru_cache(maxsize=2)
def _load_net(path_str: str, stamp_ns: int):
    import cv2

    data = Path(path_str).read_bytes()
    return cv2.dnn.readNetFromONNX(data)


def _network(allow_sync_download: bool = False):
    path = model_path()
    ready, _ = _verify_model_file(path)
    if not ready:
        sync_env = (os.environ.get("CLOSET_STUDIO_SYNC_DOWNLOAD") or "").strip() == "1"
        if allow_sync_download or sync_env:
            download_model(timeout=30)
        else:
            ensure_model_async()
            raise ValueError(
                "抠图模型正在后台下载，请稍候片刻重试；现在可先用「保留原背景」或「整理纯色背景」。"
            )
    st = path.stat()
    return _load_net(str(path), st.st_mtime_ns)


def cutout(image: Image.Image) -> Image.Image:
    import cv2
    import numpy as np

    sample = np.asarray(image.resize((320, 320), Image.Resampling.LANCZOS), dtype=np.float32)
    if sample.max() == 0:
        raise ValueError("图片过暗，无法提取单品。")
    sample /= sample.max()
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    tensor = ((sample - mean) / std).transpose(2, 0, 1)[None]
    # OpenCV reuses mutable input/output buffers, even with a cached model.
    try:
        with MODEL_LOCK:
            net = _network()
            net.setInput(tensor)
            prediction = net.forward(net.getUnconnectedOutLayersNames()[0]).squeeze().copy()
    except cv2.error as exc:
        raise ValueError("抠图暂时不可用，可以保留照片或手动裁剪。") from exc
    peak = float(prediction.max())
    if not np.isfinite(prediction).all() or peak < 0.5:
        raise ValueError("未找到清晰单品。请框选衣服或鞋子，再生成预览。")
    alpha = np.clip((prediction - 0.12) / 0.78, 0, 1)
    foreground = float((alpha > 0.5).mean())
    if not 0.025 < foreground < 0.96:
        raise ValueError("单品和背景难以分开。请调整框选范围，给单品边缘留一点空间。")
    mask = Image.fromarray((alpha * 255).astype(np.uint8))
    mask = mask.resize(image.size, Image.Resampling.LANCZOS)
    result = image.convert("RGBA")
    result.putalpha(mask)
    return result.crop(mask.getbbox())
