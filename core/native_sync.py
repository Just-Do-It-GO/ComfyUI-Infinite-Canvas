"""ComfyUI 原生工作流（UI 格式）→ Infinite-Canvas API 工作流自动同步。

背景：
    Infinite-Canvas 的画布节点只接受 API 格式工作流 {节点id: {class_type, inputs}}，
    而 ComfyUI 原生编辑器保存的是 UI 格式 {nodes, links, definitions, ...}。
    以前每次在原生编辑器改完，都要「导出 API → 上传 → 重新勾选暴露字段」。

本模块在后端自动完成这一步：
    1. 扫描 ComfyUI 原生工作流目录（user/default/workflows，或配置指定的目录）
    2. 把 UI 格式转换为 API 格式（含 definitions.subgraphs 子图递归展开）
    3. 内容有变化时写入插件工作流目录；没有字段配置时按 autoFields 规则自动生成
    4. 启动时全量同步一次，之后后台线程按 mtime 增量同步

集成点：__init__.py 启动后台线程、routes/ 暴露手动同步与配置接口、
core/workflows.py 记录用户删除的自动字段。
"""

import json
import os
import threading
import time

from .paths import _data_dir, _workflow_dir
from .workflows import _is_api_workflow, _safe_name

# 与前端 frontend/src/features/workflow/utils/autoFields.js 保持一致
_ASPECT_RATIO_OPTIONS = [
    "1:1 (Square)",
    "2:3 (Portrait Photo)",
    "3:2 (Photo)",
    "3:4 (Portrait Standard)",
    "4:3 (Standard)",
    "9:16 (Portrait Widescreen)",
    "16:9 (Widescreen)",
    "21:9 (Ultrawide)",
]
_AUTO_INPUTS = {
    "prompt": {"type": "textarea", "label": "", "primary": True},
    "seed": {"type": "random", "label": "种子"},
    "noise_seed": {"type": "random", "label": "噪声种子"},
    "width": {"type": "number", "label": "宽度"},
    "height": {"type": "number", "label": "高度"},
    "batch_size": {"type": "number", "label": "批量大小"},
    "megapixels": {"type": "number", "label": "百万像素"},
    "aspect_ratio": {"type": "select", "label": "宽高比", "options": _ASPECT_RATIO_OPTIONS},
}
_AUTO_NODES = {
    "ImagePicker": {"key": "image_paths", "type": "image_list", "label": ""},
    "PrimitiveStringMultiline": {
        "key": "value",
        "type": "textarea",
        "label": "",
        "primary": True,
    },
    "NdSuperLoraLoader": {
        "key": "lora_bundle",
        "type": "lora",
        "label": "多lora加载器",
    },
}


def _config_path():
    return os.path.join(_data_dir(), "native_sync.json")


def _default_config():
    return {
        "enabled": True,
        "source_dir": "",
        "interval_sec": 3,
        "auto_fields": True,
        "delete_missing": False,
    }


def _normalize_config(cfg):
    """把配置归一化为合法类型/范围，避免非法值让后台同步线程崩溃。"""
    cfg["enabled"] = bool(cfg.get("enabled", True))
    cfg["auto_fields"] = bool(cfg.get("auto_fields", True))
    cfg["delete_missing"] = bool(cfg.get("delete_missing", False))
    cfg["source_dir"] = str(cfg.get("source_dir") or "")
    try:
        cfg["interval_sec"] = max(1, min(60, int(cfg.get("interval_sec", 3) or 3)))
    except (TypeError, ValueError):
        cfg["interval_sec"] = 3
    return cfg


def load_config():
    cfg = _default_config()
    path = _config_path()
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                saved = json.load(handle)
            if isinstance(saved, dict):
                cfg.update({k: v for k, v in saved.items() if k in cfg})
        except Exception:
            pass
    return _normalize_config(cfg)


def save_config(updates):
    cfg = load_config()
    for key in _default_config():
        if key in updates:
            cfg[key] = updates[key]
    cfg = _normalize_config(cfg)
    os.makedirs(_data_dir(), exist_ok=True)
    with open(_config_path(), "w", encoding="utf-8") as handle:
        json.dump(cfg, handle, ensure_ascii=False, indent=2)
    return cfg


def detect_source_dir(config=None):
    """确定原生工作流目录：优先配置值，其次 ComfyUI 的 user/default/workflows。"""
    cfg = config or load_config()
    configured = str(cfg.get("source_dir") or "").strip()
    if configured and os.path.isdir(configured):
        return configured
    try:
        import folder_paths

        default_dir = os.path.join(folder_paths.get_user_directory(), "default", "workflows")
        if os.path.isdir(default_dir):
            return default_dir
    except Exception:
        pass
    return ""


def auto_fields_of(workflow):
    """从 API 格式工作流推断默认暴露字段（等价前端 autoFieldsOf）"""
    result = []
    if not isinstance(workflow, dict):
        return result
    for node_id, node in workflow.items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        if not isinstance(inputs, dict):
            continue
        class_type = str(node.get("class_type") or "")
        handled = set()

        by_node = _AUTO_NODES.get(class_type)
        if by_node and by_node["key"] in inputs:
            value = inputs[by_node["key"]]
            empty_list_ok = by_node["type"] == "image_list" and isinstance(value, list)
            if empty_list_ok or (value is not None and not isinstance(value, (list, dict))):
                field = {
                    "nodeId": str(node_id),
                    "key": by_node["key"],
                    "type": by_node["type"],
                    "label": by_node["label"],
                }
                if by_node.get("primary"):
                    field["primary"] = True
                result.append(field)
                handled.add(by_node["key"])

        for key, value in inputs.items():
            if key in handled:
                continue
            rule = _AUTO_INPUTS.get(key)
            if not rule or value is None or isinstance(value, (list, dict)):
                continue
            field = {
                "nodeId": str(node_id),
                "key": key,
                "type": rule["type"],
                "label": rule["label"],
            }
            if rule.get("primary"):
                field["primary"] = True
            if rule.get("options"):
                field["options"] = list(rule["options"])
            result.append(field)

    primary_taken = False
    for field in result:
        if not field.get("primary"):
            continue
        if primary_taken:
            del field["primary"]
        else:
            primary_taken = True
    return result


# ---------------------------------------------------------------------------
# UI 格式 → API 格式转换
# ---------------------------------------------------------------------------


def _normalize_links(raw):
    """兼容新版 links 为 dict 列表、旧版为 tuple 列表两种形式"""
    links = {}
    if isinstance(raw, dict):
        for key, link in raw.items():
            if isinstance(link, dict):
                links[link.get("id", key)] = link
            elif isinstance(link, (list, tuple)) and len(link) >= 5:
                links[link[0]] = {
                    "id": link[0],
                    "origin_id": link[1],
                    "origin_slot": link[2],
                    "target_id": link[3],
                    "target_slot": link[4],
                }
    elif isinstance(raw, list):
        for link in raw:
            if isinstance(link, dict) and "id" in link:
                links[link["id"]] = link
            elif isinstance(link, (list, tuple)) and len(link) >= 5:
                links[link[0]] = {
                    "id": link[0],
                    "origin_id": link[1],
                    "origin_slot": link[2],
                    "target_id": link[3],
                    "target_slot": link[4],
                }
    return links


def _widget_value(node, spec):
    """取输入槽位对应的 widget 值：优先 widgets_values_named，再回退 widgets_values"""
    widget = spec.get("widget") if isinstance(spec.get("widget"), dict) else {}
    name = widget.get("name") or spec.get("name")
    named = node.get("widgets_values_named")
    if isinstance(named, dict) and name in named:
        return named[name]
    values = node.get("widgets_values")
    if isinstance(values, list):
        widget_specs = [
            item
            for item in (node.get("inputs") or [])
            if isinstance(item, dict) and item.get("widget") is not None
        ]
        for index, item in enumerate(widget_specs):
            item_widget = item.get("widget") if isinstance(item.get("widget"), dict) else {}
            if (item_widget.get("name") or item.get("name")) == name:
                if index < len(values):
                    return values[index]
                break
    return None


class _GraphConverter:
    """把一层图（主图或子图内部）转换为 API prompt。

    prefix 用于给子图内部节点 ID 加唯一前缀，避免同名子图多次实例化冲突。
    """

    def __init__(self, nodes, links, subgraphs, prefix=""):
        self.nodes = {
            str(node.get("id")): node
            for node in (nodes or [])
            if isinstance(node, dict) and node.get("id") is not None
        }
        self.links = _normalize_links(links)
        self.subgraphs = {
            str(sg.get("id")): sg
            for sg in (subgraphs or [])
            if isinstance(sg, dict) and sg.get("id")
        }
        self.prefix = prefix
        # (子图实例节点id, 输出slot) -> 内部实际输出 [节点id, slot]
        self.subgraph_outputs = {}
        # mode == 2 (NEVER) 的节点不参与执行
        self.muted_ids = {
            nid for nid, node in self.nodes.items() if node.get("mode") == 2
        }
        # mode == 4 (BYPASS) 的节点同样不能写进 API prompt：
        # API 格式没有 bypass 概念，只要节点存在就必须有对应 class_type，
        # 否则未安装的注释/占位节点会导致「Node 'xxx' not found」。
        self.bypass_ids = {
            nid for nid, node in self.nodes.items() if node.get("mode") == 4
        }
        self.warnings = []

    def _resolve_bypass_origin(self, origin, slot):
        """穿透 bypass 链，把输出 slot 映射到真正的上游 (node_id, slot)。"""
        seen = set()
        for _ in range(8):
            if origin in seen or origin in self.muted_ids:
                return None
            seen.add(origin)
            if origin not in self.bypass_ids:
                return (origin, slot)
            bypass = self.nodes.get(origin) or {}
            connected = [
                spec.get("link")
                for spec in (bypass.get("inputs") or [])
                if isinstance(spec, dict) and spec.get("link") is not None
            ]
            if slot >= len(connected):
                return None
            link = self.links.get(connected[slot])
            if not link:
                return None
            origin = str(link.get("origin_id"))
            slot = link.get("origin_slot", 0)
        return None

    def convert(self, input_overrides=None, boundary_input_id=None, boundary_input_map=None):
        """input_overrides: {(None, 输入名): 值}，用于把子图实例输入注入内部连线"""
        overrides = input_overrides or {}
        result = {}

        # 第一遍先展开所有子图实例：下游节点可能排在子图实例前面，
        # 必须先把 (实例节点id, 输出slot) -> 内部输出 的映射建好
        for nid, node in self.nodes.items():
            if nid == str(boundary_input_id) or nid in self.muted_ids or nid in self.bypass_ids:
                continue
            if str(node.get("type") or "") in self.subgraphs:
                result.update(
                    self._expand_subgraph(
                        nid,
                        node,
                        self.subgraphs[str(node.get("type"))],
                        overrides,
                        boundary_input_id,
                        boundary_input_map,
                    )
                )

        # 第二遍转换普通节点
        for nid, node in self.nodes.items():
            if nid == str(boundary_input_id) or nid in self.muted_ids or nid in self.bypass_ids:
                continue
            if str(node.get("type") or "") in self.subgraphs:
                continue
            api_node = self._convert_node(
                nid, node, overrides, boundary_input_id, boundary_input_map
            )
            if api_node is not None:
                result[self.prefix + nid] = api_node
        return result

    def _resolve_link(self, link_id, overrides, boundary_input_id, boundary_input_map):
        link = self.links.get(link_id)
        if not link:
            return None
        origin = str(link.get("origin_id"))
        slot = link.get("origin_slot", 0)
        if origin == str(boundary_input_id):
            name = (boundary_input_map or {}).get(slot)
            return overrides.get((None, name)) if name else None
        if origin in self.muted_ids:
            return None
        if origin in self.bypass_ids:
            resolved = self._resolve_bypass_origin(origin, slot)
            if resolved is None:
                return None
            origin, slot = resolved
        if (origin, slot) in self.subgraph_outputs:
            return self.subgraph_outputs[(origin, slot)]
        return [self.prefix + origin, slot]

    def _convert_node(self, nid, node, overrides, boundary_input_id, boundary_input_map):
        inputs = {}
        for spec in (node.get("inputs") or []):
            if not isinstance(spec, dict):
                continue
            key = spec.get("name")
            if not key:
                continue
            link_id = spec.get("link")
            if link_id is not None:
                value = self._resolve_link(
                    link_id, overrides, boundary_input_id, boundary_input_map
                )
                if value is None:
                    continue
            elif spec.get("widget") is not None:
                value = _widget_value(node, spec)
                if value is None:
                    continue
            else:
                # 非 widget 且未连线的输入是可选输入，不写进 API prompt
                continue
            inputs[str(key)] = value

        api_node = {"class_type": str(node.get("type") or ""), "inputs": inputs}
        title = node.get("title")
        if title:
            api_node["_meta"] = {"title": str(title)}
        return api_node

    def _expand_subgraph(
        self, instance_id, instance_node, sg, parent_overrides,
        parent_boundary_input_id=None, parent_boundary_input_map=None,
    ):
        instance_inputs = {}
        for spec in (instance_node.get("inputs") or []):
            if not isinstance(spec, dict):
                continue
            name = spec.get("name")
            if not name:
                continue
            link_id = spec.get("link")
            if link_id is not None:
                value = self._resolve_link(
                    link_id,
                    parent_overrides,
                    parent_boundary_input_id,
                    parent_boundary_input_map,
                )
            elif spec.get("widget") is not None:
                value = _widget_value(instance_node, spec)
            else:
                value = None
            if value is not None:
                instance_inputs[str(name)] = value

        boundary_input_id = (sg.get("inputNode") or {}).get("id", -10)
        boundary_input_map = {
            idx: item.get("name")
            for idx, item in enumerate(sg.get("inputs") or [])
            if isinstance(item, dict)
        }
        inner_overrides = {
            (None, name): value for name, value in instance_inputs.items()
        }
        inner_prefix = self.prefix + instance_id + "_"
        inner = _GraphConverter(
            sg.get("nodes"), sg.get("links"), self.subgraphs, prefix=inner_prefix
        )
        inner_api = inner.convert(
            input_overrides=inner_overrides,
            boundary_input_id=boundary_input_id,
            boundary_input_map=boundary_input_map,
        )
        self.warnings.extend(inner.warnings)

        # 把子图实例的输出 slot 映射到内部真实节点输出
        outputs = []
        for output_def in (sg.get("outputs") or []):
            if not isinstance(output_def, dict):
                outputs.append(None)
                continue
            linked = None
            for link_id in output_def.get("linkIds") or []:
                link = inner.links.get(link_id)
                if link:
                    origin = str(link.get("origin_id"))
                    origin_slot = link.get("origin_slot", 0)
                    resolved = inner._resolve_bypass_origin(origin, origin_slot)
                    if resolved is not None:
                        linked = [inner_prefix + resolved[0], resolved[1]]
                    break
            outputs.append(linked)
        for slot, linked in enumerate(outputs):
            if linked is not None:
                self.subgraph_outputs[(instance_id, slot)] = linked
        return inner_api


def ui_workflow_to_api(data):
    """把 ComfyUI UI 格式工作流转换为 API 格式；已满足 API 格式则原样返回。"""
    if not isinstance(data, dict):
        return None
    if _is_api_workflow(data):
        return data
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        return None
    subgraphs = ((data.get("definitions") or {}).get("subgraphs") or [])
    converter = _GraphConverter(nodes, data.get("links"), subgraphs)
    try:
        api = converter.convert()
    except Exception as exc:
        print(f"[Infinite-Canvas] 原生工作流转换失败: {exc}")
        return None
    return api or None


# ---------------------------------------------------------------------------
# 增量同步
# ---------------------------------------------------------------------------


def _backup_before_delete(target_dir, filenames):
    """删除前把 API 副本与字段配置移入备份目录，避免误删不可恢复。"""
    if not filenames:
        return ""
    import shutil

    trash_root = os.path.join(_data_dir(), "_trash")
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 100000000:08d}"
    backup_dir = os.path.join(trash_root, stamp)
    try:
        os.makedirs(backup_dir, exist_ok=True)
        for filename in filenames:
            src = os.path.join(target_dir, filename)
            if os.path.isfile(src):
                os.replace(src, os.path.join(backup_dir, filename))
        # 只保留最近 10 份备份，避免长期堆积
        old = sorted(
            d for d in os.listdir(trash_root)
            if os.path.isdir(os.path.join(trash_root, d))
        )
        for name in old[:-10]:
            shutil.rmtree(os.path.join(trash_root, name), ignore_errors=True)
        return backup_dir
    except Exception as exc:
        print(f"[Infinite-Canvas] 备份待删除工作流失败，已跳过删除: {exc}")
        return ""


def _write_if_changed(path, content):
    """内容一致时跳过写盘；有变化则原子替换，避免半截写入损坏工作流"""
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                if handle.read() == content:
                    return False
        except Exception:
            pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
    return True


def _merge_auto_fields(existing, inferred, removed=None):
    """保留已有字段配置，只追加新出现的自动推断字段。

    返回 (合并后的字段列表, 是否发生追加)。已有字段的顺序/类型/标签/primary
    一律不动，避免覆盖用户在画布「字段」界面里的手工配置。
    removed 是用户主动删除过的 (nodeId, key) 集合，这些字段不再自动追加。
    """
    if not inferred:
        return existing, False
    existing = [item for item in existing if isinstance(item, dict)]
    seen = {
        (str(item.get("nodeId") or ""), str(item.get("key") or ""))
        for item in existing
    }
    removed = set(removed or ())
    has_primary = any(item.get("primary") for item in existing)
    additions = []
    for field in inferred:
        ident = (str(field.get("nodeId") or ""), str(field.get("key") or ""))
        if ident in seen or ident in removed:
            continue
        seen.add(ident)
        item = dict(field)
        if has_primary and item.get("primary"):
            del item["primary"]
        else:
            has_primary = has_primary or bool(item.get("primary"))
        additions.append(item)
    if not additions:
        return existing, False
    return existing + additions, True


def sync_once(config=None, notify=True):
    """执行一次同步，返回本次同步报告。"""
    cfg = config or load_config()
    source_dir = detect_source_dir(cfg)
    target_dir = _workflow_dir()
    report = {
        "enabled": bool(cfg.get("enabled", True)),
        "source_dir": source_dir,
        "target_dir": target_dir,
        "synced": [],
        "deleted": [],
        "failed": [],
        "skipped": 0,
    }
    if not report["enabled"] or not source_dir or not os.path.isdir(source_dir):
        return report

    os.makedirs(target_dir, exist_ok=True)
    for filename in sorted(os.listdir(source_dir)):
        if not filename.lower().endswith(".json") or filename.startswith("."):
            continue
        if filename.lower().endswith(".fields.json"):
            continue
        stem = filename[:-5]
        name = _safe_name(stem)
        if not name:
            continue
        source_path = os.path.join(source_dir, filename)
        target_path = os.path.join(target_dir, f"{name}.json")
        try:
            with open(source_path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except Exception as exc:
            report["failed"].append({"name": stem, "error": f"读取失败: {exc}"})
            continue
        api = ui_workflow_to_api(raw)
        if not api or not _is_api_workflow(api):
            report["failed"].append({"name": stem, "error": "不是可转换的 ComfyUI 工作流"})
            continue
        content = json.dumps(api, ensure_ascii=False, indent=2)
        changed = _write_if_changed(target_path, content)

        fields_path = os.path.join(target_dir, f"{name}.fields.json")
        fields_changed = False
        if cfg.get("auto_fields", True):
            inferred = auto_fields_of(api)
            if os.path.isfile(fields_path):
                # 已有字段配置只在 API 工作流真的变化时合并，避免每 3 秒
                # 无条件重推断把用户刚删掉的字段又加回来。
                if changed:
                    try:
                        with open(fields_path, "r", encoding="utf-8") as handle:
                            saved = json.load(handle)
                    except Exception:
                        saved = {}
                    current = saved.get("fields") if isinstance(saved, dict) else None
                    current = (
                        [item for item in current if isinstance(item, dict)]
                        if isinstance(current, list)
                        else []
                    )
                    removed = set()
                    raw_removed = saved.get("removed") if isinstance(saved, dict) else None
                    if isinstance(raw_removed, list):
                        for entry in raw_removed:
                            if isinstance(entry, str) and ":" in entry:
                                node_id, key = entry.split(":", 1)
                                removed.add((node_id, key))
                            elif isinstance(entry, dict):
                                removed.add(
                                    (str(entry.get("nodeId") or ""), str(entry.get("key") or ""))
                                )
                    merged, added = _merge_auto_fields(current, inferred, removed)
                    if added:
                        payload = {"fields": merged}
                        if raw_removed:
                            payload["removed"] = raw_removed
                        fields_changed = _write_if_changed(
                            fields_path,
                            json.dumps(payload, ensure_ascii=False, indent=2),
                        )
            elif inferred:
                fields_changed = _write_if_changed(
                    fields_path,
                    json.dumps({"fields": inferred}, ensure_ascii=False, indent=2),
                )
        if changed or fields_changed:
            report["synced"].append(name)
        else:
            report["skipped"] += 1

    # 源目录里删掉的工作流，同步清理 API 副本及其字段配置。
    # 本次扫描有读取失败时跳过删除；删除前先移入备份目录，避免误删不可恢复。
    if (
        cfg.get("delete_missing", False)
        and not report["failed"]
        and os.path.isdir(source_dir)
    ):
        source_abs = os.path.normcase(os.path.abspath(source_dir))
        target_abs = os.path.normcase(os.path.abspath(target_dir))
        if source_abs == target_abs or target_abs.startswith(source_abs + os.sep):
            print("[Infinite-Canvas] 源目录与 API 目录重叠，跳过删除同步")
        else:
            source_names = {
                _safe_name(f[:-5])
                for f in os.listdir(source_dir)
                if f.lower().endswith(".json")
                and not f.startswith(".")
                and not f.lower().endswith(".fields.json")
            }
            to_delete = []
            for filename in sorted(os.listdir(target_dir)):
                if not filename.lower().endswith(".json"):
                    continue
                if filename.lower().endswith(".fields.json"):
                    continue
                name = filename[:-5]
                if name not in source_names:
                    to_delete.append(filename)
                    fields = f"{name}.fields.json"
                    if os.path.isfile(os.path.join(target_dir, fields)):
                        to_delete.append(fields)
            if to_delete:
                backup_dir = _backup_before_delete(target_dir, to_delete)
                if backup_dir:
                    report["deleted"].extend(f[:-5] for f in to_delete if not f.endswith(".fields.json"))
                    print(f"[Infinite-Canvas] 已清理 {len(report['deleted'])} 个 API 副本，备份至 {backup_dir}")

    if (report["synced"] or report["deleted"]) and notify:
        try:
            from server import PromptServer

            PromptServer.instance.send_sync(
                "infinite-canvas:workflows-changed", {"source": "native_sync"}
            )
        except Exception:
            pass
    return report


_stop_event = threading.Event()
_worker = None
_last_report = {"synced": [], "deleted": [], "failed": [], "skipped": 0}
_last_signature = None


def _source_signature(source_dir):
    if not source_dir or not os.path.isdir(source_dir):
        return None
    entries = []
    for filename in sorted(os.listdir(source_dir)):
        if not filename.lower().endswith(".json") or filename.startswith("."):
            continue
        if filename.lower().endswith(".fields.json"):
            continue
        path = os.path.join(source_dir, filename)
        try:
            stat = os.stat(path)
            entries.append((filename, stat.st_mtime_ns, stat.st_size, stat.st_ino))
        except Exception:
            pass
    return tuple(entries)


def _worker_loop():
    global _last_report, _last_signature
    while not _stop_event.is_set():
        interval = 3
        try:
            cfg = load_config()
            interval = cfg["interval_sec"]
            source_dir = detect_source_dir(cfg)
            signature = _source_signature(source_dir)
            if (
                cfg.get("enabled", True)
                and signature is not None
                and signature != _last_signature
            ):
                try:
                    _last_report = sync_once(cfg)
                    _last_signature = signature
                except Exception as exc:
                    _last_report = {
                        "synced": [], "deleted": [], "failed": [{"name": "*", "error": str(exc)}],
                        "skipped": 0,
                    }
                    # 同步失败时保留空签名，下一轮自动重试，避免卡死在「已同步」
                    _last_signature = None
        except Exception as exc:
            _last_report = {
                "synced": [], "deleted": [], "failed": [{"name": "*", "error": str(exc)}],
                "skipped": 0,
            }
            _last_signature = None
        _stop_event.wait(interval)


def start_native_sync():
    """启动后台增量同步线程（幂等）"""
    global _worker, _last_signature, _last_report
    if _worker and _worker.is_alive():
        return
    _stop_event.clear()
    cfg = load_config()
    # 先做一次全量同步，成功后再记录签名并启动轮询线程；
    # 首次失败则留空签名，交给后台线程重试。
    try:
        _last_report = sync_once(cfg)
        _last_signature = _source_signature(detect_source_dir(cfg))
        print(
            f"[Infinite-Canvas] 原生工作流同步: 源={_last_report['source_dir'] or '未找到'} "
            f"新增/更新={len(_last_report['synced'])} 失败={len(_last_report['failed'])}"
        )
    except Exception as exc:
        _last_report = {
            "synced": [], "deleted": [], "failed": [{"name": "*", "error": str(exc)}],
            "skipped": 0,
        }
        _last_signature = None
        print(f"[Infinite-Canvas] 原生工作流首次同步异常: {exc}")
    _worker = threading.Thread(target=_worker_loop, name="infinite-canvas-native-sync", daemon=True)
    _worker.start()


def stop_native_sync():
    _stop_event.set()


def status():
    cfg = load_config()
    source_dir = detect_source_dir(cfg)
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "source_dir": source_dir,
        "config": cfg,
        "running": bool(_worker and _worker.is_alive()),
        "last_report": _last_report,
    }
