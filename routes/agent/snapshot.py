"""画布快照接口：前端上报结构，agent 读快照。"""

import time

from aiohttp import web

from .state import _DEFAULT_CANVAS, _count_of, _prune_snapshots, _snapshot_of


# 每层最多保留多少个字段：参数很多的工作流也不会把快照撑爆
_PARAM_LIMIT = 40


def _flatten_params(raw):
    """把 {nodeId: {key: value}} 展开成 {key: value}。

    只取「能当一层键用」的标量值；长文本截断到 200 字（快照是给模型看的摘要，
    完整内容用 inspect 拿）。同名 key 保留第一个并加后缀区分，避免互相覆盖。
    """
    if not isinstance(raw, dict):
        return {}
    flat = {}
    for _node_id, bag in raw.items():
        if not isinstance(bag, dict):
            # 老结构：直接就是 {key: value}
            if not isinstance(bag, (list, dict)) and len(flat) < _PARAM_LIMIT:
                flat[str(_node_id)] = str(bag)[:200]
            continue
        for key, value in bag.items():
            if isinstance(value, (dict, list)):
                continue
            name = str(key)
            # 同名 key（H3 的 value 既是提示词又是时长）加节点前缀区分
            if name in flat:
                name = f"{name}@{_node_id}"
            if len(flat) >= _PARAM_LIMIT:
                break
            flat[name] = str(value)[:200]
    return flat


def _point_of(raw):
    """{x, y} / {w, h} 归一：读不到就给 0，别让一个坏字段把整份快照拒掉"""
    if not isinstance(raw, dict):
        return {"x": 0, "y": 0}
    out = {}
    for key in ("x", "y", "w", "h"):
        if key in raw:
            try:
                out[key] = int(round(float(raw.get(key) or 0)))
            except (TypeError, ValueError):
                out[key] = 0
    return out or {"x": 0, "y": 0}


async def save_canvas_snapshot(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    nodes = payload.get("nodes")
    if not isinstance(nodes, list):
        return web.json_response({"error": "缺少 nodes"}, status=400)
    # 只保留 agent 需要的字段，防止把整个画布数据塞进来
    cleaned = []
    for node in nodes[:200]:
        if not isinstance(node, dict):
            continue
        data = node.get("data") if isinstance(node.get("data"), dict) else {}
        cleaned.append(
            {
                "id": str(node.get("id") or ""),
                "type": str(node.get("type") or ""),
                "title": str(data.get("title") or ""),
                "workflow": str(data.get("workflow") or ""),
                # params 是两层结构 {底层节点id: {字段key: 值}}，下面那层是 dict。
                # 以前只保留「值不是 dict/list」的键，等于把所有字段全过滤掉了——
                # agent 每轮看到的 params 都是空的，于是反复「重填」用户已经填好的提示词，
                # 还以为自己没填成功（2026-12-19 真实翻车，四轮都没纠正）
                "params": _flatten_params(data.get("params")),
                # 产物 / 输入素材数量：助手要知道节点有没有图，才能判断该跑谁、
                # 会不会因为「已有产物」而派出多余的下游节点
                "mediaCount": _count_of(data.get("mediaCount")),
                "inputCount": _count_of(data.get("inputCount")),
                # 坐标和尺寸：助手要排布就得知道谁在哪、占多大。不给的话
                # 用户说「把视频排成一排」它只能盲调，改完也说不出对不对
                "position": _point_of(node.get("position")),
                "size": _point_of(node.get("size")),
            }
        )
    edges = payload.get("edges") if isinstance(payload.get("edges"), list) else []
    canvas_id = str(payload.get("canvas") or _DEFAULT_CANVAS)[:120]
    slot = _snapshot_of(canvas_id)
    # 上报有防抖、定时、工具执行后三种来源，并发时可能乱序到达：
    # 旧快照晚到会把新数据盖回去，表现就是「刚说有节点，下一问又说画布是空的」。
    # seq 用前端时间戳，只接受不比当前旧的
    seq = payload.get("seq")
    seq = int(seq) if isinstance(seq, (int, float)) else 0
    if seq and seq < slot.get("seq", 0):
        return web.json_response({"ok": True, "stale": True})
    # 画布上一共有多少节点：上报的只是视窗内那部分，
    # 把总数带上模型才知道「你看到的是局部，画布上还有更多」
    try:
        total_nodes = max(int(payload.get("totalNodes") or 0), len(cleaned))
    except (TypeError, ValueError):
        total_nodes = len(cleaned)
    slot["data"] = {
        "totalNodes": total_nodes,
        "nodes": cleaned,
        "edges": [
            {"source": str(e.get("source") or ""), "target": str(e.get("target") or "")}
            for e in edges[:400]
            if isinstance(e, dict)
        ],
    }
    # 用墙钟毫秒：get_canvas_snapshot 会把 ts 返回给前端，
    # 用 loop.time() 的单调时钟前端没法拿它比较 / 显示
    slot["ts"] = int(time.time() * 1000)
    slot["seq"] = seq or slot.get("seq", 0) + 1
    _prune_snapshots()
    return web.json_response({"ok": True, "count": len(cleaned), "canvas": canvas_id})


async def get_canvas_snapshot(request):
    canvas_id = str(request.query.get("canvas") or _DEFAULT_CANVAS)
    slot = _snapshot_of(canvas_id)
    _prune_snapshots()
    return web.json_response({"snapshot": slot["data"], "ts": slot["ts"]})
