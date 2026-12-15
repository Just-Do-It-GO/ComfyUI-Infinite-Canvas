"""设置类接口：悬浮球位置、快捷键。（AI 助手接口见 agent.py）"""

from aiohttp import web
from ..core.settings import _load_settings, _save_settings


async def get_settings(request):
    return web.json_response(_load_settings())


async def get_fab_position(request):
    return web.json_response({"fab_position": _load_settings().get("fab_position")})


async def get_keymap(request):
    return web.json_response(_load_settings().get("keymap"))


async def save_keymap(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    return web.json_response(_save_settings(keymap=payload)["keymap"])


async def save_prefs(request):
    """全局偏好（常驻显存胶囊 / 连线流光 / 主题）：缺的字段不动"""
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    kwargs = {}
    if "mem_pill" in payload:
        kwargs["mem_pill"] = bool(payload["mem_pill"])
    if "edge_flow" in payload:
        kwargs["edge_flow"] = bool(payload["edge_flow"])
    if isinstance(payload.get("theme"), str):
        kwargs["theme"] = payload["theme"]
    if not kwargs:
        return web.json_response({"error": "没有可保存的字段"}, status=400)
    settings = _save_settings(**kwargs)
    return web.json_response(
        {
            "mem_pill": settings["mem_pill"],
            "edge_flow": settings["edge_flow"],
            "theme": settings["theme"],
        }
    )


async def save_fab_position(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    try:
        fab = {
            "fx": min(max(float(payload.get("fx")), 0.0), 1.0),
            "fy": min(max(float(payload.get("fy")), 0.0), 1.0),
            "ts": int(payload.get("ts") or 0),
        }
    except (TypeError, ValueError):
        return web.json_response({"error": "位置格式不正确"}, status=400)
    return web.json_response(
        {"fab_position": _save_settings(fab_position=fab)["fab_position"]}
    )