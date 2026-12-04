"""胶囊衣橱 · FastAPI 入口。

启动：python -m uvicorn app.main:app --host 0.0.0.0 --port 8077
手机与电脑同一 WiFi 时，用电脑局域网 IP + :8077 访问。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import db, gate
from .models import ITEM_FIELDS, ItemIn, PlanIn, PlanSegment
from .models import clean_item_payload as _clean_payload
from .models import insert_item as _insert
from .models import update_item as _update
from .routes import items as items_routes
from .routes import media as media_routes
from .routes import plan as plan_routes
from .routes import sets as sets_routes
from .routes import system as system_routes
from .routes import today as today_routes
from .routes.items import api_stats
from .routes.plan import _plan_weather_segments, api_plan, api_plan_week
from .routes.system import APP_TAG, OCCASIONS, WEB_DIR, api_backup
from .routes.today import api_today


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="胶囊衣橱", lifespan=lifespan)

# 口令门。**没配 gate.json 时整段穿透**，本机行为与加它之前一字不差；
# 配了（= 挂到公网上）才要求先过门。见 app/gate.py 顶部为什么不用"来自本机"当判据。
gate.install(app)

for _router in (
    system_routes.router,
    items_routes.router,
    today_routes.router,
    plan_routes.router,
    sets_routes.router,
    media_routes.router,
):
    app.include_router(_router)

db.IMG_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/img", StaticFiles(directory=str(db.IMG_DIR)), name="img")
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

__all__ = [
    "app",
    "APP_TAG",
    "WEB_DIR",
    "OCCASIONS",
    "ItemIn",
    "ITEM_FIELDS",
    "PlanIn",
    "PlanSegment",
    "_clean_payload",
    "_insert",
    "_update",
    "_plan_weather_segments",
    "api_today",
    "api_stats",
    "api_plan",
    "api_plan_week",
    "api_backup",
]
