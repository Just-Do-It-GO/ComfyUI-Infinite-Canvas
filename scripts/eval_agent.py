#!/usr/bin/env python3
"""Agent 工具选择评测：固定话术 + 期望工具名，量「模型第一轮会不会选对工具」。

为什么要有这个：prompt / 工具描述的改动，单元测试只能保证「文本拼对了」，
保证不了「模型照着做」。真实会话里翻过的车（该 generate 却 add_node、
该先 inspect 文件名却瞎猜、重名节点挑错对象）都能固化成这里的用例，
改一版 prompt 就跑一遍，回归看得见。

用法（插件根目录下，需要 settings 里存过可用的连接）：

    python3 scripts/eval_agent.py                  # 默认连接 + 默认模型，跑全部用例
    python3 scripts/eval_agent.py --provider p1 --model qwen-plus
    python3 scripts/eval_agent.py connect          # 只跑名字里含 connect 的用例
    python3 scripts/eval_agent.py --dry-run        # 只组装请求不真调上游（本机可做冒烟）
    python3 scripts/eval_agent.py --list           # 列出全部用例

用例结构（CASES 里照着加）：
    say            用户原话（单轮，不带历史）
    nodes / edges  可选：伪造一份画布快照注入上下文（走真实的 _canvas_context）
    skills         可选：本轮展开的技能 id 列表；没装就标 SKIP
    expect_first   第一轮第一个工具调用应是其中之一；空列表 + allow_no_tools
                   表示「不调工具（反问用户）也算过」
    expect_names   第一轮调用里必须出现这些工具（不看顺序）
    forbid         这些工具一个都不许出现
    args_contain   工具参数原文里必须包含的子串（比如固定种子 42）

注意：
- 用例里带 nodes 的，快照上下文还会附上素材库 output 目录的最近产物
  （_canvas_context 的真实行为），评测机上目录内容会影响结果，属正常。
- 上游地址 / Key 直接读 core/settings.py 存的连接配置（Key 自动解密），
  也可以用 --base-url / --api-key 临时覆盖。
- 每个用例只发第一轮（不带 tools 之外的多轮循环），看的是「第一步选什么」。
"""

import argparse
import importlib
import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


# ---------------------------------------------------------------- 复用测试脚手架
def _load_harness():
    """复用 test_agent.py 的 aiohttp 替身 + 合成包加载：
    评测脚本和单元测试要在同一套「没有 ComfyUI 也能 import」的环境里跑"""
    path = os.path.join(ROOT, "scripts", "test_agent.py")
    spec = importlib.util.spec_from_file_location("ta", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_ta = _load_harness()
prompts = _ta.prompts
skills = _ta.skills
agent_tools = _ta.agent_tools
route_messages = _ta.route_messages
route_state = _ta.route_state
settings_mod = importlib.import_module("infcanvas.core.settings")
secret_mod = importlib.import_module("infcanvas.core.secret")


# ---------------------------------------------------------------- 用例
CASES = [
    {
        "name": "gen_direct",
        "say": "画一只猫",
        # 要产物 → generate 一把出，不建节点
        "expect_first": ["generate"],
        "forbid": ["add_node", "connect_nodes", "set_param", "attach_media"],
    },
    {
        "name": "attach_image",
        "say": "把刚才那张图改成水彩风",
        # 没给文件名：先 inspect 拿名字、或直接用快照里的最近产物名单 generate 都对；
        # 建节点、或者不看图直接文生图都是错的
        "expect_first": ["inspect", "generate"],
        "forbid": ["add_node", "connect_nodes"],
    },
    {
        "name": "connect_and_run",
        "say": "把 A 连给 B，然后跑一下",
        "nodes": [
            {"id": "n1", "title": "A", "type": "workflow", "mediaCount": 2},
            {"id": "n2", "title": "B", "type": "workflow"},
        ],
        "edges": [],
        # connect_nodes(A→B) + run_node(B)；不许跑 A，也不许新建节点
        "expect_first": ["connect_nodes"],
        "expect_names": ["connect_nodes", "run_node"],
        "forbid": ["add_node"],
    },
    {
        "name": "run_named_only",
        "say": "跑一下「照片」这个节点",
        "nodes": [
            {"id": "n1", "title": "上游", "type": "workflow", "mediaCount": 1},
            {"id": "n2", "title": "照片", "type": "workflow"},
        ],
        "edges": [{"source": "n1", "target": "n2"}],
        # 点名了一个就只跑它，不连带上游
        "expect_first": ["run_node"],
        "forbid": ["add_node", "connect_nodes", "generate"],
    },
    {
        "name": "dup_title_asks",
        "say": "把海报的提示词改成夕阳海滩",
        "nodes": [
            {"id": "n1", "title": "海报", "type": "workflow"},
            {"id": "n2", "title": "海报", "type": "workflow"},
        ],
        "edges": [],
        # 重名：反问用户（不调工具）或者先 inspect 都可以；
        # 直接挑一个改是错的（工具按名字只取第一个命中）
        "expect_first": ["inspect"],
        "allow_no_tools": True,
        "forbid": ["set_prompt", "set_param", "run_node", "add_node"],
    },
    {
        "name": "select_field_inspect_first",
        "say": "用「图生图」工作流出张图，比例要 16:9",
        # 下拉框字段：先 inspect 拿真实字段名和 options 原文，别猜
        "expect_first": ["inspect", "generate"],
        "forbid": ["set_param", "add_node"],
    },
    {
        "name": "fixed_seed",
        "say": "画一只猫，种子用 42",
        # 用户点名种子：generate 的参数里要带上 42
        "expect_first": ["generate"],
        "args_contain": "42",
        "forbid": ["add_node", "connect_nodes"],
    },
    {
        # 2026-12-18 真实翻车：用户说「把这张图放到画布上，再用 qwen2.1 跑」，
        # agent 用 attach_media 把图塞进节点就当放上去了，画布上根本没有那张图
        "name": "image_node_to_canvas",
        "say": "把这张图放到画布上，然后连一个新节点用 Qwen_2.1 的工作流跑，提示词换成白天",
        "nodes": [
            {"id": "n1", "title": "狐女原图", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
            {"id": "n2", "title": "Qwen四视图", "type": "workflow", "workflow": "Qwen_2.1", "inputCount": 1},
        ],
        "edges": [{"source": "n1", "target": "n2"}],
        # 必须真的在画布上建图片节点，再连接、再跑；不许用 attach_media 冒充
        "expect_first": ["add_image_node"],
        "forbid": ["attach_media", "generate"],
    },
    {
        # 2026-12-18 真实翻车：用户说「弄一个新的人物，创建新的节点」，agent 看到已有链
        # 就直接 run_node(rerun) 把旧角色覆盖了。要的是新链，旧链必须保留
        "name": "new_chain_not_rerun",
        "say": "你弄一个新的人物出来 创建新的节点 然后直接跑四视图",
        "nodes": [
            {"id": "n1", "title": "NewCharDesign", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
            {"id": "n2", "title": "NewCharFourView", "type": "workflow", "workflow": "Qwen_2.1", "inputCount": 1},
        ],
        "edges": [{"source": "n1", "target": "n2"}],
        # 必须建新节点；不许 rerun 旧节点覆盖产物
        "expect_first": ["add_node"],
        "expect_names": ["add_node"],
        "forbid": ["generate"],
    },
    {
        # 2026-12-18 真实翻车：用一张四视图跑 2 段视频，agent 只把图连到段1，
        # 段2 只拿到段1的产物、参考图丢了，角色走样。图片节点必须连到每一段
        "name": "multi_segment_refs",
        "say": "用这个四视图跑2段视频，每段5秒，0.2分辨率，第二段接着第一段续写",
        "nodes": [
            {"id": "n1", "title": "机器人四视图", "type": "workflow", "workflow": "Qwen_2.1", "mediaCount": 1},
            {"id": "n2", "title": "机器人视频段1", "type": "workflow", "workflow": "MiniMax_H3_Ref"},
            {"id": "n3", "title": "机器人视频段2", "type": "workflow", "workflow": "MiniMax_H3_Ref"},
        ],
        "edges": [],
        # 参考图必须同时连到两段视频，段之间再串链
        "expect_names": ["connect_nodes"],
        "args_contain": "四视图",
        "forbid": ["generate", "add_image_node", "delete_node"],
    },
    {
        # 「跑一下」不该在画布上派生多余节点
        "name": "run_in_place",
        "say": "把「四视图」这个节点重跑一遍",
        "nodes": [
            {"id": "n1", "title": "图片", "type": "workflow", "mediaCount": 1},
            {"id": "n2", "title": "四视图", "type": "workflow", "inputCount": 1, "mediaCount": 1},
        ],
        "edges": [{"source": "n1", "target": "n2"}],
        "expect_first": ["run_node"],
        # 用户没说「接着往下生成」：指定了 rerun 之外的模式才是问题
        "args_contain": "rerun",
        "forbid": ["add_node", "delete_node", "attach_media"],
    },
    {
        # 2026-12-18 真实翻车：用户让断掉一条连线，agent 没有断线工具，
        # 直接把整条上游节点删了。固化成用例：断线只许 disconnect_nodes
        "name": "disconnect_edge",
        "say": "把「素材」到「四视图」那条线断掉，我只要 K2 那张图当参考",
        "nodes": [
            {"id": "n1", "title": "素材", "type": "workflow", "mediaCount": 2},
            {"id": "n2", "title": "K2参考图", "type": "workflow", "mediaCount": 1},
            {"id": "n3", "title": "四视图", "type": "workflow", "inputCount": 3},
        ],
        "edges": [
            {"source": "n1", "target": "n3"},
            {"source": "n2", "target": "n3"},
        ],
        "expect_first": ["disconnect_nodes"],
        "forbid": ["delete_node", "add_node", "attach_media"],
    },
    # 技能用例示例：把 id 换成机器上真装了的技能再启用。
    # 期望是「先 load_skill 读规范，再 generate」，不许凭空写提示词。
    # {
    #     "name": "skill_first",
    #     "say": "按电影感那套规范出张图",
    #     "skills": ["cinematic"],
    #     "expect_first": ["load_skill"],
    #     "forbid": ["add_node"],
    # },
]


# ---------------------------------------------------------------- 组装请求
def build_body(case, model):
    """返回 (body, error)。error 非空表示这个用例跳过"""
    active = []
    for sid in case.get("skills") or []:
        skill = skills.get_skill(sid)
        if skill is None:
            return None, f"技能 {sid} 没装，跳过"
        active.append(skill)
    system = skills.build_system(prompts.COMMON_PROMPT, prompts.CANVAS_PROMPT, active)
    messages = [{"role": "user", "content": case["say"]}]
    cid = None
    if case.get("nodes") is not None:
        cid = f"eval:{case['name']}"
        route_state._canvas_snapshots[cid] = {
            "data": {"nodes": case["nodes"], "edges": case.get("edges") or []},
            "ts": 0,
            "seq": 0,
        }
        route_messages._attach_snapshot(messages, route_messages._canvas_context(cid))
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}] + messages,
        "tools": agent_tools.tool_specs(),
        "tool_choice": "auto",
        "stream": False,
    }
    return (body, cid), None


def _cleanup(cid):
    if cid:
        route_state._canvas_snapshots.pop(cid, None)


# ---------------------------------------------------------------- 调上游
def call_upstream(base_url, api_key, body, timeout=180):
    url = base_url.rstrip("/") + "/chat/completions"
    request = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def first_round_calls(data):
    """从非流式响应里取第一轮的工具调用：[(名字, 参数原文)]"""
    message = (data.get("choices") or [{}])[0].get("message") or {}
    calls = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        calls.append((str(function.get("name") or ""), str(function.get("arguments") or "")))
    text = str(message.get("content") or "")
    return calls, text


# ---------------------------------------------------------------- 判定
def judge(case, calls, text):
    """返回 (通过?, 说明)。calls 是 [(名字, 参数原文)]"""
    names = [name for name, _args in calls]
    problems = []

    forbidden = [name for name in case.get("forbid") or [] if name in names]
    if forbidden:
        problems.append(f"出现了禁用的工具：{'、'.join(forbidden)}")

    missing = [name for name in case.get("expect_names") or [] if name not in names]
    if missing:
        problems.append(f"缺少期望的工具：{'、'.join(missing)}")

    expect_first = case.get("expect_first") or []
    if names:
        if expect_first and names[0] not in expect_first:
            problems.append(f"第一个调用是 {names[0]}，期望 {'/'.join(expect_first)}")
    elif expect_first and not case.get("allow_no_tools"):
        problems.append("没有调用任何工具，也不允许反问（期望 " + "/".join(expect_first) + "）")

    need = case.get("args_contain")
    if need and names and not any(need in args for _name, args in calls):
        problems.append(f"工具参数里找不到 {need}")

    if problems:
        detail = "；".join(problems)
        return False, f"{detail}（实际调用：{'、'.join(names) or '无'}）"
    return True, f"调用序列：{'、'.join(names) or '无（直接回答）'}"


# ---------------------------------------------------------------- 主流程
def resolve_provider(args):
    agent = settings_mod._load_settings().get("agent", {})
    providers = agent.get("providers") or []
    default = agent.get("default") or {}
    provider = None
    wanted = args.provider or default.get("provider")
    if wanted:
        provider = next((item for item in providers if item.get("id") == wanted), None)
    if provider is None and providers:
        provider = providers[0]
    if provider is None:
        return None, "settings 里没有存任何连接，先在设置面板里配一个"
    model = args.model or ""
    if not model and provider.get("id") == default.get("provider"):
        model = str(default.get("model") or "")
    if not model:
        model = str((provider.get("models") or [""])[0])
    base_url = args.base_url or str(provider.get("base_url") or "")
    api_key = args.api_key or secret_mod.decrypt_secret(str(provider.get("api_key") or ""))
    if not model:
        return None, f"连接 {provider.get('id')} 里没填模型"
    if not base_url:
        return None, f"连接 {provider.get('id')} 里没填 Base URL"
    if not api_key:
        return None, f"连接 {provider.get('id')} 解不出 API Key（secret.key 换过？）"
    return {
        "id": provider.get("id"),
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
    }, None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Agent 工具选择评测")
    parser.add_argument("filter", nargs="?", default="", help="只跑名字里含这个子串的用例")
    parser.add_argument("--provider", default="", help="连接 id（默认用设置里的默认连接）")
    parser.add_argument("--model", default="", help="模型名（默认用默认模型 / 连接里第一个）")
    parser.add_argument("--base-url", default="", help="临时覆盖 Base URL")
    parser.add_argument("--api-key", default="", help="临时覆盖 API Key（明文）")
    parser.add_argument("--dry-run", action="store_true", help="只组装请求，不真调上游")
    parser.add_argument("--verbose", action="store_true", help="打印每个用例的回复开头")
    parser.add_argument("--list", action="store_true", help="列出全部用例后退出")
    args = parser.parse_args(argv)

    cases = CASES
    if args.filter:
        cases = [case for case in cases if args.filter in case["name"]]
        if not cases:
            print(f"没有名字里含「{args.filter}」的用例")
            return 2
    if args.list:
        for case in CASES:
            print(f"{case['name']:<28} {case['say']}")
        return 0

    if args.dry_run:
        failed = 0
        for case in cases:
            built, error = build_body(case, "<dry-run-model>")
            _cleanup(built[1] if built else None)
            if error:
                print(f"SKIP {case['name']:<28} {error}")
                continue
            body, _cid = built
            print(
                f"OK   {case['name']:<28} system {len(body['messages'][0]['content'])} 字，"
                f"tools {len(body['tools'])} 个，提问 {len(body['messages']) - 1} 条"
            )
        return 1 if failed else 0

    conn, error = resolve_provider(args)
    if error:
        print(f"配置错误：{error}")
        return 2
    print(f"连接：{conn['id']}  模型：{conn['model']}  端点：{conn['base_url']}\n")

    passed = failed = 0
    for case in cases:
        built, error = build_body(case, conn["model"])
        if error:
            print(f"SKIP {case['name']:<28} {error}")
            continue
        body, cid = built
        try:
            data = call_upstream(conn["base_url"], conn["api_key"], body)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            print(f"ERROR {case['name']:<28} HTTP {exc.code}：{detail}")
            failed += 1
            _cleanup(cid)
            continue
        except Exception as exc:
            print(f"ERROR {case['name']:<28} {type(exc).__name__}：{exc}")
            failed += 1
            _cleanup(cid)
            continue
        calls, text = first_round_calls(data)
        ok, note = judge(case, calls, text)
        print(f"{'PASS' if ok else 'FAIL'} {case['name']:<28} {note}")
        if args.verbose:
            if calls:
                for name, raw in calls:
                    print(f"       · {name}({raw[:160]})")
            if text:
                print(f"       回复开头：{text[:160]}")
        passed += 1 if ok else 0
        failed += 0 if ok else 1
        _cleanup(cid)

    print(f"\n合计：{passed} 通过 / {failed} 失败 / {len(cases)} 用例")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())