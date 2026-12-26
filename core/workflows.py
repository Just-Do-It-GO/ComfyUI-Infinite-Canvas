"""工作流文件与字段定义：读写、排序、字段清洗、主提示词与 bbox 解析。"""

import json
import math
import os
import re
import threading
from .paths import _workflow_dir
from .settings import _load_settings


def _safe_name(name):
    """把工作流名规整成安全的文件名（去掉扩展名和非法字符）"""
    name = (name or "").strip()
    if name.lower().endswith(".json"):
        name = name[:-5]
    name = re.sub(r"[^\w\-.]+", "_", name, flags=re.UNICODE).strip("._")
    return name[:80]


def _workflow_path(name):
    return os.path.join(_workflow_dir(), f"{name}.json")


def _is_api_workflow(data):
    """ComfyUI API 格式：{node_id: {"class_type": ..., "inputs": {...}}}"""
    if not isinstance(data, dict) or not data:
        return False
    return all(
        isinstance(value, dict) and "class_type" in value for value in data.values()
    )


def _list_workflows():
    workflow_dir = _workflow_dir()
    if not os.path.isdir(workflow_dir):
        return []
    items = []
    for filename in sorted(os.listdir(workflow_dir)):
        if not filename.lower().endswith(".json"):
            continue
        # <名称>.fields.json 是字段配置，不是工作流
        if filename.lower().endswith(".fields.json"):
            continue
        path = os.path.join(workflow_dir, filename)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:
            continue
        items.append(
            {
                "name": filename[:-5],
                "nodes": len(data) if isinstance(data, dict) else 0,
                "updated": int(os.path.getmtime(path)),
            }
        )

    # 用户拖拽调整过的顺序优先，其余（新增的）按名称排在后面
    order = _load_settings().get("workflow_order", [])
    ranked = {name: index for index, name in enumerate(order)}
    items.sort(key=lambda item: (ranked.get(item["name"], len(ranked)), item["name"]))
    return items


def _save_workflow(name, workflow):
    os.makedirs(_workflow_dir(), exist_ok=True)
    with open(_workflow_path(name), "w", encoding="utf-8") as handle:
        json.dump(workflow, handle, ensure_ascii=False, indent=2)
    return name


def _read_workflow(name):
    """读取工作流 JSON，不存在或解析失败返回 None"""
    path = _workflow_path(name)
    if not name or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return None


def _name_key(text):
    """工作流名比对用的归一化：去掉大小写、空白和 _-. 分隔符"""
    return re.sub(r"[\s_\-.]+", "", str(text or "")).lower()


def _resolve_workflow(name):
    """把模型给的工作流名对到真实文件，找不到返回 None。

    模型经常把名字写短或改分隔符（「MiniMax_H3_Ref」写成「MiniMax_H3」、
    「minimax h3 ref」），精确查文件必然失败，所以按「归一化相等 → 唯一前缀」放宽一次；
    仍然匹配不上就返回 None，让调用方带着真实名字列表报错。
    """
    wanted = str(name or "").strip()
    if not wanted:
        return None
    if os.path.isfile(_workflow_path(wanted)):
        return wanted
    target = _name_key(wanted)
    if not target:
        return None
    names = [item["name"] for item in _list_workflows()]
    same = [item for item in names if _name_key(item) == target]
    if len(same) == 1:
        return same[0]
    prefixed = [item for item in names if _name_key(item).startswith(target)]
    if len(prefixed) == 1:
        return prefixed[0]
    return None

_FIELD_TYPES = {
    "text",
    "textarea",
    "number",
    "slider",
    "select",
    "switch",
    "image",
    "image_list",
    "audio",
    "video",
    "random",
    "lora",
    "bbox",
}

_FIELD_NUM_KEYS = ("min", "max", "step")


def _fields_path(name):
    return os.path.join(_workflow_dir(), f"{name}.fields.json")


def _load_fields(name):
    path = _fields_path(name)
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except Exception:
        return []
    fields = raw.get("fields") if isinstance(raw, dict) else None
    return [item for item in fields if isinstance(item, dict)] if isinstance(fields, list) else []


def _is_link(value, workflow):
    """这个输入是不是一条连线 [上游节点id, 输出序号]。

    连线在图里没有具体值，不能当作可配置字段；真正的字面量列表
    （比如 ImagePicker 的 image_paths）不该被误判成连线。
    """
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], str)
        and isinstance(workflow, dict)
        and value[0] in workflow
    )


def _clean_fields(raw, workflow):
    """只保留工作流里真实存在、且是字面量（不是连线）的输入"""
    cleaned = []
    seen = set()
    # 主提示词只能有一个：按配置顺序认第一个带标记的文本字段，后面重复的忽略
    primary_taken = False
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        node_id = str(item.get("nodeId") or "")
        key = str(item.get("key") or "")
        node = workflow.get(node_id) if isinstance(workflow, dict) else None
        if not isinstance(node, dict) or not key:
            continue
        # last_incoming 是边界框节点自己维护的内部状态，不参与字段配置
        if key == "last_incoming":
            continue
        field_type = str(item.get("type") or "text")
        if field_type not in _FIELD_TYPES:
            field_type = "text"
        value = (node.get("inputs") or {}).get(key)
        # 连线是 [上游节点id, 输出序号]，不是值；这种字段一律不可配
        if _is_link(value, workflow):
            continue
        # 边界框的 editor_state 本身就是对象；其他字段仍然是字面量
        if field_type == "bbox":
            if not isinstance(value, dict):
                continue
        elif isinstance(value, (list, dict)):
            # 图像列表在节点里可能是裸数组（ImagePicker 的 image_paths 初值就是 []）。
            # 早先一律按「不是字面量」丢掉，结果空列表的工作流在 inspect 里看不到图片字段，
            # 模型不知道还能挂图，用户让它「用这张图去改」时就只能纯文生图。
            if field_type == "image_list" and isinstance(value, list):
                value = list(value)
            else:
                continue
        marker = (node_id, key)
        if marker in seen:
            continue
        seen.add(marker)

        title = (node.get("_meta") or {}).get("title")
        # 显式给空字符串表示「不显示标签」，不能退回节点标题。
        # 图像列表、提示词这类字段在画布上本来就有明确位置，再加个标签反而多余
        raw_label = item.get("label")
        label = (title or key) if raw_label is None else raw_label
        entry = {
            "nodeId": node_id,
            "key": key,
            "type": field_type,
            "label": str(label)[:40],
        }
        # 主提示词标记：只有文本类字段才有意义，画布上它会显示成顶部那个大输入框。
        # 不标的话画布退回「第一个文本字段」，多个文本字段时容易被拖拽顺序带跑
        if field_type in ("text", "textarea") and item.get("primary") and not primary_taken:
            entry["primary"] = True
            primary_taken = True
        if field_type == "select":
            options = item.get("options")
            # 选项就是提交给 ComfyUI 的字面量，不能截断或丢弃，
            # 否则下拉框里的值和实际模型文件名对不上
            entry["options"] = (
                [str(option) for option in options] if isinstance(options, list) else []
            )
        if field_type in ("number", "slider", "random"):
            for num_key in _FIELD_NUM_KEYS:
                num = item.get(num_key)
                if isinstance(num, (int, float)) and not isinstance(num, bool):
                    entry[num_key] = num
        # 单张媒体字段可以指定用节点上的第几个素材（0 起），不填则按节点编号顺序自动分配
        if field_type in ("image", "audio", "video"):
            media_index = item.get("mediaIndex")
            if (
                isinstance(media_index, int)
                and not isinstance(media_index, bool)
                and 0 <= media_index < 100
            ):
                entry["mediaIndex"] = media_index
        cleaned.append(entry)
    return cleaned

_BBOX_ASPECT_RATIOS = {
    "1:1 (Square)": (1, 1),
    "2:3 (Portrait Photo)": (2, 3),
    "3:2 (Photo)": (3, 2),
    "3:4 (Portrait Standard)": (3, 4),
    "4:3 (Standard)": (4, 3),
    "9:16 (Portrait Widescreen)": (9, 16),
    "16:9 (Widescreen)": (16, 9),
    "21:9 (Ultrawide)": (21, 9),
}


def _resolution_size(inputs):
    """复刻 ResolutionSelector：由比例、百万像素和对齐倍数算出宽高"""
    pair = _BBOX_ASPECT_RATIOS.get(str(inputs.get("aspect_ratio") or ""))
    if not pair:
        return None
    try:
        megapixels = float(inputs.get("megapixels", 1))
        multiple = int(inputs.get("multiple", 8))
    except (TypeError, ValueError):
        return None
    if megapixels <= 0 or multiple <= 0:
        return None
    total = megapixels * 1024 * 1024
    scale = math.sqrt(total / (pair[0] * pair[1]))
    return {
        "width": int(round(pair[0] * scale / multiple)) * multiple,
        "height": int(round(pair[1] * scale / multiple)) * multiple,
        "aspectRatio": str(inputs.get("aspect_ratio")),
        "megapixels": megapixels,
        "multiple": multiple,
    }


def _bbox_meta(workflow, node):
    """边界框的尺寸来源与背景图来源，供画布按同样规则渲染"""
    inputs = node.get("inputs") if isinstance(node, dict) else None
    if not isinstance(inputs, dict):
        return {}
    meta = {}

    background = inputs.get("background")
    if isinstance(background, list) and background:
        source = workflow.get(str(background[0]))
        if isinstance(source, dict) and str(source.get("class_type") or "") == "LoadImage":
            image_inputs = source.get("inputs")
            if isinstance(image_inputs, dict) and isinstance(image_inputs.get("image"), str):
                meta["background"] = {"nodeId": str(background[0]), "key": "image"}

    width = inputs.get("width")
    height = inputs.get("height")
    if (
        isinstance(width, (int, float))
        and not isinstance(width, bool)
        and isinstance(height, (int, float))
        and not isinstance(height, bool)
    ):
        meta["size"] = {"width": int(width), "height": int(height)}
        return meta

    if (
        isinstance(width, list)
        and isinstance(height, list)
        and width
        and height
        and str(width[0]) == str(height[0])
    ):
        source = workflow.get(str(width[0]))
        if isinstance(source, dict) and str(source.get("class_type") or "") == "ResolutionSelector":
            size = _resolution_size(source.get("inputs") or {})
            if size:
                size["nodeId"] = str(width[0])
                meta["size"] = size
    return meta


def _public_fields(name, workflow):
    """返回字段配置，并把默认值取成工作流里的当前值"""
    result = []
    for field in _clean_fields(_load_fields(name), workflow):
        value = (workflow[field["nodeId"]].get("inputs") or {}).get(field["key"])
        field["default"] = (
            value if isinstance(value, (str, int, float, bool, list, dict)) else ""
        )
        if field["type"] == "bbox":
            field.update(_bbox_meta(workflow, workflow[field["nodeId"]]))
        result.append(field)
    return result

# 实时预览节点：KJNodes 的 Model Preview Override 通过 WebSocket 事件
# kj_preview_override 推送采样中的画面，事件里只有工作流节点 id，
# 前端需要这份 id 映射才能把预览落到发起任务的那个画布节点上
_PREVIEW_NODE_TYPES = {"ModelPreviewOverrideKJ", "PreviewOverrideKJ", "PreviewOverride"}


def _preview_node_ids(workflow):
    """工作流里负责实时预览的节点 id（保持提交时的原始字符串形式）"""
    if not isinstance(workflow, dict):
        return []
    return [
        str(node_id)
        for node_id, node in workflow.items()
        if isinstance(node, dict) and node.get("class_type") in _PREVIEW_NODE_TYPES
    ]


def _save_fields(name, fields, reset_removed=False):
    """保存字段配置，同时记录用户主动关闭的自动推断字段。

    后台原生同步器每 3 秒按 API 工作流推断默认字段并增量合并；若不记录
    用户删掉的字段，下次扫描就会把它们重新加回来。这里把「自动推断中未保留」
    的字段写入 removed 黑名单，同步器据此跳过。
    reset_removed=True 时清空黑名单，恢复默认自动字段。
    """
    from .native_sync import auto_fields_of

    workflow = _read_workflow(name)
    inferred = auto_fields_of(workflow) if workflow else []
    kept = {
        (str(item.get("nodeId") or ""), str(item.get("key") or ""))
        for item in fields
        if isinstance(item, dict)
    }
    removed = [] if reset_removed else sorted({
        "{}:{}".format(str(item.get("nodeId") or ""), str(item.get("key") or ""))
        for item in inferred
        if (str(item.get("nodeId") or ""), str(item.get("key") or "")) not in kept
    })
    payload = {"fields": fields}
    if removed:
        payload["removed"] = removed
    target = _fields_path(name)
    os.makedirs(_workflow_dir(), exist_ok=True)
    tmp = f"{target}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


def _delete_fields(name):
    path = _fields_path(name)
    if os.path.isfile(path):
        os.remove(path)
