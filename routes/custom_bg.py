"""自定义画布背景：用户上传一张图，作为画布空白处的背景，铺在所有主题之上。

与主题体系解耦：任何主题都能叠，移除后回落到主题自身的背景。
图片存插件持久化数据目录 custom_bg/，单槽位——换图即删旧文件，
文件名固定 custom_bg.<扩展名>，不信任用户给的原始文件名（防路径穿越）。
"""

import os

from aiohttp import web

from ..core.paths import _custom_bg_dir
from ..core.settings import _load_settings, _save_settings

_ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}

# 透明度 / 亮度的持久化跟着全局 canvas_settings.json 走（custom_bg_adjust 键），
# 不单独存文件。


def _read_adjust():
    """读调节值（钳范围在 settings 层做）；缺失 / 坏了回默认"""
    return _load_settings()["custom_bg_adjust"]


def _current_bg():
    """当前唯一的自定义背景文件路径；没设置时返回 None"""
    folder = _custom_bg_dir()
    for name in sorted(os.listdir(folder)):
        if name.startswith("custom_bg."):
            return os.path.join(folder, name)
    return None


async def get_custom_bg(request):
    """查询有没有背景；有就带上 mtime，前端拿它当缓存版本号。调节值一并返回"""
    path = _current_bg()
    adjust = _read_adjust()
    if not path:
        return web.json_response({"exists": False, **adjust})
    return web.json_response(
        {"exists": True, "mtime": int(os.path.getmtime(path)), **adjust}
    )


async def save_custom_bg_adjust(request):
    """保存透明度 / 亮度（百分比）。服务端再钳一遍范围，防前端传坏值"""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "请求格式不正确"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "请求格式不正确"}, status=400)
    try:
        values = _save_settings(custom_bg_adjust=body)["custom_bg_adjust"]
    except OSError as exc:
        return web.json_response({"error": f"保存失败: {exc}"}, status=500)
    return web.json_response(values)


async def custom_bg_file(request):
    """把背景图原样返回给前端当 body 背景"""
    path = _current_bg()
    if not path:
        return web.json_response({"error": "没有自定义背景"}, status=404)
    return web.FileResponse(path)


async def upload_custom_bg(request):
    """multipart 上传一张图，存成 custom_bg.<扩展名>，顺带清掉旧扩展名的文件"""
    try:
        reader = await request.multipart()
    except Exception:
        return web.json_response({"error": "请求格式不正确"}, status=400)

    ext = ""
    dest = ""
    while True:
        part = await reader.next()
        if part is None:
            break
        if part.name != "file" or not part.filename:
            while await part.read_chunk():
                pass
            continue
        ext = os.path.splitext(part.filename)[1].lower()
        if ext not in _ALLOWED_EXT:
            return web.json_response(
                {"error": "只支持 png / jpg / webp / gif 图片"}, status=400
            )
        dest = os.path.join(_custom_bg_dir(), f"custom_bg{ext}")
        try:
            with open(dest, "wb") as handle:
                while True:
                    chunk = await part.read_chunk()
                    if not chunk:
                        break
                    handle.write(chunk)
        except OSError as exc:
            return web.json_response({"error": f"保存失败: {exc}"}, status=500)

    if not dest:
        return web.json_response({"error": "没有收到图片"}, status=400)

    # 单槽位：新图落盘后，清掉别的扩展名的旧文件
    folder = _custom_bg_dir()
    for name in os.listdir(folder):
        if name.startswith("custom_bg.") and name != os.path.basename(dest):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass

    return web.json_response(
        {"exists": True, "mtime": int(os.path.getmtime(dest)), **_read_adjust()}
    )


async def delete_custom_bg(request):
    """移除背景：删文件，前端回落到主题背景"""
    folder = _custom_bg_dir()
    for name in os.listdir(folder):
        if name.startswith("custom_bg."):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
    return web.json_response({"exists": False, **_read_adjust()})