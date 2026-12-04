"""系统元数据、偏好、天气、备份、维护与页面路由。"""

from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import tempfile

from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

BACKUP_SKIP_DIRS = {"__pycache__", "photo-review", "photo-models"}

from .. import db, gate, outfits, photo, prefs, studio, weather
from ..catalog import (
    CATEGORIES, COLORS, COLLARS, FITS, LENGTHS, MATERIALS, PATTERNS,
    SLEEVES, SLOT_NAMES, STATUSES, STATUS_NAMES,
)
from ..engine import graph, rules
from ..models import CleanupIn, PrefsIn, WeatherCfgIn

router = APIRouter()

WEB_DIR = Path(__file__).resolve().parent.parent.parent / "web"
APP_TAG = "capsule-wardrobe"
OCCASIONS = list(rules.OCCASION_FORMALITY.keys())


@router.get("/api/ping")
def api_ping():
    """给启动器探活用：判断某个端口上跑的是不是本应用。

    只能回一个固定标识，不要返回业务数据 —— 它被调用时可能连库都还没初始化。
    """
    return {"app": APP_TAG}


@router.get("/api/meta")
def api_meta():
    return {
        "categories": CATEGORIES,
        "colors": [{"name": c, "hex": h, "neutral": n} for c, h, n in COLORS],
        "collars": COLLARS,
        "lengths": LENGTHS,
        "sleeves": SLEEVES,
        "fits": FITS,
        "materials": MATERIALS,
        "patterns": PATTERNS,
        "statuses": STATUSES,
        "status_names": STATUS_NAMES,
        "occasions": OCCASIONS,
        "slots": SLOT_NAMES,
        # 穿搭标签词表。**只下发引擎真的会读的标签**，前端按 slots 决定在哪层显示，
        # 免得出现"点了没反应"的控件。
        "tags": rules.TAGS,
        # 品类默认值下发到前端：选完槽位/品类就能就地填满，不用来回请求
        "category_defaults": catalog_defaults(),
        # 颜色词表也下发：图片测色不可信时（截图），前端要从模型给的命名里取颜色
        "color_words": catalog_color_words(),
        # 体感舒适温度（「26℃穿衣法则」里 26 的那个位置）。前端要显示、要能改。
        "comfort": prefs.comfort(),
        "comfort_range": [prefs.COMFORT_MIN, prefs.COMFORT_MAX],
        "comfort_folk": prefs.COMFORT_FOLK,
        "commute": prefs.commute(),
        "thermal_underlayer": prefs.thermal_underlayer(),
        "dryer_auto_clear": prefs.dryer_auto_clear(),
    }


def catalog_defaults():
    from .. import catalog
    return catalog.CATEGORY_DEFAULTS


def catalog_color_words():
    from .. import catalog
    return catalog.COLOR_WORDS


@router.get("/api/prefs")
def api_prefs():
    return {
        "ok": True,
        "prefs": prefs.load(),
        "range": [prefs.COMFORT_MIN, prefs.COMFORT_MAX],
        "default": prefs.DEFAULT_PREFS["comfort"],
        "folk": prefs.COMFORT_FOLK,
    }


@router.post("/api/prefs")
def api_prefs_save(payload: PrefsIn):
    """改「体感舒适温度」。

    它直接决定"多少度以上能只穿一件、多少度以下必须有第二层" ——
    所以改完必须让引擎的缓存失效。`_CORE_CACHE` 的键含 comfort，天然会失效；
    这里再清一次是防止将来有人把 comfort 从键里拿掉（那个坑吃过）。
    """
    saved = prefs.save(payload.model_dump(exclude_none=True))
    graph._CORE_CACHE.clear()
    from . import today as today_routes
    today_routes.clear_today_cache()
    return {"ok": True, "prefs": saved}


@router.get("/api/weather")
def api_weather(days: int = 14, force: bool = False):
    """当日 / 未来预报。

    **这个接口不会因为网络问题而返回 5xx。** 拿不到就 ok=False + reason，
    今日页安静地退回手动滑杆 —— 天气是个增强，不该让首页打不开。
    天气预报是直连 open-meteo 的，跟接没接大模型无关（模型 API 不联网）。
    """
    return weather.forecast(days=days, force=force)


@router.get("/api/weather/search")
def api_weather_search(q: str = ""):
    hits = weather.search_city(q)
    return {
        "ok": bool(hits),
        "q": q,
        "hits": hits,
        "reason": "" if hits else "没搜到这个城市 —— 换个写法试试，比如只写「杭州」。",
    }


@router.get("/api/weather/config")
def api_weather_config():
    cfg = weather.load_config()
    return {
        "config": cfg,
        "label": weather.city_label(cfg),
        "has_city": bool(cfg.get("city") and cfg.get("lat") is not None),
    }


@router.post("/api/weather/config")
def api_weather_config_save(payload: WeatherCfgIn):
    cfg = weather.save_config(payload.model_dump(exclude_none=True))
    return {"ok": True, "config": cfg, "label": weather.city_label(cfg)}


@router.get("/api/studio/status")
def api_studio_status():
    """云端/本地状态：抠图模型就绪情况、口令保护与状态存储后端。"""
    st = studio.model_status()
    return {
        **st,
        "gate_enabled": bool(gate.state()["enabled"]),
        "state_backend": "sqlite",
    }


@router.post("/api/maintenance/cleanup")
def api_maintenance_cleanup(payload: CleanupIn = CleanupIn()):
    """检查或清理孤儿图片与无用临时搭配记录。"""
    conn = db.get_conn()
    try:
        img_res = photo.cleanup_orphan_images(
            conn,
            db.IMG_DIR,
            min_age_seconds=max(0, int(payload.min_image_age_seconds)),
            dry_run=payload.dry_run,
        )
        outfit_res = outfits.prune_stale_outfits(
            conn,
            keep_days=max(0, int(payload.keep_days)),
            dry_run=payload.dry_run,
        )
        return {
            "ok": True,
            "dry_run": payload.dry_run,
            "images": img_res,
            "outfits": outfit_res,
        }
    finally:
        conn.close()


def _cleanup_temp_file(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


@router.get("/api/backup")
def api_backup():
    """把整个核心 `data/` 打包成一个 zip 流式下载。

    这是**唯一能把云上数据拿回来**的通道。云上的沙箱不归自己管 ——
    没有这个口子，数据就等于只存在别人家里，随时可能没了而自己不知道。

    ⚠️ 库要用 sqlite3 的在线备份 API 做**一致快照**再打包，
    不能边写边拷文件：拷出来可能是个坏库，而且**拷坏了不会报错**。
    ⚠️ 它在 `/api/` 下 → **口令门自动挡住未登录**（gate 对 `/api/*` 回 401）。
    """
    import zipfile

    conn = db.get_conn()
    try:
        snap = db.backup_db(conn)          # 一致快照，落在 data/ 下
    finally:
        conn.close()

    tmp_fd, tmp_name = tempfile.mkstemp(prefix="closet-data-", suffix=".zip")
    os.close(tmp_fd)
    tmp_zip = Path(tmp_name)

    try:
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, "data/closet.db")
            for p in sorted(db.DATA_DIR.rglob("*")):
                if not p.is_file():
                    continue
                rel = p.relative_to(db.DATA_DIR)
                # 跳过旧备份树、缓存目录及非核心大体积目录（如 photo-review / photo-models）
                if any(".bak-" in part or part in BACKUP_SKIP_DIRS for part in rel.parts):
                    continue
                # `closet.db.*`（-wal / -shm / .bak-…）是**正在被写的那个库**的伴生物。
                # 放进包毫无用处，还原时还可能把快照带歪 —— 上面那份快照是自洽的。
                if rel.name.startswith("closet.db."):
                    continue
                if p.resolve() in (snap.resolve(), db.DB_PATH.resolve()):
                    continue               # 用快照，不用正在被写的那个
                z.write(p, "data/" + rel.as_posix())
    except Exception:
        _cleanup_temp_file(tmp_zip)
        raise
    finally:
        snap.unlink(missing_ok=True)       # 快照只是这次请求的临时产物

    name = f"closet-data-{datetime.now().strftime('%Y%m%d-%H%M')}.zip"
    return FileResponse(
        tmp_zip,
        media_type="application/zip",
        filename=name,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
        background=BackgroundTask(_cleanup_temp_file, tmp_zip),
    )


def _page(filename: str, method: str):
    # no-store：开发期一直在改页面，浏览器缓存住旧 HTML 会让人以为改动没生效
    # （这个坑真踩过 —— 用户刷新后看到的还是上一版界面）。
    headers = {"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"}
    if method == "HEAD":
        return Response(status_code=200, headers=headers)
    return FileResponse(WEB_DIR / filename, headers=headers)


@router.api_route("/", methods=["GET", "HEAD"])
def index(request: Request):
    """首页 = 今日。打开就有一套能直接穿出门的搭配。"""
    return _page("today.html", request.method)


@router.api_route("/today", methods=["GET", "HEAD"])
def page_today(request: Request):
    return _page("today.html", request.method)


@router.api_route("/stats", methods=["GET", "HEAD"])
def page_stats(request: Request):
    """衣橱体检 —— 月报性质，不需要天天看，所以从首页降级到这里。"""
    return _page("index.html", request.method)


@router.api_route("/settings", methods=["GET", "HEAD"])
def page_settings(request: Request):
    """模型接入页。所有「去配置」的入口都指向这里 —— 之前把配置面板折叠在录入页里，
    用户点「去配置」跳过去什么也看不到。接入入口必须是一个稳定、独立、直接打开的地址。"""
    return _page("settings.html", request.method)


@router.api_route("/wardrobe", methods=["GET", "HEAD"])
def page_wardrobe(request: Request):
    return _page("wardrobe.html", request.method)


@router.api_route("/prebuy", methods=["GET", "HEAD"])
def page_prebuy(request: Request):
    return _page("prebuy.html", request.method)


@router.api_route("/plan", methods=["GET", "HEAD"])
def page_plan(request: Request):
    """一周穿搭 / 旅行穿搭。两个模式共用同一屏 —— 它们的区别只有一句代价函数。"""
    return _page("plan.html", request.method)


@router.api_route("/sets", methods=["GET", "HEAD"])
def page_sets(request: Request):
    """自己搭的套装。存下来之后，今日页会优先端出来。"""
    return _page("sets.html", request.method)
