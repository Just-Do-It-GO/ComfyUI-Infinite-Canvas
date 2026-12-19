"""技能（skill）包：data/skills/<id>/SKILL.md，一份可被模型按需读取的知识包。

组装请求时的层级约定——技能不参与这两层的构造：
- system = 通用层 + 画布层（恒在）+ 其余技能清单 + 本轮展开的技能正文
- tools  = 全部工具（恒在）

技能没有「模式」：它只回答「模型该知道什么」，不决定「这一轮能用哪些工具」。
「不给工具」「只准用这几个」是会话级的事，不该塞进一个知识包里。

展开规则：
- 用户这一轮勾上的技能，正文整段拼进 system（明确勾了就是要这份能力）
- 没勾的只在清单里留一行 id + 简介，模型需要时用 load_skill 读
- 清单顺序按 id 固定：system 是前缀缓存的第一段，顺序一变整段失效

技能包结构（兼容 Anthropic 的 SKILL.md 格式）：
    data/skills/<id>/SKILL.md      frontmatter: name / description
    data/skills/<id>/references/*  按需读取的参考资料
"""

import contextvars
import io
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile

from ..paths import _data_dir

# 单包体积 / 文件数上限：技能包只是提示词和参考资料，不该有几十 MB 的东西
MAX_PACK_BYTES = 5 * 1024 * 1024
# 解压后的总量：png 参考图会膨胀，但也不能无限，防 zip 炸弹
MAX_UNPACKED_BYTES = 20 * 1024 * 1024
MAX_FILES = 200
# 只收这些后缀，可执行文件 / 脚本一律忽略
ALLOWED_EXT = {".md", ".txt", ".json", ".yaml", ".yml", ".png"}

# 单个文件读给模型的上限：SKILL.md 正文可能很长，截断比撑爆上下文好
MAX_READ_CHARS = 40000

# 待确认的安装（上传解到临时目录，用户在前端确认名字后再整体搬入）
_STAGED = {}
_STAGE_TTL = 30 * 60

# 本轮展开了哪几个技能：由 routes/agent 在 agent_chat 里设置。
# load_skill 拿不到请求参数，不传 skill 时靠它兜底
_active_skills = contextvars.ContextVar("infinite_canvas_active_skills", default=())
# 本次请求已经读过的文件：同一次回答里不重复读同一个 reference
_read_seen = contextvars.ContextVar("infinite_canvas_skill_reads", default=None)


def begin_turn(skill_ids):
    """每次对话请求开始时调用：记住本轮展开了哪几个技能，并重置「已读」记录"""
    ids = []
    for item in skill_ids or []:
        sid = _safe_id(item)
        if sid and sid not in ids:
            ids.append(sid)
    _active_skills.set(tuple(ids))
    _read_seen.set(set())


def _skills_dir():
    path = os.path.join(_data_dir(), "skills")
    os.makedirs(path, exist_ok=True)
    return path


def _builtin_skills_dir():
    """随插件发布的内置技能目录（core/agent/builtin_skills/<id>/SKILL.md）。

    画布操作类知识（改图流程、多段视频串链…）只在特定任务下需要，
    常驻 system 会稀释注意力，做成技能按需 load_skill 更省也更准。
    """
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin_skills")


def _safe_id(value):
    """技能 id 规整成安全目录名：保留中文，其它符号统一成 -"""
    text = str(value or "").strip().lower()
    text = re.sub(r"[^\w\-]+", "-", text, flags=re.UNICODE).strip("-_.")
    return text[:60]


# ---------------------------------------------------------------- 解析

_FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)


def _parse_frontmatter(text):
    """拆出 frontmatter（只认 key: value 和 [a, b] 数组）和正文"""
    raw = text or ""
    match = _FM_RE.match(raw)
    if not match:
        return {}, raw
    meta = {}
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        key = key.strip().lower()
        value = value.strip().strip("'\"")
        if value.startswith("[") and value.endswith("]"):
            meta[key] = [
                item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()
            ]
        else:
            meta[key] = value
    return meta, raw[match.end():]


def _first_heading(body):
    for line in (body or "").splitlines():
        text = line.strip()
        if text.startswith("#"):
            return text.lstrip("#").strip()
    return ""


def _first_para(body):
    """没写 description 就拿正文第一段顶一下，前端要显示一句简介"""
    for line in (body or "").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or text.startswith("---"):
            continue
        return text[:120]
    return ""


def _read_dir(path):
    """读一个技能目录；没有 SKILL.md 就不是技能目录"""
    file_path = os.path.join(path, "SKILL.md")
    if not os.path.isfile(file_path):
        return None
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return None
    meta, body = _parse_frontmatter(text)
    sid = os.path.basename(os.path.normpath(path))
    # 内置技能是 agent 自己的操作手册，不是给用户勾选的知识包：
    # 对前端接口隐藏，只出现在模型的技能清单里（按需 load_skill）
    builtin_dir = os.path.normpath(_builtin_skills_dir())
    is_builtin = os.path.normpath(os.path.dirname(os.path.normpath(path))).startswith(builtin_dir)
    return {
        "id": sid,
        "name": str(meta.get("name") or "").strip() or _first_heading(body) or sid,
        "description": str(meta.get("description") or "").strip() or _first_para(body),
        "body": body,
        "dir": path,
        "builtin": is_builtin,
    }


def _public(skill):
    """给前端 / 接口用的瘦身版：不带正文和目录"""
    return {
        "id": skill["id"],
        "name": skill["name"],
        "description": skill["description"],
        "builtin": bool(skill.get("builtin")),
    }


# build_system 每次组装请求都会列一遍技能；listdir + 逐个读 SKILL.md 在技能多、
# 文件大时不便宜。缓存的钥匙是每个 SKILL.md 的 (路径, mtime_ns, size)：
# 改名（update_skill 重写 frontmatter）、装包、删包都会改动这些值，缓存自动失效，
# 不需要在任何变更入口手动清缓存
_LIST_CACHE = {"stamp": None, "items": []}


def list_skills(include_builtin=True):
    """已装的技能，按名字排（名字一样再按 id，顺序必须稳定）。

    include_builtin=False 时只返回用户自己装的：前端「选择技能」面板走这条，
    内置的画布操作手册不该混进用户的技能列表里当可勾选项。
    """
    candidates = []
    # 两个来源：随插件内置的（跟着代码走，升级即更新）+ 用户自己装的（数据目录）。
    # 用户目录优先：同名 id 以内置为准会挡住用户覆盖，所以这里用户目录先收
    for directory in (_skills_dir(), _builtin_skills_dir()):
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            names = []
        for name in names:
            # .tmp- 是安装过程中的临时目录，不能当成技能露出来
            if name.startswith(".") or name.startswith("_"):
                continue
            path = os.path.join(directory, name)
            if not os.path.isdir(path):
                continue
            file_path = os.path.join(path, "SKILL.md")
            try:
                stat = os.stat(file_path)
            except OSError:
                continue
            # 用户目录里已经有同名技能时，内置的那份不重复收
            if any(os.path.basename(exist[0]) == name for exist in candidates):
                continue
            candidates.append((path, stat.st_mtime_ns, stat.st_size))
    stamp = tuple(candidates)

    def apply_filter(rows):
        # 缓存命中也要过这个：否则第二次调用会把内置技能漏给前端
        if not include_builtin:
            return [item for item in rows if not item.get("builtin")]
        return list(rows)

    if _LIST_CACHE["stamp"] == stamp:
        return apply_filter(_LIST_CACHE["items"])
    items = []
    for path, _mtime, _size in candidates:
        skill = _read_dir(path)
        if skill is None:
            continue
        items.append(_public(skill))
    items = sorted(items, key=lambda item: (item["name"].lower(), item["id"]))
    _LIST_CACHE["stamp"] = stamp
    # 缓存里留全量（模型侧要用），过滤放在返回处
    _LIST_CACHE["items"] = items
    return apply_filter(items)


def get_skill(skill_id, include_builtin=True):
    """按 id 取技能。include_builtin=False 只查用户目录。

    管理类操作（看详情、改名、删除）必须走 False：内置技能的文件在插件目录里，
    删了改了下一次升级就被覆盖，还会让 agent 的操作手册处于用户不知道的状态。
    """
    sid = _safe_id(skill_id)
    if not sid:
        return None
    directories = (_skills_dir(), _builtin_skills_dir()) if include_builtin else (_skills_dir(),)
    # 用户目录优先，没有再找内置：和 list_skills 的「用户覆盖内置」保持一致
    for directory in directories:
        path = os.path.join(directory, sid)
        if not os.path.isdir(path):
            continue
        skill = _read_dir(path)
        if skill is not None:
            return skill
    return None


def skill_detail(skill_id):
    """管理界面用的详情：正文 + 目录里的文件清单（不含内置技能）"""
    skill = get_skill(skill_id, include_builtin=False)
    if skill is None:
        return None
    detail = _public(skill)
    body = skill.get("body") or ""
    detail["body"] = body[:MAX_READ_CHARS]
    detail["truncated"] = len(body) > MAX_READ_CHARS
    files = []
    directory = skill.get("dir") or ""
    if directory and os.path.isdir(directory):
        for root, _dirs, names in os.walk(directory):
            for filename in names:
                full = os.path.join(root, filename)
                try:
                    size = os.path.getsize(full)
                except OSError:
                    size = 0
                files.append(
                    {
                        "path": os.path.relpath(full, directory).replace(os.sep, "/"),
                        "size": size,
                    }
                )
    detail["files"] = sorted(files, key=lambda item: item["path"])
    return detail


def update_skill(skill_id, name=None):
    """改已装技能的名字：直接改写 SKILL.md 的 frontmatter"""
    sid = _safe_id(skill_id)
    if not sid:
        return False, {"error": "缺少技能 id"}
    skill = get_skill(sid, include_builtin=False)
    if skill is None or not skill.get("dir"):
        # 内置技能也走这里：用户在面板上删不掉它，别让他以为改成功了
        return False, {"error": "技能不存在，或是随插件内置的技能（不能改名）"}
    updates = {}
    if name is not None and str(name).strip():
        updates["name"] = str(name).strip()[:60]
    if not updates:
        return False, {"error": "没有要改的内容"}
    _write_frontmatter(os.path.join(skill["dir"], "SKILL.md"), updates)
    updated = get_skill(sid)
    if updated is None:
        return False, {"error": "保存后读不回来了，检查 SKILL.md 是否被写坏"}
    return True, {"skill": _public(updated)}


# ---------------------------------------------------------------- 组装请求

def build_system(common, canvas, active=None):
    """system = 通用层 + 画布层 + 其余技能清单 + 本轮展开的技能正文

    画布层恒在：技能不再有「纯聊天」这种能把它整段摘掉的模式，
    工具也恒为全量，所以这里没有任何条件分支。

    active 是用户这一轮勾上的技能：正文整段展开——明确勾了就是要这份能力，
    不能指望模型自己再去 load 一遍。

    没勾的技能只在清单里占一行，顺序按 id 固定：system 是前缀缓存的第一段，
    顺序一变整段失效，所以这里绝不能按「最近使用」之类的动态顺序排。
    """
    parts = [str(common or "").strip(), str(canvas or "").strip()]

    # 同一个技能只展开一次：调用方漏了去重也不会把正文贴两遍
    expanded = []
    seen = set()
    for item in active or []:
        if not item:
            continue
        sid = str(item.get("id") or "")
        if sid and sid in seen:
            continue
        if sid:
            seen.add(sid)
        expanded.append(item)

    # 其余已装技能：一行 id + 简介
    others = []
    for item in sorted(list_skills(), key=lambda row: str(row.get("id") or "")):
        if item.get("id") in seen:
            continue
        desc = " ".join(str(item.get("description") or "").split())
        if not desc:
            continue
        others.append(f"- {item['id']}：{desc[:120]}")
    if others:
        parts.append(
            "# 可用技能\n"
            "下面这些是这次没展开的技能，需要时先用 load_skill（传 skill 和 file）读它的 SKILL.md，"
            "再按里面提到的 references 逐个读。\n"
            "**什么时候读**：任务确实复杂、步骤多、或者你拿不准该怎么做时才读"
            "（比如多段串链、改图指代不清、要用提示词库里的收藏）。"
            "**简单直接的操作不要读**——「跑一下这个节点」「把 A 连给 B」「画张图」这类"
            "工具描述里已经写清楚了，先 load_skill 只会白花一轮。\n"
            "技能里写的是这类任务的具体步骤和已知的坑：\n" + "\n".join(others)
        )
    if expanded:
        # 勾了的技能正文就在下面，模型还经常 load_skill 再读一遍，白多一轮
        parts.append(
            "# 技能提醒\n"
            "本轮勾了的技能正文已在下面展开：写提示词直接按展开的规范来，"
            "不要再 load_skill 读它们；只读正文里提到的 references 文件。"
        )

    # 展开的正文放在最后：前面那段（通用层 + 画布层 + 清单）越稳定，前缀缓存越有效
    for item in expanded:
        body = str(item.get("body") or "").strip()
        if not body:
            continue
        # 标题里带上 id：正文里提到 references/xxx.md 时，模型得知道拿哪个 id 去 load
        parts.append(
            f"# 技能：{item.get('name') or item.get('id')}（id: {item.get('id')}）\n{body}"
        )
    return "\n\n".join(part for part in parts if part)


def _file_in_dir(directory, target):
    """把相对路径解析到技能目录内；越界（../、绝对路径）返回 None"""
    text = str(target or "").strip() or "SKILL.md"
    path = os.path.normpath(os.path.join(directory, text))
    if path != directory and not path.startswith(directory + os.sep):
        return None
    return path


def read_skill_file(name, rel):
    """load_skill 工具的实现：读 SKILL.md 或某个 reference"""
    wanted = str(name or "").strip()
    if wanted:
        skill = get_skill(wanted)
        if skill is None:
            # 模型有时会把标题里的显示名当 id 传（标题写的是「名字（id: xxx）」）：
            # 按名字兜一次，省一轮「没有技能 X」的重试
            hit = next((item for item in list_skills() if item["name"] == wanted), None)
            if hit:
                skill = get_skill(hit["id"])
        if skill is None:
            available = "、".join(item["id"] for item in list_skills()) or "（还没装任何技能）"
            return False, {"error": f"没有技能「{wanted}」，现有技能：{available}"}
    else:
        # 没传 id：只有本轮正好展开了一个技能时才敢猜。多个就让模型说清楚是哪个，
        # 猜错会把 A 技能的 reference 当成 B 的读出来
        active = [item for item in (get_skill(sid) for sid in _active_skills.get()) if item]
        if len(active) != 1:
            ids = "、".join(item["id"] for item in active) or "（本轮没有展开技能）"
            return False, {"error": f"要读哪个技能？请用 skill 传 id。本轮展开的：{ids}"}
        skill = active[0]

    directory = skill["dir"]
    target = str(rel or "").strip() or "SKILL.md"
    # 路径穿越：参考资料只允许在技能目录里
    path = _file_in_dir(directory, target)
    if path is None:
        return False, {"error": "只能读技能目录里的文件"}
    if not os.path.isfile(path):
        files = []
        for root, _dirs, names in os.walk(directory):
            for filename in names:
                full = os.path.join(root, filename)
                files.append(os.path.relpath(full, directory).replace(os.sep, "/"))
                if len(files) >= 40:
                    break
            if len(files) >= 40:
                break
        return False, {
            "error": f"技能「{skill['name']}」里没有「{target}」",
            "files": sorted(files),
        }

    seen = _read_seen.get()
    key = f"{skill['id']}::{os.path.relpath(path, directory)}"
    if seen is not None:
        if key in seen:
            return True, {
                "alreadyRead": True,
                "note": "这个文件本次回答里已经读过了，内容就在前面的工具结果里，不用重复读",
            }
        seen.add(key)

    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(MAX_READ_CHARS + 1)
    except OSError as exc:
        return False, {"error": f"读取失败：{exc}"}
    truncated = len(text) > MAX_READ_CHARS
    return True, {
        "skill": skill["name"],
        "file": os.path.relpath(path, directory),
        "content": text[:MAX_READ_CHARS],
        "truncated": truncated,
    }


def skill_file(skill_id, rel):
    """详情面板里点开某个文件看内容：只读文本，图片不给预览"""
    skill = get_skill(skill_id)
    if skill is None:
        return False, {"error": "技能不存在"}
    directory = skill.get("dir") or ""
    if not directory:
        return False, {"error": "技能目录不存在"}
    path = _file_in_dir(directory, rel)
    if path is None:
        return False, {"error": "只能读技能目录里的文件"}
    if os.path.isdir(path):
        return False, {"error": "这是一个目录"}
    if not os.path.isfile(path):
        return False, {"error": "文件不存在"}
    if os.path.splitext(path)[1].lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return False, {"error": "图片文件不能在面板里预览"}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(MAX_READ_CHARS + 1)
    except OSError as exc:
        return False, {"error": f"读取失败：{exc}"}
    return True, {
        "path": os.path.relpath(path, directory).replace(os.sep, "/"),
        "content": text[:MAX_READ_CHARS],
        "truncated": len(text) > MAX_READ_CHARS,
    }


# ---------------------------------------------------------------- 安装

def _safe_member(name):
    """压缩包里的路径：拒绝绝对路径和 ..，反斜杠统一成正斜杠"""
    text = str(name or "").replace("\\", "/")
    if text.startswith("/") or re.match(r"^[a-zA-Z]:", text):
        return None
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return None
    if not parts:
        return None
    return "/".join(parts)


def _stage_dir():
    # 临时目录放在 skills/ 下（同一个盘，后面整体 move 不会跨设备拷贝）
    return tempfile.mkdtemp(prefix=".tmp-", dir=_skills_dir())


def _purge_staged():
    now = time.time()
    for token, item in list(_STAGED.items()):
        if now - item.get("ts", 0) > _STAGE_TTL:
            _STAGED.pop(token, None)
            shutil.rmtree(item["dir"], ignore_errors=True)
    # 进程重启后内存表是空的，但上次没确认完的临时目录还躺在磁盘上。
    # 按修改时间扫一遍，过期的直接删（内存里还没过期的这里也会跳过）
    directory = _skills_dir()
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        if not name.startswith(".tmp-"):
            continue
        path = os.path.join(directory, name)
        try:
            if now - os.path.getmtime(path) <= _STAGE_TTL:
                continue
        except OSError:
            continue
        shutil.rmtree(path, ignore_errors=True)


def _stage_from_text(text, suggested_id):
    """单个 .md：直接当 SKILL.md 建一个临时目录"""
    meta, body = _parse_frontmatter(text)
    tmp = _stage_dir()
    with open(os.path.join(tmp, "SKILL.md"), "w", encoding="utf-8") as handle:
        handle.write(text)
    return {
        "dir": tmp,
        "files": ["SKILL.md"],
        "skill": {
            "id": suggested_id,
            "name": str(meta.get("name") or "").strip() or _first_heading(body) or suggested_id,
            "description": str(meta.get("description") or "").strip() or _first_para(body),
        },
    }


def _stage_from_zip(raw, suggested_id):
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:
        return None, "不是有效的 zip 文件"

    members = []
    unpacked = 0
    for info in archive.infolist():
        if info.is_dir():
            continue
        rel = _safe_member(info.filename)
        if rel is None:
            return None, f"压缩包里有不安全的路径：{info.filename}"
        ext = os.path.splitext(rel)[1].lower()
        # 可执行文件 / 脚本直接忽略，不报错：正规包里常有 .DS_Store、run.sh
        if ext not in ALLOWED_EXT:
            continue
        unpacked += max(0, int(info.file_size or 0))
        if unpacked > MAX_UNPACKED_BYTES:
            return None, "技能包解压后太大（超过 20MB）"
        members.append((info, rel))
        if len(members) > MAX_FILES:
            return None, f"技能包文件太多（超过 {MAX_FILES} 个）"
    if not members:
        return None, "技能包里没有可用的文件（只收 .md / .txt / .json / .yaml / .png）"

    # 定位 SKILL.md：取层级最浅的那个，它所在的目录就是技能根
    mds = [rel for _info, rel in members if os.path.basename(rel).lower() == "skill.md"]
    if mds:
        root = os.path.dirname(min(mds, key=lambda item: item.count("/")))
    else:
        tops = [rel for _info, rel in members if os.path.splitext(rel)[1].lower() == ".md"]
        if len(tops) != 1:
            return None, "技能包里没有 SKILL.md（只有一个 .md 时才自动拿它当 SKILL.md）"
        root = os.path.dirname(tops[0])

    tmp = _stage_dir()
    files = []
    for info, rel in members:
        # 去掉压缩包里那一层顶层目录，SKILL.md 落到根上
        inner = rel[len(root) + 1:] if root and rel.startswith(root + "/") else rel
        if not inner:
            continue
        dest = os.path.normpath(os.path.join(tmp, inner))
        if not dest.startswith(tmp + os.sep):
            return None, f"压缩包里有不安全的路径：{info.filename}"
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as handle:
            handle.write(archive.read(info))
        files.append(inner)

    skill_md = os.path.join(tmp, "SKILL.md")
    if not os.path.isfile(skill_md):
        # 没有 SKILL.md、只有一个 .md：把那个改名成 SKILL.md
        candidates = [item for item in files if item.lower().endswith(".md")]
        if len(candidates) != 1:
            shutil.rmtree(tmp, ignore_errors=True)
            return None, "技能包里没有 SKILL.md"
        os.replace(os.path.join(tmp, candidates[0]), skill_md)

    with open(skill_md, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    meta, body = _parse_frontmatter(text)
    return {
        "dir": tmp,
        "files": sorted(files),
        "skill": {
            "id": suggested_id,
            "name": str(meta.get("name") or "").strip() or _first_heading(body) or suggested_id,
            "description": str(meta.get("description") or "").strip() or _first_para(body),
        },
    }, None


def stage_skill(raw, filename):
    """上传第一步：解到临时目录并解析出 name / description，等用户确认"""
    _purge_staged()
    if len(raw) > MAX_PACK_BYTES:
        return False, {"error": "技能包太大了（上限 5MB）"}
    if not raw:
        return False, {"error": "没有收到文件"}

    name = str(filename or "").strip()
    stem = os.path.splitext(os.path.basename(name))[0]
    suggested_id = _safe_id(stem) or "skill"

    if name.lower().endswith(".zip"):
        staged, error = _stage_from_zip(raw, suggested_id)
        if staged is None:
            return False, {"error": error}
    elif name.lower().endswith((".md", ".markdown", ".txt")):
        text = raw.decode("utf-8", "replace")
        staged = _stage_from_text(text, suggested_id)
    else:
        return False, {"error": "只支持 .zip 或 .md 技能包"}

    token = uuid.uuid4().hex
    staged["ts"] = time.time()
    _STAGED[token] = staged
    return True, {
        "token": token,
        "skill": staged["skill"],
        "files": staged["files"][:60],
    }


def _write_frontmatter(path, updates):
    """用户在前端改过名字：写回 SKILL.md 的 frontmatter"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return
    meta, body = _parse_frontmatter(text)
    # 老版本写在 frontmatter 里的 mode / tools 已经没有意义了，顺手清掉：
    # 留着会让后来读这个文件的人以为它还管用
    for legacy in ("mode", "tools", "allowed-tools", "allowed_tools"):
        meta.pop(legacy, None)
    meta.update(updates)
    lines = ["---"]
    for key, value in meta.items():
        if isinstance(value, list):
            value = ", ".join(value)
        lines.append(f"{key}: {value}")
    lines.append("---")
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n\n" + body.lstrip("\n"))
    except OSError:
        pass


def commit_skill(token, skill_id="", name="", force=False):
    """上传第二步：确认名字后整体搬进 data/skills/<id>"""
    staged = _STAGED.get(token)
    if not staged:
        return False, {"error": "安装会话已失效，请重新上传"}
    final_id = _safe_id(skill_id) or staged["skill"]["id"]
    if not final_id:
        return False, {"error": "技能 id 不能为空"}

    target = os.path.join(_skills_dir(), final_id)
    if os.path.isdir(target):
        if not force:
            existing = _read_dir(target)
            return False, {
                "conflict": True,
                "id": final_id,
                "name": (existing or {}).get("name") or final_id,
            }
        shutil.rmtree(target, ignore_errors=True)

    final_name = str(name or "").strip() or staged["skill"]["name"]
    _write_frontmatter(
        os.path.join(staged["dir"], "SKILL.md"),
        {"name": final_name},
    )

    try:
        shutil.move(staged["dir"], target)
    except OSError as exc:
        return False, {"error": f"写入失败：{exc}"}
    _STAGED.pop(token, None)

    skill = get_skill(final_id)
    # 目录名和 frontmatter 里的 name 可能不一样：回收站里留着临时目录也没意义，
    # 这里统一把 id 归到目录名上
    if skill:
        skill["id"] = final_id
    return True, {"skill": _public(skill) if skill else None}


def remove_skill(skill_id):
    sid = _safe_id(skill_id)
    if not sid:
        return False, {"error": "缺少技能 id"}
    target = os.path.join(_skills_dir(), sid)
    if not os.path.isdir(target):
        return False, {"error": "技能不存在"}
    try:
        shutil.rmtree(target)
    except OSError as exc:
        return False, {"error": f"删除失败：{exc}"}
    return True, {"ok": True}
