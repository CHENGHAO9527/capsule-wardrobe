"""图片上传、2.0 图片整理工作室、上身自拍与视觉识别路由。"""

from __future__ import annotations

import math
from pathlib import Path
import re

from fastapi import APIRouter, Body, File, HTTPException, Response, UploadFile

from .. import colorlab, db, imgs, photo, vision
from ..models import PhotoPrepareIn, VisionConfigIn

router = APIRouter()


def _selfie_path(outfit: str) -> Path:
    if not re.fullmatch(r"[1-9][0-9]{0,17}(?:-[1-9][0-9]{0,17}){0,9}", outfit):
        raise HTTPException(400, "搭配编号无效")
    ids = [int(value) for value in outfit.split("-")]
    if ids != sorted(set(ids)):
        raise HTTPException(400, "搭配编号无效")
    return db.DATA_DIR / "outfit-selfies" / f"{outfit}.jpg"


@router.get("/api/outfit-selfies/{outfit}")
def api_outfit_selfie(outfit: str):
    headers = {"Cache-Control": "no-store"}
    try:
        image = _selfie_path(outfit).read_bytes()
    except FileNotFoundError as exc:
        raise HTTPException(404, "这套搭配还没有自拍", headers=headers) from exc
    return Response(image, media_type="image/jpeg", headers=headers)


@router.post("/api/outfit-selfies/{outfit}")
def api_save_outfit_selfie(outfit: str, file: UploadFile = File(...)):
    from PIL import Image, ImageOps, UnidentifiedImageError
    from uuid import uuid4

    path = _selfie_path(outfit)
    limit = 20 * 1024 * 1024
    raw = file.file
    raw.seek(0, 2)
    if raw.tell() > limit:
        raise HTTPException(413, "自拍请小于 20 MB")
    raw.seek(0)
    try:
        with Image.open(raw) as source:
            if source.width * source.height > 40_000_000:
                raise HTTPException(413, "自拍像素过大，请缩小后上传")
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((1200, 1600), Image.Resampling.LANCZOS)
    except Image.DecompressionBombError as exc:
        raise HTTPException(413, "自拍像素过大，请缩小后上传") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(400, "无法读取自拍，请选择 JPG、PNG 或 WebP 图片") from exc

    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        image.save(temp, format="JPEG", quality=90)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return {"ok": True}


@router.delete("/api/outfit-selfies/{outfit}")
def api_remove_outfit_selfie(outfit: str):
    _selfie_path(outfit).unlink(missing_ok=True)
    return {"ok": True}


@router.post("/api/upload")
async def api_upload(file: UploadFile = File(...)):
    """存原图 + 生成展示图与模型图 + 就地提取主色。"""
    from PIL import Image, ImageOps, UnidentifiedImageError
    from starlette.concurrency import run_in_threadpool
    import io
    import uuid

    limit = 20 * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(413, "图片请小于 20 MB")
        chunks.append(chunk)
    raw = b"".join(chunks)

    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.width * source.height > 40_000_000:
                raise HTTPException(413, "图片像素过大，请缩小后上传")
            im = ImageOps.exif_transpose(source).convert("RGB")
    except Image.DecompressionBombError as exc:
        raise HTTPException(413, "图片像素过大，请缩小后上传") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(400, f"图片无法解析：{exc}") from exc

    db.IMG_DIR.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex[:12]
    raw_path = db.IMG_DIR / f"{uid}_raw.jpg"

    im.save(raw_path, "JPEG", quality=92)   # 原图永久归档，标准化会丢信息

    clean, box, trim = imgs.strip_bands(im)

    try:
        color = colorlab.dominant_color(clean)
    except Exception as exc:
        color = {"name": "", "hex": "", "neutral": 0, "observed_hex": "",
                 "share": 0.0, "confident": False, "framed": False,
                 "color_error": str(exc)}
    color["trimmed"] = trim["cropped"]
    color["trim_box"] = list(box)
    color["garment_ok"] = trim["garment_ok"]
    color["keep"] = trim["keep"]

    versions, photo_status = await run_in_threadpool(
        photo.save_upload_preview, clean, db.IMG_DIR, uid, trim["garment_ok"]
    )

    return {"uid": uid,
            "img_raw": f"/img/{raw_path.name}",
            **versions,
            "photo_status": photo_status,
            "trimmed": trim["cropped"],
            "trim": trim,
            "color": color}


@router.post("/api/photos/prepare")
def api_photo_prepare(body: PhotoPrepareIn):
    """Create a new preview; item updates remain an explicit separate PATCH."""
    if not re.fullmatch(r"/img/[a-f0-9]{12}_raw\.jpg", body.img_raw):
        raise HTTPException(400, "请使用已上传的原图")
    source = db.IMG_DIR / Path(body.img_raw).name
    if not source.is_file():
        raise HTTPException(404, "原图不存在，请重新上传")
    if body.background not in ("studio", "keep", "plain", "cutout"):
        raise HTTPException(400, "不支持的背景处理方式")
    if not math.isfinite(body.padding) or not 0.02 <= body.padding <= 0.20:
        raise HTTPException(400, "留白范围应为 2%～20%")
    if body.crop is not None and (len(body.crop) != 4 or not all(math.isfinite(v) for v in body.crop)):
        raise HTTPException(400, "裁剪范围需要四个有效坐标")
    try:
        result = photo.prepare(source, db.IMG_DIR, body.crop, body.background, body.padding)
    except ValueError as exc:
        raise HTTPException(400, str(exc))

    # 顺手清理超过 1 小时的废弃预览图，避免图片目录无限膨胀；失败不影响预览返回。
    try:
        conn = db.get_conn()
        try:
            photo.cleanup_orphan_images(conn, db.IMG_DIR, min_age_seconds=3600, dry_run=False)
        finally:
            conn.close()
    except Exception:
        pass
    return result


@router.get("/api/vision/config")
def api_vision_config():
    return vision.public_config()


@router.post("/api/vision/config")
def api_vision_config_save(payload: VisionConfigIn):
    vision.save_config(payload.model_dump(exclude_none=True))
    return vision.public_config()


@router.post("/api/vision/test")
def api_vision_test():
    return vision.test_connection()


@router.post("/api/vision/analyze")
def api_vision_analyze(payload: dict = Body(...)):
    """批量识别。"""
    from concurrent.futures import ThreadPoolExecutor

    items = payload.get("items") or []
    enabled, reason = vision.available()
    if not enabled:
        return {"enabled": False, "reason": reason, "results": {}, "errors": {}}

    def one(entry: dict):
        key = str(entry.get("key"))
        uid = str(entry.get("uid") or "")

        if not uid or not all(c in "0123456789abcdef" for c in uid):
            return key, {"ok": False, "error": "图片标识不合法"}
        path = db.IMG_DIR / f"{uid}_llm.jpg"
        if not path.exists():
            path = db.IMG_DIR / f"{uid}_raw.jpg"
        if not path.exists():
            return key, {"ok": False, "error": "找不到图片"}

        slot = entry.get("slot") or None
        return key, vision.analyze(path, fallback_slot=slot)

    results, errors = {}, {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for key, res in pool.map(one, items[:200]):
            if res.get("ok"):
                results[key] = res
            else:
                errors[key] = res.get("error", "识别失败")
    return {"enabled": True, "results": results, "errors": errors}
