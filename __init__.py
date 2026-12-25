"""
ComfyUI-Infinite-Canvas

把 ComfyUI 变成一块无限画布：节点即素材，拖线即派发。

- web/         ComfyUI 扩展入口（infinite_canvas.js，会被前端加载）
- frontend/    Vue 源码，npm run build 后输出到 frontend/dist
- core/        后端实现（路径、设置、资产库、工作流、画布、媒体、ComfyUI 队列、时间线、AI 助手）
- routes/      接口层，handler 按域分文件，统一在 routes.register() 挂到 app 上
- scripts/     开发用校验脚本（不随插件发布）

本文件只留 ComfyUI 扩展必需的入口和启动逻辑。
"""

import os

# 只有启动时打印路径要用到这两个；其余实现都在子模块里
from .core.paths import _FRONTEND_DIST, _canvas_dir, _workflow_dir

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]


def register_routes(app):
    """把全部接口挂到 app 上（实现见 routes/，handler 按域分文件）。"""
    from .routes import register

    register(app)



def _register_routes():
    try:
        from aiohttp import web
        from server import PromptServer
    except Exception as exc:
        print(f"[Infinite-Canvas] 无法导入 aiohttp/server: {exc}")
        return

    app = getattr(PromptServer.instance, "app", None)
    if app is None:
        print("[Infinite-Canvas] PromptServer.app 不可用")
        return

    # Vue 构建产物：web/ 只放扩展入口脚本，页面本体在这里托管
    if os.path.isdir(_FRONTEND_DIST):
        print(f"[Infinite-Canvas] 前端: /infinite_canvas/app -> {_FRONTEND_DIST}")
    else:
        print(
            f"[Infinite-Canvas] 缺少 {_FRONTEND_DIST}，"
            "请先在 frontend/ 执行 npm install && npm run build"
        )

    # 编辑器 iframe 首次加载时，ComfyUI 的 #splash-loader 已在 index.html 首帧渲染，
    # 等扩展 JS 注入 CSS 才会隐藏，因此会闪一下 Comfy logo。
    # 这里在返回首页 HTML 时直接注入隐藏样式，做到首帧即无启动页。
    try:
        from aiohttp import web

        @web.middleware
        async def _editor_splash_middleware(request, handler):
            response = await handler(request)
            if (
                request.method == "GET"
                and request.path == "/"
                and "infinite-canvas-editor" in request.query
                and isinstance(response, web.FileResponse)
            ):
                web_root = getattr(PromptServer.instance, "web_root", None)
                if web_root:
                    index_path = os.path.join(web_root, "index.html")
                    if os.path.isfile(index_path):
                        with open(index_path, encoding="utf-8") as fh:
                            html = fh.read()
                        inject = (
                            '<style id="infinite-canvas-editor-splash">'
                            "#splash-loader{display:none!important}"
                            "</style>"
                        )
                        if "</head>" in html:
                            html = html.replace("</head>", inject + "</head>", 1)
                            new_response = web.Response(
                                text=html,
                                content_type="text/html",
                                charset="utf-8",
                            )
                            new_response.headers["Cache-Control"] = (
                                "no-store, must-revalidate"
                            )
                            new_response.headers["Pragma"] = "no-cache"
                            new_response.headers["Expires"] = "0"
                            response = new_response
            return response

        app.middlewares.append(_editor_splash_middleware)
    except Exception as exc:
        print(f"[Infinite-Canvas] 编辑器首帧 splash 隐藏未启用: {exc}")

    register_routes(app)
    print(f"[Infinite-Canvas] 工作流目录: {_workflow_dir()}")
    print(f"[Infinite-Canvas] 画布目录: {_canvas_dir()}")

    # 原生工作流 → 画布 API 工作流自动同步（配置见 user/ComfyUI-Infinite-Canvas/native_sync.json）
    from .core.native_sync import start_native_sync

    start_native_sync()


_register_routes()

print("[Infinite-Canvas] 已加载")
