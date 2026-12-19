"""在线上真实环境跑 agent：直接打远程后端，看它到底做了什么。

和 eval_agent.py 的区别：那个在本地模拟（写类工具都是桩），这个走真实后端，
会真的建节点、真的提交工作流、真的出图/出视频。所以慢，但结论可信。

用法：
    python3 scripts/live_probe.py                  # 跑内置场景
    python3 scripts/live_probe.py gen              # 只跑名字含 gen 的
    python3 scripts/live_probe.py --canvas 测试画布  # 换一个画布 id（避免污染现有画布）

注意：会在画布上真的建节点、跑工作流，请用单独的 canvas id。
"""

import argparse
import json
import re
import sys
import time
import urllib.request

HOST = "http://www.yang1998.top:8188"
API = f"{HOST}/infinite_canvas/api"


def _call(path, payload=None, method=None, timeout=300):
    """发一个请求，返回 (状态码, 响应正文 bytes)。

    不返回响应对象：SSE 那条路之前用 `with` 包着 read，块退出后文件已关；
    换成分块迭代又拿不到数据（chunked 响应迭代会立刻空结束）。
    统一在这里读完再返回，调用方只处理 bytes。
    """
    url = f"{API}{path}"
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method=method or ("POST" if data else "GET"),
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, response.read()


def canvas_state(canvas):
    try:
        _status, raw = _call(f"/agent/canvas?canvas={canvas}", timeout=30)
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    return data.get("snapshot") or {}


def push_canvas(canvas, nodes, edges):
    """把画布快照推给后端（前端每轮提问前做的就是这件事）"""
    body = {"canvas": canvas, "nodes": nodes, "edges": edges}
    _status, raw = _call("/agent/canvas", body, timeout=30)
    return raw.decode("utf-8")


def _to_write_shape(node):
    """把读回来的扁平节点转成上报要的嵌套结构"""
    return {
        "id": node.get("id") or "",
        "type": node.get("type") or "workflow",
        "data": {
            "title": node.get("title") or "",
            "workflow": node.get("workflow") or "",
            "params": dict(node.get("params") or {}),
            "mediaCount": node.get("mediaCount") or 0,
            "inputCount": node.get("inputCount") or 0,
        },
    }


def _simulate_frontend(canvas, command_id, name, args):
    """模拟前端执行写类工具：真的建节点 / 连线，然后回传结果。

    不这么做的话，后端会一直等前端回话，等到 120 秒超时，
    模型只会收到「等待前端执行超时」——真实用户那边是有页面在执行这些的。
    """
    # 每次都重新读一遍：上一轮写进去的节点/连线要保留，
    # 只在自己维护的列表上累加会让「查画布」和实际不一致
    #
    # 注意两边结构不同：
    #   读回来 → 扁平 {id, title, workflow, params, ...}
    #   写回去 → 嵌套 {id, data: {title, workflow, params, ...}}
    # 后端 save_canvas_snapshot 只读 node["data"]
    state = canvas_state(canvas)
    nodes = [_to_write_shape(n) for n in (state.get("nodes") or [])]
    edges = [dict(e) for e in (state.get("edges") or [])]
    message = "已执行"

    # 快照格式必须和前端一致：title / workflow / 计数都挂在 data 下面，
    # 后端 save_canvas_snapshot 只读 node["data"]，放顶层会被清洗成空节点
    if name == "add_node":
        title = str(args.get("title") or "")
        nodes.append(
            {
                "id": f"live-{len(nodes)}",
                "type": "workflow",
                "data": {
                    "title": title,
                    "workflow": args.get("workflow") or "",
                    "params": {},
                    "mediaCount": 0,
                    "inputCount": 0,
                },
            }
        )
        message = f"已新建节点「{title}」"
    elif name == "add_image_node":
        title = str(args.get("title") or args.get("filename") or "")
        nodes.append({"id": f"live-{len(nodes)}", "type": "workflow",
                      "data": {"title": title, "workflow": "", "params": {},
                               "mediaCount": 1, "inputCount": 0}})
        message = f"已在画布上新建图片节点「{title}」"
    elif name == "build_chain":
        count = max(1, min(int(args.get("count") or 0), 20))
        prefix = str(args.get("titlePrefix") or args.get("workflow") or "段")
        workflow = str(args.get("workflow") or "")
        titles = [f"{prefix}{i + 1}" for i in range(count)]
        # 把每段的提示词和共用参数也写进节点，否则核对时永远是空，
        # 评出来的是脚本问题而不是模型问题
        prompts = [str(x) for x in (args.get("prompts") or [])]
        shared = args.get("params") or {}
        for idx, title in enumerate(titles):
            params = dict(shared)
            if idx < len(prompts):
                params["prompt"] = prompts[idx]
            nodes.append({"id": f"live-{len(nodes)}", "type": "workflow",
                          "data": {"title": title, "workflow": workflow, "params": params,
                                   "mediaCount": 0, "inputCount": 0}})
        refs = [str(r) for r in (args.get("refs") or [])]
        for ref in refs:
            for title in titles:
                edges.append({"source": ref, "target": title})
        if args.get("chain") is not False:
            for i in range(1, count):
                edges.append({"source": titles[i - 1], "target": titles[i]})
        message = f"已建 {count} 段「{workflow}」：{'、'.join(titles)}"
    elif name == "copy_node":
        src = str(args.get("node") or "")
        title = str(args.get("title") or (src + "-副本"))
        nodes.append({"id": f"live-{len(nodes)}", "type": "workflow",
                      "data": {"title": title, "workflow": "", "params": {},
                               "mediaCount": 0, "inputCount": 0}})
        message = f"已复制节点为「{title}」"
    elif name == "connect_nodes":
        edges.append({"source": str(args.get("from") or ""), "target": str(args.get("to") or "")})
        message = f"已连接「{args.get('from')}」→「{args.get('to')}」"
    elif name == "disconnect_nodes":
        src, dst = str(args.get("from") or ""), str(args.get("to") or "")
        edges = [e for e in edges if not (e.get("source") == src and e.get("target") == dst)]
        message = f"已断开「{src}」和「{dst}」的连线"
    elif name == "delete_node":
        edges = [e for e in edges if e.get("source") != args.get("nodeTitle")
                 and e.get("target") != args.get("nodeTitle")]
        message = f"已删除节点「{args.get('nodeTitle')}」"
    elif name == "run_node":
        message = f"已提交运行「{args.get('nodeTitle')}」（异步）"
    elif name in ("set_prompt", "set_param"):
        title = str(args.get("nodeTitle") or "")
        for node in nodes:
            data = node.get("data") or {}
            if data.get("title") != title:
                continue
            params = dict(data.get("params") or {})
            if name == "set_prompt":
                params["prompt"] = args.get("text") or ""
                message = f"已设置「{title}」提示词"
            else:
                params[str(args.get("field"))] = args.get("value")
                message = f"已设置「{title}」{args.get('field')}"
            data["params"] = params
            node["data"] = data
            break
        else:
            message = f"找不到节点「{title}」"
    elif name == "attach_media":
        message = f"已把「{args.get('filename')}」挂到「{args.get('nodeTitle')}」"

    try:
        push_canvas(canvas, nodes, edges)
    except Exception:  # noqa: BLE001
        pass

    try:
        _call(
            "/agent/tool-result",
            {"canvas": canvas, "command_id": command_id, "result": {"ok": True, "message": message}},
            timeout=30,
        )
    except Exception:  # noqa: BLE001
        pass
    return message


def chat(canvas, text, provider="", model="", timeout=900, on_event=None):
    """发一轮对话，返回 (工具调用列表, 最终文本, 错误)。

    期间会模拟前端：收到 tool_call 就执行写操作并回传结果，否则后端会等到超时。
    """
    body = {
        "sessionId": f"live-{int(time.time())}-{abs(hash(text)) % 10000}",
        "canvas": canvas,
        "messages": [{"role": "user", "content": text}],
        "skills": [],
    }
    if provider:
        body["provider"] = provider
    if model:
        body["model"] = model
    # SSE 是流式的：边读边解析，别等整条流结束再一次性 read
    # （之前用 with 包着 read，块退出后文件已关，抛 I/O operation on closed file）
    # 必须边读边处理：后端推 tool_call 之后会挂起等前端回话，
    # 一次性 read() 等整条流结束等于永远等不到（前端也没在跑）
    url = f"{API}/agent/chat"
    request = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    calls = []
    text_out = ""
    error = None
    response = urllib.request.urlopen(request, timeout=timeout)
    try:
        for chunk in response:
            for line in chunk.decode("utf-8", "replace").splitlines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload:
                    continue
                try:
                    event = json.loads(payload)
                except Exception:
                    continue
                if "tool_start" in event:
                    start = event["tool_start"]
                    calls.append((start.get("name", ""), start.get("args") or {}))
                    if on_event:
                        args = start.get("args") or {}
                        brief = ""
                        for key in ("nodeTitle", "title", "filename", "workflow", "field"):
                            if args.get(key):
                                brief = f" {args[key]}"
                                break
                        on_event(f"  · {start.get('name', '')}{brief}", False)
                if "progress" in event and on_event:
                    info = event["progress"]
                    status = info.get("status")
                    if status == "sampling":
                        on_event(f"    … 采样 {info.get('pct', 0)}%", True)
                    elif status == "running" and info.get("promptId"):
                        on_event("    … 已提交，排队中", True)
                if "tool_call" in event:
                    call = event["tool_call"]
                    name = call.get("name", "")
                    args = call.get("args") or {}
                    _simulate_frontend(canvas, call.get("command_id", ""), name, args)
                if "delta" in event:
                    text_out += event["delta"]
                if "error" in event:
                    error = str(event["error"])[:300]
    finally:
        response.close()
    return calls, text_out, error


def summary(calls):
    if not calls:
        return "（无工具调用）"
    return " → ".join(f"{name}" for name, _args in calls)


def show(label, calls, text, error):
    print(f"\n=== {label}")
    print(f"  调用：{summary(calls)}")
    for name, args in calls:
        brief = json.dumps(args, ensure_ascii=False)
        if name in ("generate", "set_prompt"):
            brief = brief[:150] + ("…" if len(brief) > 150 else "")
        print(f"    · {name} {brief[:200]}")
    if error:
        print(f"  ⚠️ 错误：{error}")
    if text:
        print(f"  回复：{text[:400].replace(chr(10), ' ')}")


def _check_multi_segment(calls):
    """多段视频：参考图必须连到每一段，段之间再串链"""
    connects = [a for n, a in calls if n == "connect_nodes"]
    if len(connects) < 3:
        return False
    edges = [(str(a.get("from") or ""), str(a.get("to") or "")) for a in connects]
    # 找出两个「段」节点
    targets = [b for _a, b in edges]
    seg2 = next((t for t in targets if "2" in t), "")
    if not seg2:
        return False
    # 必须有一条边同时指向段2，且来源不是段1（= 参考图也连过去了）
    into2 = [a for a, b in edges if seg2 in b or b in seg2]
    return len(into2) >= 2


SCENES = [
    {
        "name": "gen_simple",
        "say": "画一只猫，随便什么风格都行",
        "check": lambda calls: any(n == "generate" for n, _a in calls),
    },
    {
        "name": "video_5s",
        "say": "用 Krea2 出一张图，然后拿它跑 5 秒视频，分辨率 0.2",
        "check": lambda calls: any(n == "generate" for n, _a in calls),
    },
    {
        # 你反复踩的那个坑：多段视频，参考图必须连到每一段
        "name": "multi_segment_live",
        "say": (
            "先画一张图，然后把它放到画布上，用这个图跑 2 段视频，"
            "每段 5 秒、0.2 分辨率，第二段接着第一段续写"
        ),
        "check": _check_multi_segment,
    },
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("filter", nargs="?", default="")
    parser.add_argument("--canvas", default="live-probe")
    parser.add_argument("--fresh", action="store_true", help="跑之前先清空这个画布的节点")
    args = parser.parse_args()

    print(f"目标：{HOST}\n画布：{args.canvas}")
    state = canvas_state(args.canvas)
    nodes = state.get("nodes") or []
    print(f"当前画布节点：{len(nodes)} 个\n")

    if args.fresh:
        push_canvas(args.canvas, [], [])
        print("已清空画布\n")

    scenes = [s for s in SCENES if not args.filter or args.filter in s["name"]]
    if not scenes:
        print(f"没有名字含「{args.filter}」的场景")
        return 1

    passed = failed = 0
    for scene in scenes:
        started = time.time()
        try:
            calls, text, error = chat(args.canvas, scene["say"])
        except Exception as exc:  # noqa: BLE001
            print(f"\n=== {scene['name']}\n  ⚠️ 请求失败：{type(exc).__name__}: {exc}")
            failed += 1
            continue
        show(scene["name"], calls, text, error)
        ok = bool(scene["check"](calls)) and not error
        print(f"  {'✅ PASS' if ok else '❌ FAIL'}  用时 {round(time.time() - started)}s")
        if ok:
            passed += 1
        else:
            failed += 1

    print(f"\n合计：{passed} 通过 / {failed} 失败 / {len(scenes)} 场景")
    return 0 if not failed else 1


if __name__ == "__main__":
    import os

    sys.exit(main())