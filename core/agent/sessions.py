"""AI 助手会话存储：agent_sessions/ 下的 JSON，每个会话一个文件。

会话结构：{id, name, created, updated, revision, messages: [{role, text, uid?, ts?, images?, error?, trace?, files?, results?}]}
- uid 是消息 id：多标签页写同一条会话时按它合并，避免整份覆盖丢消息
- revision 是写入版本：前端带着自己读到的版本保存，对不上就先合并
- ts 是消息时间（毫秒时间戳，前端悬停气泡时显示），老数据没有这个字段
- trace 是工具轨迹（名字 / 状态 / 关键参数），下一轮请求会压成一句话回填给模型
"""

import json
import os
import re
import time
import uuid

from ..paths import _data_dir


def _session_dir():
    path = os.path.join(_data_dir(), "agent_sessions")
    os.makedirs(path, exist_ok=True)
    return path


def _safe_name(name):
    """会话名规整成安全文件名"""
    name = (name or "").strip()
    name = re.sub(r"[^\w\-.]+", "_", name, flags=re.UNICODE).strip("._")
    return name[:80]


def _session_path(session_id):
    return os.path.join(_session_dir(), f"{_safe_name(session_id)}.json")


def _new_session():
    now = int(time.time())
    return {
        "id": uuid.uuid4().hex[:12],
        "name": "新对话",
        "created": now,
        "updated": now,
        # 这条会话上一次用的连接 / 模型：切换会话时前端按它恢复选择
        "provider": "",
        "model": "",
        # 思考强度（连接里自定义的可选值之一）：输入框上方随时可切
        "thinking": "",
        # 这条会话当前勾着哪几个技能（空 = 一个都不展开，模型按需 load）：
        # 技能是知识包，勾选只是「这轮把哪几份正文直接塞进 system」
        "skills": [],
        # 写入版本号：每次落盘 +1。前端带上自己读到的版本，对不上说明
        # 另一个标签页改过这条会话，后端先按消息 uid 合并再落盘，避免整份覆盖丢消息
        "revision": 0,
        "messages": [],
    }


def _list_sessions():
    """会话概要列表（不含消息正文），按更新时间倒序"""
    items = []
    for filename in os.listdir(_session_dir()):
        if not filename.lower().endswith(".json"):
            continue
        path = os.path.join(_session_dir(), filename)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        items.append(
            {
                "id": str(data.get("id") or filename[:-5]),
                "name": str(data.get("name") or "未命名"),
                "created": int(data.get("created") or 0),
                "updated": int(data.get("updated") or os.path.getmtime(path)),
                "count": len(data.get("messages") or []),
                "provider": str(data.get("provider") or ""),
                "model": str(data.get("model") or ""),
                "skills": [str(item)[:60] for item in (data.get("skills") or []) if item],
                "revision": _revision_of(data),
            }
        )
    items.sort(key=lambda item: item["updated"], reverse=True)
    return items


def _revision_of(session):
    try:
        return max(0, int((session or {}).get("revision") or 0))
    except (TypeError, ValueError):
        return 0


def _load_session(session_id):
    if not session_id:
        return None
    path = _session_path(session_id)
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        return None
    # 老会话没有 revision 字段：读出来补 0，前端拿到后写回时会带版本
    data["revision"] = _revision_of(data)
    return data


# 会话落盘的硬上限：聊天里会带产物缩略图的 data URL，单条最大能到几 MB，
# 不设限的话一个会话文件能涨到 GB 级
_MAX_MESSAGES = 300
_MAX_TEXT = 50000
_MAX_IMAGES = 8


def _trim_messages(messages):
    items = messages[-_MAX_MESSAGES:] if isinstance(messages, list) else []
    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        if isinstance(row.get("text"), str):
            row["text"] = row["text"][:_MAX_TEXT]
        if isinstance(row.get("content"), str):
            row["content"] = row["content"][:_MAX_TEXT]
        if isinstance(row.get("images"), list):
            row["images"] = row["images"][:_MAX_IMAGES]
        cleaned.append(row)
    return cleaned


def _save_session(session_id, session):
    """原子写入：先写临时文件再替换，并推进 revision"""
    session["id"] = session_id
    session["updated"] = int(time.time())
    if "messages" in session:
        session["messages"] = _trim_messages(session["messages"])
    session["revision"] = _revision_of(session) + 1
    path = _session_path(session_id)
    temp = f"{path}.tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(session, handle, ensure_ascii=False, separators=(",", ":"))
    os.replace(temp, path)
    return session


def _server_only(server_messages, incoming):
    """服务端有、前端这份没有的消息（另一个标签页写的那些）"""
    have = {str(item.get("uid")) for item in (incoming or []) if isinstance(item, dict) and item.get("uid")}
    return [
        item
        for item in (server_messages or [])
        if isinstance(item, dict) and item.get("uid") and str(item.get("uid")) not in have
    ]


def _merge_messages(server_messages, incoming):
    """把服务端已有的消息并进前端这份列表，避免多标签页整份覆盖丢消息。

    前端每条消息带 uid（首次落盘时补上），按 uid 对齐：
    - 两边都有的：以前端这份为准（用户可能刚编辑过）
    - 只在服务端有的（另一个标签页新写的）：按 ts 插回时间顺序
    - 只在本地有的：保留
    没有 uid 的老消息无法对齐，按同一份处理，不做插入——重复插入比丢消息更糟。
    """
    incoming = [item for item in (incoming or []) if isinstance(item, dict)]
    extras = _server_only(server_messages, incoming)
    if not extras:
        return incoming
    merged = list(incoming)
    for extra in extras:
        stamp = _stamp_of(extra)
        pos = len(merged)
        if stamp > 0:
            for index, item in enumerate(merged):
                current = _stamp_of(item)
                if current > 0 and current > stamp:
                    pos = index
                    break
        else:
            # 没有时间的老消息只能放在最前面（更早）
            pos = 0
        merged.insert(pos, extra)
    return merged[-_MAX_MESSAGES:]


def _stamp_of(item):
    try:
        value = int((item or {}).get("ts") or 0)
    except (TypeError, ValueError):
        return 0
    return value if value > 0 else 0


def _backup_session(session_id, session):
    """覆盖前留一份旧版本（.json.bak，不会被会话列表读到）。

    前端万一在「历史还没读回来」的状态下落盘，一次整份覆盖就会把旧对话冲掉；
    有这份备份还能手工捞回来。
    """
    try:
        path = f"{_session_path(session_id)}.bak"
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(session, handle, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        pass


def _delete_session(session_id):
    path = _session_path(session_id)
    if os.path.isfile(path):
        os.remove(path)
        return True
    return False


def _ensure_session(session_id):
    """读取会话，不存在就新建（前端首条消息直接带新 id 的场景）"""
    session = _load_session(session_id)
    if session is None:
        session = _new_session()
        session_id = session["id"]
    return session_id, session