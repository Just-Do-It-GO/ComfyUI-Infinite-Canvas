"""SSE 流式对话：工具循环、思考段拆分、生成进度、中断。"""

import asyncio
import json
import re
import time

import aiohttp
from aiohttp import web

from ...core import secret as _secret
from ...core.agent import skills as _skills
from ...core.agent import tools as _agent_tools
from ...core.agent.prompt import NUDGE_PROMPT as _NUDGE_PROMPT
from ...core.agent.prompt import RULE_NUDGE_PROMPT as _RULE_NUDGE_PROMPT
from ...core.comfy import _abort_prompt, _comfy_base
from ...core.settings import _load_settings
from .messages import _build_messages, _real_usage_payload, _usage_payload
from .pending import _await_tool_result, _pending_tools, _wait_tool_result
from .state import _DEFAULT_CANVAS, _current_canvas


# 一轮对话里 view_asset 最多看几张图：图片进上下文很贵，而且之后每轮都要重发。
# 视频抽帧一张宫格 = 一张图，0.5 秒精度看 10 秒视频要 2 张，所以上限不能太小。
_MAX_VIEWS_PER_ROUND = 10


def _cap_detail(value, depth=0):
    """给「点开看返回内容」用的瘦身版：列表最多 40 条、字符串最多 300 字。

    list_assets 一次能列几十个文件，原样塞进 SSE 帧会把流撑大，
    而用户点开只是想确认「它到底看见了什么」，不需要全量。
    """
    if depth > 8:
        return "…"
    if isinstance(value, dict):
        return {k: _cap_detail(v, depth + 1) for k, v in list(value.items())[:30]}
    if isinstance(value, list):
        return [_cap_detail(item, depth + 1) for item in value[:40]]
    if isinstance(value, str):
        return value[:300]
    return value


# 生成期间的心跳间隔：比反代的默认空闲超时（nginx 60s）留出足够余量
_KEEPALIVE_SECONDS = 15


async def _keepalive(resp, stop):
    """生成期间定期写一个 SSE 注释帧，防止反向代理把长时间无数据的连接掐断。

    注释帧（`:` 开头）不是 `data:`，前端的解析循环会直接跳过，不会影响消息内容。
    """
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=_KEEPALIVE_SECONDS)
            return
        except asyncio.TimeoutError:
            pass
        try:
            await resp.write(b": keepalive\n\n")
        except Exception:
            # 连接已经断了，没必要继续写
            return


def _client_gone(request):
    """客户端是不是已经走了（刷新 / 关页面 / 关掉对话面板）。

    客户端断开后 aiohttp 会把 request.transport 置成 None（BaseProtocol.connection_lost），
    而心跳每 15 秒写一次，断开后立刻就能探到，所以这个判断在工具跑完之后是准的。
    取不到 transport 属性时按「没断」处理：宁可多跑一轮，也别在正常请求上误判成断开。
    """
    return getattr(request, "transport", "unknown") is None


def _write_signature(name, args):
    """写类工具的去重签名：工具名 + 归一化参数。

    参数里的键顺序无关，值统一转字符串，保证模型重发时能算出同一个签名。
    只用于「这次对话里已经成功过」的判重，不参与任何业务判断。
    """
    if not isinstance(args, dict):
        return ""
    items = []
    for key in sorted(args):
        value = args[key]
        if isinstance(value, (dict, list)):
            try:
                value = json.dumps(value, ensure_ascii=False, sort_keys=True)
            except Exception:
                value = str(value)
        items.append(f"{key}={value}")
    return name + "|" + "&".join(items)


def _instruction_key(args):
    """长期指令的判重键：只比内容，容忍模型换个说法。

    模型常把一条规则拆两次发（「不需要再询问」/「中间不要再询问，直接出图」），
    参数签名认不出这种情况，结果弹两张确认卡、用户只确认一张，
    长期指令里留一条半成品。这里按「去掉标点后的前缀 / 字面重合」判同一件事。
    """
    if not isinstance(args, dict):
        return ""
    text = str(args.get("instruction") or "")
    return "".join(ch for ch in text if ch not in " \t\n，。,.!！?？、;；:：\"'「」『』")


def _same_instruction(a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) >= 8 and long.startswith(short):
        return True
    if len(short) < 12:
        return False
    return sum(1 for ch in long if ch in set(short)) / len(long) >= 0.85


# ---------------------------------------------------------------- 用户拒绝过的长期指令
# 用户点「忽略」= 他这次不想记，不是「没看见」。再拿同一件事问第二遍是骚扰：
# 2026-12-20 真实案例，用户一句「分辨率不用这么低，跑图就用工作流默认的」说了三遍，
# 模型每轮都发起 remember_instruction，用户每轮都点忽略，对话被三张一样的卡打断。
# 记在这里之后，同一个会话里同一件事不再发起，模型直接按「这次的要求」处理。
_REFUSED_INSTRUCTIONS = {}
_REFUSED_LIMIT = 256


def _refused_of(session_id):
    return _REFUSED_INSTRUCTIONS.get(session_id) or []


def _remember_refused(session_id, text):
    """记下一条被用户忽略的规则（按会话）"""
    key = _instruction_key({"instruction": text})
    if not session_id or not key:
        return
    rows = list(_refused_of(session_id))
    if any(_same_instruction(row, key) for row in rows):
        return
    rows.append(key)
    if len(_REFUSED_INSTRUCTIONS) >= _REFUSED_LIMIT and session_id not in _REFUSED_INSTRUCTIONS:
        for old in list(_REFUSED_INSTRUCTIONS)[: len(_REFUSED_INSTRUCTIONS) - _REFUSED_LIMIT + 1]:
            _REFUSED_INSTRUCTIONS.pop(old, None)
    _REFUSED_INSTRUCTIONS[session_id] = rows[-20:]


def _user_restates_rule(raw_messages):
    """用户这一轮是不是在**主动**交代一条规则，而不是在纠正某次操作。

    用来决定「之前拒绝过的规则要不要再拦一次」：
      · 「分辨率不用这么低，跑图就用默认的」——纠正这次的做法，不拦不行（会反复弹）
      · 「以后跑四视图默认用 Qwen2.1」——明确在立规矩，该让他记上

    判据看两点：带「记住 / 记一下」这类记忆动词，或者带「以后 / 今后 / 每次 / 一律」
    这类跨会话时间词。只说「不用这么低」不算。
    """
    last = next(
        (m for m in reversed(raw_messages or [])
         if isinstance(m, dict) and m.get("role") == "user"),
        None,
    )
    if not last:
        return False
    ask = str(last.get("content") or last.get("text") or "").strip()
    if not ask:
        return False
    if _RULE_ASK_RE.search(ask):
        return True
    return bool(_RULE_BODY_RE.search(ask))


def _forget_refused(session_id, text):
    """用户这次点了「记住」：把之前的拒绝记录清掉，别让旧决定继续拦着"""
    key = _instruction_key({"instruction": text})
    if not session_id or not key:
        return
    rows = [row for row in _refused_of(session_id) if not _same_instruction(row, key)]
    if rows:
        _REFUSED_INSTRUCTIONS[session_id] = rows
    else:
        _REFUSED_INSTRUCTIONS.pop(session_id, None)


def _is_refused(session_id, text):
    """这件事用户已经忽略过了"""
    key = _instruction_key({"instruction": text})
    if not key:
        return False
    return any(_same_instruction(row, key) for row in _refused_of(session_id))


def _pick_skills(raw):
    """本轮展开的技能：用户在输入框里用 / 勾上的那几个。

    去重、最多 8 个（再多 system 会明显变长）。id 拼错或技能已被删掉的
    静默跳过——不能因为勾了个失效的技能让整条消息发不出去。

    没勾就是空列表，这是合法状态：技能清单照样发给模型，它按需用 load_skill 读。
    """
    picked = []
    seen = set()
    if not isinstance(raw, list):
        return picked
    for item in raw[:8]:
        sid = str(item or "").strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        skill = _skills.get_skill(sid)
        if skill:
            picked.append(skill)
    return picked


# 上游不支持 stream_options 的（400 报 unknown field）记在这里，之后不再带这个参数。
# 键是 base_url，一个进程里试一次就够
_NO_STREAM_USAGE = set()

# 上游不认 enable_thinking 的（DeepSeek 官方 API、部分自建端点）记在这里：
# 键是 (base_url, model)，命中后这个模型就不再带思考参数，直接走模型默认
_NO_ENABLE_THINKING = set()

# 内容审核明确拒绝过的图：会话 id -> {"uid#序号"}。
#
# 阿里云（DashScope）的 data_inspection_failed 是「整次请求被拒」，不是工具错误：
# 只要历史里还带着那张图，之后**每句提问都会失败**，用户说什么都发不出去
# （实测就是这么卡住的：一张舞者图让整条对话彻底不能用）。
# 记住后按会话摘掉这几张图，不再每轮撞一次审核；用户在界面点「重试带图」会清掉。
_REJECTED_IMAGES = {}
_REJECTED_LIMIT = 256

# 上游「内容审核拒绝」的识别特征：错误码 + 关键词，两个都认是防各家实现不一样
_INSPECTION_MARKS = ("data_inspection_failed", "inappropriate content", "data inspection")

# 摘掉被拦图片后推给前端的一句话：说清「发生了什么 + 后面还能正常聊」就够了，
# 原因和补救办法在界面上另说，不塞进提示条（太长会占掉半屏）
_SKIP_NOTICE = "图片被内容审核拦下了，本轮改为不带图继续"


def _nested_set(body, path, value):
    """参数名支持点号嵌套：reasoning.effort -> {"reasoning": {"effort": …}}"""
    keys = [key for key in str(path or "").split(".") if key]
    if not keys:
        return
    node = body
    for key in keys[:-1]:
        child = node.get(key)
        if not isinstance(child, dict):
            child = {}
            node[key] = child
        node = child
    node[keys[-1]] = value


def _coerce_value(raw):
    """可选值按字面量转类型：true/false -> bool，纯数字 -> int/float，其它原样发字符串"""
    text = str(raw or "").strip()
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _apply_sampling(body, cfg):
    """采样参数 / 输出上限：用户填了才发，留空就完全用服务商默认"""
    for key in ("temperature", "top_p"):
        value = cfg.get(key)
        if isinstance(value, (int, float)):
            body[key] = value
    top_k = cfg.get("top_k")
    if isinstance(top_k, int) and top_k > 0:
        body["top_k"] = top_k
    max_tokens = cfg.get("max_tokens")
    if isinstance(max_tokens, int) and max_tokens > 0:
        body["max_tokens"] = max_tokens


# 部分上游把思考内容混在 content 里，用 <think>…</think> 包裹（llama.cpp、部分 qwen 部署）
_THINK_OPEN = "<think>"
_THINK_CLOSE = "</think>"
def _split_think(reasoning, content, buf):
    """把混在 content 里的 <think> 段拆出来，返回 (reasoning, content)。

    buf 是调用方传进来的「本次请求」的缓冲，不能放模块级：
    两个对话同时流式时，跨 chunk 的半截思考段会串到对方的回复里。
    思考段未闭合时先留在 buf，等后续 chunk 补上闭合标签。"""
    if _THINK_OPEN not in content and not buf["on"]:
        return reasoning, content
    if buf["on"]:
        # 接续上一轮未闭合的思考段
        content = buf["text"] + content
        buf["text"] = ""
        buf["on"] = False
    parts = []
    rest = content
    while _THINK_OPEN in rest:
        head, rest = rest.split(_THINK_OPEN, 1)
        if _THINK_CLOSE in rest:
            inner, rest = rest.split(_THINK_CLOSE, 1)
            parts.append(inner)
        else:
            # 闭合标签还没到：整段暂存，等下一个 chunk
            buf["on"] = True
            buf["text"] = _THINK_OPEN + rest
            parts.append(head)
            rest = ""
            break
        parts.append(head)
    thinking = "".join(p for p in parts if p)
    return ((reasoning + thinking) if reasoning else thinking), rest


# 用户消息里有这些词，说明这一轮是要「执行」，不是闲聊
_ACTION_RE = re.compile(
    r"跑|执行|生成|出图|出视频|新建|建一个|建个|挂载|挂到|连线|连上|设置|改成|"
    r"删除|反推|工作流|运行|重跑|再跑|再来一张|继续"
)

# 工具轮数用完后补的收尾轮：不挂 tools，只让模型把已有结果讲完。
# 没有这一轮的话，循环走完就直接 write_eof，用户看到画布被改了、对话却说半句就断了，
# 也分不清是「做完了」还是「卡住了」
_ROUNDS_DONE_PROMPT = (
    "（系统提醒）本次的工具调用轮数已经用完，不能再调用任何工具了。"
    "请直接用文字汇报：已经做完了什么、哪些还没做、没做的部分建议下一步怎么做。"
    "不要假装自己又调用了工具。"
)

def _is_inspection_error(status, body):
    """上游是不是因为「内容审核」拒绝了这次请求。

    DashScope 返回 400 + {"code":"data_inspection_failed", …}；
    其它服务商（Azure 等）用 403 + inappropriate content 之类的说法。
    认不出来就返回 False，交给原来的通用错误分支，别把普通报错误当审核问题。
    """
    if status not in (400, 403):
        return False
    low = str(body or "").lower()
    return any(mark in low for mark in _INSPECTION_MARKS)


def _suspect_media(media, body):
    """被拒的是哪张图：上游说了序号就按序号，没说就全部算可疑。

    media 是这次请求真正发出去的图，按发送顺序（见 _build_messages）。
    「Input image [0] …」里的 0 是整次请求里第几张图，不是某条消息里的第几张。
    """
    text = str(body or "")
    match = re.search(r"image\s*\[\s*(\d+)\s*\]", text, re.I)
    if match:
        index = int(match.group(1))
        return media[index : index + 1] if 0 <= index < len(media) else list(media)
    return list(media)


def _rejected_of(session_id):
    """这个会话里已经确认被审核拒过的图片槽位"""
    return _REJECTED_IMAGES.get(session_id, set())


def _remember_rejected(session_id, entries):
    """记住被拒的图，之后的请求默认不再带它们"""
    if not session_id or not entries:
        return
    slots = _rejected_of(session_id) | {entry["slot"] for entry in entries if entry.get("slot")}
    if len(_REJECTED_IMAGES) >= _REJECTED_LIMIT and session_id not in _REJECTED_IMAGES:
        # 进程常驻：按插入顺序丢最旧的一组，别只增不减
        for key in list(_REJECTED_IMAGES)[: len(_REJECTED_IMAGES) - _REJECTED_LIMIT + 1]:
            _REJECTED_IMAGES.pop(key, None)
    _REJECTED_IMAGES[session_id] = slots


def _forget_rejected(session_id):
    """用户点了「重试带图」：清掉记录，下一轮照常带图（可能依然被拒，那就再记一次）"""
    _REJECTED_IMAGES.pop(session_id, None)


def _inspection_message():
    """给用户看的错误：只说「发生了什么 + 下一步」，一行能读完。

    只在「连不带图的重发也被拒」时用（图已经一张不剩还拒，说明是文字触发的审核）。
    普通的图片审核不再报错，而是自动摘掉图片继续并推一条 notice。

    不写「不是插件出错」这类解释：用户此刻要的是怎么办，不是归责；
    真要看细节，后端日志里有上游原话。
    """
    return "内容审核拦下了这次请求，换个说法或换个连接再试"


def _reply_needs_nudge(reply, raw_messages):
    """这一轮是不是「等于没答」，而用户明显在等一个结果"""
    plain = re.sub(r"[\s，。！？、,.!?~～…:：]", "", reply or "")
    if len(plain) > 6:
        return False
    last = next(
        (m for m in reversed(raw_messages) if isinstance(m, dict) and m.get("role") == "user"),
        None,
    )
    if not last:
        return False
    # 只发了附件（图 / 视频）本身就是「拿这个跑」的指令
    if last.get("images"):
        return True
    text = str(last.get("content") or last.get("text") or "")
    # 提问也算在等一个结果：只回「你好」同样等于没答
    return bool(_ACTION_RE.search(text)) or "?" in text or "？" in text


# 用户这句话是不是在交代一条长期规则（「以后 / 每次 / 一律」+ 做什么）。
# 注意「再」是时间顺序（先问再跑），不是「以后都」，不能当触发词
_RULE_ASK_RE = re.compile(r"以后|今后|每次|一律|记忆|记住|记一下|记成|记下来")
# 用户只是让「记一下」但没说记什么：要从上下文里找
_BARE_REMEMBER_RE = re.compile(r"^(?:记一下|记成长期记忆|记成记忆|记下来|记住|记忆)[。！!.~～\s]*$")
# 上一条用户消息本身就是一条规则（「以后 / 每次 / 一律 …」）
_RULE_BODY_RE = re.compile(r"以后|今后|每次|一律|都要|必须")
# 模型回的内容是不是在复述画布状态
_CANVAS_ECHO_RE = re.compile(
    r"画布(状态|上现在|现状|上有)|核对[了下].*画布|节点\s*[（(]?\d+|\d+\s*个节点|连线\s*\d+\s*条|已同步"
)


def _rule_from_context(raw_messages):
    """用户只说「记一下」时，回看他最近几条消息，把那条规则原文捞出来。

    2026-12-19 真实案例：用户先说「以后你改图之前明确一下我要改的是什么图」，
    接着说「记成长期记忆」，agent 两条都没处理——它既没把前者认成规则，
    也没在后者时回头去找内容。这一步由代码代劳，不再指望模型自己想起来。
    """
    users = [
        m for m in raw_messages
        if isinstance(m, dict) and m.get("role") == "user"
    ]
    if len(users) < 2:
        return ""
    # 最后一条是「记一下」本身，往前找最近那条像规则的
    for item in reversed(users[:-1][-4:]):
        text = str(item.get("content") or item.get("text") or "").strip()
        if not text or _BARE_REMEMBER_RE.match(text):
            continue
        if _RULE_BODY_RE.search(text):
            return text[:500]
    return ""


def _rule_ask_needs_remember(reply_text, raw_messages, session_id=""):
    """用户这轮在交代 / 要求记录长期规则，模型却没调 remember_instruction。

    比「答非所问」更强：只要用户的话是规则、或者用户明说「记一下」，
    而这一轮根本没有 remember_instruction，就算没做到——
    不管模型回的是画布状态、还是复述已有的规则，都不算完成任务。

    但用户已经点过「忽略」的不算没做到：他这次不想记，再催一遍还是同一张卡。
    """
    last = next(
        (m for m in reversed(raw_messages) if isinstance(m, dict) and m.get("role") == "user"),
        None,
    )
    if not last:
        return False
    ask = str(last.get("content") or last.get("text") or "").strip()
    if not ask:
        return False
    # 用户明说「记一下」：一定要记（内容从上下文里取）。明确要求记录的那句话
    # 即使之前忽略过也别放弃——他这次是在主动要求，再拒绝是另一回事
    if _BARE_REMEMBER_RE.match(ask):
        return True
    # 用户这轮就在交代规则：也要记。但这件事他之前点过忽略，就不再发起
    if _RULE_BODY_RE.search(ask) and len(ask) > 6:
        if _is_refused(session_id, ask):
            return False
        return True
    return False


def _answer_misses_the_ask(reply_text, raw_messages):
    """用户让记规则，模型却整段复述画布 —— 明显答非所问。

    2026-12-18 真实案例：用户连说四遍「以后改图都用 qwen2.1 的工作流」，
    agent 每轮都只回「画布状态已同步：5 个节点、2 条连线」，一条指令都没记。
    这种回复又长又「像在回答」，普通的「只回寒暄」检查拦不住，需要单独判一次。
    """
    body = str(reply_text or "")
    if len(body) < 20:
        return False
    last = next(
        (m for m in reversed(raw_messages) if isinstance(m, dict) and m.get("role") == "user"),
        None,
    )
    if not last:
        return False
    ask = str(last.get("content") or last.get("text") or "")
    if not _RULE_ASK_RE.search(ask):
        return False
    # 回复里如果真提到「记住 / 长期指令 / 已记录」，说明至少回应了，不算跑偏
    if re.search(r"记住|长期指令|已记录|已记下|remember_instruction", body):
        return False
    return bool(_CANVAS_ECHO_RE.search(body))


async def stop_agent_task(request):
    """中断这张画布上正在跑的生成任务。

    「停止对话」和任务卡上的「中断」都打这个接口：
    1. 先置 cancel，让工具循环里的 _wait_outputs 立刻退出（不用等 ComfyUI 更新队列状态）
    2. 再按 prompt_id 去 ComfyUI 队列删 / 打断，真正把显卡上的任务停掉
    """
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    canvas = str(payload.get("canvas") or _DEFAULT_CANVAS)[:120]
    turn = _agent_tools.turn_for(canvas)
    prompt_id = str((turn or {}).get("prompt_id") or "")
    if turn is not None:
        # 先无条件置 cancel：这一轮可能正卡在别处（等模型回话、等用户回答提问面板），
        # 那些地方没有 prompt_id，但它们同样需要知道「用户已经喊停了」。
        # 以前只在有 prompt_id 时才置，于是模型思考 / 提问面板等待期间点停止完全不起作用，
        # 主循环继续跑、回合迟迟不释放，用户下一条消息就撞上「已经有一条对话在运行」
        #（2026-12-21 真实反馈：中断后连撞两次才恢复）
        turn["cancel"].set()
    if not prompt_id:
        # 没有正在跑的 ComfyUI 任务：cancel 已经置了，这一轮会自己收尾
        return web.json_response({"action": "cancel-only"})
    origin = _comfy_base(request)
    try:
        async with aiohttp.ClientSession() as session:
            action = await _abort_prompt(session, origin, prompt_id)
    except aiohttp.ClientError as exc:
        # ComfyUI 连不上也要让后端停止等待，至少对话能立刻结束
        return web.json_response({"action": "cancel-only", "note": str(exc)})
    return web.json_response({"action": action, "prompt_id": prompt_id})


async def agent_chat(request):
    """SSE 流式工具循环：模型可调用画布工具，读类后端直接执行，写类经前端确认后执行。

    循环结构：调上游 → 有 tool_calls 就执行（读类立即 / 写类等前端）→ 结果塞回
    messages → 再调上游，直到模型不再调工具或达到轮数上限。
    """
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"error": "请求体不是对象"}, status=400)
    # 前端按会话记住 provider / model，随每条消息一起发上来；
    # 没带（旧前端 / 新会话）就退回设置里的默认连接和默认模型
    agent = _load_settings().get("agent", {})
    providers = agent.get("providers") or []
    default = agent.get("default") or {}
    provider = next(
        (item for item in providers if item.get("id") == str(payload.get("provider") or "")),
        None,
    )
    if provider is None:
        provider = next(
            (item for item in providers if item.get("id") == default.get("provider")),
            providers[0] if providers else {},
        )
    cfg = dict(provider)
    # 清掉用户从聊天里复制时可能带上的反引号 / 引号 / 空白
    base_url = str(cfg.get("base_url") or "").strip().strip("`\"'").rstrip("/")
    api_key = _secret.decrypt_secret(str(cfg.get("api_key") or "")).strip()
    model = str(payload.get("model") or "").strip().strip("`\"'")
    if not model and cfg.get("id") == default.get("provider"):
        model = str(default.get("model") or "").strip()
    if not model:
        models = cfg.get("models") or []
        model = str(models[0] if models else "").strip()
    # 盘上是密文，发给上游前解密；老配置里的明文由 decrypt_secret 原样返回。
    # 有密文却解不出明文 = secret.key 丢了，直接说清楚，别让上游返回 401 让人去猜
    if str(cfg.get("api_key") or "").strip() and not api_key:
        return web.json_response(
            {"error": "API Key 解不开（secret.key 丢了或被替换过），请在「模型配置」里重新填一次"},
            status=400,
        )
    if not base_url or not api_key or not model:
        return web.json_response(
            {"error": "AI 助手尚未配置完整（连接地址 / API Key / 模型），请先打开「模型配置」补上"},
            status=400,
        )
    raw_messages = payload.get("messages")
    if not isinstance(raw_messages, list) or not raw_messages:
        return web.json_response({"error": "缺少 messages"}, status=400)
    # 摘要压缩要自己再调一次上游：把解析好的连接信息回填进 cfg，
    # 让 _build_messages 里的 _complete_once 不必再解一遍密文
    cfg["base_url"] = base_url
    cfg["api_key"] = api_key
    cfg["model"] = model
    # 长期指令随请求带下来（用户可能刚在设置里改过，不必等下一次重启）
    cfg["instructions"] = str(_load_settings().get("agent_instructions") or "")
    # 当前画布 id：快照、挂起的工具都按它隔离，多标签页 / 多画布互不干扰
    canvas_id = str(payload.get("canvas") or _DEFAULT_CANVAS)[:120]
    # 让 inspect / generate 这些工具读到同一张画布的快照
    _current_canvas.set(canvas_id)
    # 技能是知识包：勾上的几个这一轮展开正文，没勾的只出现在清单里。
    # 勾错了 / 技能被删了都只是少一份知识，不该让整条对话发不出去
    active = _pick_skills(payload.get("skills"))
    # load_skill 不传 skill 时靠它兜底；顺便重置「本次已读」
    _skills.begin_turn([item["id"] for item in active])

    def sse(obj):
        # 必须是 bytes：aiohttp 的 StreamResponse.write() 只收 bytes / bytearray / memoryview，
        # 传 str 会抛 AssertionError，异常被外层吞掉后流直接结束，前端一帧都收不到
        return (f"data: {json.dumps(obj, ensure_ascii=False)}" + "\n\n").encode("utf-8")

    # 会话 id：被审核拒过的图按它会话记，换会话不受影响
    session_id = str(payload.get("session") or "")[:120]
    # 用户点了「重试带图」：清掉这个会话里「别再带」的记录
    if payload.get("retry_images"):
        _forget_rejected(session_id)
    # 前端把落盘的那份「被拒图片」一起带上：后端进程重启过的话内存记录是空的，
    # 两边取并集才能保证同一张图不会又把整条对话卡死
    denied = payload.get("images_denied")
    if isinstance(denied, list) and denied:
        _remember_rejected(
            session_id,
            [{"slot": str(item)[:120]} for item in denied[:100] if isinstance(item, str)],
        )
    # 附件不再只看 images 字段：新消息里图片是 files 里的引用（会话文件不存 base64）
    use_vision = bool(cfg.get("vision")) and any(
        isinstance(item, dict) and (item.get("images") or item.get("files"))
        for item in raw_messages
    )
    skipped = _rejected_of(session_id)

    def build():
        # 每次重建都要重新读一遍被拒记录：重试前刚刚记过一批
        return _build_messages(
            raw_messages,
            cfg,
            use_vision,
            canvas_id,
            active,
            skip_images=_rejected_of(session_id),
        )

    # prepare 之前的任何异常都直接以 JSON 错误返回，避免前端拿到空流
    try:
        messages, media = build()
    except Exception as exc:
        import traceback

        traceback.print_exc()
        return web.json_response({"error": f"组装请求失败: {exc}"}, status=500)
    # 会话里之前被拒过的图这次都被摘掉了：结果里带一句，界面上「重试带图」才有意义
    restored = bool(skipped) and not media

    async def drop_images_and_retry(detail):
        """带图请求被内容审核拒了：记住那几张图，把消息里带图的重建一遍。

        返回 True 表示「已重建，重发一次」；False 表示这个请求到此为止——
        要么图已经摘光（再重发也只是同样的失败），要么这是第二次撞审核。
        两种情况都已写好错误帧，调用方只管收尾。
        """
        nonlocal messages, media, inspection_retries
        if not media or inspection_retries >= 1:
            # 图一张不剩还拒：是文字触发的审核，重发没有意义
            await resp.write(sse({"error": _inspection_message()}))
            return False
        suspects = _suspect_media(media, detail)
        inspection_retries += 1
        _remember_rejected(session_id, suspects)
        print(
            "[Infinite-Canvas] 上游内容审核拒绝了带图请求，"
            f"改为不带图重发：{str(detail)[:160]}",
            flush=True,
        )
        # imagesDenied 让前端也记进会话：后端进程重启后内存记录会丢，会话这份能补回来
        await resp.write(
            sse(
                {
                    "imagesDenied": [entry["slot"] for entry in suspects if entry.get("slot")],
                    "notice": _SKIP_NOTICE,
                }
            )
        )
        messages, media = build()
        return True

    # 同一张画布只允许一个回合：两个标签页同时对话时，后开始的会覆盖前一个的
    # prompt_id，用户点「中断」可能停错任务、或者停不掉。这里在 prepare 之前
    # 就抢回合，抢不到直接 409（此时还没发 SSE 头，前端能正常读到 JSON 错误）
    turn = _agent_tools.begin_turn(canvas_id)
    if turn is None:
        return web.json_response(
            {
                "error": "这张画布上已经有一条对话在运行，等它结束或点「停止」后再发"
            },
            status=409,
        )
    try:
        resp = web.StreamResponse(
            headers={
                "Content-Type": "text/event-stream; charset=utf-8",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            }
        )
        await resp.prepare(request)
    except Exception:
        # 客户端在握手阶段就断了：别把回合留成「永远在跑」
        _agent_tools.end_turn(turn)
        raise

    # 本次请求专用的思考缓冲（不能共享，否则并发对话会串内容）
    think_buf = {"on": False, "text": ""}
    # 本次请求因审核摘图重发的次数：只给一次机会，别和上游来回拉锯
    inspection_retries = 0
    # 本次请求自己注册的等待键：断连时只清这些，
    # 不能 clear() 全局——另一个标签页可能正等着它自己的确认卡
    mine = set()
    timeout = aiohttp.ClientTimeout(sock_connect=15, sock_read=180)
    # 思考模式是模型级开关：只有这个模型被标记过才发 enable_thinking，
    # 没标记 = 一个参数都不带，完全走上游模型自己的默认行为
    thinking_on = model in (cfg.get("thinking_models") or [])
    thinking_path = ""
    # 工具集恒为全量：技能只是知识包，不决定这一轮能用什么
    specs = _agent_tools.tool_specs()
    # 本次对话里已经成功执行过的写操作签名 → 结果。
    # 超时重试会让模型把同一个操作再发一遍（它只看到「前端超时」，不知道其实做成了），
    # 这里按「工具 + 参数」去重，避免画布上真被改两次
    write_done = {}
    # 本次对话已记下的长期指令原文：用于「同一件事换个说法」的判重
    instruction_done = {}
    # 本轮是否已经提交过长期指令确认：同一轮只问一次
    instruction_asked = False
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            rounds = max(1, min(int(cfg.get("tool_rounds") or _agent_tools.MAX_TOOL_ROUNDS), 50))
            # view_asset 每轮对话最多看 10 张：图片进上下文很贵，而且之后每轮都要重发。
            # 视频抽帧一张宫格就是一张图，一次 0.5 秒精度看 10 秒视频要 2 张，
            # 所以上限比「只看图」时宽一些，否则精度一上来就没额度做别的事了
            viewed_total = 0
            # 被审核拒过的图片文件名：view_asset 再被叫去看它，直接说看不了，
            # 别把同一张图又塞回上下文、让整轮请求再撞一次审核
            blocked_names = {entry["name"] for entry in media if entry.get("name")}
            # 是否已经用过「只回寒暄」的兜底重试
            nudged = False
            # 本轮已经推给用户看过的文本：show_asset 再贴同一份就跳过，
            # 否则同一段 txt 会出现「工作流名」和「素材」两张一模一样的卡
            shown_texts = set()
            # 多留一轮收尾：rounds 轮工具用完后，再要一次「不挂 tools」的回答，
            # 让模型把进展讲完再结束。不加这一轮的话，循环走完直接 write_eof，
            # 界面上就是画布被改了、对话却说半句就断了
            for _round in range(rounds + 1):
                # 客户端断开（刷新 / 关页面）后没人收结果了：别再调模型、别再跑新工具。
                # 已经提交给 ComfyUI 的任务不受影响——等待在工具内部（_wait_outputs），
                # 产物由前端回来时轮询 /prompts/{id} 取回来。不加这道判断的话，工具
                # 跑完还会接着调模型（模型若又发 tool_calls 就是连着好几轮），
                # token 白烧，画布还可能在你不知情的情况下被继续改
                if _client_gone(request):
                    print("[Infinite-Canvas] 客户端已断开，提前结束本轮", flush=True)
                    break
                # 用户点了「停止」：立刻收手。工具等待已经能被打断，
                # 但如果这里不检查，循环会接着调下一轮模型——
                # 回合也就迟迟不结束，用户下一条消息会撞上「已经有一条对话在运行」
                if turn["cancel"].is_set():
                    print("[Infinite-Canvas] 用户已停止，结束本轮", flush=True)
                    break
                final_round = _round >= rounds
                if final_round:
                    # 先给用户一句明话：不然模型只说「还有没做完的」，用户会以为它偷懒，
                    # 不知道是配置里的工具轮数到了顶（模型配置 → 高级配置 → 工具轮数）
                    await resp.write(
                        sse(
                            {
                                "delta": f"（本次已用完 {rounds} 轮工具调用上限，以下是当前进展）\n\n"
                            }
                        )
                    )
                    messages.append({"role": "user", "content": _ROUNDS_DONE_PROMPT})
                body = {"model": model, "messages": messages, "stream": True}
                if specs and not final_round:
                    body["tools"] = specs
                    body["tool_choice"] = "auto"
                # 采样参数 / 输出上限：填了才发，留空就是服务商默认
                _apply_sampling(body, cfg)
                # 上下文用量只报上游实测值，不推估算：估的数看着像真的，反而误导。
                # estimate 仍然算，但只用来把「系统 / 工具 / 消息」的拆分按比例
                # 缩放到上游给的真实总数上（上游只回总数，不给拆分）
                estimate = _usage_payload(messages, cfg, [] if final_round else specs)
                # 让上游在流末尾多给一帧 usage（真实 prompt_tokens）
                if base_url not in _NO_STREAM_USAGE:
                    body["stream_options"] = {"include_usage": True}
                # 思考参数：连接里自定义的参数名 + 可选值，输入框上方随时可切。
                # 选到 default 表示不发这个参数，完全走上游模型自己的默认。
                thinking_path = ""
                if thinking_on and (base_url, model) not in _NO_ENABLE_THINKING:
                    values = cfg.get("thinking_values") or []
                    level = str(payload.get("thinking") or "").strip()
                    if values and level not in values:
                        level = str(cfg.get("thinking_default") or "") or values[0]
                    if level and level != "default":
                        thinking_path = str(cfg.get("thinking_param") or "enable_thinking")
                        _nested_set(body, thinking_path, _coerce_value(level))
                        # DashScope 兼容模式的开关型参数还要 incremental_output 才会流式吐思考
                        if thinking_path == "enable_thinking":
                            body["incremental_output"] = True
                think_buf["on"] = False
                think_buf["text"] = ""

                tool_calls = []
                # 本轮模型说的正文：回填历史时要带上，否则下一轮模型不知道
                # 自己刚说过什么，会把同一句话换个说法再讲一遍（表现为回答重复）
                round_text = []
                finish_reason = None
                real_usage = None
                async with session.post(
                    f"{base_url}/chat/completions",
                    json=body,
                    headers={"Authorization": f"Bearer {api_key}"},
                ) as upstream:
                    if upstream.status == 400:
                        detail = (await upstream.text())[:300]
                        low = detail.lower()
                        # 有的服务不认 stream_options / enable_thinking：判断准了就把那个
                        # 参数摘掉重来这一轮，别让整场对话因为一个可选字段直接失败
                        if "stream_options" in body and (
                            "stream_options" in low or "unknown" in low or "unrecognized" in low
                        ):
                            _NO_STREAM_USAGE.add(base_url)
                            continue
                        if thinking_path and (
                            thinking_path.lower() in low
                            or thinking_path.split(".")[-1].lower() in low
                            or "unknown" in low
                            or "unrecognized" in low
                        ):
                            _NO_ENABLE_THINKING.add((base_url, model))
                            continue
                        # 内容审核拒绝：这是整次请求级的失败，工具层拦不住。
                        # 把被拒的图记进会话，并立刻用「不带图」的版本重发一次——
                        # 否则用户说什么都会被同一张图卡住（见 _REJECTED_IMAGES）
                        if _is_inspection_error(upstream.status, detail):
                            # 返回 None = 已推过错误帧，这一轮到此为止；
                            # 否则用不带图的消息重建后再发一次
                            if await drop_images_and_retry(detail):
                                continue
                            await resp.write_eof()
                            return resp
                        await resp.write(sse({"error": f"上游服务返回 400: {detail}"}))
                        await resp.write_eof()
                        return resp
                    if upstream.status != 200:
                        err_body = (await upstream.text())[:300]
                        # 有的服务审核不过时回 403 / 422：同样按「被拒图片」处理，
                        # 别让整条对话停在一个永远过不去的请求上
                        if _is_inspection_error(upstream.status, err_body):
                            if await drop_images_and_retry(err_body):
                                continue
                            await resp.write_eof()
                            return resp
                        # 正常对话不打日志（一次问答能刷好几行），只在出错时留一条线索
                        print(
                            f"[Infinite-Canvas] 上游返回 {upstream.status}: {err_body[:200]}",
                            flush=True,
                        )
                        await resp.write(sse({"error": f"上游服务返回 {upstream.status}: {err_body}"}))
                        await resp.write_eof()
                        return resp
                    async for line in upstream.content:
                        # 用户点了「停止」就立刻放手：模型的流可能还要几十秒才说完，
                        # 不在这里检查的话，中断要等这一轮说完才生效，
                        # 回合一直挂在 RUNNING 里，用户下一条消息直接撞 409
                        if turn["cancel"].is_set():
                            print("[Infinite-Canvas] 用户已停止，中断模型输出", flush=True)
                            break
                        text = line.decode("utf-8", "replace").strip()
                        if not text.startswith("data:"):
                            continue
                        data = text[len("data:"):].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except Exception:
                            continue
                        # 流末尾那一帧通常只有 usage、没有 choices
                        if isinstance(chunk.get("usage"), dict):
                            real_usage = chunk["usage"]
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        if choices[0].get("finish_reason"):
                            finish_reason = choices[0]["finish_reason"]
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
                        content = delta.get("content") or ""
                        if content:
                            reasoning, content = _split_think(reasoning, content, think_buf)
                            if reasoning:
                                await resp.write(sse({"reasoning": reasoning}))
                            if content:
                                round_text.append(content)
                                await resp.write(sse({"delta": content}))
                        # 累积工具调用分片：流式下 arguments 也是分片给的
                        for tc in delta.get("tool_calls") or []:
                            idx = tc.get("index", 0)
                            while len(tool_calls) <= idx:
                                tool_calls.append({"id": "", "name": "", "arguments": ""})
                            slot = tool_calls[idx]
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] = fn["name"]
                            if fn.get("arguments"):
                                slot["arguments"] += fn["arguments"]

                # 上游给了真实 usage：这是唯一会推给前端的用量帧（每轮结束一次）
                if real_usage:
                    merged = _real_usage_payload(estimate, real_usage)
                    if merged:
                        await resp.write(sse({"usage": merged}))

                # 用户已经喊停：不管收到什么，都别再执行工具、别再调下一轮。
                # 流被中途打断时 tool_calls 可能只收到半截，拿去执行只会出错
                if turn["cancel"].is_set():
                    print("[Infinite-Canvas] 用户已停止，跳过工具执行", flush=True)
                    break
                # 模型不再调工具：回答完毕，结束循环
                if finish_reason != "tool_calls" or not tool_calls:
                    reply_text = "".join(round_text).strip()
                    # 这个会话的图片正被「审核挡过」的记录摘掉：告诉前端，
                    # 结果旁才能出一个「重试带图」（用户确认换了图 / 换了模型时用）
                    if restored:
                        # 只报条目不报 base64：前端要的是「有几张被挡了」
                        await resp.write(
                            sse(
                                {
                                    "imagesSkipped": len(_rejected_of(session_id)),
                                    "notice": "这个会话里被审核挡下的图这次没有发出去，文字提问照常",
                                }
                            )
                        )
                        break
                    # 收尾轮本来就没挂工具，再 nudge 让它「直接调工具」只会更糟
                    if final_round:
                        break
                    # 只回了寒暄就收尾时，把原话塞回历史提醒它重来一次，
                    # 否则用户明明让它跑工作流，界面上只留下一句「你好」
                    # 该记规则却没记：这一轮就算回了别的也不算完成，优先纠正它
                    need_rule = specs and _rule_ask_needs_remember(reply_text, raw_messages, session_id)
                    if not nudged and specs and (
                        need_rule
                        or _reply_needs_nudge(reply_text, raw_messages)
                        or _answer_misses_the_ask(reply_text, raw_messages)
                    ):
                        nudged = True
                        messages.append({"role": "assistant", "content": reply_text})
                        if need_rule:
                            # 用户只说「记一下」时，把从上下文里捞出来的规则原文
                            # 一起交给模型，它就不必再猜、也没理由反问了
                            picked = _rule_from_context(raw_messages)
                            body = _RULE_NUDGE_PROMPT
                            if picked:
                                body += f"\n要记的规则原文：「{picked}」"
                            messages.append({"role": "user", "content": body})
                        else:
                            messages.append({"role": "user", "content": _NUDGE_PROMPT})
                        continue
                    break

                # 收尾轮不执行任何工具：上游偶尔无视「这次没挂 tools」仍然回 tool_calls，
                # 这里直接结束，避免轮数已经用完还在改画布
                if final_round:
                    break

                # 把模型的 tool_calls 消息塞回历史，再逐个执行拿结果。
                # content 要带上本轮说过的正文：置空的话下一轮模型不知道自己
                # 已经说过「已提交」，会把同一句换个说法再答一遍
                messages.append(
                    {
                        "role": "assistant",
                        "content": "".join(round_text) or None,
                        "tool_calls": [
                            {
                                "id": tc["id"] or f"call_{_round}_{i}",
                                "type": "function",
                                "function": {"name": tc["name"], "arguments": tc["arguments"] or "{}"},
                            }
                            for i, tc in enumerate(tool_calls)
                        ],
                    }
                )
                round_views = []
                # 读类工具之间没有依赖：一次任务常常同时要看画布 / 工作流 / 字段 / 素材，
                # 串行执行只是平白排队。这里先并发跑完，下面循环直接取结果。
                # 参数完全相同的调用只跑一次，结果分给所有相同 call_id——
                # 模型经常在同一轮里把同一个 inspect 发两遍。
                read_groups = {}
                for i, tc in enumerate(tool_calls):
                    read_name = str(tc["name"] or "").strip()
                    if not _agent_tools.is_parallel_read_tool(read_name):
                        continue
                    try:
                        read_args = json.loads(tc["arguments"] or "{}")
                    except Exception:
                        read_args = {}
                    if not isinstance(read_args, dict):
                        read_args = {}
                    key = (read_name, json.dumps(read_args, sort_keys=True, ensure_ascii=False))
                    group = read_groups.setdefault(
                        key, {"name": read_name, "args": read_args, "ids": []}
                    )
                    group["ids"].append(tc["id"] or f"call_{_round}_{i}")

                read_results = {}
                if read_groups:
                    groups = list(read_groups.values())
                    # 执行前先把「正在查看…」推给前端：读类工具虽然秒回，但一次请求
                    # 常常并发好几项，界面上要能实时看到它此刻在看什么
                    for group in groups:
                        for call_id in group["ids"]:
                            await resp.write(
                                sse(
                                    {
                                        "tool_start": {
                                            "id": call_id,
                                            "name": group["name"],
                                            "args": group["args"],
                                        }
                                    }
                                )
                            )
                    settled = await asyncio.gather(
                        *[
                            asyncio.to_thread(
                                _agent_tools.exec_read_tool, group["name"], group["args"]
                            )
                            for group in groups
                        ],
                        return_exceptions=True,
                    )
                    for group, outcome in zip(groups, settled):
                        value = (
                            (False, {"error": str(outcome)})
                            if isinstance(outcome, Exception)
                            else outcome
                        )
                        for call_id in group["ids"]:
                            read_results[call_id] = value

                for i, tc in enumerate(tool_calls):
                    call_id = tc["id"] or f"call_{_round}_{i}"
                    # 模型偶尔会在工具名里带空格 / 换行，不 strip 会落到「未知工具」
                    name = str(tc["name"] or "").strip()
                    try:
                        args = json.loads(tc["arguments"] or "{}")
                    except Exception:
                        args = {}
                    if not isinstance(args, dict):
                        args = {}

                    if _agent_tools.is_show_tool(name):
                        # 展示类：素材本来就在磁盘上，不跑工作流，直接推给前端显示
                        await resp.write(
                            sse({"tool_start": {"id": call_id, "name": name, "args": args}})
                        )
                        ok, payload = _agent_tools.exec_show_asset(args)
                        show_detail = ""
                        if ok:
                            # 同一段文本本轮已经显示过（generate 的文本产物也是这个内容）：
                            # 只推新内容；全是重复就不推卡，免得出现两张一样的卡
                            texts = [t for t in payload["texts"] if t not in shown_texts]
                            images = payload["images"]
                            show_detail = f"{len(images)} 张图 / {len(texts)} 段文本"
                            if images or texts:
                                await resp.write(
                                    sse(
                                        {
                                            "result": {
                                                "title": payload.get("title") or "素材",
                                                "images": images,
                                                "texts": texts,
                                            }
                                        }
                                    )
                                )
                                shown_texts.update(texts)
                            result = {
                                "ok": True,
                                "shown": len(images),
                                "texts": len(texts),
                                "missing": payload.get("missing") or [],
                                "note": (
                                    "文件已经直接显示在对话里了，不用再贴路径"
                                    if images or texts
                                    else "这段内容本轮已经显示过了，不要再贴一遍"
                                ),
                            }
                        else:
                            error_text = str(payload.get("error") or "找不到素材")
                            await resp.write(
                                sse(
                                    {
                                        "tool_fail": {
                                            "id": call_id,
                                            "name": name,
                                            "error": error_text,
                                        }
                                    }
                                )
                            )
                            result = {"error": error_text}
                        # 过程流里这条「展示素材」收尾：工具没有 tool_done 的话
                        # 前端会一直转圈，用户以为还没看完
                        await resp.write(
                            sse(
                                {
                                    "tool_done": {
                                        "id": call_id,
                                        "name": name,
                                        "ok": ok,
                                        "error": "" if ok else str(payload.get("error") or "找不到素材"),
                                        "detail": show_detail,
                                    }
                                }
                            )
                        )
                    elif _agent_tools.is_generate_tool(name):
                        # 生成类：后端直接跑工作流，产物推给前端显示在对话里。
                        # 不给确认卡——用户说「画一张」就是要看到结果，多一步点击反而打断
                        await resp.write(
                            sse({"tool_start": {"id": call_id, "name": name, "args": args}})
                        )
                        # 生成期间一个字节都不发，反代（nginx 默认 proxy_read_timeout 60s）
                        # 会把连接掐掉，前端只看到「连接中断」。定期写一个 SSE 注释帧续命
                        stop_ping = asyncio.Event()
                        pinger = asyncio.create_task(_keepalive(resp, stop_ping))
                        started_at = time.monotonic()

                        # 进度帧：ComfyUI 的 /ws 采样进度 + 队列位置，前端按它画进度条。
                        # 生成可能跑几分钟，只有「正在跑」没有百分比，用户会以为卡死
                        async def push_progress(info):
                            frame = {"id": call_id, **(info or {})}
                            # 任务 id：一提交就带回来（exec_generate 把它登记在 turn 上）。
                            # 前端收到就落进过程条目并立刻存盘——用户这时刷新 / 断网，
                            # 下次打开会话还能拿它回 /prompts/{id} 把产物捞回来
                            turn_state = turn or {}
                            prompt_id = str(turn_state.get("prompt_id") or "")
                            if prompt_id:
                                frame["promptId"] = prompt_id
                                # 明细只带第一帧：几 KB 的参数表，每次进度都带一遍
                                # 纯属浪费。断线补产物时前端就靠这一份把「明细」补回来
                                detail = turn_state.get("prompt_detail")
                                if detail and not turn_state.get("prompt_detail_sent"):
                                    frame["detail"] = detail
                                    turn_state["prompt_detail_sent"] = True
                            try:
                                await resp.write(sse({"progress": frame}))
                            except Exception:
                                # 连接断了：exec_generate 那边的 /history 轮询会照常收尾
                                pass

                        try:
                            ok, payload = await _agent_tools.exec_generate(
                                args, request, turn=turn, on_progress=push_progress
                            )
                        finally:
                            stop_ping.set()
                            pinger.cancel()
                            await asyncio.gather(pinger, return_exceptions=True)
                        elapsed = time.monotonic() - started_at
                        gen_error = ""
                        if ok:
                            await resp.write(
                                sse(
                                    {
                                        "result": {
                                            "workflow": payload["workflow"],
                                            "images": payload["images"],
                                            "texts": payload["texts"],
                                            # 实际提交的参数明细：前端落盘后用户可点开核对
                                            **(
                                                {"detail": payload["detail"]}
                                                if payload.get("detail")
                                                else {}
                                            ),
                                        }
                                    }
                                )
                            )
                            # 文本产物已经作为卡片显示了，记下来供 show_asset 去重
                            shown_texts.update(t for t in payload["texts"] if t)
                            # 回给模型的只是摘要：文件引用对模型没用，白占 token
                            result = {
                                "ok": True,
                                "workflow": payload["workflow"],
                                "images": len(payload["images"]),
                                "texts": len(payload["texts"]),
                                "note": "产物已经直接显示在对话里了，不用再贴路径或链接",
                            }
                            ignored = payload.get("ignored") or []
                            if ignored:
                                # 提示词库里的 JSON 结构常带着 wh_ratio 这类不是工作流字段的键，
                                # 静默忽略会让模型以为设置成功了，这里明确告诉它没生效
                                result["ignored"] = ignored
                                result["note"] += (
                                    f"；这些参数不是该工作流的字段、没有应用：{'、'.join(ignored)}"
                                    "（要改比例 / 尺寸，先用 inspect 查真实字段名和可选值）"
                                )
                        else:
                            error_text = str(payload.get("error") or "生成失败")
                            gen_error = error_text
                            await resp.write(
                                sse(
                                    {
                                        "tool_fail": {
                                            "id": call_id,
                                            "name": name,
                                            "error": error_text,
                                            # 用户主动中断：前端显示「已中断」，不标红
                                            "cancelled": bool(payload.get("cancelled")),
                                            **(
                                                {"detail": payload["detail"]}
                                                if payload.get("detail")
                                                else {}
                                            ),
                                        }
                                    }
                                )
                            )
                            result = {"error": error_text}
                        # 过程流收尾：成功 / 失败 / 中断都要落一条，否则那行一直转圈
                        await resp.write(
                            sse(
                                {
                                    "tool_done": {
                                        "id": call_id,
                                        "name": name,
                                        "ok": ok,
                                        "error": gen_error,
                                        "detail": (
                                            f"{payload['workflow']} · {len(payload['images'])} 张图"
                                            f" · {elapsed:.1f}s"
                                            if ok
                                            else ""
                                        ),
                                        "cancelled": bool(payload.get("cancelled")),
                                        # 任务 id：前端存进工具轨迹，刷新页面后靠它
                                        # 回 /prompts/{id} 把产物补回来
                                        "promptId": payload.get("prompt_id") or "",
                                    }
                                }
                            )
                        )
                    elif _agent_tools.is_view_tool(name):
                        # 看图类：工具结果只能放文本，所以这里只回摘要，
                        # 缩略图在下一轮之前补成一条 user 消息（见本轮末尾的 round_views）
                        await resp.write(
                            sse({"tool_start": {"id": call_id, "name": name, "args": args}})
                        )
                        if not cfg.get("vision"):
                            ok, payload = False, {
                                "error": "当前连接没有开启视觉，看不到图片 / 视频内容。"
                                "请在连接设置里勾选「支持图片输入」，或换一个能看图的模型。"
                            }
                        elif viewed_total >= _MAX_VIEWS_PER_ROUND:
                            ok, payload = False, {
                                "error": f"本轮已经看过 {_MAX_VIEWS_PER_ROUND} 份素材，"
                                "先基于已经看到的内容回答"
                            }
                        elif str(args.get("filename") or "") in blocked_names:
                            ok, payload = False, {
                                "error": "这张图之前被服务商的内容审核拒绝过，看不了。"
                                "别再用它；需要它做什么就直接用用户给的文字说明，"
                                "并告诉用户换一张图才能看到内容。"
                            }
                        else:
                            # 解码 / 缩放是纯 CPU 活，扔线程里跑，别卡住 SSE 和别的请求
                            ok, payload = await asyncio.to_thread(
                                _agent_tools.exec_view_asset, args
                            )
                        detail = ""
                        if ok and payload.get("text") is not None:
                            # 文本素材（比如反推的产物 txt）没有图可发，
                            # 直接把内容塞进工具结果给模型，别让它反复试
                            detail = f"{payload['filename']}（文本）"
                            result = {
                                "ok": True,
                                "filename": payload["filename"],
                                "text": payload["text"],
                                "note": "这是文本素材的完整内容，直接用",
                            }
                        elif ok:
                            # 一次调用可能返回多张图（视频抽帧拆成几片宫格）：
                            # 额度按实际张数扣，否则连续几次视频就把上下文撑爆
                            sheets = payload.get("sheets") or [payload]
                            room = _MAX_VIEWS_PER_ROUND - viewed_total
                            if len(sheets) > room:
                                sheets = sheets[:max(0, room)]
                            if not sheets:
                                ok = False
                                result = {
                                    "error": f"本轮已经看过 {_MAX_VIEWS_PER_ROUND} 张图，额度用完了，"
                                    "先基于已经看到的内容回答"
                                }
                            else:
                                # 记进本轮的聚合消息，post_tool 的消息格式是
                                # [{filename, width, height, dataUrl}]
                                for sheet in sheets:
                                    round_views.append(
                                        {
                                            "filename": payload["filename"],
                                            "dataUrl": sheet["dataUrl"],
                                            "width": sheet["width"],
                                            "height": sheet["height"],
                                            "caption": sheet.get("caption") or "",
                                        }
                                    )
                                    viewed_total += 1
                                detail = (
                                    f"{payload['filename']}"
                                    f"（{len(sheets)} 张宫格，共 {viewed_total} 张图）"
                                    if len(sheets) > 1
                                    else f"{payload['filename']}"
                                         f"（{sheets[0]['width']}×{sheets[0]['height']}）"
                                )
                            video = payload.get("video")
                            if ok and video:
                                # 视频抽帧：把「这是哪几秒的帧」讲给模型，
                                # 让它知道信息是离散采样的，别把间隔当成连续时间
                                times = video.get("frameTimes") or []
                                stamps = "、".join(f"{t:g}s" for t in times)
                                total_sheets = video.get("sheets") or 1
                                detail = (
                                    f"{payload['filename']}（视频，抽帧 {len(times)} 张：{stamps}）"
                                )
                                result = {
                                    "ok": True,
                                    "filename": payload["filename"],
                                    "size": detail,
                                    "duration": video.get("duration"),
                                    "frameTimes": times,
                                    "sheets": total_sheets,
                                    "note": (
                                        f"这是这个视频按时间顺序采样的宫格图（每格左上角标了时间点），"
                                        f"一共 {total_sheets} 张，会作为下一条消息按顺序发给你。"
                                        "能看到内容和镜头运动的大致走向，"
                                        "但采样是离散的，帧与帧之间的细节看不到，也没有声音。"
                                        + (
                                            f"\n{payload['note']}（上面对应的宫格是这次重新抽的）"
                                            if payload.get("note")
                                            else ""
                                        )
                                    ),
                                }
                            elif ok:
                                result = {
                                    "ok": True,
                                    "filename": payload["filename"],
                                    "size": detail,
                                    "note": "图片内容会作为下一条消息发给你，看到什么直接说就行",
                                }
                        else:
                            result = {"error": str(payload.get("error") or "读取失败")}
                        await resp.write(
                            sse(
                                {
                                    "tool_done": {
                                        "id": call_id,
                                        "name": name,
                                        "ok": ok,
                                        "error": "" if ok else result["error"],
                                        "detail": detail,
                                    }
                                }
                            )
                        )
                    elif _agent_tools.is_write_tool(name):
                        # 幂等：同一个工具 + 同一份参数这次对话里已经执行成功过，就别再做了一遍。
                        # 起因是超时重试——前端执行慢于 120 秒（或结果在超时之后才回来）时，
                        # 模型看到「等待前端执行超时」会换一个 call_id 重发同一个操作，
                        # 于是画布上真的建出两个节点 / 连着断两次同样的线（2026-12-18 实测）
                        sig = _write_signature(name, args)
                        done_before = write_done.get(sig) if sig else None
                        # 长期指令额外按「内容是否同一件事」判重：模型常把一条规则
                        # 拆两次发，参数签名认不出，会弹两张确认卡
                        if done_before is None and name == "remember_instruction":
                            key = _instruction_key(args)
                            prev = instruction_done.get("text")
                            if prev is not None and _same_instruction(_instruction_key({"instruction": prev}), key):
                                done_before = {
                                    "message": f"「{prev}」已经记过了，没有重复添加"
                                }
                            # 兜底：不看上一次有没有成功。同一轮里已经发过一次 remember_instruction，
                            # 再来一次就不再弹卡——用户已经确认过（或明确忽略过）了，
                            # 再弹一张一模一样的卡只会让人以为要连着点两次
                            # （真实翻车：两张卡内容完全相同，用户不知道要点几下）
                            elif instruction_asked:
                                done_before = {
                                    "message": "这一轮已经提交过长期指令了，不重复弹确认。"
                                    "如果用户想要的是另一条规则，等这轮结束再说一次。"
                                }
                            # 这件事用户在这个会话里已经点过忽略：不再弹第二遍。
                            # 弹窗只在用户明确要求「记住」时该出现；他连着说三次
                            # 「分辨率不用这么低」只是在提要求，不是要立规矩。
                            # 但用户这一轮要是又在**明确立规矩**（「以后跑四视图…」），
                            # 说明他改主意了——这条要放行，否则永远记不上
                            #（2026-12-21 真实反馈：拒绝了之后再说一遍，模型一直回
                            #  「你之前选择过不记录」，用户没法翻案）
                            elif (
                                _is_refused(session_id, str(args.get("instruction") or ""))
                                and not _user_restates_rule(raw_messages)
                            ):
                                done_before = {
                                    "message": (
                                        "这条规则用户之前已经选择不记了，不要再发起确认，也不要再问他"
                                        "「要不要记成长期规则」。直接按他这次说的要求做完当前任务就行。"
                                    ),
                                    "refused": True,
                                }
                        if done_before is not None:
                            result = done_before
                            await resp.write(
                                sse(
                                    {
                                        "tool_start": {
                                            "id": call_id,
                                            "name": name,
                                            "args": args,
                                        }
                                    }
                                )
                            )
                            await resp.write(
                                sse(
                                    {
                                        "tool_done": {
                                            "id": call_id,
                                            "name": name,
                                            "ok": True,
                                            "detail": f"{result.get('message') or ''}"
                                            "（这次操作之前已经成功执行过，未重复执行）",
                                            "deduped": True,
                                        }
                                    }
                                )
                            )
                        else:
                            command_id = f"{call_id}_{name}"
                            # 内部等待按「画布 + 命令」建键：两个标签页可能拿到相同的
                            # call_id，只按命令 id 存会互相抢结果
                            pending_key = f"{canvas_id}::{command_id}"
                            # 先把等待注册好再推给前端：前端执行很快，若先推后注册，
                            # 回传的结果会因为找不到 future 被丢掉
                            # 提问等的是人读题、思考、可能还要回画布确认，比点一下确认慢得多
                            _wait_tool_result(
                                pending_key,
                                timeout=300 if name == "ask_user" else 120,
                            )
                            mine.add(pending_key)
                            if name == "remember_instruction":
                                instruction_asked = True
                            # 过程流里先占一条「正在…」：等用户点确认的这段时间
                            # 界面上要能看到它在等什么，而不是一片空白
                            await resp.write(
                                sse({"tool_start": {"id": call_id, "name": name, "args": args}})
                            )
                            await resp.write(
                                sse(
                                    {
                                        "tool_call": {
                                            "id": call_id,
                                            "command_id": command_id,
                                            "name": name,
                                            "args": args,
                                            # 低风险操作前端直接执行，不弹确认卡
                                            "auto": _agent_tools.is_auto_tool(name),
                                        }
                                    }
                                )
                            )
                            result = await _await_tool_result(
                                pending_key,
                                timeout=300 if name == "ask_user" else 120,
                                # 用户点「停止」时立刻放行，别让回合卡在等待里
                                cancel=turn["cancel"],
                            )
                            # 执行成功就记下签名，供后面的重复调用直接复用
                            info_done = result if isinstance(result, dict) else {}
                            if sig and not (info_done.get("error") or info_done.get("dismissed")):
                                write_done[sig] = info_done
                            # 长期指令不论成功 / 失败 / 被忽略都记下原文：
                            # 用户已经做过决定，同一轮不该再问第二遍
                            if name == "remember_instruction":
                                instruction_done["text"] = str(args.get("instruction") or "")
                                # 点「忽略」= 明确不要这条规则：按会话记住，
                                # 之后相同的事不再发起弹窗，也不再追问「要记吗」
                                instruction_text = str(args.get("instruction") or "")
                                if info_done.get("dismissed"):
                                    _remember_refused(session_id, instruction_text)
                                elif not (info_done.get("error") or info_done.get("refused")):
                                    # 用户这次点了「记住」，之前拒绝过的同一条就此作废
                                    _forget_refused(session_id, instruction_text)
                            # 前端执行完（或被忽略 / 超时）回传结果：过程流原地收尾
                            info = result if isinstance(result, dict) else {}
                            write_ok = not (info.get("error") or info.get("dismissed"))
                            await resp.write(
                                sse(
                                    {
                                        "tool_done": {
                                            "id": call_id,
                                            "name": name,
                                            "ok": write_ok,
                                            "error": ""
                                            if write_ok
                                            else str(info.get("message") or info.get("error") or "执行失败"),
                                            "detail": str(info.get("message") or ""),
                                            # 用户点了「忽略」：前端显示「已跳过」，不标红
                                            "cancelled": bool(info.get("dismissed")),
                                        }
                                    }
                                )
                            )
                    else:
                        cached = read_results.get(call_id)
                        if cached is None:
                            ok, result = _agent_tools.exec_read_tool(name, args)
                        else:
                            ok, result = cached
                        # 失败原因也推给前端：只在模型那边留一份的话，界面上只剩「失败」两个字，
                        # 用户分不清是版本不一致、权限问题还是真没找到
                        #
                        # detail 是给用户看的结果原文（前端点开轨迹时展开）：
                        # 之前只回给模型，界面上「查看工作流字段」这类标签点开什么都没有。
                        # 用 JSON 串传、并截断，避免 list_assets 这种一次几十条把流撑大
                        detail = ""
                        if ok:
                            try:
                                detail = json.dumps(_cap_detail(result), ensure_ascii=False)
                            except Exception:
                                detail = ""
                            if len(detail) > 4000:
                                detail = detail[:4000] + "…"
                        await resp.write(
                            sse(
                                {
                                    "tool_done": {
                                        "id": call_id,
                                        "name": name,
                                        "ok": ok,
                                        "error": "" if ok else str((result or {}).get("error") or ""),
                                        "detail": detail,
                                    }
                                }
                            )
                        )
                        if not isinstance(result, dict):
                            result = {"result": result}

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "content": json.dumps(result, ensure_ascii=False)[:8000],
                        }
                    )

                # 本轮看过的图集中补一条 user 消息：必须等所有 tool 消息都写完再插，
                # 否则 tool 消息之间夹了 user 消息，部分上游会校验失败
                if round_views:
                    content = [
                        {"type": "text", "text": "以下是刚才用 view_asset 看到的素材内容："}
                    ]
                    for view in round_views:
                        # caption 是视频拆片时的「第 1/2 片 · 0.0s–5.5s」：
                        # 多张图同时进来，不写清楚顺序模型很容易把后一片当前一片
                        caption = view.get("caption") or ""
                        label = f"{view['filename']}（{view['width']}×{view['height']}）"
                        if caption:
                            label = f"{view['filename']} · {caption}"
                        content.append({"type": "text", "text": label})
                        content.append(
                            {"type": "image_url", "image_url": {"url": view["dataUrl"]}}
                        )
                    messages.append({"role": "user", "content": content})
    except asyncio.CancelledError:
        # 前端断开（关闭面板 / 点了停止）：只清本次请求挂起的等待
        for key in mine:
            future = _pending_tools.pop(key, None)
            if future is not None and not future.done():
                future.cancel()
    except Exception as exc:
        # 打到 ComfyUI 控制台日志，方便排查；同时写进 SSE 让前端能看到
        import traceback

        traceback.print_exc()
        try:
            await resp.write(sse({"error": f"请求 AI 服务失败: {exc}"}))
        except Exception:
            pass
    finally:
        _agent_tools.end_turn(turn)
    try:
        await resp.write_eof()
    except Exception:
        # 客户端已经断开：EOF 写不出去是正常现象，别让它变成一条 500 刷日志
        pass
    return resp
