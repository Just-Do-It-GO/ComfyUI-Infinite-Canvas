"""技能包接口：列表、上传安装（分两步：解析 → 确认落盘）、删除。"""

import asyncio

from aiohttp import web

from ...core.agent import skills as _skills


async def list_skills(request):
    # 前端「选择技能」面板只要用户自己装的：内置的是 agent 的操作手册，
    # 混进列表会挤占用户技能的版面，勾了还会让每轮上下文白白变长
    return web.json_response({"skills": _skills.list_skills(include_builtin=False)})


async def install_skill(request):
    """上传第一步：收包、解到临时目录、解析出 name / description。

    真正的落盘等前端确认窗点「安装」后走 commit：用户可能改名，
    也有可能同名冲突要改 id，这时候还没往 data/skills 里写过东西。
    """
    try:
        reader = await request.multipart()
    except Exception:
        return web.json_response({"error": "请求格式不正确"}, status=400)

    raw = b""
    filename = ""
    while True:
        part = await reader.next()
        if part is None:
            break
        if not part.filename:
            continue
        filename = part.filename
        chunks = []
        total = 0
        while True:
            chunk = await part.read_chunk()
            if not chunk:
                break
            total += len(chunk)
            # 边读边卡：等整个文件读完再判断，5MB 上限就形同虚设
            if total > _skills.MAX_PACK_BYTES:
                return web.json_response({"error": "技能包太大了（上限 5MB）"}, status=400)
            chunks.append(chunk)
        raw = b"".join(chunks)
        break

    if not raw:
        return web.json_response({"error": "没有收到文件"}, status=400)

    ok, payload = await asyncio.to_thread(_skills.stage_skill, raw, filename)
    if not ok:
        return web.json_response(payload, status=400)
    return web.json_response(payload)


async def commit_skill(request):
    """上传第二步：确认名字后落盘。同名冲突返回 409，由前端决定覆盖还是改名"""
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"error": "请求体不是对象"}, status=400)
    ok, result = await asyncio.to_thread(
        _skills.commit_skill,
        str(payload.get("token") or ""),
        str(payload.get("id") or ""),
        str(payload.get("name") or ""),
        bool(payload.get("force")),
    )
    if not ok:
        status = 409 if result.get("conflict") else 400
        return web.json_response(result, status=status)
    return web.json_response(result)


async def delete_skill(request):
    # 删目录是 rmtree，带着参考图会有几十个文件，别占着事件循环
    ok, payload = await asyncio.to_thread(
        _skills.remove_skill, request.match_info["skill_id"]
    )
    if not ok:
        return web.json_response(payload, status=400)
    return web.json_response(payload)


async def get_skill_detail(request):
    detail = await asyncio.to_thread(_skills.skill_detail, request.match_info["skill_id"])
    if detail is None:
        return web.json_response({"error": "技能不存在"}, status=404)
    return web.json_response(detail)


async def get_skill_file(request):
    """详情面板里点某个文件看内容（?path=references/xxx.md）"""
    ok, payload = await asyncio.to_thread(
        _skills.skill_file,
        request.match_info["skill_id"],
        request.query.get("path") or "",
    )
    if not ok:
        return web.json_response(payload, status=400)
    return web.json_response(payload)


async def update_skill(request):
    """改名字：只动 SKILL.md 的 frontmatter，文件本身不动"""
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"error": "请求体不是对象"}, status=400)
    ok, result = await asyncio.to_thread(
        _skills.update_skill,
        request.match_info["skill_id"],
        payload.get("name"),
    )
    if not ok:
        return web.json_response(result, status=400)
    return web.json_response(result)
