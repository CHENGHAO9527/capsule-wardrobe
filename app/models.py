"""统一模型与单品 Schema 定义（Single Source of Truth）。"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, field_validator

from .engine import rules


class ItemIn(BaseModel):
    name: str
    slot: str
    category: str
    stage: str = "owned"
    color_main: Optional[str] = None
    color_hex: Optional[str] = None
    is_neutral: int = 0
    color_second: Optional[str] = None
    pattern: Optional[str] = "纯色"
    formality: Optional[int] = 3
    temp_min: Optional[int] = 5
    temp_max: Optional[int] = 30
    # 保暖值（℃）—— 「26℃穿衣法则」里的那个数。只上装参与加总。
    # ⚠️ 必须在这里显式声明：`_insert()` 按 ITEM_FIELDS 过滤，
    # 没声明的字段会被静默丢掉（img_* 就是这么丢了整整一版）。
    warmth: Optional[int] = None
    thickness: Optional[int] = 3
    collar: Optional[str] = None
    length_band: Optional[str] = "常规"
    sleeve: Optional[str] = "长袖"
    fit: Optional[str] = "合身"
    material: Optional[str] = None
    status: str = "in_wardrobe"
    location: Optional[str] = None
    notes: Optional[str] = None
    intent: Optional[str] = None
    source_url: Optional[str] = None
    eval_batch_id: Optional[int] = None
    purchase_price: Optional[float] = None
    purchase_date: Optional[str] = None
    is_signature: int = 0
    # 穿搭标签（JSON 数组字符串）。**必须在模型里显式声明** —— _insert() 按
    # ITEM_FIELDS 过滤，没声明的字段会被静默丢掉（img_* 就是这么丢了整整一版）。
    tags: Optional[str] = None
    # 图片集合。**必须在模型里显式声明** —— _insert() 按
    # ITEM_FIELDS 过滤，没声明的字段会被静默丢掉。
    img_raw: Optional[str] = None
    img_display: Optional[str] = None
    img_llm: Optional[str] = None
    img_mask: Optional[str] = None
    img_worn: Optional[str] = None

    @field_validator("tags", mode="before")
    @classmethod
    def _norm_tags(cls, v):
        """tags 允许数组、JSON 字符串或手写逗号分隔，统一成入库用的 JSON 字符串。

        **必须在模型层归一化**：`clean_item_payload` 是在 Pydantic 校验之后才跑的，
        数组传进来会在 422 就被挡下，根本轮不到它（实测过 —— apitest 直接报 422）。
        """
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, (list, tuple, set)):
            return rules.dump_tags(v) or None
        return rules.dump_tags(rules.item_tags({"tags": v})) or None


ITEM_FIELDS = list(ItemIn.model_fields.keys())
ITEM_IMAGE_FIELDS = ("img_raw", "img_display", "img_llm", "img_mask", "img_worn")

# 参与「能不能搭」判定的字段 —— 缓存键必须覆盖它们，不能只用 id。
# **加了新的判定字段（比如 tags）一定要加到这里**，否则改了它搭配不变 ——
# 同一个坑（指纹不覆盖）已经吃过一次了。
FINGERPRINT_FIELDS = (
    "id", "slot", "category", "temp_min", "temp_max", "warmth",
    "formality",
    "thickness", "color_hex", "is_neutral", "collar", "sleeve",
    "length_band", "fit", "material", "pattern", "tags",
    "status", "stage",
)


def clean_item_payload(data: dict) -> dict:
    """过滤到已声明字段 + 归一化 tags。"""
    cleaned = {k: v for k, v in data.items() if k in ITEM_FIELDS}
    if "tags" in cleaned:
        v = cleaned["tags"]
        if v is None or (isinstance(v, str) and not v.strip()):
            cleaned["tags"] = None
        elif isinstance(v, (list, tuple, set)):
            cleaned["tags"] = rules.dump_tags(v) or None
        else:
            cleaned["tags"] = rules.dump_tags(rules.item_tags({"tags": v})) or None
    return cleaned


def insert_item(conn, data: dict) -> int:
    cleaned = clean_item_payload(data)
    cols = ", ".join(cleaned)
    ph = ", ".join("?" * len(cleaned))
    cur = conn.execute(
        f"INSERT INTO items ({cols}) VALUES ({ph})",
        list(cleaned.values()),
    )
    return int(cur.lastrowid)


def update_item(conn, item_id: int, data: dict) -> None:
    cleaned = clean_item_payload(data)
    if not cleaned:
        return
    sets = ", ".join(f"{k} = ?" for k in cleaned)
    conn.execute(
        f"UPDATE items SET {sets}, updated_at = datetime('now','localtime') WHERE id = ?",
        list(cleaned.values()) + [item_id],
    )


class PrefsIn(BaseModel):
    comfort: Optional[float] = None
    commute: Optional[str] = None
    thermal_underlayer: Optional[bool] = None
    dryer_auto_clear: Optional[bool] = None


class PrebuyIn(BaseModel):
    temp: Optional[int] = None
    occasion: Optional[str] = None
    save: bool = True


class FeedbackIn(BaseModel):
    outfit_id: Optional[int] = None
    gesture: str          # accepted | skipped | rejected | auto_worn
    items: Optional[list[dict]] = None
    temp: Optional[float] = None
    occasion: Optional[str] = None
    score: Optional[float] = None


class FeelIn(BaseModel):
    outfit_id: Optional[int] = None
    verdict: str          # cold / hot
    temp: float = 20
    items: Optional[list[dict]] = None
    occasion: Optional[str] = None
    score: Optional[float] = None


class KitIn(BaseModel):
    label: str = "旅行"
    start: str
    n_days: int = 1
    item_ids: list[int] = []
    temps: Optional[list[dict]] = None


class LaundryIn(BaseModel):
    item_id: int
    # true = 洗了，false = 放回。默认"洗"：这个接口的主要用法就是把它丢进篮子。
    washed: bool = True


class WeatherCfgIn(BaseModel):
    city: Optional[str] = None
    admin: Optional[str] = None
    country: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    timezone: Optional[str] = None
    bias: Optional[str] = None


class PlanSegment(BaseModel):
    """旅行的一"段"：一段日子待在一个地方。"""
    label: Optional[str] = None
    city: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    start: Optional[str] = None
    days: int = 3


class PlanIn(BaseModel):
    mode: str = "week"
    start: Optional[str] = None
    n_days: int = 7
    city: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    segments: Optional[list[PlanSegment]] = None
    occasion: Optional[str] = None
    commute: Optional[str] = None
    temps: Optional[list[float]] = None
    days: Optional[list[dict]] = None
    seed: Optional[int] = 0
    use_llm: bool = True
    must_ids: Optional[list[int]] = None


class SetIn(BaseModel):
    name: Optional[str] = None
    item_ids: Optional[list[int]] = None
    occasion: Optional[str] = None
    note: Optional[str] = None


class SetEvalIn(BaseModel):
    item_ids: list[int] = []
    occasion: Optional[str] = None


class SetUseIn(BaseModel):
    temp: float = 20
    occasion: Optional[str] = None


class PhotoPrepareIn(BaseModel):
    img_raw: str
    crop: Optional[list[float]] = None
    background: str = "keep"
    padding: float = 0.08


class VisionConfigIn(BaseModel):
    provider: Optional[str] = None
    kind: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    timeout: Optional[int] = None
    enabled: Optional[bool] = None


class CleanupIn(BaseModel):
    dry_run: bool = True
    keep_days: int = 1
    min_image_age_seconds: int = 3600


class StatusBatchIn(BaseModel):
    item_ids: list[int]
    status: str
