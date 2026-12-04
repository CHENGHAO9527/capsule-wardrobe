"""Non-destructive photo preparation. Previews never update wardrobe records."""
from collections import deque
from pathlib import Path
import re
import time
from uuid import uuid4

from PIL import Image, ImageOps, ImageFilter

from . import imgs, studio

MANAGED_IMG_RE = re.compile(
    r"^[a-f0-9]{12}_(?:raw|display|llm|mask|worn|ai_display)\.(?:jpg|jpeg|png|webp)$"
)
_ITEM_IMG_COLS = ("img_raw", "img_display", "img_llm", "img_mask", "img_worn")


def referenced_image_names(conn) -> set[str]:
    """收集 items 表 5 个图片字段实际引用的精确文件名，避免误删 2.0 原图或展示图。"""
    cols = ", ".join(_ITEM_IMG_COLS)
    rows = conn.execute(f"SELECT {cols} FROM items").fetchall()
    names: set[str] = set()
    for row in rows:
        for idx, col in enumerate(_ITEM_IMG_COLS):
            val = row[col] if hasattr(row, "keys") else row[idx]
            if not val:
                continue
            name = Path(str(val).split("?", 1)[0]).name
            if name:
                names.add(name)
    return names


def cleanup_orphan_images(
    conn,
    img_dir: Path,
    min_age_seconds: int = 3600,
    dry_run: bool = True,
) -> dict:
    """安全清理无人引用的托管图片文件（不会触碰原图或未过期预览）。"""
    if not img_dir.is_dir():
        return {"orphan_count": 0, "orphan_bytes": 0, "deleted_count": 0, "freed_bytes": 0, "files": []}

    referenced = referenced_image_names(conn)
    now = time.time()
    orphans: list[tuple[Path, int]] = []
    for p in sorted(img_dir.iterdir()):
        if not p.is_file():
            continue
        if not MANAGED_IMG_RE.match(p.name):
            continue
        if p.name in referenced:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        if min_age_seconds > 0 and (now - st.st_mtime) < min_age_seconds:
            continue
        orphans.append((p, int(st.st_size)))

    total_bytes = sum(sz for _, sz in orphans)
    preview_names = [p.name for p, _ in orphans[:20]]
    if dry_run:
        return {
            "orphan_count": len(orphans),
            "orphan_bytes": total_bytes,
            "files": preview_names,
        }

    deleted = 0
    freed = 0
    for p, sz in orphans:
        try:
            p.unlink(missing_ok=True)
            deleted += 1
            freed += sz
        except OSError:
            continue
    return {
        "orphan_count": len(orphans),
        "orphan_bytes": total_bytes,
        "deleted_count": deleted,
        "freed_bytes": freed,
        "files": preview_names,
    }


def prepare(source: Path, output: Path, crop=None, background="keep", padding=0.08):
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
    if crop is None:
        image, _, trim = imgs.strip_bands(image)
    else:
        left, top, right, bottom = crop
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise ValueError("裁剪范围无效")
        w, h = image.size
        box = (round(left*w), round(top*h), round(right*w), round(bottom*h))
        if box[2]-box[0] < 24 or box[3]-box[1] < 24:
            raise ValueError("框选区域太小，请保留完整衣服")
        image = image.crop(box)
        trim = {"cropped": box != (0, 0, w, h), "box": list(box)}
    message = "已统一构图；未改变衣服的颜色和纹理。"
    mask = None
    if background == "studio":
        image = studio.cutout(image)
        message = "已换成统一的暖灰背景。保存前请检查单品轮廓和细节。"
    elif background == "cutout":
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise ValueError("主体提取依赖尚未安装，请安装 requirements.txt 中的依赖") from exc
        small = image.copy()
        small.thumbnail((900, 900))
        pixels = np.array(small)
        h, w = pixels.shape[:2]
        labels = np.zeros((h, w), np.uint8)
        edge = max(2, round(min(w, h)*0.015))
        cv2.grabCut(pixels, labels, (edge, edge, w-2*edge, h-2*edge),
                    np.zeros((1,65), np.float64), np.zeros((1,65), np.float64),
                    5, cv2.GC_INIT_WITH_RECT)
        alpha = np.where((labels == 1) | (labels == 3), 255, 0).astype('uint8')
        share = float((alpha > 0).mean())
        if not 0.04 < share < 0.93:
            message = "主体边界不清晰，已保留背景。请重新框选，或改用保留背景。"
        else:
            mask = Image.fromarray(alpha).resize(image.size, Image.Resampling.LANCZOS)
            mask = mask.filter(ImageFilter.GaussianBlur(0.4))
            rgba = image.convert("RGBA")
            rgba.putalpha(mask)
            bounds = mask.getbbox()
            image = rgba.crop(bounds) if bounds else rgba
            message = "已尝试提取主体。请检查鞋带、袖口和边缘；模特与衣服相连时无法可靠分开，可保留背景。"
    elif background == "plain":
        # Only connected, near-uniform border pixels. Never claim semantic segmentation.
        small = image.copy()
        small.thumbnail((420, 420))
        w, h = small.size
        px = small.load()
        border = ([px[x, 0] for x in range(w)] + [px[x, h-1] for x in range(w)]
                  + [px[0, y] for y in range(h)] + [px[w-1, y] for y in range(h)])
        ref = tuple(sorted(p[c] for p in border)[len(border)//2] for c in range(3))
        near = lambda p: max(abs(p[c]-ref[c]) for c in range(3)) <= 24
        agreement = sum(near(p) for p in border) / len(border)
        if agreement < 0.82:
            message = "背景不够单一，已保留背景。模特和杂物无法用纯色整理移除，请框选或换图。"
        else:
            seen = bytearray(w*h)
            queue = deque()
            def add(x, y):
                i = y*w+x
                if not seen[i] and near(px[x, y]):
                    seen[i] = 1
                    queue.append((x, y))
            for x in range(w):
                add(x, 0); add(x, h-1)
            for y in range(h):
                add(0, y); add(w-1, y)
            while queue:
                x, y = queue.popleft()
                for nx, ny in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                    if 0 <= nx < w and 0 <= ny < h:
                        add(nx, ny)
            removed = sum(seen) / (w*h)
            if not 0.05 <= removed <= 0.88:
                message = "主体与背景不易区分，已保留背景，请调整框选。"
            else:
                mask = Image.frombytes("L", (w,h), bytes(0 if v else 255 for v in seen))
                bounds = mask.getbbox()
                mask = mask.resize(image.size, Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(0.4))
                rgba = image.convert("RGBA")
                rgba.putalpha(mask)
                # Use all retained foreground, never discard detached sleeves or accessories.
                if bounds:
                    sx, sy = image.width/w, image.height/h
                    b = (int(bounds[0]*sx), int(bounds[1]*sy), min(image.width, int(bounds[2]*sx)+1), min(image.height, int(bounds[3]*sy)+1))
                    rgba = rgba.crop(b)
                image = rgba
                message = "已整理边缘相连的纯色背景。请对照原图检查浅色衣服、袖口和细节。"
    files = save_versions(image, output, uuid4().hex[:12], padding,
                          studio.BACKGROUND if background == "studio" else "white")
    return {**files, "message": message, "trim": trim}


def save_versions(image, output, uid, padding=0.02, backdrop="white"):
    output.mkdir(parents=True, exist_ok=True)

    def compose(width):
        height = round(width*1.25)
        fitted = ImageOps.contain(image, (round(width*(1-2*padding)), round(height*(1-2*padding))), Image.Resampling.LANCZOS)
        result = Image.new("RGB", (width,height), backdrop)
        result.paste(fitted, ((width-fitted.width)//2,(height-fitted.height)//2), fitted.getchannel("A") if fitted.mode == "RGBA" else None)
        return result
    display, model = f"{uid}_display.webp", f"{uid}_llm.jpg"
    compose(1080).save(output/display, "WEBP", quality=92)
    compose(512).save(output/model, "JPEG", quality=85)
    mask_name = None
    if image.mode == "RGBA":
        mask_name = f"{uid}_mask.png"
        image.save(output/mask_name)
    return {"img_display": f"/img/{display}", "img_llm": f"/img/{model}",
            "img_mask": f"/img/{mask_name}" if mask_name else None}


def save_upload_preview(clean, output, uid, garment_ok):
    """Only segment and compose source pixels. Keep uploads usable if segmentation fails."""
    try:
        if not garment_ok:
            raise ValueError("截图中没有找到清晰单品")
        subject = studio.cutout(clean)
    except (ValueError, ImportError, RuntimeError, OSError):
        return save_versions(clean, output, uid), "review"
    return save_versions(subject, output, uid, 0.08, studio.BACKGROUND), "studio"
