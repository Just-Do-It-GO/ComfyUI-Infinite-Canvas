"""上下文装填：把前端消息列表转成上游格式，并按轮数 / token 预算裁剪。

两条不能动的规矩：
- system 必须逐字不变（前缀缓存全靠它），每轮都变的画布快照一律挂在最后一条提问上
- 工具轨迹附在助手消息末尾，模型下一轮才知道自己做过什么
"""

import json
import os
from collections import Counter

from ...core import library as _library
from ...core.agent import skills as _skills
from ...core.agent import tools as _agent_tools
from ...core.agent.prompt import CANVAS_PROMPT as _AGENT_CANVAS_PROMPT
from ...core.agent.prompt import COMMON_PROMPT as _AGENT_COMMON_PROMPT
from .state import _count_of, _snapshot_of


def _trace_note(item):
    """把上一轮的工具轨迹压成一句话，附在助手消息末尾。

    模型在下一轮只拿得到消息正文，看不到上一条回复里调用过什么工具；
    不补这一句，用户说「再改一下刚才那张」时它会重新开始，甚至重复已经做过的操作。
    """
    trace = item.get("trace")
    if not isinstance(trace, list) or not trace:
        return ""
    marks = {"done": "成功", "failed": "失败", "skipped": "跳过", "waiting": "等待确认"}
    parts = []
    for step in trace[-8:]:
        if not isinstance(step, dict):
            continue
        name = str(step.get("name") or "")[:40]
        if not name:
            continue
        args = step.get("args") if isinstance(step.get("args"), dict) else {}
        # 前端传上来的轨迹没有经过 _clean_trace（它只在落盘时跑）：
        # 这里再截一次，别让一个超长参数把上下文撑爆
        arg_text = "、".join(
            f"{str(key)[:40]}={str(args[key])[:80]}" for key in list(args)[:4]
        )
        state = marks.get(str(step.get("state") or ""), "")
        parts.append(f"{name}({arg_text})→{state or '已执行'}" if arg_text else f"{name}→{state or '已执行'}")
    if not parts:
        return ""
    return (
        "\n\n（上一轮工具轨迹，只用于衔接上下文，不要重复已经成功的操作："
        + "；".join(parts)
        + "）"
    )


def _results_note(item):
    """把上一轮真实落盘的产物文件名附在助手消息末尾。

    为什么要有这个：助手正文里提到的文件名只是它「以为」的（经常记错、或者那批文件
    根本没跑成功），而 results 是前端拿到真实产物后写回去的事实。用户说「刚才那张」
    时，模型如果只信自己上一轮说过的话，就会拿着一个不存在的文件名反复 inspect、
    甚至跑去 view_asset 看错图。这里把事实直接钉在历史里。
    """
    results = item.get("results")
    if not isinstance(results, list) or not results:
        return ""
    parts = []
    for res in results[:4]:
        if not isinstance(res, dict):
            continue
        label = str(res.get("label") or res.get("workflow") or "产物")[:40]
        files = []
        for ref in (res.get("refs") or [])[:6]:
            if not isinstance(ref, dict):
                continue
            name = str(ref.get("name") or ref.get("filename") or "")[:120]
            if name:
                files.append(name)
        texts = res.get("texts")
        text_n = len(texts) if isinstance(texts, list) else 0
        bits = []
        if files:
            bits.append("文件 " + "、".join(files))
        if text_n:
            bits.append(f"文本 {text_n} 段")
        if bits:
            parts.append(f"{label}: " + "，".join(bits))
    if not parts:
        return ""
    return (
        "\n\n（这一轮实际产生的文件，以此为准，正文里写错的文件名不算数："
        + "；".join(parts)
        + "）"
    )


# 附件里允许进多模态消息的图片类型
_IMAGE_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp"}


def _estimate_tokens(text):
    """粗估 token 数：中日韩字符约 1 字 1 token，其余约 4 字符 1 token"""
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return cjk + (len(text) - cjk + 3) // 4


# 工具 schema 的 token 数固定不变，算一次缓存住（每轮都要推用量，别每轮都 dumps）。
# 技能会收窄工具集，所以按「这次实际发了哪些工具」分开缓存
_TOOL_TOKENS = {}


def _tool_tokens(specs):
    key = tuple(spec["function"]["name"] for spec in specs)
    if key not in _TOOL_TOKENS:
        try:
            raw = json.dumps(specs, ensure_ascii=False)
        except Exception:
            raw = ""
        _TOOL_TOKENS[key] = _estimate_tokens(raw)
    return _TOOL_TOKENS[key]


def _real_usage_payload(estimate, real):
    """把上游返回的真实 usage 合进估算结果。

    prompt_tokens 是上游自己数出来的，比 _estimate_tokens 准得多；但只有总数、
    没有「系统 / 工具 / 消息」的拆分，所以拆分仍按估算的比例缩放过去。
    """
    try:
        prompt = int((real or {}).get("prompt_tokens") or 0)
    except (TypeError, ValueError):
        prompt = 0
    if prompt <= 0:
        return {}
    parts = estimate.get("parts") or {}
    total = estimate.get("prompt") or 0
    scale = (prompt / total) if total else 0
    out = {
        "prompt": prompt,
        "parts": {k: int(round(v * scale)) for k, v in parts.items()} if scale else parts,
        "real": True,
    }
    # 上限跟着真实值一起发：前端不再收到估算帧，这里不给的话它只能退回本地配置
    if estimate.get("limit"):
        out["limit"] = estimate["limit"]
    try:
        completion = int((real or {}).get("completion_tokens") or 0)
    except (TypeError, ValueError):
        completion = 0
    if completion:
        out["completion"] = completion
    return out


def _usage_payload(messages, cfg, specs):
    """本次请求的上下文用量估算。

    不直接展示：上游只回 prompt_tokens 总数、不给拆分，所以拿它当基准，
    由 _real_usage_payload 把「系统 / 工具 / 消息」按比例缩放到真实总数上。
    """
    system = ""
    rest = messages
    if messages and messages[0].get("role") == "system":
        system = messages[0].get("content") or ""
        rest = messages[1:]
    system_tokens = _estimate_tokens(system) if isinstance(system, str) else 0
    history_tokens = 0
    for item in rest:
        content = item.get("content")
        if isinstance(content, str):
            history_tokens += _estimate_tokens(content)
        elif isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text":
                    history_tokens += _estimate_tokens(str(part.get("text") or ""))
                elif part.get("type") == "image_url":
                    # 每张图按 DashScope 常见折算记 1200 token（和裁剪时同一口径）
                    history_tokens += 1200
    tools_tokens = _tool_tokens(specs)
    limit = int(cfg.get("context_tokens") or 128) * 1024
    return {
        "prompt": system_tokens + tools_tokens + history_tokens,
        "limit": limit,
        "parts": {"system": system_tokens, "tools": tools_tokens, "messages": history_tokens},
    }


def _canvas_context(canvas_id=None):
    """把指定画布的快照转成注入提示词的文本。
    没上报时也要给一句：返回空串会让模型用"记忆"去回答画布上有哪些节点，
    于是出现「画布是空的」和实际不符的错"""
    data = _snapshot_of(canvas_id).get("data")
    if data is None:
        return "（画布快照还没有上报过：需要节点信息请先调用 inspect，targets 选 canvas）"
    nodes = data.get("nodes") or []
    if not nodes:
        return "当前快照里没有节点；若这和用户看到的画面不一致，请用 inspect 复查。"
    # 名单摘要放最前：模型最常犯的错是凭上一轮记忆断言「画布上有 / 没有某节点」，
    # 先给一份完整名单，再明确「名单外不存在」，把存在性判断钉死在快照上
    titles = [str(node.get("title") or node.get("id") or "") for node in nodes]
    shown = "、".join(f"「{title}」" for title in titles[:40])
    more = f" 等 {len(titles)} 个" if len(titles) > 40 else ""
    lines = [
        f"画布节点名单（共 {len(titles)} 个）：{shown}{more}。"
        "不在这份名单里的节点名不存在：用户点名的节点不在名单里时，"
        "如实说画布上没有它，不要断言它存在，也不要 add_node 建同名节点。"
    ]
    # 重名提醒：按名字找节点时工具只取第一个命中，模型不知道重名就会悄悄操作错节点
    counts = Counter(titles)
    dups = [title for title in dict.fromkeys(titles) if counts[title] > 1]
    if dups:
        lines.append(
            "注意：画布上有重名节点："
            + "、".join(f"「{title}」" for title in dups[:10])
            + "。用户点名这些名字时，先问清楚指的是哪一个，不要随便挑一个操作。"
        )
    lines.append(
        "当前画布上的节点（每行开头引号里的才是节点名称，"
        "后面的「类型 / 工作流 / 产物 / 输入素材」只是说明，调用工具时不要带进 nodeTitle）："
    )
    for node in nodes[:60]:
        title = node.get("title") or node.get("id")
        workflow = node.get("workflow")
        params = node.get("params") or {}
        detail = f"，工作流: {workflow}" if workflow else ""
        param_str = ""
        if params:
            items = [f"{k}={v}" for k, v in list(params.items())[:6]]
            param_str = "，参数: " + "、".join(items)
        # 有没有产物 / 输入素材是「该跑哪个节点」的关键依据：
        # 上游节点有产物不等于要重跑它，下游节点没产物才是真正要跑的那个
        media = _count_of(node.get("mediaCount"))
        inputs = _count_of(node.get("inputCount"))
        media_str = ""
        if media or inputs:
            parts = []
            if media:
                parts.append(f"产物 {media} 张")
            if inputs:
                parts.append(f"输入素材 {inputs} 张")
            media_str = "，" + "、".join(parts)
        lines.append(f"- 「{title}」（类型: {node.get('type', '?')}{detail}{media_str}{param_str}）")
    edges = data.get("edges") or []
    if edges:
        # 只给条数没法判断「谁连谁」，多步指令经常就错在这里，直接把拓扑列出来
        names = {str(n.get("id")): (n.get("title") or n.get("id")) for n in nodes}
        pairs = [
            f"「{names.get(str(e.get('source')), e.get('source'))}」→"
            f"「{names.get(str(e.get('target')), e.get('target'))}」"
            for e in edges[:30]
        ]
        lines.append(f"连线 {len(edges)} 条：" + "、".join(pairs))
    # 最近产物：用户说「刚才那张」时模型常要额外一轮 inspect 才能拿到文件名，
    # 这里直接带上最近几个，省一次往返。列目录失败就算了，不能因为它弄坏快照
    try:
        recent = [item["filename"] for item in _library._list_assets("output")[:5]]
    except Exception:
        recent = []
    if recent:
        lines.append(
            "最近产物（output 目录，最新在前）：" + "、".join(recent) + "。"
            "用户说「刚才那张 / 上一张」但没给文件名时，从这份名单里挑，"
            "拿不准再用 inspect 确认，不要猜一个不存在的文件名。"
        )
    return "\n".join(lines)


def _attach_snapshot(messages, canvas_ctx):
    """把画布快照挂到本轮提问的前面。

    为什么不在 system 里：system + 工具 schema 是每次请求的公共前缀，服务商的
    前缀缓存（KV cache）全靠它命中。快照每轮都在变，拼进 system 就等于从第一个
    token 起就分叉，整场对话的缓存全废——长对话下既费钱又拖首字。
    为什么不单独插一条 user：会和真正的提问连成两条 user，部分服务商不接受
    角色不交替。挂在本轮提问正文前最稳：角色不变，历史部分逐字不变。
    """
    if not canvas_ctx:
        return
    block = (
        "以下是画布快照（前端在你回答之前刚刚上报，以此为准；"
        "回答「画布上有哪些节点」时不要凭上一轮的记忆推断，"
        "只有需要参数细节或素材时才调用工具）：\n" + canvas_ctx
    )
    last = messages[-1] if messages else None
    # 正常情况：最后一条就是本轮提问
    if last and last.get("role") == "user":
        content = last.get("content")
        if isinstance(content, list):
            # 视觉消息：正文是 [{type:text}, {type:image_url}…]，插在最前面
            last["content"] = [{"type": "text", "text": block}] + content
        else:
            last["content"] = block + "\n\n" + str(content or "")
        return
    # 本轮没有 user 消息（只有附件且没开视觉）：补一条，别让快照丢掉
    messages.append({"role": "user", "content": block})


def _image_paths_of(item):
    """一条消息里的全部图片：已落盘的附件引用 + 只有 data URL 的老消息。

    返回 [(dataUrl, 文件名)]。文件名用来给模型指认「这是哪张图」——
    用户说「用第二张图去跑」时，模型要靠它把文件名传给 generate。
    """
    found = []
    files = item.get("files")
    if isinstance(files, list):
        from ..core.paths import _dir_for_type

        for f in files[:4]:
            if not isinstance(f, dict) or f.get("kind") != "image":
                continue
            ref = f.get("ref") if isinstance(f.get("ref"), dict) else {}
            filename = str(ref.get("filename") or "")
            if not filename:
                continue
            path = os.path.join(
                _dir_for_type(str(ref.get("type") or "input")),
                str(ref.get("subfolder") or ""),
                filename,
            )
            try:
                url, _, _ = _agent_tools._thumb_data_url(path)
            except Exception:
                # 文件被删 / 不是有效图片：跳过，别让整轮对话挂掉
                continue
            found.append((url, filename))
    # 上传失败、只剩 data URL 的老消息
    images = item.get("images") if isinstance(item.get("images"), list) else []
    for index, url in enumerate(images[:4]):
        if not isinstance(url, str) or "," not in url:
            continue
        mime = url[5:].split(";", 1)[0].lower() if url.startswith("data:") else ""
        if mime in _IMAGE_MIME:
            found.append((url, f"附图{index + 1}"))
    return found


def _strip_images(item):
    """把一条消息里的图片摘干净，只留文字。

    用途有两个：带图请求被上游内容审核拒了以后重发不带图的那一轮；
    以及「已拒图片」按会话记住后，之后的请求默认不再带它。
    """
    clean = {key: value for key, value in item.items() if key not in ("files", "images")}
    files = [
        f
        for f in (item.get("files") or [])
        if isinstance(f, dict) and f.get("kind") != "image"
    ]
    if files:
        clean["files"] = files
    return clean


# 被审核拒过的图按「会话 id + 消息 uid + 序号」记在缓存里，进程重启会丢。
# 所以请求里还带了一个 images_denied 字段（前端存在会话里），两边取并集——
# 缓存丢了用户也不至于又被同一张图卡死
def message_uid(item):
    """消息的稳定标识：前端每条消息都有 uid，老会话没有就什么都不认"""
    return str(item.get("uid") or "") if isinstance(item, dict) else ""


def image_slot(item, index):
    """会话里「某条消息的第几张图」的键。审核是逐张判的，
    用户换了图、或同一条消息里另一张没问题，都要能分开记"""
    return f"{message_uid(item)}#{int(index)}"


def _with_names(text, files, urls):
    """给模型讲清楚每张图对应哪个文件。

    附件顺序和占位符顺序一致，所以按序编号即可；这条说明对工具调用很关键——
    用户说「用第二张图去跑」，模型得知道第二张叫什么名字才能传给 generate。
    纯文字消息不带，免得每轮都多一段废话。
    """
    names = [name for name in files if name]
    if urls and not names:
        names = [f"附图{index + 1}" for index in range(len(urls))]
    if not names:
        return text
    listed = "、".join(f"{index + 1}. {name}" for index, name in enumerate(names))
    note = f"（本条消息的附图按顺序是：{listed}）"
    return f"{text}\n\n{note}" if text else note


def _with_attachments(text, item):
    """把不走视觉通道的附件告诉模型。

    图片以 image_url 发出去、名字由 _with_names 编号；视频 / 音频 / 文本卡
    不在这里点名的话根本到不了上游：拖进对话框看着界面加上了，模型却完全
    不知道有这么个素材，自然拿它当不了素材。文本卡把正文原样贴进去，模型
    直接读得到粘贴的内容；视频 / 音频按顺序列文件名，模型调工具时能指名。
    """
    files = item.get("files")
    if not isinstance(files, list):
        return text
    notes = []
    cards = []
    for f in files[:4]:
        if not isinstance(f, dict):
            continue
        kind = f.get("kind")
        name = str(f.get("name") or "")
        if kind in ("video", "audio"):
            label = "视频" if kind == "video" else "音频"
            notes.append(f"{len(notes) + 1}. {name or f'附件{len(notes) + 1}'}（{label}）")
        elif kind == "text":
            body = str(f.get("text") or "")
            if body.strip():
                if len(body) > 20000:
                    body = body[:20000] + "\n…（内容过长，已截断）"
                cards.append(f"【文本卡：{name or '粘贴内容'}】\n{body}")
    if notes:
        listed = "、".join(notes)
        note = f"（本条消息的附件按顺序是：{listed}。需要用到素材时按文件名指认）"
        text = f"{text}\n\n{note}" if text else note
    for card in cards:
        text = f"{text}\n\n{card}" if text else card
    return text


def _build_messages(
    raw_messages, cfg, use_vision, canvas_id=None, active_skills=None, skip_images=None
):
    """把前端消息列表转成上游格式，并按轮数 / token 预算装填。

    active_skills 是本轮勾上要展开正文的技能；没勾的只进 system 的清单。

    返回 (messages, media)：media 是这次真正作为图片发出去的内容，
    [{"slot": 槽位, "name": 文件名, "dataUrl": ...}, …] 按发送顺序。
    上游因为图片拒绝了请求时，agent_chat 拿它反查是哪几张图。
    """
    # system 必须逐字不变：它是前缀缓存的第一段，任何变动都会让缓存失效。
    # 画布快照这种每轮都变的内容一律不进 system，见 _attach_snapshot。
    # 技能正文跟着勾选走：勾了才展开，没勾的只在清单里留一行
    system = _skills.build_system(
        _AGENT_COMMON_PROMPT, _AGENT_CANVAS_PROMPT, active_skills or []
    )
    canvas_ctx = _canvas_context(canvas_id)
    messages = [{"role": "system", "content": system}]
    turns = int(cfg.get("context_turns", 10))
    # 上游明确拒绝过的图（按会话记）：不整条消息丢，只把图摘掉留文字——
    # 一条「看看这张图」的提问被整条删掉，模型会以为用户什么都没说
    skip_images = skip_images or set()
    history = []
    media = []
    for item in raw_messages[-turns * 2:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "user"))
        if role not in ("user", "assistant"):
            role = "user"
        # 先按 uid 前缀粗筛一次，命中了才把这条消息的图整个摘掉，
        # 免得下面逐张判断时又去读盘压图
        uid = message_uid(item)
        if uid and any(slot.startswith(uid + "#") for slot in skip_images):
            item = _strip_images(item)
        # 前端发的字段是 content（兼容 text），两处都认
        text = str(item.get("content") or item.get("text") or "")[:20000]
        # 上一轮的工具轨迹：附在助手消息末尾，模型下一轮才知道自己做过什么
        if role == "assistant":
            text = text[:20000] + _results_note(item) + _trace_note(item)
        # 图片附件：只在启用视觉模型时带上，且只带用户消息里的
        vision_images = []
        files = []
        if use_vision and role == "user":
            for index, (url, name) in enumerate(_image_paths_of(item)):
                # 已经记进 _rejected_images 的跳过：用户让「别带图了」之后，
                # 同一张图不该每轮再去撞一次审核
                if image_slot(item, index) in skip_images:
                    continue
                vision_images.append(url)
                files.append(name)
                media.append({"slot": image_slot(item, index), "name": name, "dataUrl": url})
        text = _with_names(text, files, vision_images)
        text = _with_attachments(text, item)
        if not text and not vision_images:
            continue
        if vision_images:
            content = [{"type": "text", "text": text or "（请结合附图回答）"}]
            for url in vision_images:
                content.append({"type": "image_url", "image_url": {"url": url}})
            history.append({"role": role, "content": content})
        else:
            history.append({"role": role, "content": text})

    budget = int(cfg.get("context_tokens", 128)) * 1024
    # 给回复预留的额度：按输出上限的 1/4 估，至少 1K
    budget -= max(min(int(cfg.get("context_tokens", 128)) * 256, 16384), 1024)
    # 快照虽然不参与裁剪，但要占预算：不扣掉的话最后拼上去会顶破窗口
    used = _estimate_tokens(system) + _estimate_tokens(canvas_ctx)
    kept = []
    for item in reversed(history):
        content = item["content"]
        text = content if isinstance(content, str) else "".join(
            part.get("text", "") for part in content if part.get("type") == "text"
        )
        cost = _estimate_tokens(text)
        # 每张图按 DashScope 常见折算记 1200 token（粗估）
        if isinstance(content, list):
            cost += sum(1200 for part in content if part.get("type") == "image_url")
        if used + cost > budget:
            break
        used += cost
        kept.append(item)
    messages.extend(reversed(kept))
    _attach_snapshot(messages, canvas_ctx)
    # 预算裁剪是从最旧的消息往前砍的，所以真正发出去的一定是 media 的尾部；
    # 只报这一部分，调用方拿它反查「被拒的是哪几张图」才不会指错
    image_count = sum(
        1
        for message in messages
        if isinstance(message.get("content"), list)
        for part in message["content"]
        if part.get("type") == "image_url"
    )
    return messages, media[len(media) - image_count:]
