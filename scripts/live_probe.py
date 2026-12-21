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
    elif name == "build_chain":  # 已并入 canvas_ops，保留给旧场景的桩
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
    elif name == "canvas_ops":
        # 画布上唯一的批量建结构工具（build_chain 已并入这里）。
        # 不模拟它的话，脚本会回一句「已执行」但节点一个都没建，
        # 后面的判定全错——之前「节点没建出来」的假象就是这个原因。
        by_title = {str((n.get("data") or {}).get("title") or ""): n for n in nodes}
        ids = {}
        made = []
        for op in args.get("ops") or []:
            kind = str(op.get("op") or "")
            if kind == "node":
                key = str(op.get("id") or "")
                title = str(op.get("title") or key)
                workflow = "" if op.get("ref") else str(op.get("workflow") or "")
                node = {"id": f"live-{len(nodes)}", "type": "workflow",
                        "data": {"title": title, "workflow": workflow, "params": {},
                                 "mediaCount": 1 if op.get("ref") else 0, "inputCount": 0}}
                nodes.append(node)
                by_title[title] = node
                ids[key] = title
                made.append(title)
            elif kind in ("edge", "remove_edge"):
                src = ids.get(str(op.get("from") or ""), str(op.get("from") or ""))
                dst = ids.get(str(op.get("to") or ""), str(op.get("to") or ""))
                if kind == "edge":
                    edges.append({"source": src, "target": dst})
                    # 和真实前端一致：连线会把上游产物继承成下游的输入素材。
                    # 不模拟这一步的话，后面 inspect 会显示「有图但输入 0」，
                    # 模型于是自己补连——那是脚本造出来的假象，不是产品问题
                    up = by_title.get(src)
                    down = by_title.get(dst)
                    if up and down:
                        up_media = int((up.get("data") or {}).get("mediaCount") or 0)
                        if up_media:
                            d = dict(down.get("data") or {})
                            d["inputCount"] = int(d.get("inputCount") or 0) + up_media
                            down["data"] = d
                else:
                    edges = [e for e in edges
                             if not (e.get("source") == src and e.get("target") == dst)]
            elif kind in ("prompt", "prompts"):
                names = ([op.get("node")] if kind == "prompt"
                         else list(op.get("nodes") or []))
                for name_ in names:
                    title = ids.get(str(name_), str(name_))
                    node = by_title.get(title)
                    if not node:
                        continue
                    data = dict(node.get("data") or {})
                    params = dict(data.get("params") or {})
                    params["prompt"] = str(op.get("text") or "")
                    data["params"] = params
                    node["data"] = data
            elif kind == "param":
                title = ids.get(str(op.get("node") or ""), str(op.get("node") or ""))
                node = by_title.get(title)
                if not node:
                    continue
                data = dict(node.get("data") or {})
                params = dict(data.get("params") or {})
                params[str(op.get("field") or "")] = op.get("value")
                data["params"] = params
                node["data"] = data
        message = (f"已执行 {len(args.get('ops') or [])} 个操作，新建 {len(made)} 个节点："
                   + "、".join(made)) if made else "已执行"
    elif name == "connect_nodes":
        src, dst = str(args.get("from") or ""), str(args.get("to") or "")
        edges.append({"source": src, "target": dst})
        # 同上：真实前端连线时会继承上游素材，这里也要能体现出来
        up = next((n for n in nodes if (n.get("data") or {}).get("title") == src), None)
        down = next((n for n in nodes if (n.get("data") or {}).get("title") == dst), None)
        fed = 0
        if up and down:
            up_media = int((up.get("data") or {}).get("mediaCount") or 0)
            if up_media:
                d = dict(down.get("data") or {})
                d["inputCount"] = int(d.get("inputCount") or 0) + up_media
                down["data"] = d
                fed = d["inputCount"]
        message = (f"已连接「{src}」→「{dst}」"
                   + (f"，{dst} 现有 {fed} 张输入素材" if fed else ""))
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


def _check_multi_segment(calls, canvas="live-probe"):
    """多段视频：参考图必须连到每一段，段之间再串链。

    判定看**画布真实状态**，不看工具调用方式——新版连线全在 canvas_ops 里
    完成，不再走 connect_nodes，按调用名去数边的话永远判失败
    （这版判定就因此误报过一次）。
    """
    state = canvas_state(canvas)
    nodes = {str(n.get("title") or ""): n for n in (state.get("nodes") or [])}
    edges = [(str(e.get("source") or ""), str(e.get("target") or ""))
             for e in (state.get("edges") or [])]
    if not edges:
        print("    （画布上没有连线）")
        return False

    # 两个视频节点：标题里带 1 / 2 的 H3 节点
    videos = [t for t in nodes if nodes[t].get("workflow") == "MiniMax_H3_Ref"]
    if len(videos) < 2:
        print(f"    （只有 {len(videos)} 个视频节点：{videos}）")
        return False

    # ① 段与段串链：v2 的上游里有 v1
    seg1 = next((v for v in videos if "1" in v), "")
    seg2 = next((v for v in videos if "2" in v), "")
    chained = any(a == seg1 and b == seg2 for a, b in edges)
    # ② 参考图连到每一段：除段1之外的每个视频节点，至少还有一条别的来边
    ref_ok = all(
        len([1 for _a, b in edges if b == v and _a != seg1]) >= 1
        for v in videos if v != seg1
    )
    # ③ 段1 也要有参考图（不是拿空输入跑）
    seg1_ref = any(b == seg1 for _a, b in edges)
    print(f"    段链 {seg1}→{seg2}: {chained}；"
          f"参考图连到每段: {ref_ok}；段1 有参考图: {seg1_ref}")
    return chained and ref_ok and seg1_ref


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
        ok = bool(scene["check"](calls, args.canvas)) and not error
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