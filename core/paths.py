"""路径与目录：插件数据、工作流、画布、素材、缩略图的唯一来源。"""

import os


# 插件根目录：core/ 的上一层（web/、frontend/、user/ 都在根目录下）
_NODE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_FRONTEND_DIST = os.path.join(_NODE_ROOT, "frontend", "dist")

# 插件的持久化数据（工作流、画布、画布设置、提示词库、缩略图缓存）统一放在
# ComfyUI 的用户目录下，节点重装/更新不会丢
_DATA_SUBDIR = "ComfyUI-Infinite-Canvas"

_data_dir_cache = None

API_PREFIX = "/infinite_canvas/api"


def _data_dir():
    global _data_dir_cache
    if _data_dir_cache:
        return _data_dir_cache

    base = None
    try:
        import folder_paths

        base = folder_paths.get_user_directory()
    except Exception:
        base = None
    if not base:
        base = os.path.join(_NODE_ROOT, "user")

    root = os.path.join(base, _DATA_SUBDIR)
    os.makedirs(root, exist_ok=True)
    _data_dir_cache = root
    return root


def _workflow_dir():
    return os.path.join(_data_dir(), "workflows")


def _canvas_dir():
    return os.path.join(_data_dir(), "canvases")


def _settings_path():
    return os.path.join(_data_dir(), "canvas_settings.json")


def _prompts_path():
    return os.path.join(_data_dir(), "prompts.json")


def _custom_bg_dir():
    # 自定义画布背景图：单槽位，文件名固定 custom_bg.<扩展名>，换图时删旧文件
    d = os.path.join(_data_dir(), "custom_bg")
    os.makedirs(d, exist_ok=True)
    return d


def _input_dir():
    try:
        import folder_paths

        return folder_paths.get_input_directory()
    except Exception:
        return os.path.join(_NODE_ROOT, "input")


def _output_dir():
    try:
        import folder_paths

        return folder_paths.get_output_directory()
    except Exception:
        return os.path.join(_NODE_ROOT, "output")


def _temp_dir():
    try:
        import folder_paths

        return folder_paths.get_temp_directory()
    except Exception:
        return os.path.join(_NODE_ROOT, "temp")


def _dir_for_type(source_type):
    if source_type == "output":
        return _output_dir()
    if source_type == "temp":
        return _temp_dir()
    return _input_dir()
