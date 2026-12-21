"""上下文装填：把前端消息列表转成上游格式，并按轮数 / token 预算裁剪。

两条不能动的规矩：
- system 必须逐字不变（前缀缓存全靠它），每轮都变的画布快照一律挂在最后一条提问上
- 工具轨迹附在助手消息末尾，模型下一轮才知道自己做过什么
"""

import json
import re
import urllib.request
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


# 摘要压缩：把装不下预算的老历史压成一条摘要，而不是直接丢弃。
# 和 DSH 的 compaction 同一思路（历史换成摘要 + 保留最近一段原文），
# 只是这里同步做、不落盘，够用且不引入额外状态
_SUMMARY_PROMPT = (
    "把下面这段较早的对话压缩成简报，供后续继续使用。要求：\n"
    "1. 用户明确交代过的**要求和偏好**（尤其「以后都……」「每次都……」这类长期规则）必须逐条保留，"
    "不要改写成模糊描述；\n"
    "2. 已经做出/确认的关键结论、用户否定过的做法，各用一句话记下；\n"
    "3. 出现过的文件名、节点名、工作流名可以列出，但不要罗列全部；\n"
    "4. 寒暄、重复确认、中间过程一律不写；\n"
    "5. 只输出简报正文，不超过 400 字。"
)


def _summary_block(summary):
    return (
        "## 较早对话的摘要（原文已因长度被压缩，以下是保留要点）\n"
        "用户接下来提到「之前说过的 / 一开始要求的 / 我刚才讲的」时，先在这份摘要里找答案。\n"
        + str(summary).strip()
    )


def _complete_once(cfg, prompt):
    """同步调一次上游做摘要。用标准库实现：_build_messages 是同步函数，
    在这里 await aiohttp 会把调用方整条链路改成异步，代价远大于收益"""
    base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    api_key = str(cfg.get("api_key") or "").strip()
    model = str(cfg.get("model") or "").strip()
    if not base_url or not model:
        return ""
    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "stream": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        base_url + "/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}" if api_key else "",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8", "replace"))
    choices = data.get("choices") or []
    if not choices:
        return ""
    content = (choices[0].get("message") or {}).get("content") or ""
    return str(content).strip()[:4000]


# 摘要缓存：key = 这一批被挤掉的消息的指纹。每轮都重新摘要既慢又费钱，
# 而且同一段历史每轮摘要出来还不一样，会让前缀缓存失效
_summary_cache = {}


def _summarize_dropped(dropped, cfg):
    """把被挤掉的历史压成摘要；失败就返回空串，调用方照常继续（不能因为摘要失败就不回答）"""
    if not dropped:
        return ""
    fingerprint = hash(
        "\n".join(
            str(item.get("content") or "")[:200] for item in dropped[-20:]
        )
        + f"|{len(dropped)}"
    )
    cached = _summary_cache.get(fingerprint)
    if cached:
        return cached
    # 摘要本身也调一次上游，所以要限制输入规模：太长的历史先粗剪
    lines = []
    used = 0
    for item in dropped:
        content = item.get("content")
        text = content if isinstance(content, str) else "".join(
            part.get("text", "") for part in content if part.get("type") == "text"
        )
        text = str(text or "").strip()
        if not text:
            # 纯图片消息也要留个痕，否则「用户发过一张图」这件事会消失
            text = "（发了图片）" if isinstance(content, list) else ""
        if not text:
            continue
        role = "用户" if item.get("role") == "user" else "助手"
        line = f"{role}：{text}"
        used += _estimate_tokens(line)
        if used > 6000:
            break
        lines.append(line)
    if not lines:
        return ""
    try:
        summary = _complete_once(cfg, _SUMMARY_PROMPT + "\n\n---\n" + "\n".join(lines))
    except Exception:
        return ""
    if summary:
        # 只留最近 8 份：这是纯粹的加速缓存，不该无限增长
        if len(_summary_cache) > 8:
            _summary_cache.clear()
        _summary_cache[fingerprint] = summary
    return summary


def _instructions_block(text):
    """长期指令拼进 system 的固定区块。

    为什么不放进历史：历史会被摘要压缩，摘要天然是有损的——「以后跑四视图都用我
    提示词库里的那条」这种约定一旦被压成一句模糊的话，后面就再也不生效了。
    挂在 system 里则每轮逐字重发，压缩永远碰不到它。
    """
    body = str(text or "").strip()
    if not body:
        return ""
    rules = [line.strip() for line in body.splitlines() if line.strip()]
    numbered = "\n".join(f"{i + 1}. {rule}" for i, rule in enumerate(rules))
    return (
        f"\n\n## 用户长期指令（当前版本，共 {len(rules)} 条）\n"
        "以下是用户明确交代过的规则，每次回答都要遵守；"
        "和本次对话里的临时指令冲突时，以用户最新的明确指令为准，"
        "但不要因为一轮对话就忘掉这些长期约定：\n"
        + numbered
        + "\n\n注意：**这一节就是长期指令的全部且最新的内容**。"
        "对话历史里你之前列举过、复述过的指令版本一律作废"
        "（用户随时会在设置里增删改），不要依据历史复述。"
        "用户问「我的长期指令是什么 / 有几条」时，只照这一节回答。"
    )


# 历史里凡是「复述长期指令」的助手消息，注入前一律抹掉正文。
# 原因：用户随时会在设置里增删改规则，而模型上一轮列举的旧版本还留在历史里；
# 两个版本同时出现在上下文里时，模型会相信自己说过的话（真实案例：用户删掉一条后，
# 模型仍然回答「你目前的长期指令有 2 条」，把已经删掉的规则复述了一遍）
_INSTRUCTION_ECHO = re.compile(
    r"长期指令|长期规则|你的指令|记住的规则|记住了以下|我会遵守以下",
)

_INSTRUCTION_ECHO_NOTE = "（这条回复是在复述当时的长期指令，内容已过期，此处省略）"


def _drop_instruction_echo(text):
    """助手消息如果主要是复述长期指令，正文换成一句占位说明。

    只处理助手消息：用户自己说「以后都……」不能丢，那是信息来源。
    判定看是否命中关键词且篇幅不长——长回复里顺带提一句「已按你的长期指令」不算复述，
    整段删掉反而丢信息。
    """
    body = str(text or "").strip()
    if not body:
        return body
    if not _INSTRUCTION_ECHO.search(body):
        return body
    # 判定「复述」而不是「顺带提一句」，看两点：
    #   1) 有编号清单 —— 在列条目，基本就是复述指令清单
    #   2) 通篇没有别的内容 —— 去掉跟指令相关的句子后几乎不剩东西
    # 只凭「出现关键词 + 短」会把「已按长期指令执行，图生成好了」也误杀
    numbered = len(re.findall(r"^\s*\d+[.、)]\s", body, re.MULTILINE))
    if numbered >= 2:
        return _INSTRUCTION_ECHO_NOTE
    # 复述的标志是「把规则内容本身写出来」：带上引导冒号、或者把规则原文抄了一遍。
    # 「已完成 / 已执行 / 已按…处理」这类是执行汇报，不构成复述，必须留着
    if re.search(r"(长期指令|长期规则|你的指令|记住的规则)[^\n]{0,12}[:：]", body):
        rest = [
            line
            for line in body.splitlines()
            if line.strip() and not _INSTRUCTION_ECHO.search(line)
        ]
        if len("".join(rest).strip()) < 20:
            return _INSTRUCTION_ECHO_NOTE
    return body


# 用户消息里交代长期规则时的特征：跨对话语气 + 在说「用什么跑」
_USER_RULE = re.compile(r"以后|今后|每次|一律|默认|都(?:用|走|使用)|统一")
_USER_RULE_OBJ = re.compile(r"工作流|提示词|比例|分辨率|时长|节点|命名|默认|都用|一律")


# 提问（而不是交代）：「默认就是 10 秒吧？」「都支持吗？」「分辨率是多少」这类句子
# 带「默认 / 都」但不是规则。规则的语气是祈使的（用 / 走 / 别 / 不要 / 以后都…）
_USER_QUESTION = re.compile(
    r"[？?]\s*$|吧[？?。！]?$|吗[？?。]?$|呢[？?]?$"
    r"|(?:多少|什么|哪些|哪个|怎么|如何|是否|能不能|可不可以)"
    r"[？?。：:]?\s*$"
)


def _rule_lines_of(body):
    """挑出像「交代规则」的行：以后 / 每次 / 一律 / 默认 + 具体对象，且不是提问"""
    hit = []
    for line in body.splitlines():
        rule_line = line.strip()
        if not rule_line:
            continue
        if not _USER_RULE.search(rule_line) or not _USER_RULE_OBJ.search(rule_line):
            continue
        if _USER_QUESTION.search(rule_line):
            continue
        hit.append(rule_line)
    return hit


def _drop_user_rule_statement(text):
    """给用户消息里的「以后都……」原话加一句时效提示，**原文一律保留**。

    这里以前是把规则句换掉、只留一句「请以 system 的长期指令为准」。这个写法
    有两个真实问题：

    1. **信息黑洞**：用户说完规则后如果忽略了确认卡，这条规则就没进 system，
       而原话又被换掉了——模型两手空空。2026-12-19 真实翻车：用户说「跑图的话
       用我工作流默认的分辨率就行」，嫌弹窗太宽点了忽略，之后又跑了两张 0.5 的图，
       因为历史里那句话已经被替换成一句指向空 system 的指路牌。
    2. **误伤提问**：「这条视频默认就是 10 秒吧？」也会命中规则词，被抹成指路牌。

    现在只追加一句说明，不改写原文：用户原话是事实，是否仍然有效交给模型配合
    system 判断即可。system 里真有更新过的版本时，模型能自己看出以哪句为准。
    """
    body = str(text or "").strip()
    if not body or not _USER_RULE.search(body):
        return body
    rules = _rule_lines_of(body)
    if not rules:
        return body
    note = (
        "（上面这句是长期规则的语气。它是否仍然生效，以 system 的「用户长期指令」为准；"
        "如果用户刚刚说过但那边没有，说明这条还没被确认记住——按用户这句话执行，"
        "不要因为 system 里没有就退回旧的默认做法）"
    )
    return f"{body}\n{note}"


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


def _canvas_context(canvas_id=None, detailed=True):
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
    # 精简模式（用户这话跟画布无关）：只给一句总数，不给名单也不给参数。
    # 完整快照有几百字，排在本轮提问旁边时模型会整轮复述画布、读漏真正的诉求
    #（真实案例：用户连说四遍「以后改图都用 qwen2.1」，agent 每轮只回「画布状态已同步」）
    if not detailed:
        edge_n = len(data.get("edges") or [])
        total_n = _count_of(data.get("totalNodes"))
        # 报总数而不是本次列出几个：精简模式下 nodes 可能只是视窗附近那一批，
        # 说「有 1 个节点」而实际有 1243 个，模型会当真
        count_text = str(total_n) if total_n > len(titles) else str(len(titles))
        return (
            f"画布上现在有 {count_text} 个节点"
            + (f"、{edge_n} 条连线" if edge_n else "")
            + "（这次没有展开细节）。需要节点名 / 工作流 / 参数时调用 inspect（targets 选 canvas）。"
        )
    shown = "、".join(f"「{title}」" for title in titles[:40])
    more = f" 等 {len(titles)} 个" if len(titles) > 40 else ""
    # 上报的只是视窗内那部分节点；画布上总数更多时要说清楚，
    # 否则模型会把「名单里没有」当成「画布上没有」
    total_nodes = _count_of(data.get("totalNodes"))
    partial = total_nodes > len(nodes)
    # 概况行：不管这次是不是只给了局部，都先告诉模型画布的规模。
    # 上千节点的画布如果不给这一句，模型会把「名单里没有」当成「画布上没有」；
    # 而视窗内恰好装下全部时（120 个以内），下面那句「只覆盖视窗附近」
    # 又不会出现，模型连总数都拿不到（2026-12-21 讨论后补上）
    if total_nodes > 0:
        lines = [f"画布概况：共 {total_nodes} 个节点、{len(data.get('edges') or [])} 条连线。"]
    else:
        lines = []
    lines.append(
        f"画布节点名单（{len(titles)} 个"
        + (f"，画布上一共 {total_nodes} 个，这里只列出当前视窗附近的" if partial else "")
        + f"）：{shown}{more}。"
        + (
            "**这份名单只覆盖视窗附近**：不在名单里的节点可能只是没滚到，"
            "不要断言「画布上没有它」。要处理视窗外的节点，让用户滚过去再说一次，"
            "或者用 tidy_canvas(scope=\"all\") 明确要求整理全画布。"
            if partial
            else "不在这份名单里的节点名不存在：用户点名的节点不在名单里时，"
                 "如实说画布上没有它，不要断言它存在，也不要 add_node 建同名节点。"
        )
    )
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
    # 上游状态表：告诉模型「这个节点的上游出图了没有」。
    # 画布规则是「上游在跑时提交下游，下游会等上游」，但上游**没开始跑**时
    # 提交下游，下游会当独立任务跑（拿空输入）。这是机制事实，不是意图判断——
    # 直接说给模型，它就能自己决定该先跑谁，不需要我们写规则去拦。
    upstream_of = {}
    for edge in data.get("edges") or []:
        upstream_of.setdefault(str(edge.get("target")), []).append(str(edge.get("source")))
    by_id = {str(n.get("id")): n for n in nodes}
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
        # 坐标：用户说「视频排成一排」「图放视频下面」时，模型得先知道
        # 现在谁在哪儿。以前只给清单不给坐标，它只能盲调 tidy_canvas，
        # 改完也说不出对不对（2026-12-21 实测，连着试了七八轮）
        pos = node.get("position") or {}
        size = node.get("size") or {}
        try:
            px = int(pos.get("x") or 0)
            py = int(pos.get("y") or 0)
        except (TypeError, ValueError):
            px = py = 0
        pos_str = f"，位置: ({px}, {py})"
        try:
            sw = int(size.get("w") or 0)
            sh = int(size.get("h") or 0)
        except (TypeError, ValueError):
            sw = sh = 0
        if sw or sh:
            pos_str += f"，尺寸: {sw}×{sh}"
        up_str = ""
        ups = upstream_of.get(str(node.get("id"))) or []
        if ups and node.get("type") == "workflow":
            marks = []
            for up_id in ups:
                up = by_id.get(up_id) or {}
                up_title = up.get("title") or up_id
                up_media = _count_of(up.get("mediaCount"))
                marks.append(f"「{up_title}」{'有产物' if up_media else '未运行'}")
            up_str = "，上游: " + "、".join(marks)
        lines.append(
            f"- 「{title}」（类型: {node.get('type', '?')}{detail}{media_str}{up_str}{pos_str}{param_str}）"
        )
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
            "这是整个素材库最近的产出，**不一定是你这一轮生成的，也不一定是用户发的**——"
            "里面可能混着更早的任务、别的画布、甚至别的会话留下的文件。"
            "用户说「刚才那张」时**优先用你这一轮 generate 返回的文件名**；"
            "只有你没有可用的返回、确实要翻旧文件时，才从这里挑，并且要用 inspect 核对后再用，"
            "不要一看到列表里有图就当作用户刚发的图。"
        )
    return "\n".join(lines)


# 用户这句话是不是在问画布：命中才注入完整快照。
# 「画布 / 节点 / 连线 / 素材 / 加到画布 / 摆上 / 删掉 / 重跑」这些词基本覆盖了
# 需要看画布的场景；普通闲聊、问记忆、问能力时不需要整份节点清单
_CANVAS_TOPIC = re.compile(
    r"画布|节点|连线|连上|连给|断开|上游|下游|素材|摆上|放到画布|加到画布|"
    r"重跑|跑一下|运行|第[一二三四五六七八九十\d]+张|这几个|那几[个张]",
)


def _needs_full_snapshot(text):
    return bool(_CANVAS_TOPIC.search(str(text or "")))


def _attach_snapshot(messages, canvas_ctx):
    """把画布快照挂到本轮提问的**后面**。

    为什么不进 system：system + 工具 schema 是每次请求的公共前缀，服务商的
    前缀缓存（KV cache）全靠它命中。快照每轮都在变，拼进 system 就等于从第一个
    token 起就分叉，整场对话的缓存全废。
    为什么不单独插一条 user：会和真正的提问连成两条 user，部分服务商不接受
    角色不交替。

    **顺序很重要**：用户的问题要排在快照前面。以前是「快照 + 提问」，
    几百字的节点清单顶在最前，模型整轮都在复述画布状态，
    把用户真正的要求读漏了（2026-12-19 真实案例：用户连说四遍
    「以后改图都用 qwen2.1 的工作流」，agent 每轮只回「画布状态已同步」）。
    """
    if not canvas_ctx:
        return
    block = (
        "\n\n---\n（附：画布快照，前端在你回答前刚上报。"
        "回答画布相关问题以此为准，不要凭上一轮记忆推断）\n" + canvas_ctx
    )
    last = messages[-1] if messages else None
    # 正常情况：最后一条就是本轮提问 —— 追问在正文之后追加
    if last and last.get("role") == "user":
        content = last.get("content")
        if isinstance(content, list):
            # 视觉消息：正文是 [{type:text}, {type:image_url}…]，接在第一段文本后面
            head = content[0] if content and content[0].get("type") == "text" else None
            if head:
                head["text"] = str(head.get("text") or "") + block
            else:
                content.insert(0, {"type": "text", "text": block.strip()})
        else:
            last["content"] = str(content or "") + block
        return
    # 本轮没有 user 消息（只有附件且没开视觉）：补一条，别让快照丢掉
    messages.append({"role": "user", "content": block.strip()})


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
    # 长期指令：用户交代的「以后都这样做」的规则。挂在 system 里、不参与任何裁剪——
    # 历史会被摘要压缩，摘要会失真，这类约定不能靠摘要记住
    instructions = str(cfg.get("instructions") or "").strip()
    if instructions:
        system = system + _instructions_block(instructions)
    # 这一轮用户是不是在问画布：相关才给完整快照，否则只报一句总数。
    # 判断依据是本轮最后一条 user 消息——历史里提过画布不代表这次也要看
    latest_ask = ""
    for candidate in reversed(raw_messages or []):
        if isinstance(candidate, dict) and str(candidate.get("role") or "user") == "user":
            latest_ask = str(candidate.get("content") or candidate.get("text") or "")
            break
    canvas_ctx = _canvas_context(canvas_id, detailed=_needs_full_snapshot(latest_ask))
    messages = [{"role": "system", "content": system}]
    # 不再按「最近 N 轮」截断：轮数是个拍脑袋的数（10 轮能把一条长期要求冲掉，
    # 100 轮又能一次撑爆窗口）。改成只按 token 预算装填，装不下才截断，
    # 真正该压缩的时机交给 _compact_history
    turns = int(cfg.get("context_turns", 10))
    # 上游明确拒绝过的图（按会话记）：不整条消息丢，只把图摘掉留文字——
    # 一条「看看这张图」的提问被整条删掉，模型会以为用户什么都没说
    skip_images = skip_images or set()
    history = []
    media = []
    for item in raw_messages:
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
            # 复述过的长期指令版本已经过期：抹掉正文，避免和 system 里的当前版本打架
            text = _drop_instruction_echo(text[:20000]) + _results_note(item) + _trace_note(item)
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
        # 用户交代过的长期规则原文会过期：换成指向 system 当前版本的说明。
        # **但本轮这句绝不能动**——用户说「记一下，以后跑图默认用 X」时，
        # 规则正文就在这句话里；把它替换掉，模型就只能回「规则正文被省略了」
        # （2026-12-19 真实翻车：agent 连续三轮说看不到规则内容，用户以为它坏了）
        if role == "user" and text != latest_ask:
            text = _drop_user_rule_statement(text)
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
    kept.reverse()
    # 被预算挤掉的那一段不是直接丢：交给模型压成一条摘要挂在历史最前面。
    # 纯截断的代价是「用户之前交代过什么」永久消失（真实案例：用户第 40 轮说
    # 「以后跑四视图都用我提示词库」，中间问了 11 次「你好」，回头那条要求就没了）
    dropped_count = len(history) - len(kept)
    if dropped_count > 0:
        summary = _summarize_dropped(history[:dropped_count], cfg)
        if summary:
            messages.append({"role": "system", "content": _summary_block(summary)})
    messages.extend(kept)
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
