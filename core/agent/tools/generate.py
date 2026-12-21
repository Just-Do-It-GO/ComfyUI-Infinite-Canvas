"""生成类工具：跑一次 ComfyUI 工作流，并把采样进度 / 队列位置推给前端。

产物留在 ComfyUI 的 output 目录，前端用 /view 显示在对话里；
真正的结果仍由 /history 轮询决定，WebSocket 只负责进度。
"""

import asyncio
import inspect
import json
import random
import re
import time
import uuid

from ...workflows import _list_workflows
from .fields import _fit_field_value
from .read import _display_label


# 模型猜图片字段名时最常写的几个词
_IMAGE_FIELD_GUESS = ("image", "images", "image_path", "image_paths", "img", "picture",
                      "reference", "ref", "input_image", "image_input", "photo")


def _looks_like_image_field(key):
    """这个键名看起来是不是在指「图片」——模型通常写 image / image_path / reference"""
    text = str(key or "").strip().lower()
    if not text:
        return False
    if text in _IMAGE_FIELD_GUESS:
        return True
    return any(word in text for word in ("image", "img", "picture", "photo"))


def _normalize_image_paths(workflow):
    """把 image_paths 这类「JSON 字符串数组」的输入统一成合法数组。

    模型和用户都可能直接给单个文件名（甚至 "output/xxx.png"），原样提交到
    ImagePicker 会在 json.loads 处报「Expecting value: line 1 column 1 (char 0)」。
    这里顺手把文件接进 input 目录，output 里刚生成的产物也能直接拿来当输入。
    """
    from ...media import _resolve_media_value

    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict) or "image_paths" not in inputs:
            continue
        value = inputs["image_paths"]
        # 连线是 [上游节点id, 输出序号]，不能当值处理
        if (
            isinstance(value, list)
            and len(value) == 2
            and isinstance(value[0], str)
            and value[0] in workflow
        ):
            continue
        inputs["image_paths"] = _resolve_media_value(value, "image_list")


# ---------------------------------------------------------------- 生成类工具执行
# 和服务端「跑一次工作流」走同一条路：读工作流 → 注入提示词 / 参数 → 提交 /prompt
# → 轮询 /history → 收产物。产物留在 ComfyUI 的 output 目录，前端用 /view 显示在对话里。


def _pick_prompt_field(fields):
    """主提示词字段：优先显式标记的，其次第一个文本类字段"""
    for field in fields:
        if field.get("primary"):
            return field
    for field in fields:
        if field.get("type") in ("text", "textarea"):
            return field
    return None


# 采样进度最小推送间隔：ComfyUI 每一步都发一帧，原样转成 SSE 会把流刷爆
_PROGRESS_MIN_INTERVAL = 0.4


def _pick_param_field(fields, key, value):
    """按名字找字段；同名的有多个时按值的类型挑一个。

    一个工作流里两个字段共用 key 是常事：MiniMax_H3_Ref 的提示词（324，textarea）
    和时长（147:132，number）都叫 value。以前这里用 next() 取第一个命中，
    「跑 5 秒的视频」把 5 写进了提示词（2026-12-20 真实翻车）。

    现在：
      1. 只有一个候选 → 直接用
      2. 多个候选 → 按值的类型挑（数字找 number，字符串找 text，布尔找 switch）
      3. 挑不出来 → 返回 None，让调用方如实报错，不要猜
    """
    probe = str(key or "").strip()
    if not probe:
        return None
    # 名字可以是字段 key，也可以是界面上显示的名字（含派生的「提示词」这类）
    candidates = [
        f for f in fields
        if f.get("key") == probe or f.get("label") == probe or _display_label(f) == probe
    ]
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    kind = _value_kind(value)
    typed = [f for f in candidates if _field_accepts(f, kind, value)]
    if len(typed) == 1:
        return typed[0]
    # 挑不出来就把候选交回去，调用方带着它们报错
    return {"__ambiguous__": candidates}


# 「5秒」「1.5 秒」「0.2」这种：数字打头、后面只跟单位或空白。
# 用户在对话里说「5 秒的视频」，模型照抄「5秒」传进来是常事，
# 不能因为不是纯数字就当成文本塞进提示词
_NUMBER_WITH_UNIT = re.compile(
    r"^[\s]*[-+]?\d+(?:\.\d+)?[\s]*(?:秒|s|sec|seconds?|毫秒|ms)?[\s]*$",
    re.IGNORECASE,
)


def _value_kind(value):
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return "text"
        if _NUMBER_WITH_UNIT.match(text):
            return "number"
        return "text"
    return "other"


def _field_accepts(field, kind, value):
    field_type = str(field.get("type") or "")
    if kind == "bool":
        return field_type == "switch"
    if kind == "number":
        return field_type in ("number", "slider", "random", "select")
    if kind == "text":
        return field_type in ("text", "textarea", "select")
    return False


def _detail_of(fields, params, ignored):
    """这次生成实际提交了什么：给「点开看明细」用的参数表。

    和工具轨迹不同——轨迹为了喂模型被截到 100 字，用户想核对参数时根本看不清。
    这里按字段逐条记录最终值（已被 _fit_field_value 校准过、种子也已经落定）。
    """
    # 键必须是「节点 + 字段」：一个节点上通常有好几个可配字段（提示词 / 种子 /
    # 步数…），只按 nodeId 索引会让最后一条盖掉前面所有，明细表里的参数名
    # 就会张冠李戴（提示词那一行显示成「种子」）
    by_field = {(f["nodeId"], f["key"]): f for f in fields}
    rows = []
    for node_id, values in (params or {}).items():
        for key, value in values.items():
            field = by_field.get((node_id, key)) or {}
            rows.append(
                {
                    "node": node_id,
                    "key": key,
                    "label": field.get("label") or key,
                    "type": field.get("type") or "",
                    "value": value,
                }
            )
    return {"params": rows, "ignored": list(ignored or [])}


def _random_int(field):
    """按字段的 min / max 取一个随机整数，范围和画布上的骰子一致"""
    def bound(raw, fallback):
        try:
            number = int(float(raw))
        except (TypeError, ValueError):
            return fallback
        return number

    lo = max(0, bound(field.get("min"), 0))
    hi = bound(field.get("max"), 4294967295)
    if hi < lo:
        hi = lo
    return random.randint(lo, hi)


def _roll_random_seeds(fields, params, explicit):
    """随机种子：默认每次生成换一个，和画布上「骰子开着」的行为一致。

    不改的话，工作流 JSON 里写死的那个种子会被无限复用——
    一旦那个种子在某个分辨率下必然出坏图（Qwen2.1 turbo 上就有这种组合），
    agent 就会每次生成都花，而画布上因为每次都随机反而碰不到。

    explicit 是模型这次主动传了值的字段 key；用户说「用这个种子」时必须尊重它，
    所以只要模型给了就原地不动。返回 {显示名: 本次实际用的种子}，回给模型核对。
    """
    rolled = {}
    for field in fields:
        if field.get("type") != "random":
            continue
        key = str(field.get("key") or "")
        if not key or key in explicit:
            continue
        seed = _random_int(field)
        params.setdefault(field["nodeId"], {})[key] = seed
        rolled[field.get("label") or key] = seed
    return rolled


def _ws_url(origin):
    """http(s) 地址转 ws(s)，后端连的是本机回环，不经过反向代理"""
    text = str(origin or "").rstrip("/")
    if text.startswith("https://"):
        return "wss://" + text[len("https://"):]
    if text.startswith("http://"):
        return "ws://" + text[len("http://"):]
    return text


def _sampling_frame(info, kind):
    """从 progress / progress_state 两种帧里取采样进度。

    ComfyUI 新旧版本发的帧不一样：老版本是 {value, max}，
    新版本的 progress_state 把每个节点的进度放在 nodes{node_id: {value, max, state}} 里。
    取不到就返回 None，让调用方跳过这一帧。
    """
    def pack(value, total):
        if isinstance(value, (int, float)) and isinstance(total, (int, float)) and total > 0:
            return value, total, int(max(0, min(100, round(value * 100 / total))))
        return None

    if kind == "progress":
        return pack(info.get("value"), info.get("max"))

    nodes = info.get("nodes")
    if not isinstance(nodes, dict):
        return None
    for node in nodes.values():
        if not isinstance(node, dict):
            continue
        state = node.get("state")
        if state not in (None, "", "running"):
            continue
        packed = pack(node.get("value"), node.get("max"))
        if packed:
            return packed
    return None


async def _watch_progress(origin, prompt_id, cancel, on_progress):
    """订阅 ComfyUI 的 /ws，把采样进度转成回调。

    为什么不用轮询：/history 只有「跑完没」，没有百分比；采样进度只在 WebSocket 上。
    连不上 / 上游不推都不影响主流程——真正的结果仍由 /history 轮询决定。
    """
    if on_progress is None:
        return
    import aiohttp

    client_id = f"infinite-canvas-{uuid.uuid4().hex[:12]}"
    last_sent = 0.0
    last_pct = -1

    async def emit(info, force=False):
        nonlocal last_sent
        now = time.monotonic()
        if not force and now - last_sent < _PROGRESS_MIN_INTERVAL:
            return
        last_sent = now
        try:
            outcome = on_progress(info)
            if inspect.isawaitable(outcome):
                await outcome
        except Exception:
            # 推给前端失败（连接断了）不影响任务本身
            pass

    try:
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=5, sock_read=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.ws_connect(
                f"{_ws_url(origin)}/ws?clientId={client_id}", heartbeat=20
            ) as ws:
                async for message in ws:
                    if cancel is not None and cancel.is_set():
                        return
                    if message.type != aiohttp.WSMsgType.TEXT:
                        if message.type in (
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.CLOSING,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            return
                        continue
                    try:
                        frame = json.loads(message.data)
                    except Exception:
                        continue
                    kind = str(frame.get("type") or "")
                    info = frame.get("data") if isinstance(frame.get("data"), dict) else {}
                    # 同一台 ComfyUI 上可能有别的标签页 / 画布的任务：只认自己的 prompt_id
                    owner = info.get("prompt_id")
                    if owner and str(owner) != str(prompt_id):
                        continue
                    if kind in ("progress", "progress_state"):
                        packed = _sampling_frame(info, kind)
                        if packed is None:
                            continue
                        value, total, pct = packed
                        if pct == last_pct:
                            continue
                        last_pct = pct
                        await emit(
                            {
                                "status": "sampling",
                                "pct": pct,
                                "value": value,
                                "max": total,
                                "node": str(info.get("node") or info.get("node_id") or ""),
                            }
                        )
                    elif kind == "execution_start":
                        await emit({"status": "running"}, force=True)
                    elif kind == "executing" and info.get("node") is None:
                        # 所有节点执行完：让前端把进度条收掉，结果由 /history 跟上
                        await emit({"status": "finished"}, force=True)
                        return
                    elif kind in ("execution_success", "execution_interrupted"):
                        await emit({"status": "finished"}, force=True)
                        return
                    elif kind == "execution_error":
                        await emit({"status": "failed"}, force=True)
                        return
    except Exception:
        # WebSocket 不可用 / 被上游拒绝：静默退回队列位置 + 轮询
        return


async def _emit_queue_position(session, origin, prompt_id, on_progress):
    """刚提交时先报一次队列位置：排在别人后面时，前端至少知道还要等"""
    if on_progress is None:
        return
    from ...comfy import _queue_state

    try:
        state = await _queue_state(session, origin, prompt_id)
    except Exception:
        return
    if not state:
        return
    info = {"status": state.get("status") or "running"}
    if state.get("position"):
        info["position"] = state["position"]
    try:
        outcome = on_progress(info)
        if inspect.isawaitable(outcome):
            await outcome
    except Exception:
        pass


# 等待生成的上限 / 下限（秒）。上限 30 分钟：慢机器跑一段视频二三十分钟很正常，
# 等不到就报超时会让用户以为生成失败（任务其实还在跑）。
# **默认值就是上限**——上限比默认小的话，默认值会被悄悄砍掉
# （改 30 分钟时差点踩到：默认改 1800、上限还留着 900，实际还是等 15 分钟）
_GENERATE_TIMEOUT_MAX = 1800
_GENERATE_TIMEOUT_MIN = 30


def _clamp_timeout(value, default=_GENERATE_TIMEOUT_MAX):
    """把模型传的 timeout 夹进 [30, 1800]。

    模型可以要求更短（它知道这个工作流很快，不想干等），但不许更长。
    脏值（字符串、null、布尔）一律退回默认，别让一个参数把整轮对话卡死。
    """
    try:
        seconds = int(value or default)
    except (TypeError, ValueError):
        seconds = default
    return max(_GENERATE_TIMEOUT_MIN, min(seconds, _GENERATE_TIMEOUT_MAX))


async def exec_generate(
    args, request, timeout_default=_GENERATE_TIMEOUT_MAX, turn=None, on_progress=None
):
    """跑一次工作流，返回 (ok, result)。result 里带 images / texts 供前端展示。

    turn 是本次对话的回合对象：提交后把 prompt_id 登记进去，
    前端点中断时才能定位到队列里这个任务；等待期间也靠它的 cancel 提前退出。
    on_progress 可选：队列位置 / 采样进度回调（同步或协程），用于前端进度条。

    默认最多等 30 分钟（见 _GENERATE_TIMEOUT_MAX）。
    """
    import aiohttp

    from ...comfy import (
        _comfy_base,
        _collect_outputs,
        _collect_texts,
        _fetch_node_inputs,
        _prompt_error,
        _wait_outputs,
    )
    from ...media import _apply_media_params, _apply_params
    from ...workflows import _clean_fields, _load_fields, _read_workflow, _resolve_workflow

    # 同一轮里已经有一份任务在跑：再提交就是两份同时跑、产物互相覆盖。
    # 典型场景：第一次参数没填对，模型发现后又提交了一次（真实案例：跑歌）。
    # 这里不替它决定「要不要放弃旧的」，但必须让它知道——
    # 想重做就先跟用户确认，别默默再排一份
    if turn is not None and turn.get("prompt_id"):
        return False, {
            "error": (
                f"这一轮已经有一份生成任务在跑了（prompt_id: {turn.get('prompt_id')}），"
                "现在再提交会变成两份任务同时跑、产物互相覆盖。"
                "先告诉用户上一次的结果/问题，等他确认要不要重跑；"
                "不要自己再提交一遍。"
            ),
            "stillRunning": True,
        }

    name = str(args.get("workflow") or "").strip()
    if not name:
        # 用户交代过「以后跑图默认用 XX 工作流」时，以设置里的当前值为准，
        # 而不是列表第一个也不是历史里说过的话——规则改了之后代码立刻跟上，
        # 不依赖模型记得（它很容易服从对话历史里那句旧的原话）
        try:
            from ..instructions import default_image_workflow

            from ...settings import _load_settings

            name = default_image_workflow(_load_settings().get("agent_instructions"))
        except Exception:
            name = ""
    if not name:
        items = _list_workflows()
        name = items[0]["name"] if items else ""
    if not name:
        return False, {"error": "还没有可用的工作流，请先在「工作流配置」里上传"}
    # 名字写短 / 大小写不一致也认（「MiniMax_H3」→「MiniMax_H3_Ref」）
    resolved = _resolve_workflow(name)
    if resolved is None:
        names = "、".join(item["name"] for item in _list_workflows()) or "（无）"
        return False, {"error": f"工作流「{name}」不存在，可用：{names}"}
    name = resolved
    workflow = _read_workflow(name)
    if workflow is None:
        return False, {"error": f"工作流「{name}」不存在，先用 inspect（targets 选 workflow）确认名称"}

    fields = _clean_fields(_load_fields(name), workflow)
    params = {}
    prompt = str(args.get("prompt") or "").strip()
    if prompt:
        target = _pick_prompt_field(fields)
        if target is None:
            return False, {"error": f"工作流「{name}」没有可填提示词的文本字段"}
        params.setdefault(target["nodeId"], {})[target["key"]] = prompt

    origin = _comfy_base(request)
    # 提交前先拿 ComfyUI 的权威输入定义（类型 / 选项 / 范围）。
    # 字段配置里存的选项可能已经过期——节点更新后多几项少几项，
    # 拿旧列表校验「16:9 Cinematic Widescreen」这类写法必然误判。
    defs = {}
    try:
        async with aiohttp.ClientSession() as session:
            for class_type in {
                str(node.get("class_type") or "")
                for node in workflow.values()
                if isinstance(node, dict)
            }:
                if not class_type:
                    continue
                payload = await _fetch_node_inputs(session, origin, class_type)
                if payload:
                    defs[class_type] = payload
    except aiohttp.ClientError:
        # 拿不到定义不阻断生成：退回字段配置里那份选项
        defs = {}

    def live_options(field):
        """这个字段在 ComfyUI 里的真实选项（拿不到返回 None）"""
        node = workflow.get(field.get("nodeId")) if isinstance(workflow, dict) else None
        class_type = str((node or {}).get("class_type") or "")
        payload = defs.get(class_type) or {}
        return (payload.get("options") or {}).get(field.get("key"))

    # 图片 / 图片列表字段的真实 key：既要用来判断「该不该提醒没挂图」，
    # 也要在模型把字段名猜错时（image / image_path…）直接把正确名字回给它
    image_fields = [f["key"] for f in fields if f.get("type") in ("image", "image_list")]
    # 额外参数：键可以是字段 key，也可以是界面上显示的名字
    extra = args.get("params")
    ignored = []
    # 这次实际喂了图的字段 key：用来判断「该不该提醒模型它没挂图」
    fed_images = set()
    # 模型这次主动传了值的字段 key：随机种子只在这些之外重新抽
    explicit = set()
    if isinstance(extra, dict):
        for key, value in extra.items():
            field = _pick_param_field(fields, key, value)
            if isinstance(field, dict) and "__ambiguous__" in field:
                # 同名多个字段、值类型也分不开：如实报错，让模型换用字段的真实名字
                rows = "、".join(
                    f"{_display_label(f)}（节点 {f.get('nodeId')}，{f.get('type')}）"
                    for f in field["__ambiguous__"]
                )
                return False, {
                    "error": (
                        f"「{key}」在工作流「{name}」里对应多个字段：{rows}。"
                        "请改用上面括号里的字段名重新提交，不要传这个含糊的名字。"
                    )
                }
            if not field:
                # 模型想填「图片」却猜错了字段名（image / image_path / reference_image…）：
                # 静默忽略会退化成纯文生图，跑出一张和参考图无关的图，用户白等几十秒。
                # 这种情况直接拦下来，把真实字段名告诉它，让它改对再提交
                guess = str(key).strip().lower()
                if image_fields and _looks_like_image_field(guess):
                    return False, {
                        "error": (
                            f"工作流「{name}」没有字段「{key}」。它的图片字段是："
                            f"{'、'.join(image_fields)}；请把参考图文件名填到这些键下重新提交。"
                            "（这次没有提交，不会浪费一次生成）"
                        )
                    }
                # 其余不是这个工作流的字段（比如提示词库里 JSON 带的 wh_ratio）：
                # 静默丢掉会让模型以为设置成功了，这里记下来回给模型说明
                ignored.append(str(key))
                continue
            fitted, problem = _fit_field_value(field, value, live_options(field))
            if problem:
                # 失败时也要让用户看到「模型到底传了什么」：参数校验失败最常见的原因
                # 就是模型编了个不存在的值，光看一条报错看不出它原本想填什么
                return False, {
                    "error": problem,
                    "detail": {
                        "params": [
                            {
                                "node": field.get("nodeId") or "",
                                "key": field.get("key") or str(key),
                                "label": field.get("label") or str(key),
                                "type": field.get("type") or "",
                                "value": value,
                            }
                        ],
                        "ignored": [],
                    },
                }
            # 图像列表在节点里是一个 JSON 字符串数组；模型直接给数组时先转成字符串，
            # output→input 的接入在 _apply_media_params 里统一做
            if field.get("type") == "image_list" and isinstance(fitted, list):
                fitted = json.dumps(fitted, ensure_ascii=False)
            params.setdefault(field["nodeId"], {})[field["key"]] = fitted
            explicit.add(field["key"])
            # 记下这次真正给了值的图片字段：warning 要按实际内容判断，
            # 只看 params 里有没有这个键会被「传了空字符串」骗过去
            if field.get("type") in ("image", "image_list") and fitted not in ("", [], None):
                fed_images.add(field["key"])

    # 随机种子：模型没显式指定就重新抽一个（模型显式传了 = 用户要固定种子，保持不动）
    rolled_seeds = _roll_random_seeds(fields, params, explicit)

    _apply_params(workflow, params)
    _apply_media_params(workflow, name)
    # 兜底：字段没被配成 image_list 时，image_paths 还是一行裸文件名，
    # ImagePicker 执行时 json.loads 会直接报「Expecting value」
    _normalize_image_paths(workflow)
    # 实际提交的参数表：用户点开就能核对提示词 / 种子 / 比例到底传了什么。
    # 必须等媒体参数落地之后再取：output 目录里的产物这时已经被接进 input、
    # 换成了 infinite_canvas_* 的真实文件名，照着模型给的原名展示会和实际提交的对不上
    detail = _detail_of(fields, params, ignored)
    for row in detail["params"]:
        if row.get("type") not in ("image", "image_list", "audio", "video"):
            continue
        inputs = (workflow.get(row["node"]) or {}).get("inputs") or {}
        if row["key"] in inputs:
            row["value"] = inputs[row["key"]]

    progress_task = None
    # 明确初始化：finally 里要读它判断「是不是真跑完了」，异常路径下不能是未定义
    result = None
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{origin}/prompt", json={"prompt": workflow}) as response:
                body = await response.json(content_type=None)
                if response.status != 200:
                    return False, {"error": _prompt_error(body)}
                prompt_id = (body or {}).get("prompt_id")
            if not prompt_id:
                return False, {"error": "ComfyUI 未返回任务 id"}
            # 登记给「中断」用：前端只知道画布，不知道 prompt_id
            if turn is not None:
                turn["prompt_id"] = str(prompt_id)
                # 参数明细在提交前就算好了：挂到回合上，让第一帧进度一起带出去。
                # 前端收到就落盘——用户这时候刷新，下次打开会话补回产物时
                # 还能点「明细」核对提示词 / 种子，而不是只剩一张图
                turn["prompt_detail"] = detail
            # 刚提交先报一次队列位置；随后由 WebSocket 推进采样百分比
            await _emit_queue_position(session, origin, prompt_id, on_progress)
            progress_task = asyncio.create_task(
                _watch_progress(
                    origin,
                    prompt_id,
                    turn["cancel"] if turn is not None else None,
                    on_progress,
                )
            )
            try:
                try:
                    seconds = int(args.get("timeout") or timeout_default)
                except (TypeError, ValueError):
                    seconds = timeout_default
                result = await _wait_outputs(
                    session,
                    origin,
                    prompt_id,
                    timeout=_clamp_timeout(seconds, timeout_default),
                    cancel=turn["cancel"] if turn is not None else None,
                    on_progress=on_progress,
                )
            finally:
                if progress_task is not None:
                    progress_task.cancel()
                    await asyncio.gather(progress_task, return_exceptions=True)
                # 只有「任务确实还活着」时才保留 prompt_id，其余一律清空：
                #   done     —— 跑完了，没有在跑的任务
                #   error    —— 上游报错，任务已结束
                #   cancelled—— 用户中断，任务已停
                #   None / 其他 / 异常 —— 拿不到状态，按结束处理（宁可下次能提交）
                # 只有超时（status 既不是 done 也不是 error/cancelled）要留着：
                # 那时任务还在 ComfyUI 队列里跑，前端「中断」得靠这个 id 找到它，
                # 下次提交也要据此拦住「还有一份在跑」。
                # 以前无条件清空，超时后任务就成了孤儿——拦不住重复提交，
                # 用户点中断也定位不到
                still_running = (
                    result is not None
                    and result.get("status") not in ("done", "error", "cancelled")
                )
                if turn is not None and not still_running:
                    turn["prompt_id"] = ""
                    turn["prompt_detail"] = None
    except aiohttp.ClientError as exc:
        return False, {"error": f"连接 ComfyUI 失败: {exc}"}

    if result.get("status") == "cancelled":
        # 用户点了中断：不是失败，别让前端标红。
        # 文案里明确写「不要重试」——模型看到工具失败常会自己再跑一遍
        return False, {
            "error": "用户已中断这次生成，不要重试；直接告诉用户任务已停止",
            "cancelled": True,
        }
    if result.get("status") == "error":
        return False, {"error": result.get("error") or "执行失败"}
    if result.get("status") != "done":
        # 超时 ≠ 失败：任务还在 ComfyUI 队列里跑（prompt_id 照样返回给前端了）。
        # 文案必须把这点说死，否则模型看到「失败」就再提交一份，
        # 两份任务同时跑、产物互相覆盖（真实案例：跑歌时参数没填对，超时后
        # 模型又提交了一次，用户看到两份任务）。
        return False, {
            "error": (
                "等待超时了，但**任务没有失败，它还在 ComfyUI 队列里跑**"
                f"（prompt_id: {prompt_id}）。不要重新提交——再提交会变成两份任务同时跑。"
                "可以告诉用户「还在跑，跑完我来拿」，过一会儿用 show_asset 或 inspect"
                "（targets 选 assets）看这次的新产物。"
                "如果确实要放弃这一份，先和用户确认，不要自己再跑一遍。"
            ),
            "stillRunning": True,
            "promptId": str(prompt_id),
        }

    images = _collect_outputs(result.get("outputs"))
    texts = _collect_texts(result.get("outputs"))
    if not images and not texts:
        return False, {
            "error": "跑完了但没有产物：检查工作流末尾有没有 SaveImage / SaveVideo 这类保存节点"
        }
    # 工作流有图片输入、这次却一张没挂：多半是用户让「用这张图去改」而模型只填了提示词。
    # 不自动帮它塞图（那会把文生图也改成图生图），只把事实回给模型，让它自己判断要不要补跑
    payload = {
        "workflow": name,
        "images": images,
        "texts": texts,
        "ignored": ignored,
        "detail": detail,
        # 任务 id：前端记进工具轨迹并落盘。刷新 / 断网后这一轮拿不到结果，
        # 但下次打开会话还能拿它去 /prompts/{id} 把产物捞回来
        "prompt_id": str(prompt_id),
    }
    # 实际用的种子回给模型：用户说「就用这个种子再跑一张」时有据可依，
    # 也让「这张是哪个种子出的」在对话里可追溯
    if rolled_seeds:
        payload["seed"] = rolled_seeds
    if image_fields and not fed_images:
        payload["warning"] = (
            f"这次没有给工作流「{name}」传任何图片（图片字段：{'、'.join(image_fields)}），"
            "所以是按纯文生图跑的。如果用户本来是要用某张已有的图来编辑 / 参考，"
            "这次的结果不对，需要带上那张图的文件名重跑一次。"
        )
    return True, payload
