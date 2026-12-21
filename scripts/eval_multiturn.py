"""多轮驱动：让评测能跑完整条工具循环，而不是只看第一轮选了什么。

单轮评测只能回答「第一步选对没」，但真实的翻车大多发生在第二三步：
建了节点却没连线、连线了却没跑、该记规则却只复述了画布。

这里模拟前端的行为：
- 读类工具（inspect / load_skill / view_asset）本地真跑；
- 写类工具（add_node / connect_nodes / run_node…）用一个桩返回成功，
  同时记下「画布上发生了什么」，供用例断言最终状态；
- 每轮把工具结果按 OpenAI 的 tool 消息格式喂回去，直到模型不再调工具或达到轮数上限。
"""

import importlib
import json

# 这个文件是给 eval_agent.py 按路径加载的，不走包导入，所以用 importlib 拿模块
agent_tools = importlib.import_module("infcanvas.core.agent.tools")


# 写类工具的桩返回：说得像真的，模型才会继续往下走
_STUB_OK = {
    "add_node": "已新建节点",
    "add_image_node": "已在画布上新建图片节点",
    "set_prompt": "提示词已设置",
    "set_param": "参数已设置",
    "connect_nodes": "已连接",
    "disconnect_nodes": "已断开连线",
    "run_node": "已提交运行（异步）",
    "delete_node": "已删除节点",
    "attach_media": "已挂载素材",
    "remember_instruction": "已写入长期指令",
}


def _tool_result_text(name, ok, payload):
    """把工具结果变成给模型看的文本（和真实后端一样的口径：JSON 或纯文本）"""
    if not ok:
        data = payload if isinstance(payload, dict) else {"error": str(payload)}
        return json.dumps(data, ensure_ascii=False)
    if isinstance(payload, dict):
        return json.dumps(payload, ensure_ascii=False)
    return str(payload)


def _simulate_write(name, args):
    """写类工具的桩：返回成功文本，并把这次操作记进 state"""
    label = _STUB_OK.get(name, "已完成")
    detail = ""
    if name == "add_node":
        detail = f"「{args.get('title', '')}」，工作流「{args.get('workflow', '')}」"
    elif name == "run_node":
        detail = f"「{args.get('nodeTitle', '')}」模式 {args.get('mode', 'rerun')}"
    elif name in ("connect_nodes", "disconnect_nodes"):
        detail = f"「{args.get('from', '')}」→「{args.get('to', '')}」"
    elif name == "add_image_node":
        detail = f"「{args.get('title') or args.get('filename', '')}」"
    return f"{label}{detail}"


def _is_empty_payload(payload):
    """inspect 的结果是不是「什么都没查到」"""
    if not isinstance(payload, dict):
        return False
    keys = [k for k in ("workflows", "files", "prompts", "workflowFields") if k in payload]
    if not keys:
        return False
    return all(not payload.get(k) for k in keys)


class TurnState:
    """一次多轮对话里累积的「画布变更」，用例据此断言最终状态"""

    def __init__(self):
        self.nodes = []      # [(title, workflow)]
        self.edges = []      # [(from, to)]
        self.removed = []    # [(from, to)] 断开的
        self.runs = []       # [(nodeTitle, mode)]
        self.remembered = [] # [instruction]
        self.images = []     # [filename] 放到画布上的图片
        self.calls = []      # [(name, args)] 全部调用，按顺序
        self.prompts = {}    # {节点名: 提示词}

    def note(self, name, args):
        self.calls.append((name, args))
        if name == "add_node":
            self.nodes.append((args.get("title", ""), args.get("workflow", "")))
        elif name == "add_image_node":
            title = args.get("title") or args.get("filename", "")
            self.nodes.append((title, ""))
            self.images.append(args.get("filename", ""))
        elif name == "canvas_ops":
            # 通用操作台：按 ops 数组还原「建了哪些节点、连了哪些线」。
            # id 是模型自己起的引用名，node 操作时用 title 建、后续操作通过 id 引用
            ids = {}
            for op in args.get("ops") or []:
                if not isinstance(op, dict):
                    continue
                kind = op.get("op")
                if kind == "node":
                    node_id = str(op.get("id") or "")
                    title = str(op.get("title") or node_id)
                    ids[node_id] = title
                    self.nodes.append((title, str(op.get("workflow") or "")))
                elif kind == "edge":
                    src = ids.get(str(op.get("from") or ""), str(op.get("from") or ""))
                    dst = ids.get(str(op.get("to") or ""), str(op.get("to") or ""))
                    self.edges.append((src, dst))
                elif kind == "prompt":
                    target = ids.get(str(op.get("node") or ""), str(op.get("node") or ""))
                    self.prompts[target] = str(op.get("text") or "")
                elif kind == "run":
                    target = ids.get(str(op.get("node") or ""), str(op.get("node") or ""))
                    self.runs.append((target, "rerun"))
                elif kind == "copy":
                    src = str(op.get("node") or (op.get("nodes") or [""])[0] or "")
                    suffix = str(op.get("titleFromSuffix") or "-副本")
                    title = str(op.get("titleFrom") or f"{src}{suffix}")
                    self.nodes.append((title, ""))
                elif kind == "prompts":
                    for name in op.get("nodes") or []:
                        target = ids.get(str(name), str(name))
                        self.prompts[target] = str(op.get("text") or "")
        elif name == "build_chain":  # 已并入 canvas_ops，保留给旧用例的桩
            # 一次建 N 段：这里要还原出「建了哪些节点、连了哪些线」，
            # 否则多轮断言会以为什么都没发生
            count = max(1, min(int(args.get("count") or 0), 20))
            prefix = str(args.get("titlePrefix") or args.get("workflow") or "段")
            titles = [f"{prefix}{i + 1}" for i in range(count)]
            for title in titles:
                self.nodes.append((title, str(args.get("workflow") or "")))
            for ref in args.get("refs") or []:
                for title in titles:
                    self.edges.append((str(ref), title))
            if args.get("chain") is not False:
                for i in range(1, count):
                    self.edges.append((titles[i - 1], titles[i]))
            if args.get("run"):
                for title in titles:
                    self.runs.append((title, "rerun"))
            # 记下每段的提示词：用例要能断言「不是空着就跑了」
            for idx, title in enumerate(titles):
                prompts = args.get("prompts") or []
                if idx < len(prompts):
                    self.prompts[title] = str(prompts[idx])
        elif name == "connect_nodes":
            self.edges.append((args.get("from", ""), args.get("to", "")))
        elif name == "disconnect_nodes":
            self.removed.append((args.get("from", ""), args.get("to", "")))
        elif name == "run_node":
            self.runs.append((args.get("nodeTitle", ""), args.get("mode", "rerun")))
        elif name == "remember_instruction":
            self.remembered.append(args.get("instruction", ""))
        elif name == "set_prompt":
            self.prompts[str(args.get("nodeTitle") or "")] = str(args.get("text") or "")


# 评测机的磁盘上没有真实工作流和素材，inspect 会回「什么都没有」，
# 模型就只能干等着。这里按用例声明的假数据兜一层，让环境自洽
_FAKE_WORKFLOWS = ("Krea2", "Qwen_2.1", "MiniMax_H3_Ref")


def _stub_read(name, args):
    """读类工具的兜底数据：真跑拿不到东西时用"""
    if name != "inspect":
        return None
    targets = args.get("targets") or ["canvas"]
    if isinstance(targets, str):
        targets = [targets]
    out = {}
    if "workflow" in targets:
        out["workflows"] = list(_FAKE_WORKFLOWS)
        # 字段结构照抄线上真实工作流（2026-12-19 从 /workflows/{name}/fields 拉到）。
        # 之前这里用 {key:"prompt", label:"提示词"} 这种「理想结构」，
        # 而真机 H3 是 key="value" 且**提示词和时长同名**——假数据太干净，
        # 评测 12/12 全过、真机却一直翻车（时长 5 被写进提示词）
        out["workflowFields"] = [
            {
                "workflow": "MiniMax_H3_Ref",
                "fields": [
                    # 2026-12-21 从线上导出的真实字段表（MiniMax_H3_Ref.fields.json）。
                    # 上一版这里把手写的「理想结构」当真数据用，续写开关标成
                    # label:"参考视频"，而线上实际叫「续写开关」——评测全过，
                    # 真机却从来没自动打开过续写开关。假数据必须照抄导出结果
                    {"nodeId": "324", "key": "value", "type": "textarea", "label": "提示词",
                     "primary": True},
                    {"nodeId": "334:333", "key": "switch", "type": "switch", "label": "续写开关"},
                    {"nodeId": "315", "key": "image_paths", "type": "image_list", "label": ""},
                    {"nodeId": "147:115", "key": "aspect_ratio", "type": "select",
                     "label": "宽高比",
                     "options": ["1:1 (Square)", "2:3 (Portrait Photo)", "3:2 (Photo)",
                                 "3:4 (Portrait Standard)", "4:3 (Standard)",
                                 "9:16 (Portrait Widescreen)", "16:9 (Widescreen)",
                                 "21:9 (Ultrawide)"]},
                    {"nodeId": "147:132", "key": "value", "type": "number", "label": "时长"},
                    {"nodeId": "147:115", "key": "megapixels", "type": "number",
                     "label": "百万像素"},
                    {"nodeId": "129", "key": "noise_seed", "type": "random", "label": "噪声种子"},
                    {"nodeId": "332", "key": "file", "type": "video", "label": "file"},
                ],
            },
            {
                "workflow": "Qwen_2.1",
                "fields": [
                    {"nodeId": "491", "key": "value", "type": "textarea", "label": "value"},
                    {"nodeId": "315", "key": "image_paths", "type": "image_list",
                     "label": "image_paths"},
                    {"nodeId": "147:115", "key": "aspect_ratio", "type": "select",
                     "label": "像素比例",
                     "options": ["1:1 (Square)", "9:16 (Portrait Widescreen)",
                                 "16:9 (Widescreen)"]},
                ],
            },
            {
                "workflow": "Krea2",
                "fields": [
                    {"nodeId": "65", "key": "value", "type": "textarea", "label": "value"},
                    {"nodeId": "147:115", "key": "aspect_ratio", "type": "select",
                     "label": "像素比例",
                     "options": ["1:1 (Square)", "3:2 (Photo)", "9:16 (Portrait Widescreen)"]},
                    {"nodeId": "147:115", "key": "megapixels", "type": "number",
                     "label": "百万像素"},
                ],
            },
        ]
    if "assets" in targets:
        out["files"] = [
            {"filename": "ComfyUI_Qwen2.1_00012_.png", "type": "output", "subfolder": ""},
            {"filename": "ComfyUI_Krea2_00027_.png", "type": "output", "subfolder": ""},
        ]
    if "prompt" in targets:
        out["prompts"] = [
            {"name": "四视图", "type": "通用",
             "preview": '{"rewritten_prompt":"Using the input image as the sole character reference, '
                        'generate a 16:9 character four-view layout..."}'}
        ]
    return True, out


def run_conversation(conn, case, build_body, call_upstream, max_rounds=6):
    """跑完整条工具循环，返回 (state, final_text, error)"""
    built, error = build_body(case, conn["model"])
    if error:
        return None, "", error
    body, cid = built
    state = TurnState()
    messages = list(body["messages"])
    final_text = ""

    for _round in range(max_rounds):
        body["messages"] = messages
        try:
            data = call_upstream(conn["base_url"], conn["api_key"], body)
        except Exception as exc:  # noqa: BLE001 —— 评测里失败就如实带回去
            return state, final_text, f"{type(exc).__name__}: {exc}"

        message = (data.get("choices") or [{}])[0].get("message") or {}
        calls = message.get("tool_calls") or []
        text = str(message.get("content") or "")
        if text:
            final_text = text
        if not calls:
            break

        # 把这一轮的助手消息（含 tool_calls）放回历史
        messages.append(
            {
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": calls,
            }
        )
        for call in calls:
            function = call.get("function") or {}
            name = str(function.get("name") or "")
            try:
                args = json.loads(function.get("arguments") or "{}")
            except Exception:
                args = {}
            if not isinstance(args, dict):
                args = {}
            state.note(name, args)

            # generate / show_asset 是后端直接执行的一类，既不是前端写类工具，
            # 也不在 read 工具表里；评测里按「成功」桩掉，否则模型会收到
            # 「未知工具」然后放弃（真实后端是有这个工具的）
            if agent_tools.is_generate_tool(name) or agent_tools.is_show_tool(name):
                ok, payload = True, f"已提交生成（工作流 {args.get('workflow', '')}）"
            elif agent_tools.is_write_tool(name):
                # 模拟前端的前置校验：提示词没填就 run 会被拒绝。
                # 不模拟这一步，评测会放过「空节点直接跑」这种真实翻车
                if name == "run_node":
                    title = str(args.get("nodeTitle") or "")
                    prompt = str(state.prompts.get(title) or "").strip()
                    node_workflow = next((wf for t, wf in state.nodes if t == title), "")
                    if node_workflow and not prompt:
                        # 真实前端会在这里拒绝；评测也要拒绝，否则会放过「空跑」
                        ok, payload = False, {
                            "error": f"「{title}」的提示词还是空的，先 set_prompt 填好再运行"
                        }
                    elif node_workflow and not any(
                        src for src, dst in state.edges if dst == title
                    ) and any(
                        # 这个工作流节点没有任何上游，且画布上有图片节点 → 可能是漏连参考图
                        wf == "" for _t, wf in state.nodes
                    ):
                        ok, payload = True, _simulate_write(name, args)
                    else:
                        ok, payload = True, _simulate_write(name, args)
                else:
                    ok, payload = True, _simulate_write(name, args)
            else:
                ok, payload = False, {"error": "unknown"}
                try:
                    ok, payload = agent_tools.exec_read_tool(name, args)
                except Exception as exc:  # noqa: BLE001
                    ok, payload = False, {"error": str(exc)}
                # 本地没有真实素材/工作流时兜一层假数据，否则模型问什么都得到空，
                # 后面的步骤全卡在这里，评出来的不是模型问题而是环境问题
                stub = _stub_read(name, args)
                if stub is not None:
                    ok_stub, payload_stub = stub
                    if not ok or not payload or _is_empty_payload(payload):
                        ok, payload = ok_stub, payload_stub

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id") or f"call_{len(state.calls)}",
                    "content": _tool_result_text(name, ok, payload),
                }
            )

    return state, final_text, None