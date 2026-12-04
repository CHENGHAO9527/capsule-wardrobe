"""用户偏好：体感舒适温度（「26℃穿衣法则」里那个 26 的位置）。

为什么单独一个文件、落在 data/ 下：它**不是"某件衣服的属性"**，而是
"这个人怕不怕冷" —— 跟天气的城市、模型的服务商一样，是整库级别的设置，
所以和 `weather.json` / `vision.json` 一个路子，不进 items 表。

**为什么默认 22 而不是法则原文的 26**：26 是标给儿童的（怕冷、代谢不同）。
拿本机真实的 27 件衣橱从 30℃ 扫到 0℃，26 会让"16℃ 穿 T恤+卫衣+夹克"被判成
不够暖（那套的保暖值只有 9，26-16=10 差 1），而 21~22 才对得上体感：
  · 舒适线 26 → 这套衣橱只覆盖到 17℃
  · 舒适线 22 → 覆盖到 13℃
  · 舒适线 21 → 覆盖到 12℃
所以**做成可调的**，不写死。改它在 `/settings`。
"""

from __future__ import annotations

import json
from pathlib import Path

from . import state

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CONFIG_PATH = DATA_DIR / "prefs.json"
_DEFAULT_CONFIG_PATH = CONFIG_PATH
_STATE_KEY = "state:prefs"

# 舒适线允许的范围。上限给到 28 是留出"很怕冷"的人；下限 18 是"很抗冻"。
COMFORT_MIN, COMFORT_MAX = 18.0, 28.0
# 法则原文的 26（儿童标准），界面上作为一档参考值列出来
COMFORT_FOLK = 26.0
COMMUTE_MODES = ("ebike", "bike", "drive")

DEFAULT_PREFS = {
    "comfort": 22.0,
    "commute": "ebike",
    "thermal_underlayer": True,
    "dryer_auto_clear": True,
}


def normalize_commute(val, default: str = "ebike") -> str:
    """归一化通勤方式；兼容旧值 'ride' → 'ebike'。"""
    c = str(val or "").strip().lower()
    if c == "ride":
        return "ebike"
    return c if c in COMMUTE_MODES else default


def _read() -> dict:
    """读配置。**任何失败都退回默认值** —— 这个值挂在"打开首页"这条路径上，
    一个坏掉的 json 不该让首页打不开。"""
    raw = state.get_json(_STATE_KEY, CONFIG_PATH, _DEFAULT_CONFIG_PATH, {})
    return raw if isinstance(raw, dict) else {}


def load() -> dict:
    prefs = dict(DEFAULT_PREFS)
    prefs.update(_read())
    prefs["comfort"] = _clamp(prefs.get("comfort"))
    prefs["commute"] = normalize_commute(prefs.get("commute"), DEFAULT_PREFS["commute"])
    prefs["thermal_underlayer"] = bool(prefs.get("thermal_underlayer"))
    prefs["dryer_auto_clear"] = bool(prefs.get("dryer_auto_clear"))
    return prefs


def save(patch: dict) -> dict:
    prefs = load()
    if "comfort" in patch and patch["comfort"] is not None:
        prefs["comfort"] = _clamp(patch["comfort"])
    if "commute" in patch and patch["commute"] is not None:
        norm = normalize_commute(patch["commute"], "")
        if norm in COMMUTE_MODES:
            prefs["commute"] = norm
    if "thermal_underlayer" in patch and patch["thermal_underlayer"] is not None:
        prefs["thermal_underlayer"] = bool(patch["thermal_underlayer"])
    if "dryer_auto_clear" in patch and patch["dryer_auto_clear"] is not None:
        prefs["dryer_auto_clear"] = bool(patch["dryer_auto_clear"])
    state.set_json(_STATE_KEY, prefs, CONFIG_PATH, _DEFAULT_CONFIG_PATH, indent=2)
    return prefs


def comfort() -> float:
    """当前的体感舒适温度。引擎每一处都走这里，不要在别处写死。"""
    return load()["comfort"]


def commute() -> str:
    """当前通勤方式：'ebike'（电瓶车抗风）、'bike'（自行车三层）或 'drive'（开车常规）。"""
    return load()["commute"]


def thermal_underlayer() -> bool:
    """冷天非短裤/极薄长裤是否默认可配秋裤。"""
    return bool(load()["thermal_underlayer"])


def dryer_auto_clear() -> bool:
    """烘干机模式：洗衣篮是否跨天自动放回。"""
    return bool(load()["dryer_auto_clear"])


def _clamp(v) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return DEFAULT_PREFS["comfort"]
    return max(COMFORT_MIN, min(COMFORT_MAX, round(f, 1)))
