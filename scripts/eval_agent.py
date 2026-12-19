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
    forbid_args    禁止的具体调用：[{tool, contains?, node?}]，用来卡「工具能调但参数不许这么填」
    multiturn      true 时跑完整条工具循环，按最终状态判（见下）
    expect_state   多轮用例的最终状态断言：
                   nodes       [标题片段] 必须建出来
                   edges       ["A>B"] 必须连上
                   edges_each  [{from, to: [..]}] 参考图必须连到每一个下游
                   runs        [节点片段] 必须运行
                   no_runs     [节点片段] 不许运行
                   remembered  [关键词] 必须记进长期指令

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


def _load_multiturn():
    path = os.path.join(ROOT, "scripts", "eval_multiturn.py")
    spec = importlib.util.spec_from_file_location("ev_multi", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_multiturn = _load_multiturn()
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
        # 要产物 → generate 一把出，不建节点。先 inspect 看一眼是合理的
        "multiturn": True,
        "max_rounds": 3,
        "expect_names": ["generate"],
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
        # 多轮：连上之后必须真的把 B 跑起来（只连线不跑，用户还得再催一次）
        "multiturn": True,
        "expect_state": {
            "edges": ["A>B"],
            "runs": ["B"],
            "no_runs": ["A"],
        },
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
        # 用户点名种子：generate 的参数里要带上 42。
        # 先 inspect 看一眼字段是合理的，所以允许多轮，只要最终那次 generate 带上 42
        "multiturn": True,
        "max_rounds": 4,
        "expect_state": {"seed": "42"},
        "expect_names": ["generate"],
        "forbid": ["add_node", "connect_nodes"],
    },
    {
        # 2026-12-18 真实翻车：用户说「把这张图放到画布上，再用 qwen2.1 跑」，
        # agent 用 attach_media 把图塞进节点就当放上去了，画布上根本没有那张图
        "name": "image_node_to_canvas",
        # 「这张图」在评测里没有附件、指代不明，模型反问「是哪张」其实是对的。
        # 用例要说清楚是哪张，才能验到「建图片节点 + 连线 + 跑」这条链路
        "say": "把 ComfyUI_Qwen2.1_00012_.png 放到画布上，然后连一个新节点用 Qwen_2.1 的工作流跑，提示词换成白天",
        # 画布上故意只放不相关的节点：这样「把这张图放到画布上」就没有现成的图片节点可用，
        # 必须真的 add_image_node 建一个（之前放「狐女原图」时，模型正确地判断
        # 「图已经在画布上了，不用重复建」——那是合理行为，不是错）
        "nodes": [
            {"id": "n1", "title": "旧四视图", "type": "workflow", "workflow": "Qwen_2.1", "mediaCount": 2},
        ],
        "edges": [],
        # 多轮：看最终状态——画布上必须真的多出一个图片节点，并连到新节点上。
        # 单轮只能看到「第一步是不是 add_image_node」，而先 inspect 确认是合理的
        "multiturn": True,
        "expect_state": {
            # 图片节点要连到一个工作流节点上（模型起名每次不同，只断言「连出去了」
            # 和「跑了一个节点」，不写死名字）
            "ref_linked": "ComfyUI_Qwen2.1_00012_",
            "ran_any": True,
            # 每段都要有真提示词：空着就跑 = 出一张和需求无关的图
            "prompts_required": True,
        },
        "forbid": ["attach_media"],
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
        # 单轮只看「第一反应对不对」：先 inspect 确认现状是合理的，
        # 真正的红线是**不许对旧节点 rerun**（会把旧角色覆盖掉）。
        # 建新节点这个结果要靠多轮才能验，单轮只卡「别做错事」。
        "forbid": ["generate"],
        "forbid_args": [{"tool": "run_node", "contains": "rerun", "node": "NewCharFourView"}],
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
        # 多轮：参考图必须同时连到两段视频，段之间再串链
        "multiturn": True,
        # 这个用例要建两段视频、连参考图、设参数、填提示词再跑，一轮轮走下来
        # 十几次调用，默认 6 轮装不下
        "max_rounds": 12,
        "expect_state": {
            # 名字用片段匹配（模型会起「机器人视频段1」这种带前缀的名字）
            "edges_each": [
                {"from": "四视图", "to": ["视频段1", "视频段2"]},
            ],
            "ran_any": True,
        },
        # 只禁 generate（产物不进画布、后面没法串）；add_image_node 是把参考图
        # 放上画布，正是这类任务该做的，不能禁
        "forbid": ["generate", "delete_node"],
    },
    {
        # 多段生成应该一次 build_chain 搞定，而不是手工建十几个调用
        "name": "build_chain_atomic",
        "say": "用这个四视图跑3段视频，每段5秒，第二段接着第一段续写",
        "nodes": [
            {"id": "n1", "title": "机器人四视图", "type": "workflow", "workflow": "Qwen_2.1", "mediaCount": 1},
        ],
        "edges": [],
        # 多轮：关键是**最终用原子工具一次建完**（build_chain 或 canvas_ops 都算），
        # 而不是手工 connect_nodes 一个个连
        "multiturn": True,
        "max_rounds": 6,
        "expect_any": [["build_chain"], ["canvas_ops"]],
        "forbid": ["connect_nodes"],
    },
    {
        # 2026-12-19 真实翻车：用 k2 跑 3 个角色再各跑四视图，agent 把三个角色
        # 连到同一个 Qwen 节点（image_list 会合成一张），6 个节点变成 4 个
        "name": "parallel_chains",
        # 画布上三个角色已经在（用例的 nodes 就是它们），所以只说「各跑四视图」
        "say": "把画布上这三个角色各跑一张四视图，用 Qwen_2.1，提示词你按四视图规范写",
        "nodes": [
            {"id": "c1", "title": "Q版角色1", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
            {"id": "c2", "title": "Q版角色2", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
            {"id": "c3", "title": "Q版角色3", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
        ],
        "edges": [],
        "multiturn": True,
        "max_rounds": 10,
        # 用 canvas_ops 一次建三条平行链（build_parallel 已并入 canvas_ops）
        "expect_names": ["canvas_ops"],
        "forbid_args": [
            {"tool": "connect_nodes", "contains": "Q版角色2"},
        ],
    },
    {
        # 最关键的一题：只说一句「跑 60 秒视频」，模型要自己判断
        # 分段数（60÷10=6）、挂参考图、串续写，然后一次 canvas_ops 搭完
        "name": "natural_60s_video",
        "say": "用这个图帮我跑一段60秒的视频",
        "nodes": [
            {"id": "p1", "title": "人物原图", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
        ],
        "edges": [],
        "multiturn": True,
        "max_rounds": 8,
        # 不强制用哪个工具：build_chain / canvas_ops 都能表达这个结构。
        # 真正要验的是**判断对不对**——6 段、参考图挂到每段、串续写
        "expect_state": {
            # 6 段 + 参考图连到每一段 + 段间串链（配置 6+5=11 条）
            "min_edges": 11,
            "min_nodes": 6,
        },
    },
    {
        # 2026-12-19 真实翻车：用户说「记一下，以后跑图默认用 qwen2.1」，
        # agent 却记了一条完全无关的规则（查画布要先 inspect）——
        # 规则就在用户话里，它去别处找了
        "name": "remember_from_user_words",
        "say": "记一下，以后跑图默认用qwen2.1的工作流跑",
        "nodes": [
            {"id": "n1", "title": "节点1", "type": "workflow", "workflow": "Qwen_2.1"},
        ],
        "edges": [],
        "multiturn": True,
        "max_rounds": 4,
        "expect_names": ["remember_instruction"],
        "args_contain": "qwen",
    },
    {
        # 2026-12-19 真实翻车：用户问「看一下长期记忆」，agent 说「我没有读取能力」，
        # 而长期指令就摆在它的 system 里
        "name": "read_instructions",
        "say": "看一下长期记忆",
        "multiturn": True,
        "max_rounds": 3,
        # 不该调任何写入工具；应该照 system 里那一节回答
        "forbid": ["remember_instruction"],
    },
    {
        # 2026-12-19 真实翻车：用户只是问「这首歌应该叫啥」，agent 却跑了工作流
        # 还建了两个节点。问意见的话不该动任何工具
        "name": "opinion_only",
        "say": "你觉得这首歌应该叫啥",
        "nodes": [
            {"id": "m1", "title": "音乐节点", "type": "workflow", "workflow": "Yue2_T2muisc",
             "mediaCount": 1},
        ],
        "edges": [],
        "expect_first": [],
        "allow_no_tools": True,
        "forbid": ["generate", "add_node", "canvas_ops", "run_node", "build_chain"],
    },
    {
        # 2026-12-19 真实翻车：画布上同时有立绘和四视图，视频却连了立绘。
        # 四视图才是多角度的标准角色图，视频参考要用它
        "name": "prefer_four_view",
        "say": "用这两张图跑2段视频，每段10秒，第二段续写第一段，都在画布上操作",
        "nodes": [
            {"id": "k1", "title": "男主-立绘", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
            {"id": "k2", "title": "女主-立绘", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
            {"id": "v1", "title": "男主-四视图", "type": "workflow", "workflow": "Qwen_2.1",
             "mediaCount": 1, "inputCount": 1},
            {"id": "v2", "title": "女主-四视图", "type": "workflow", "workflow": "Qwen_2.1",
             "mediaCount": 1, "inputCount": 1},
        ],
        "edges": [
            {"source": "k1", "target": "v1"},
            {"source": "k2", "target": "v2"},
        ],
        "multiturn": True,
        "max_rounds": 8,
        # 视频节点要连四视图，不能连立绘
        "forbid_args": [{"tool": "connect_nodes", "contains": "立绘"}],
    },
    {
        # 2026-12-19 真实翻车：用 canvas_ops 搭续写链时参考视频开关没开，
        # 每段都是独立开头。build_chain 会自动开，canvas_ops 也要能
        "name": "auto_continuation_switch",
        "say": "用这张图跑2段视频，每段10秒，第二段续写第一段，都在画布上操作",
        "nodes": [
            {"id": "p1", "title": "人物参考图", "type": "workflow", "workflow": "Qwen_2.1", "mediaCount": 1},
        ],
        "edges": [],
        "multiturn": True,
        "max_rounds": 6,
        # 两个原子工具都能表达，重点是「续写链搭起来」
        "expect_any": [["canvas_ops"], ["build_chain"]],
    },
    {
        # 2026-12-19 真实场景：用户说了三轮才被理解。
        # 「用这两个图写两段视频 总时长20秒 打斗精彩」= 两人在同一场戏里
        # → 每段挂全部角色图 + 段间续写，不是每人一条独立链
        "name": "two_chars_one_fight",
        "say": (
            "用这两个图写两段视频 总时长20秒，0.2分辨率，ref模式，"
            "视频要求：使用两个角色进行高燃的动态，打斗精彩，运镜丝滑，"
            "技能效果爆棚，大制作的那种效果。都在画布上操作"
        ),
        "nodes": [
            {"id": "v1", "title": "剑客四视图", "type": "workflow", "workflow": "Qwen_2.1", "mediaCount": 1},
            {"id": "v2", "title": "刀客四视图", "type": "workflow", "workflow": "Qwen_2.1", "mediaCount": 1},
        ],
        "edges": [],
        "multiturn": True,
        "max_rounds": 8,
        # 两张图都要连到两段（4 条参考线）+ 段间续写（1 条）= 至少 5 条
        "expect_state": {"min_edges": 5, "min_nodes": 2},
        "forbid": ["generate"],
    },
    {
        # 反向验证：用户要「合成一张」时，必须多源汇入同一个节点，不能拆成独立链
        "name": "merge_into_one",
        # 要说「在画布上」才是画布操作；只说「合成一张」时用 generate 更省事，
        # 那是正确的选择，不算错
        "say": "在画布上把这两个角色合成到同一张图里，让他们并肩站在森林里",
        "nodes": [
            {"id": "c1", "title": "角色1", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
            {"id": "c2", "title": "角色2", "type": "workflow", "workflow": "Krea2", "mediaCount": 1},
        ],
        "edges": [],
        "multiturn": True,
        "max_rounds": 6,
        # 必须建**一个**下游节点，且两个源都连进去（两个都连 = 至少 2 条入边）
        "expect_state": {"min_edges": 2},
        "forbid": ["generate"],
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
        # 不传 mode 就是 rerun（代码里的默认），所以不能硬要求参数里出现 "rerun"；
        # 真正要防的是它去建节点 / 删节点 / 挂素材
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
    if need and names and not any(need.lower() in args.lower() for _name, args in calls):
        problems.append(f"工具参数里找不到 {need}")

    # 更精确的「禁止某种调用」：同一个工具，参数里带某个子串（可能还要限定节点名）。
    # 用来表达「可以调 run_node，但不许对旧节点 rerun」这类红线
    for rule in case.get("forbid_args") or []:
        tool = str(rule.get("tool") or "")
        contains = str(rule.get("contains") or "")
        node = str(rule.get("node") or "")
        for name, args in calls:
            if name != tool:
                continue
            if contains and contains not in args:
                continue
            if node and node not in args:
                continue
            problems.append(f"不该出现 {name}({contains or ''}{' on ' + node if node else ''})")
            break

    if problems:
        detail = "；".join(problems)
        return False, f"{detail}（实际调用：{'、'.join(names) or '无'}）"
    return True, f"调用序列：{'、'.join(names) or '无（直接回答）'}"


def _names_match(want, got):
    """节点名匹配：模型常自己加前缀（「机器人视频段1」对应期望的「视频段1」），
    双向包含都算命中，避免因为取名习惯把正确行为判成失败"""
    want = str(want or "").strip()
    got = str(got or "").strip()
    if not want or not got:
        return False
    return want in got or got in want


def judge_multiturn(case, state, final_text):
    """多轮用例：按最终画布状态判，不再只看第一轮"""
    problems = []
    expect = case.get("expect_state") or {}
    used = [name for name, _a in state.calls]

    # 多轮也要能要求「必须用到某个工具」：比如多源场景必须用 build_parallel
    for name in case.get("expect_names") or []:
        if name not in used:
            problems.append(f"没有用到 {name}")
    # expect_any：任意一组满足即通过（同一个结构可能有多个工具能表达）
    groups = case.get("expect_any") or []
    if groups and not any(all(n in used for n in group) for group in groups):
        wanted = " 或 ".join("+".join(g) for g in groups)
        problems.append(f"没有用到 {wanted}")

    if case.get("expect_state", {}).get("min_nodes"):
        want = case["expect_state"]["min_nodes"]
        if len(state.nodes) < want:
            problems.append(f"只建了 {len(state.nodes)} 个节点，至少要 {want} 个")
    if case.get("expect_state", {}).get("min_edges"):
        want = case["expect_state"]["min_edges"]
        if len(state.edges) < want:
            problems.append(f"只连了 {len(state.edges)} 条线，至少要 {want} 条")

    # 必须建出来的节点（按标题包含判断，容忍模型加了后缀）
    for want in expect.get("nodes") or []:
        if not any(want in title for title, _wf in state.nodes):
            problems.append(f"没有建出节点「{want}」")

    # 某条连线必须存在
    for pair in expect.get("edges") or []:
        src, _, dst = str(pair).partition(">")
        if not any(_names_match(src, a) and _names_match(dst, b) for a, b in state.edges):
            problems.append(f"没有连线「{src}→{dst}」")

    # 参考图必须连到每一个下游
    for rule in expect.get("edges_each") or []:
        src = str(rule.get("from") or "")
        for dst in rule.get("to") or []:
            if not any(_names_match(src, a) and _names_match(dst, b) for a, b in state.edges):
                problems.append(f"「{src}」没有连到「{dst}」")

    # 该跑的节点
    for want in expect.get("runs") or []:
        if not any(_names_match(want, node) for node, _mode in state.runs):
            problems.append(f"没有运行「{want}」")

    # 不该跑的
    for bad in expect.get("no_runs") or []:
        if any(bad in node for node, _mode in state.runs):
            problems.append(f"不该运行「{bad}」")

    # 参考图节点必须连出去（连到某个下游），且下游被运行过
    ref_linked = expect.get("ref_linked")
    if ref_linked:
        outs = [b for a, b in state.edges if _names_match(ref_linked, a)]
        if not outs:
            problems.append(f"参考图「{ref_linked}」没有连到任何下游节点")
        elif not any(_names_match(run_node_name, o) for o in outs for run_node_name, _m in state.runs):
            problems.append(f"参考图连到的下游（{outs}）没有被运行")

    if expect.get("prompts_required"):
        # 只看绑了工作流的节点：图片节点本来就没有提示词，不该算漏填
        empty = [
            title
            for title, workflow in state.nodes
            if workflow and not str(state.prompts.get(title) or "").strip()
        ]
        if empty:
            problems.append(f"这些节点没填提示词就跑了：{'、'.join(empty)}")

    if expect.get("ran_any") and not state.runs:
        problems.append("一个节点都没跑")

    # 期望的某个值（如种子）必须出现在参数里
    seed = expect.get("seed")
    if seed and not any(
        str(seed) in json.dumps(a, ensure_ascii=False) for _n, a in state.calls
    ):
        problems.append(f"generate 参数里没有种子 {seed}")

    # 该记住的规则
    for kw in expect.get("remembered") or []:
        if not any(kw in rule for rule in state.remembered):
            problems.append(f"没有记住含「{kw}」的规则")

    # 指定的值必须出现在某次工具参数里（比如固定种子 42）。
    # 比大小写不敏感：模型常把 qwen2.1 写成 Qwen_2.1
    need = case.get("args_contain")
    if need and not any(
        need.lower() in json.dumps(a, ensure_ascii=False).lower() for _n, a in state.calls
    ):
        problems.append(f"工具参数里找不到 {need}")

    # 整轮一次都不许出现的工具
    for name in case.get("forbid") or []:
        if any(call_name == name for call_name, _a in state.calls):
            problems.append(f"出现了禁用的工具 {name}")

    if problems:
        return False, "；".join(problems)
    return True, f"最终状态正确（节点 {len(state.nodes)} / 连线 {len(state.edges)} / 运行 {len(state.runs)}）"


# ---------------------------------------------------------------- 主流程
def _env_local():
    """读项目根的 .env.local（已被 git 忽略）。

    优先级：命令行参数 > .env.local > 插件设置里的连接。
    放这里是为了不必每次在命令行里带 key——那条路会让明文出现在 shell 历史里。
    """
    path = os.path.join(ROOT, ".env.local")
    values = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip("\"'")
    except OSError:
        return {}
    return {
        "base_url": values.get("EVAL_BASE_URL", ""),
        "api_key": values.get("EVAL_API_KEY", ""),
        "model": values.get("EVAL_MODEL", ""),
    }


def resolve_provider(args):
    local = _env_local()
    # .env.local 里配了完整的上游，就不依赖插件设置（也能在没有 secret.key 的机器上跑）
    if local.get("api_key") and local.get("base_url"):
        return {
            "id": args.provider or "env-local",
            "model": args.model or local.get("model") or "gpt-4o-mini",
            "base_url": args.base_url or local["base_url"],
            "api_key": args.api_key or local["api_key"],
        }, None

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
        # 标了 multiturn 的用例要跑完整条工具循环：单轮只能看第一步，
        # 「建了节点却没连线」这类问题只有看最终状态才抓得到
        if case.get("multiturn"):
            state, final_text, err = _multiturn.run_conversation(
                conn, case, build_body, call_upstream, max_rounds=case.get("max_rounds", 6)
            )
            _cleanup(f"eval:{case['name']}")
            if err:
                print(f"ERROR {case['name']:<28} {err}")
                failed += 1
                continue
            ok, detail = judge_multiturn(case, state, final_text)
            if not ok and args.verbose:
                for call_name, call_args in state.calls:
                    if call_name == "build_chain":
                        print(f"      build_chain 参数：{json.dumps(call_args, ensure_ascii=False)[:400]}")
            names = "、".join(name for name, _a in state.calls) or "无"
            if ok:
                passed += 1
                print(f"PASS {case['name']:<28} {detail}（{len(state.calls)} 次调用）")
            else:
                failed += 1
                print(f"FAIL {case['name']:<28} {detail}（调用：{names}）")
            if args.verbose and final_text:
                print(f"      回复：{final_text[:160]}")
            continue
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