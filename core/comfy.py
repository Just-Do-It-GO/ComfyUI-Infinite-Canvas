"""与 ComfyUI 通信：地址解析、队列与历史查询、产出收集。"""

import asyncio
import inspect
import os
import time
from .library import _AUDIO_EXTS, _TEXT_EXTS, _VIDEO_EXTS, _asset_path


# 节点定义的下拉选项按「地址|类名」缓存，配置面板反复打开时不再请求 ComfyUI
_NODE_INPUTS_CACHE = {}


def _comfy_base(request):
    """后端访问 ComfyUI 自身接口用的地址

    经反向代理（https 域名）打开画布时，request.url.origin 是公网域名，
    服务端再回环请求它往往被代理挡掉（表现为 Server disconnected），
    所以优先走本机 127.0.0.1 + 本进程监听的端口。
    """
    try:
        from server import PromptServer

        port = getattr(PromptServer.instance, "port", None)
        if port:
            return f"http://127.0.0.1:{int(port)}"
    except Exception:
        pass
    return str(request.url.origin())


def _prompt_error(body):
    """整理 ComfyUI /prompt 的校验错误。

    真正的定位信息在 node_errors 里（哪个节点、哪个输入、允许哪些值），
    error.message 往往只有一句「Prompt outputs failed validation」、details 还是空的。
    只取 message 的话，用户和模型都看不出错在哪，只能瞎猜。
    """
    if not isinstance(body, dict):
        return "提交工作流失败"
    parts = []
    error = body.get("error")
    if isinstance(error, dict):
        message = str(error.get("message") or error.get("type") or "提交失败")
        details = str(error.get("details") or "").strip()
        parts.append(f"{message}: {details}" if details else message)
    elif isinstance(error, str):
        parts.append(error)

    node_errors = body.get("node_errors")
    if isinstance(node_errors, dict):
        for node_id, info in list(node_errors.items())[:6]:
            if not isinstance(info, dict):
                continue
            class_type = str(info.get("class_type") or "")
            label = f"节点 {node_id}" + (f"（{class_type}）" if class_type else "")
            for item in (info.get("errors") or [])[:3]:
                if not isinstance(item, dict):
                    continue
                line = str(item.get("details") or item.get("message") or "").strip()
                if line:
                    parts.append(f"{label}: {line}")

    return "；".join(parts) if parts else "提交工作流失败"


async def _wait_outputs(session, origin, prompt_id, timeout=180, cancel=None, on_progress=None):
    """轮询 /history：完成返回 outputs，失败返回 error，未完成返回 running。

    cancel（asyncio.Event）被置位时立刻返回 cancelled：用户点了中断，
    没必要再等 ComfyUI 把队列状态更新完。
    on_progress 是可选的回调（同步或协程）：轮询期间顺便报队列位置 / 运行状态，
    让前端知道任务是在排队还是已经开跑（采样百分比由 /ws 那条通道给）。
    """
    deadline = time.time() + timeout
    started = time.time()
    next_probe = 0.0
    last_label = None
    while time.time() < deadline:
        if cancel is not None and cancel.is_set():
            return {"status": "cancelled"}
        async with session.get(f"{origin}/history/{prompt_id}") as response:
            data = await response.json(content_type=None)
        entry = data.get(prompt_id) if isinstance(data, dict) else None
        if isinstance(entry, dict):
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                messages = status.get("messages") or []
                for item in messages:
                    if isinstance(item, list) and item and item[0] == "execution_error":
                        return {
                            "status": "error",
                            "error": str((item[1] or {}).get("exception_message") or "执行失败"),
                        }
                # 上游只给了 status=error、没有 execution_error 消息（中断 / 内部错误等）：
                # 光说「执行失败」模型只会原样重试，把下一步动作直接写进报错
                return {
                    "status": "error",
                    "error": "工作流执行失败（上游没给具体报错）：不要原样重试；"
                    "先 inspect（targets 选 workflow）核对这次填的字段值，改参数再跑；"
                    "仍失败就如实告诉用户去 ComfyUI 界面看这次任务的报错",
                }
            # 注意：任务记录里出现 outputs 时文件已经写完（SaveVideo / SaveImage
            # 都是 execute 里落盘后才返回），不需要再探文件可读性。
            # 要是前端拿到结果立刻 404，先查 /view 的 subfolder 参数
            # （2026-12-20 就是这么丢的），而不是怀疑「还没写完」
            if status.get("status_str") == "success" or status.get("completed") or entry.get("outputs"):
                return {"status": "done", "outputs": entry.get("outputs") or {}}
        # 队列位置每 3 秒探一次：/queue 会返回整条队列，探太勤没意义
        if on_progress is not None and time.time() >= next_probe:
            next_probe = time.time() + 3
            try:
                state = await _queue_state(session, origin, prompt_id)
                label = (state or {}).get("status") or "running"
                if label != last_label:
                    last_label = label
                    info = {"status": label}
                    if (state or {}).get("position"):
                        info["position"] = state["position"]
                    outcome = on_progress(info)
                    if inspect.isawaitable(outcome):
                        await outcome
            except Exception:
                # 进度是锦上添花，探不到就继续等结果
                pass
        # 轮询间隔：前 30 秒贴着 0.4 秒问（短任务要秒出结果），之后放宽到 1.5 秒。
        # 视频类任务可能等半小时，一直 0.4 秒就是几千次 /history，白刷日志
        elapsed = time.time() - started
        await asyncio.sleep(0.4 if elapsed < 30 else 1.5)
    return {"status": "running"}


def _queue_prompt_id(item):
    """ComfyUI /queue 的条目是数组，第 1 项是 prompt_id"""
    if isinstance(item, (list, tuple)) and len(item) > 1:
        return str(item[1])
    if isinstance(item, dict):
        return str(item.get("prompt_id") or "")
    return ""


async def _queue_state(session, origin, prompt_id):
    """在 ComfyUI 队列里定位任务：running / queued（带排队序号）"""
    async with session.get(f"{origin}/queue") as response:
        data = await response.json(content_type=None)
    if not isinstance(data, dict):
        return None
    for item in data.get("queue_running") or []:
        if _queue_prompt_id(item) == prompt_id:
            return {"status": "running"}
    for index, item in enumerate(data.get("queue_pending") or []):
        if _queue_prompt_id(item) == prompt_id:
            return {"status": "queued", "position": index + 1}
    return None


async def _abort_prompt(session, origin, prompt_id):
    """按 prompt_id 中断任务，返回 dequeued / interrupted / finished。

    排队中的直接删队列项；已经在跑的才发 /interrupt——后者作用于当前执行的任务，
    所以先确认队列里那个 running 就是它，避免误伤别的节点。
    """
    state = await _queue_state(session, origin, prompt_id)
    if state and state.get("status") == "queued":
        async with session.post(
            f"{origin}/queue", json={"delete": [prompt_id]}
        ) as response:
            await response.read()
        return "dequeued"
    if state and state.get("status") == "running":
        async with session.post(f"{origin}/interrupt") as response:
            await response.read()
        return "interrupted"
    return "finished"


def _history_files(outputs):
    """把 /history 的 outputs 摊平成素材列表

    outputs 是按节点分组的：{ 节点id: { images: [{filename, subfolder, type}], ... } }，
    同一个文件被多个节点输出时只保留一条。
    """
    files = []
    seen = set()
    for value in (outputs or {}).values():
        if not isinstance(value, dict):
            continue
        for items in value.values():
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict) or not item.get("filename"):
                    continue
                ref = {
                    "filename": str(item["filename"]),
                    "subfolder": str(item.get("subfolder") or ""),
                    "type": str(item.get("type") or "output"),
                }
                token = (ref["type"], ref["subfolder"], ref["filename"])
                if token in seen:
                    continue
                seen.add(token)
                # 带上 mtime 给前端做缓存版本：同名文件重新生成后能换掉旧缩略图 / 旧视频
                try:
                    path = _asset_path(ref["type"], ref["subfolder"], ref["filename"])
                    if path:
                        ref["updated"] = int(os.stat(path).st_mtime)
                except OSError:
                    pass
                files.append(ref)
    return files


def _history_times(status):
    """从 status.messages 里取开始/结束时间（毫秒时间戳），拿不到就返回 None"""
    started = None
    finished = None
    for item in (status or {}).get("messages") or []:
        if not isinstance(item, list) or len(item) < 2 or not isinstance(item[1], dict):
            continue
        stamp = item[1].get("timestamp")
        if not isinstance(stamp, (int, float)):
            continue
        if item[0] == "execution_start" and started is None:
            started = stamp
        elif item[0] in ("execution_success", "execution_error", "execution_interrupted"):
            finished = stamp
    return started, finished


def _history_item(prompt_id, entry):
    """把 /history 的一条记录整理成任务队列面板需要的样子"""
    status = entry.get("status") or {}
    started, finished = _history_times(status)
    state = status.get("status_str") or ("success" if status.get("completed") else "unknown")
    error = ""
    interrupted = False
    for item in status.get("messages") or []:
        if not isinstance(item, list) or not item:
            continue
        if item[0] == "execution_interrupted":
            interrupted = True
        elif item[0] == "execution_error" and not error:
            detail = item[1] if len(item) > 1 and isinstance(item[1], dict) else {}
            error = str(detail.get("exception_message") or "执行失败")
    # 手动停止的任务 status_str 也是 error，单独标出来，面板上别显示成执行失败
    if interrupted:
        state = "interrupted"
    duration = None
    if started and finished and finished >= started:
        duration = round((finished - started) / 1000, 2)
    return {
        "promptId": prompt_id,
        "status": state,
        "startedAt": started,
        "finishedAt": finished or started,
        "duration": duration,
        "error": error,
        "files": _history_files(entry.get("outputs")),
    }


def _output_kind(filename):
    lowered = filename.lower()
    if lowered.endswith(_VIDEO_EXTS):
        return "video"
    if lowered.endswith(_AUDIO_EXTS):
        return "audio"
    # 文本：SaveText / 反推这类落盘节点产物。标成 image 的话前端会把它
    # 塞进图片格子渲染，破图 + 多出一个重复的文件名块
    if lowered.endswith(_TEXT_EXTS):
        return "text"
    return "image"


def _collect_outputs(outputs):
    """把执行产物整理成素材描述（文件留在 ComfyUI 的 output 目录，
    真正被当作输入提交时再接入 input 目录）"""
    result = []
    seen = set()
    for _node_id, node_output in (outputs or {}).items():
        if not isinstance(node_output, dict):
            continue
        # files：SaveText / 反推这类落盘文本节点的产物，结构和 images 一样是
        # [{"filename","subfolder","type"}]。不认这一路的话，反推出的 .txt
        # 只以正文形式出现，对话卡片的标题后拿不到文件名（2026-12-20 实测）
        for key in ("images", "gifs", "videos", "audio", "files"):
            for item in node_output.get(key) or []:
                if not isinstance(item, dict) or not item.get("filename"):
                    continue
                # 加载类节点（如 VHS_LoadVideo）会把已上传的输入文件也列进 outputs，
                # 那不是本次产物，直接跳过，避免运行后多出一份参考素材
                if item.get("type") == "input":
                    continue
                filename = item["filename"]
                # 同一个文件可能被多个节点/多个 key 同时报告，只保留一条
                dedupe_key = (item.get("type", "output"), item.get("subfolder", ""), filename)
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)
                result.append(
                    {
                        "name": filename,
                        "filename": filename,
                        "subfolder": item.get("subfolder", ""),
                        "type": item.get("type", "output"),
                        "kind": _output_kind(filename),
                    }
                )
    return result


def _collect_texts(outputs):
    """收集文本类产物（SaveText 等节点）：返回按节点顺序去重后的文本列表

    ComfyUI 里文本产物可能挂在 outputs[节点] 的 text / ui.text 上，
    值可能是字符串，也可能是字符串数组，这里都摊平。
    """
    texts = []
    seen = set()

    def push(value):
        if isinstance(value, str):
            items = [value]
        elif isinstance(value, list):
            items = value
        else:
            return
        for item in items:
            if not isinstance(item, str) or not item.strip() or item in seen:
                continue
            seen.add(item)
            texts.append(item)

    for node_output in (outputs or {}).values():
        if not isinstance(node_output, dict):
            continue
        for key in ("text", "texts", "string", "strings"):
            push(node_output.get(key))
        ui = node_output.get("ui")
        if isinstance(ui, dict):
            for key in ("text", "texts", "string"):
                push(ui.get(key))
    return texts


# ---------------------------------------------------------------- 节点输入定义
# 前端「工作流配置」和 agent 的 generate 共用这一份：
# 选项以 ComfyUI 的 /object_info 为准，而不是用户存下来的字段配置——
# 节点更新后字段配置里的选项会过期（少了几项、多了几项），拿它校验必错。

def _input_spec_meta(spec):
    """把 ComfyUI 的一个输入定义拆成 (类型名, 元信息)。

    spec 的形态有几种（不同 ComfyUI 版本的写法不同）：
      ["COMBO", {"options": [...]}]     新版：类型名 + 元信息
      [["a", "b"], {...}]               旧版下拉：直接给选项列表
      [{"显示名": "值"}, {...}]          选项是「显示名 -> 参数」的字典
      ["INT", {"min": 0, "max": 100}]   数值
      ["STRING", {"multiline": true}]   文本
    """
    if not isinstance(spec, list) or not spec:
        return "", {}
    first = spec[0]
    meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}

    # 旧版下拉框：第一个元素直接就是选项列表 / 字典，没有类型名
    if isinstance(first, list):
        return "COMBO", {"options": [str(item) for item in first], **meta}
    if isinstance(first, dict):
        return "COMBO", {"options": [str(item) for item in first.keys()], **meta}
    if isinstance(first, str):
        kind = first.upper()
        # 新版把选项放在元信息的 options 里
        values = meta.get("options")
        if kind == "COMBO" and isinstance(values, list):
            meta = {**meta, "options": [str(item) for item in values]}
        elif kind == "COMBO" and isinstance(values, dict):
            meta = {**meta, "options": [str(item) for item in values.keys()]}
        return kind, meta
    return "", {}


def _parse_object_info(class_type, body):
    """把 /object_info 的返回整理成 {options, types, meta}"""
    info = (body or {}).get(class_type)
    # 少数节点包的返回键和请求类名不完全一致，只有一个节点时兜底取它
    if not isinstance(info, dict):
        values = [value for value in (body or {}).values() if isinstance(value, dict)]
        info = values[0] if len(values) == 1 else {}
    groups = info.get("input") or {}
    options, types, meta_out = {}, {}, {}
    for group in ("required", "optional"):
        for key, spec in (groups.get(group) or {}).items():
            kind, meta = _input_spec_meta(spec)
            if not kind:
                continue
            if isinstance(meta.get("options"), list) and meta["options"]:
                options[key] = meta["options"]
            types[key] = kind
            # 只回传用得上的数值 / 文本线索，别把整个元信息塞过去
            brief = {}
            for field in ("min", "max", "step", "default", "multiline"):
                if field in meta:
                    brief[field] = meta[field]
            if brief:
                meta_out[key] = brief
    return {"options": options, "types": types, "meta": meta_out}


async def _fetch_node_inputs(session, origin, class_type):
    """取一个节点类的输入定义（带进程内缓存）。失败返回 None，由调用方决定怎么兜底。"""
    from urllib.parse import quote

    cache_key = f"{origin}|{class_type}"
    cached = _NODE_INPUTS_CACHE.get(cache_key)
    if cached and isinstance(cached, dict) and "types" in cached:
        return cached
    try:
        async with session.get(f"{origin}/object_info/{quote(class_type)}") as response:
            if response.status != 200:
                return None
            body = await response.json(content_type=None)
    except Exception:
        return None
    payload = _parse_object_info(class_type, body)
    if payload.get("types"):
        _NODE_INPUTS_CACHE[cache_key] = payload
    return payload
