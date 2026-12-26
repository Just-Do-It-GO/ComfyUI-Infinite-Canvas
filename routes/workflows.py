"""工作流接口：列表、排序、读写、删除、字段定义读写。"""

import asyncio
import json
import os
import threading
from aiohttp import web
from ..core.settings import _load_settings, _save_settings
from ..core.native_sync import (
    detect_source_dir,
    load_config,
    save_config,
    status as sync_status,
    sync_once,
)
from ..core.workflows import (
    _clean_fields,
    _delete_fields,
    _is_api_workflow,
    _list_workflows,
    _load_fields,
    _preview_node_ids,
    _public_fields,
    _read_workflow,
    _safe_name,
    _save_fields,
    _save_workflow,
    _workflow_path,
)


def _atomic_write_json(path, payload):
    """原子写 JSON，避免写盘中断损坏工作流/字段配置"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


def _list_workflows_with_meta():
    enabled_map = _load_settings().get("enabled_workflows", {})
    items = []
    for item in _list_workflows():
        name = item["name"]
        items.append(
            {
                **item,
                "fields": len(_load_fields(name)),
                "enabled": enabled_map.get(name, False) is True,
            }
        )
    return items


async def list_workflows(request):
    return web.json_response({"workflows": await asyncio.to_thread(_list_workflows_with_meta)})


async def set_workflow_enabled(request):
    """侧边工作流库里的「开启」开关：控制该工作流是否出现在画布节点的工作流选择器"""
    name = _safe_name(request.match_info.get("name", ""))
    if _read_workflow(name) is None:
        return web.json_response({"error": "工作流不存在"}, status=404)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    enabled = payload.get("enabled") is True
    settings = _load_settings()
    enabled_map = dict(settings.get("enabled_workflows", {}))
    enabled_map[name] = enabled
    _save_settings(enabled_workflows=enabled_map)
    return web.json_response({"name": name, "enabled": enabled})


def _source_ui_path(name):
    """按规范化名在原生工作流源目录里找对应的 UI 格式文件。"""
    source_dir = detect_source_dir(load_config())
    if not source_dir or not os.path.isdir(source_dir):
        return ""
    for filename in sorted(os.listdir(source_dir)):
        if not filename.lower().endswith(".json") or filename.startswith("."):
            continue
        if filename.lower().endswith(".fields.json"):
            continue
        if _safe_name(filename[:-5]) == name:
            return os.path.join(source_dir, filename)
    return ""


def _api_to_ui(name, api):
    """只有 API 副本时（如手工新建的工作流），反推出一份最小 UI 格式图供原生编辑器打开。"""
    ids = list(api.keys())
    depth = {}

    def dep_level(nid, visiting=None):
        visiting = visiting or set()
        if nid in depth:
            return depth[nid]
        if nid in visiting:
            return 0
        visiting.add(nid)
        level = 0
        for value in ((api.get(nid) or {}).get("inputs") or {}).values():
            if isinstance(value, list) and len(value) == 2 and str(value[0]) in api:
                level = max(level, dep_level(str(value[0]), visiting) + 1)
        visiting.discard(nid)
        depth[nid] = level
        return level

    for nid in ids:
        dep_level(nid)

    # API 节点 id 是字符串，UI 节点 id 必须是唯一整数；建立稳定映射避免连线断裂
    id_map = {}
    used_ids = set()
    for idx, nid in enumerate(ids, start=1):
        candidate = int(nid) if str(nid).isdigit() and int(nid) > 0 else idx
        while candidate in used_ids:
            candidate = max(used_ids) + 1
        used_ids.add(candidate)
        id_map[nid] = candidate

    rows = {}
    nodes = []
    links = []
    link_id = 1
    for nid in ids:
        info = api[nid] or {}
        level = depth.get(nid, 0)
        row = rows.get(level, 0)
        rows[level] = row + 1
        inputs = []
        widgets_values = []
        for key, value in (info.get("inputs") or {}).items():
            if isinstance(value, list) and len(value) == 2 and str(value[0]) in id_map:
                try:
                    slot = int(value[1])
                except (TypeError, ValueError):
                    slot = 0
                inputs.append({"name": key, "type": "*", "link": link_id})
                links.append([link_id, id_map[str(value[0])], slot, id_map[nid], key, "*"])
                link_id += 1
            else:
                widgets_values.append(value)
        node = {
            "id": id_map[nid],
            "type": info.get("class_type", ""),
            "pos": [level * 260, row * 140],
            "size": [220, 100],
            "flags": {},
            "order": len(nodes),
            "mode": 0,
            "inputs": inputs,
            "outputs": [],
            "properties": {},
            "widgets_values": widgets_values,
        }
        if info.get("_meta") and info["_meta"].get("title"):
            node["title"] = info["_meta"]["title"]
        nodes.append(node)
    return {
        "id": f"infinite-canvas-{name}",
        "revision": 0,
        "last_node_id": max((n["id"] for n in nodes), default=0),
        "last_link_id": link_id - 1,
        "nodes": nodes,
        "links": links,
        "groups": [],
        "config": {},
        "extra": {},
        "version": 0.4,
    }


def _do_get_workflow_ui(name):
    path = _source_ui_path(name)
    if path:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            if isinstance(raw, dict) and isinstance(raw.get("nodes"), list):
                return {"name": name, "workflow": raw, "source": "native"}, None
        except Exception as exc:
            return None, f"读取原生工作流失败: {exc}"
    api = _read_workflow(name)
    if api is None:
        return None, "工作流不存在"
    return {"name": name, "workflow": _api_to_ui(name, api), "source": "api_fallback"}, None


async def get_workflow_ui(request):
    """取原生 UI 格式工作流，供内嵌 ComfyUI 节点编辑器加载。"""
    name = _safe_name(request.match_info.get("name", ""))
    if not name:
        return web.json_response({"error": "工作流名无效"}, status=400)
    result, error = await asyncio.to_thread(_do_get_workflow_ui, name)
    if error:
        return web.json_response(
            {"error": error}, status=404 if error == "工作流不存在" else 500
        )
    return web.json_response(result)


def _do_save_workflow_ui(name, raw):
    source_dir = detect_source_dir(load_config())
    if not source_dir:
        try:
            import folder_paths
            source_dir = os.path.join(
                folder_paths.get_user_directory(), "default", "workflows"
            )
        except Exception as exc:
            return None, f"无法确定原生工作流目录: {exc}"
    os.makedirs(source_dir, exist_ok=True)
    # 优先覆盖原文件名，避免名字里的下划线/空格差异生成第二份
    target = _source_ui_path(name) or os.path.join(source_dir, f"{name}.json")
    _atomic_write_json(target, raw)
    report = sync_once()
    settings = _load_settings()
    enabled_map = dict(settings.get("enabled_workflows", {}))
    enabled_map[name] = True
    _save_settings(enabled_workflows=enabled_map)
    return {
        "name": name,
        "enabled": True,
        "source_path": target,
        "synced": report.get("synced", []),
        "failed": report.get("failed", []),
    }, None


async def save_workflow_ui(request):
    """保存内嵌编辑器里的原生 UI 工作流，并立即转换为 API 供画布使用。"""
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    name = _safe_name(payload.get("name", ""))
    raw = payload.get("workflow")
    if not name or not isinstance(raw, dict) or not isinstance(raw.get("nodes"), list):
        return web.json_response({"error": "缺少合法的 UI 格式工作流"}, status=400)
    result, error = await asyncio.to_thread(_do_save_workflow_ui, name, raw)
    if error:
        return web.json_response({"error": error}, status=500)
    return web.json_response(result)


async def set_all_workflows_enabled(request):
    """一键开启/关闭全部工作流（默认全部关闭，按需逐个开启）"""
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    enabled = payload.get("enabled") is True
    names = [item["name"] for item in _list_workflows()]
    _save_settings(enabled_workflows={name: enabled for name in names})
    return web.json_response({"enabled": enabled, "count": len(names)})


async def reorder_workflows(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    names = payload.get("names")
    if not isinstance(names, list):
        return web.json_response({"error": "缺少 names 顺序列表"}, status=400)
    known = {item["name"] for item in _list_workflows()}
    order = [str(name) for name in names if str(name) in known]
    _save_settings(workflow_order=order)
    return web.json_response({"workflows": _list_workflows()})


async def get_workflow(request):
    name = _safe_name(request.match_info.get("name", ""))
    data = _read_workflow(name)
    if data is None:
        return web.json_response({"error": "工作流不存在"}, status=404)
    return web.json_response({"name": name, "workflow": data})


async def save_workflow(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    name = _safe_name(str(payload.get("name", "") or ""))
    workflow = payload.get("workflow")
    if not name:
        return web.json_response({"error": "缺少工作流名称"}, status=400)
    if not _is_api_workflow(workflow):
        return web.json_response(
            {"error": "不是 ComfyUI API 格式工作流（需为 {节点id: {class_type, inputs}}）"},
            status=400,
        )
    _save_workflow(name, workflow)
    return web.json_response({"name": name})


async def delete_workflow(request):
    name = _safe_name(request.match_info.get("name", ""))
    if _read_workflow(name) is None:
        return web.json_response({"error": "工作流不存在"}, status=404)
    os.remove(_workflow_path(name))
    _delete_fields(name)
    return web.json_response({"ok": True})


async def get_fields(request):
    """某个工作流暴露给画布的字段配置"""
    name = _safe_name(request.match_info.get("name", ""))
    workflow = _read_workflow(name)
    if workflow is None:
        return web.json_response({"error": "工作流不存在"}, status=404)
    return web.json_response(
        {"fields": _public_fields(name, workflow), "previewNodes": _preview_node_ids(workflow)}
    )


async def save_fields(request):
    name = _safe_name(request.match_info.get("name", ""))
    workflow = _read_workflow(name)
    if workflow is None:
        return web.json_response({"error": "工作流不存在"}, status=404)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)

    fields = _clean_fields(payload.get("fields"), workflow)
    reset_removed = payload.get("reset") is True
    await asyncio.to_thread(_save_fields, name, fields, reset_removed)
    return web.json_response({"fields": _public_fields(name, workflow)})


async def native_sync_status(request):
    """查看原生工作流同步状态与配置"""
    return web.json_response(sync_status())


async def native_sync_run(request):
    """手动触发一次同步，可选 body 中带配置更新"""
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        payload = {}
    updates = payload.get("config") if isinstance(payload.get("config"), dict) else {}

    def _run():
        if updates:
            save_config(updates)
        report = sync_once()
        return {"report": report, "status": sync_status()}

    return web.json_response(await asyncio.to_thread(_run))


def _bring_folder_to_front(path):
    """Windows: 把刚打开的资源管理器窗口恢复到前台，避免被浏览器挡住。"""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        target = os.path.basename(path.rstrip("\\/")).lower()

        enum_proc = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
        )
        candidates = []

        def _collect(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            if cls.value != "CabinetWClass":
                return True
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            score = 1 if target and target in title.value.lower() else 0
            candidates.append((score, hwnd))
            return True

        user32.EnumWindows(enum_proc(_collect), 0)
        if not candidates:
            return
        candidates.sort(key=lambda item: item[0], reverse=True)
        hwnd = candidates[0][1]

        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        cur_tid = kernel32.GetCurrentThreadId()
        # Alt 键脉冲可解除 Windows 前台锁定，允许后台进程切换前台窗口
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
        try:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        pass


async def open_workflows_folder(request):
    """在系统文件管理器中打开原生工作流目录。"""
    source_dir = detect_source_dir(load_config())
    if not source_dir or not os.path.isdir(source_dir):
        return web.json_response({"error": "未找到原生工作流目录"}, status=404)
    try:
        import subprocess
        import sys
        import threading

        if os.name == "nt":
            os.startfile(source_dir)
            threading.Timer(0.5, lambda: _bring_folder_to_front(source_dir)).start()
        elif sys.platform == "darwin":
            subprocess.Popen(["open", source_dir])
        else:
            subprocess.Popen(["xdg-open", source_dir])
    except Exception as exc:
        return web.json_response({"error": f"打开文件夹失败: {exc}"}, status=500)
    return web.json_response({"path": source_dir})
