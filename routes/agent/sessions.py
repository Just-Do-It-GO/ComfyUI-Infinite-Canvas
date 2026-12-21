"""会话接口：列表 / 新建 / 读取 / 保存（带版本合并）/ 删除。"""

import json
import re

from aiohttp import web

from ...core.agent.sessions import (
    _backup_session,
    _delete_session,
    _ensure_session,
    _list_sessions,
    _load_session,
    _merge_messages,
    _new_session,
    _revision_of,
    _save_session,
    _server_only,
)


# 落盘时会保留下来的消息字段名 / 产物字段名。
#
# 白名单式清洗的代价是「新字段静默丢失」：往消息里加了一个字段，这里没同步，
# 刷新后那个功能就消失了，界面上看不出任何异常（detail 就这么丢过一次）。
# 前端 useAgent.js 里有对应的 MESSAGE_FIELDS / RESULT_FIELDS，
# scripts/test_agent.py 会比对两边——**加字段时这几处要一起改**。
MESSAGE_FIELDS = (
    "role",
    "codeOpen",
    "text",
    "images",
    "files",
    "results",
    "trace",
    "model",
    # 这一轮展开了哪几个技能（输入框里勾的）：气泡上要能回看
    "skills",
    "ts",
    "uid",
    "error",
)

RESULT_FIELDS = ("label", "workflow", "refs", "texts", "detail", "textOpen")


def _warn_dropped_fields(item, where, known=None):
    """前端带了、后端白名单不认识的字段：打一条日志，别静默丢掉。

    只提示、不改行为——真要保留什么字段，改对应那几处白名单。
    每个字段只提示一次，避免每次保存都刷屏。
    """
    if not isinstance(item, dict):
        return
    allowed = set(known if known is not None else MESSAGE_FIELDS)
    dropped = {str(key) for key in item if key not in allowed}
    fresh = dropped - _warned_fields
    if not fresh:
        return
    _warned_fields.update(fresh)
    print(
        f"[Infinite-Canvas] 会话{where}里有后端不落盘的字段：{'、'.join(sorted(fresh))}"
        "（要保存就在 routes/agent/sessions.py 的白名单里补上）"
    )


# 已经提示过「字段被丢弃」的名字：同一进程内只提醒一次
_warned_fields = set()


def _clean_results(results):
    """生成产物只存引用（filename / subfolder / type）。

    url 和 thumbUrl 由前端按 refs 拼：存完整地址的话，换端口、换机器、走反代之后
    历史对话里的图就全 404 了。
    """
    cleaned = []
    for res in (results or [])[:10]:
        if not isinstance(res, dict):
            continue
        # 产物层同样防丢字段：detail 当初就是在这一层被丢掉的
        _warn_dropped_fields(res, "产物", known=RESULT_FIELDS)
        refs = []
        for ref in (res.get("refs") or [])[:24]:
            if not isinstance(ref, dict) or not ref.get("filename"):
                continue
            refs.append(
                {
                    "name": str(ref.get("name") or ref["filename"])[:200],
                    "filename": str(ref["filename"])[:400],
                    "subfolder": str(ref.get("subfolder") or "")[:400],
                    "type": str(ref.get("type") or "output")[:20],
                    "kind": str(ref.get("kind") or "image")[:16],
                }
            )
        texts = [str(text)[:20000] for text in (res.get("texts") or [])[:8] if isinstance(text, str)]
        if not refs and not texts:
            continue
        entry = {
            "label": str(res.get("label") or res.get("workflow") or "")[:200],
            "workflow": str(res.get("workflow") or "")[:200],
            "refs": refs,
            "texts": texts,
        }
        # 参数明细：命中这个白名单之前会被整个丢掉，刷新后「明细」按钮就没了。
        # 它和 refs / texts 一样是产物的附属数据，一并存下来
        detail = _clean_detail(res.get("detail"))
        if detail:
            entry["detail"] = detail
        # 正文折叠状态：用户点过箭头才写，没点过的不存——
        # 由前端按「长文默认收起」自己算，也免得老产物多出一个无意义的字段。
        # 单段文本是布尔；多段文本是逐段的布尔数组（每段一个开关）
        text_open = _clean_text_open(res.get("textOpen"), len(texts))
        if text_open is not None:
            entry["textOpen"] = text_open
        cleaned.append(entry)
    return cleaned


def _clean_text_open(value, count):
    """清洗正文折叠状态，返回 bool / [bool…] / None（None = 不存）。

    单段文本存一个布尔；多段文本存逐段的数组，长度要和 texts 对齐——
    对不齐就整份丢掉，让前端回落到「长文默认收起」，别让错位的数组把
    第 2 段的收起状态套到第 1 段上。
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, list) and count > 1:
        flags = value[:count]
        # 每一项都得是布尔：混进字符串 / null 就当没存过，别猜用户什么意思
        if flags and all(isinstance(item, bool) for item in flags):
            # 段数变少（产物被裁到 8 段）时多出来的丢掉，缺的位按「展开」补齐
            return (flags + [True] * count)[:count]
    return None


# 明细里单条参数值的长度上限：提示词可能很长，但没必要把整段几十 KB 的文本
# 每次都读回来；超长的部分在明细里截断，正文本身还在消息 / 产物里
_DETAIL_VALUE_MAX = 20000


def _clean_detail(detail):
    """清洗生成明细：参数逐条校验，值只留 JSON 能表达的东西。

    结构是 {params: [{node, key, label, type, value}], ignored: [...]}。
    任何一层不合法就整条丢掉，别让前端拿到半截数据渲染出错。
    """
    if not isinstance(detail, dict):
        return None
    params = []
    for row in (detail.get("params") or [])[:60]:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "")[:120]
        node = str(row.get("node") or "")[:60]
        if not key or not node:
            continue
        value = row.get("value")
        if isinstance(value, str):
            value = value[:_DETAIL_VALUE_MAX]
        elif isinstance(value, (int, float, bool)) or value is None:
            pass
        elif isinstance(value, list):
            value = value[:64]
        elif isinstance(value, dict):
            # 只保留能 JSON 化的标量值，避免把奇怪的对象带进会话文件
            value = {
                str(k)[:80]: v
                for k, v in list(value.items())[:32]
                if isinstance(v, (str, int, float, bool)) or v is None
            }
        else:
            value = str(value)[:_DETAIL_VALUE_MAX]
        params.append(
            {
                "node": node,
                "key": key,
                "label": str(row.get("label") or key)[:200],
                "type": str(row.get("type") or "")[:40],
                "value": value,
            }
        )
    ignored = [str(item)[:120] for item in (detail.get("ignored") or [])[:30]]
    if not params and not ignored:
        return None
    return {"params": params, "ignored": ignored}


# 正文里最多认这么多个代码块：正常回复里不会超过十几个，
# 多出来的键直接丢掉，免得一份坏数据把会话文件撑大
_MAX_CODE_OPEN = 40


def _clean_code_open(value):
    """清洗正文代码块的折叠状态：{"段号": bool}。

    段号必须是 0 起的整数、值必须是布尔，任何一条不合法就丢掉那一条——
    错位的键会让第 2 段的收起状态套到第 1 段上，比没有更糟。
    返回 {} 表示「什么都不存」，前端按长度算默认值。
    """
    if not isinstance(value, dict):
        return {}
    cleaned = {}
    for key, flag in list(value.items())[:_MAX_CODE_OPEN]:
        if isinstance(flag, bool) and str(key).isdigit() and int(key) < _MAX_CODE_OPEN:
            cleaned[str(int(key))] = flag
    return cleaned


def _clean_trace(trace):
    """工具轨迹：只留衔接上下文需要的最小结构（名字 / 状态 / 关键参数 / 错误）。

    完整参数和返回内容不落盘：它们可能很长，而且下一轮请求里会用
    _trace_note 压成一句话回填给模型，存全量只会把会话文件撑大。
    """
    cleaned = []
    # 以前只留 12 条：一次复杂编排（建 6 个节点 + 连线 + 跑）正好 12 条，
    # 前面「建节点」全被截掉，排障时看到的是「只跑了 6 次 run_node」，
    # 与实际（每个节点跑了两次）完全对不上
    for step in (trace or [])[:40]:
        if not isinstance(step, dict):
            continue
        name = str(step.get("name") or "").strip()[:40]
        if not name:
            continue
        row = {
            "name": name,
            "state": str(step.get("state") or "")[:16],
        }
        args = step.get("args")
        if isinstance(args, dict):
            kept = {}
            for key, value in list(args.items())[:12]:
                name_key = str(key)[:40]
                if not name_key:
                    continue
                if isinstance(value, (dict, list)):
                    # 结构化参数（canvas_ops 的 ops、generate 的 params）以前直接丢掉，
                    # 结果轨迹里看不到模型到底提交了什么——排障时完全瞎。
                    # 这里存一份压缩后的 JSON：够看清结构，又不至于把会话撑爆
                    try:
                        packed = json.dumps(value, ensure_ascii=False)
                    except Exception:
                        continue
                    kept[name_key] = packed[:800] + ("…" if len(packed) > 800 else "")
                    continue
                kept[name_key] = str(value)[:100]
            if kept:
                row["args"] = kept
        if step.get("error"):
            row["error"] = str(step.get("error"))[:200]
        # 执行结果的一句话摘要（「已建 9 个节点、12 条连线」）。
        # 以前不存，刷新后卡片只剩工具名、结果栏是空的——用户看到一排空卡片，
        # 不知道刚才到底做成没做成。摘要本身很短（几十字），存下来不是负担；
        # 完整明细（detail）仍然不存：长、只给模型核对结构用，
        # 而且下一轮会用 _trace_note 压成一句话回填给模型
        message = str(step.get("message") or "").strip()[:200]
        if message:
            row["message"] = message
        # 生成任务的 id：刷新 / 断网后这一轮拿不到结果，下次打开会话要拿它
        # 去 /prompts/{id} 把产物捞回来。只认 ComfyUI 的 id 形态，别把脏数据存进去
        prompt_id = str(step.get("promptId") or "").strip()[:64]
        if prompt_id and re.fullmatch(r"[0-9a-zA-Z_-]+", prompt_id):
            row["promptId"] = prompt_id
        # 提交时的参数明细：断线补回的产物也要能点开「明细」。结构跟结果卡里的
        # 那份一样，走同一套清洗（截断长提示词、丢掉不合法的行）
        detail = _clean_detail(step.get("detail"))
        if detail:
            row["detail"] = detail
        cleaned.append(row)
    return cleaned


async def list_sessions(request):
    return web.json_response({"sessions": _list_sessions()})


async def create_session(request):
    """新建会话：允许带上名字（弹窗里填的），没带就按默认。

    弹窗建出来的对话会立刻落盘，否则刷新后名字就回默认了。
    """
    session = _new_session()
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if isinstance(payload, dict):
        name = str(payload.get("name") or "").strip()
        if name:
            session["name"] = name[:60]
    _save_session(session["id"], session)
    return web.json_response(session)


async def get_session(request):
    session = _load_session(request.match_info["session_id"])
    if session is None:
        return web.json_response({"error": "会话不存在"}, status=404)
    return web.json_response(session)


async def save_session(request):
    """保存会话（消息列表由前端全量传来，带写入版本做冲突合并）。

    messages 全量传是为了简单，但多标签页同时聊同一条会话时，后写的会整份
    覆盖前面那份。前端每条消息带 uid、每次保存带 base_revision：版本对不上
    就把服务端独有的消息按 uid 并回来再落盘，宁可保留两份也不丢。
    """
    session_id = request.match_info["session_id"]
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    messages = payload.get("messages")
    # 不带 messages 就是局部更新（比如只改名），带了就必须是数组
    if messages is not None and not isinstance(messages, list):
        return web.json_response({"error": "messages 必须是数组"}, status=400)
    # 消息体可能带大图 data URL，限制单条长度防止失控
    cleaned = []
    for item in (messages or [])[-200:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "user")
        if role not in ("user", "assistant"):
            role = "user"
        text = str(item.get("text") or "")[:50000]
        entry = {"role": role, "text": text}
        # 消息 uid：多标签页合并时按它对齐，没有 uid 的老消息无法对齐
        uid = str(item.get("uid") or "").strip()[:64]
        if uid and re.fullmatch(r"[A-Za-z0-9_.:-]+", uid):
            entry["uid"] = uid
        images = item.get("images")
        if isinstance(images, list):
            kept = [str(url)[:2_000_000] for url in images[:8] if isinstance(url, str)]
            # 图片已经落盘（files 里有引用）时不再存 base64 副本：
            # 一张 2MB 的 data URL 落一次盘，会话文件很快就几十兆。
            # 气泡展示和模型看图都按文件名重新取，data URL 只留给上传失败的图
            if any(
                isinstance(f, dict)
                and f.get("kind") == "image"
                and isinstance(f.get("ref"), dict)
                and f["ref"].get("filename")
                for f in (item.get("files") or [])
            ):
                kept = [url for url in kept if not url.startswith("data:")]
            if kept:
                entry["images"] = kept
        # 视频 / 音频附件只存引用：文件本体在 ComfyUI 的 input 目录里，这里留个指针
        files = item.get("files")
        if isinstance(files, list):
            kept = []
            for f in files[:8]:
                if not isinstance(f, dict):
                    continue
                kind = str(f.get("kind") or "")[:20]
                # 粘贴进来的长文本没有文件实体，正文直接存在这里，
                # 否则刷新一次卡片还在、内容没了
                if kind == "text":
                    text = f.get("text")
                    if not isinstance(text, str) or not text:
                        continue
                    kept.append(
                        {
                            "name": str(f.get("name") or "粘贴文本.txt")[:200],
                            "kind": "text",
                            "size": int(f.get("size") or len(text.encode("utf-8"))),
                            "text": text[:400_000],
                        }
                    )
                    continue
                ref = f.get("ref") if isinstance(f.get("ref"), dict) else {}
                filename = str(ref.get("filename") or "")[:200]
                # 没有文件名的（上传失败 / 老数据）不落盘，免得历史里留一个空壳
                if not filename:
                    continue
                kept.append(
                    {
                        "name": str(f.get("name") or filename)[:200],
                        "kind": kind,
                        "ref": {
                            "filename": filename,
                            "subfolder": str(ref.get("subfolder") or "")[:200],
                            "type": str(ref.get("type") or "input")[:20],
                        },
                    }
                )
            if kept:
                entry["files"] = kept
        if item.get("error"):
            entry["error"] = True
        # 消息时间（毫秒时间戳，前端悬停气泡时显示）。老消息没有这个字段就跳过，
        # 界面上按「没有时间」处理，不拿会话的 updated 冒充。
        # 布尔是 int 的子类，得单独排掉，否则 True 会变成一个 1970 年的时间
        ts = item.get("ts")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
            entry["ts"] = int(ts)
        # 助手这条回复是哪个模型答的：切换模型后历史上仍要标出当时的模型
        if item.get("model"):
            entry["model"] = str(item.get("model"))[:120]
        # 这一轮展开了哪些技能（输入框里勾的）：刷新后要能看出当时带了哪几份知识，
        # 否则回看对话时一条挂了三个技能的消息看起来什么都没挂
        chosen = item.get("skills")
        if isinstance(chosen, list):
            kept_skills = []
            for name in chosen[:8]:
                value = str(name or "").strip()[:60]
                if value:
                    kept_skills.append(value)
            if kept_skills:
                entry["skills"] = kept_skills
        # 生成产物：只有引用，不存图本身
        if item.get("results"):
            cleaned_results = _clean_results(item.get("results"))
            if cleaned_results:
                entry["results"] = cleaned_results
        # 正文里代码块的折叠状态：{"段号": 是否展开}。
        # 键是代码块在正文里的段号（前端 msgParts 的 pi），不是块内下标。
        code_open = _clean_code_open(item.get("codeOpen"))
        if code_open:
            entry["codeOpen"] = code_open
        # 工具轨迹：只存名字 / 状态 / 关键参数，供下一轮回填「上一轮做过什么」
        if item.get("trace"):
            cleaned_trace = _clean_trace(item.get("trace"))
            if cleaned_trace:
                entry["trace"] = cleaned_trace
        # 防复发：前端发了后端不认识的字段时留一条日志。
        # 白名单丢字段最坑的是「没有任何提示」——功能看着没生效，却查不出原因
        _warn_dropped_fields(item, "消息")
        cleaned.append(entry)
    session_id, session = _ensure_session(session_id)
    added = []
    if isinstance(messages, list):
        previous = session.get("messages") or []
        try:
            base_revision = int(payload.get("base_revision"))
        except (TypeError, ValueError):
            base_revision = None
        conflict = base_revision is not None and base_revision != _revision_of(session)
        if conflict:
            # 另一个标签页在本次读取之后写过：把服务端独有的消息并回来。
            # 先备份一份旧版本，合并逻辑万一有偏差还能手工捞
            _backup_session(session_id, session)
            added = _server_only(previous, cleaned)
            cleaned = _merge_messages(previous, cleaned)
        elif previous and len(cleaned) < len(previous):
            # 前端没读回历史就落盘：先备份旧版本再覆盖
            _backup_session(session_id, session)
        session["messages"] = cleaned
    name = str(payload.get("name") or "").strip()
    if name:
        session["name"] = name[:60]
    # 这条会话上次用的连接 / 模型：切换会话时前端据此恢复对话框下方的选择
    if "provider" in payload:
        session["provider"] = str(payload.get("provider") or "")[:40]
    if "model" in payload:
        session["model"] = str(payload.get("model") or "")[:120]
    if "thinking" in payload:
        session["thinking"] = str(payload.get("thinking") or "")[:120]
    # 这条会话当前勾了哪几个技能：切回来时前端据此恢复。
    # 和消息里的 skills 是两件事：这里是「现在勾着谁」，那里是「那一轮用了谁」
    if "skills" in payload:
        chosen = payload.get("skills")
        session["skills"] = (
            [str(item)[:60] for item in chosen[:8] if str(item or "").strip()]
            if isinstance(chosen, list)
            else []
        )
    # 被服务商内容审核拒过的图（"uid#序号"）：后端内存里也记一份，
    # 落盘这份是为了进程重启后仍能摘掉它们，不让同一张图再把对话卡死
    if "images_denied" in payload:
        denied = payload.get("images_denied")
        session["images_denied"] = (
            [str(item)[:120] for item in denied[:100] if isinstance(item, str)]
            if isinstance(denied, list)
            else []
        )
    _save_session(session_id, session)
    return web.json_response(
        {
            "ok": True,
            "id": session_id,
            "name": session["name"],
            "revision": _revision_of(session),
            "count": len(session.get("messages") or []),
            # 合并进来的「另一个标签页的消息」：前端要插回自己的列表，
            # 否则下一次保存（版本已经是新的、不再触发合并）会把它们又冲掉
            "added": added,
        }
    )


async def delete_session(request):
    ok = _delete_session(request.match_info["session_id"])
    return web.json_response({"ok": ok})
