#!/usr/bin/env python3
"""AI 助手相关的单元测试（纯函数 + 会话合并 + 回合互斥）。

用法（插件根目录下）：

    python3 scripts/test_agent.py
    python3 scripts/test_agent.py -v
    python3 scripts/test_agent.py AgentToolTests.test_fit_field_value

为什么放在 scripts/：它和 verify_backend.py 一样是开发用脚本，
不随 Registry 发布（见 .comfyignore）；ComfyUI 运行时也不会加载它。

这里不依赖真实的 aiohttp / ComfyUI：aiohttp 用最小替身，
会话目录指到临时目录，素材目录也临时造。测试要能在没有 ComfyUI 的机器上跑。
"""

import asyncio
import importlib
import inspect
import json
import os
import re
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


# ---------------------------------------------------------------- 最小依赖替身
def _install_aiohttp_stub():
    """没有 aiohttp 时装一个只够 import 的替身（有就什么都不做）"""
    try:
        import aiohttp  # noqa: F401
        import aiohttp.web  # noqa: F401

        return False
    except ImportError:
        pass

    pkg = types.ModuleType("aiohttp")

    class ClientTimeout:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class ClientSession:
        def __init__(self, *args, **kwargs):
            pass

    class ClientError(Exception):
        pass

    class WSMsgType:
        TEXT = 1
        BINARY = 2
        CLOSED = 3
        CLOSING = 4
        ERROR = 5

    pkg.ClientTimeout = ClientTimeout
    pkg.ClientSession = ClientSession
    pkg.ClientError = ClientError
    pkg.WSMsgType = WSMsgType

    web = types.ModuleType("aiohttp.web")

    class Response:
        def __init__(self, data, status=200):
            self.data = data
            self.status = status

        @property
        def text(self):
            return json.dumps(self.data, ensure_ascii=False)

    class StreamResponse:
        def __init__(self, *args, **kwargs):
            self.frames = []

        async def prepare(self, request):
            return None

        async def write(self, data):
            self.frames.append(data)

        async def write_eof(self):
            return None

    def json_response(data, status=200):
        return Response(data, status)

    web.Response = Response
    web.StreamResponse = StreamResponse
    web.json_response = json_response
    web.static = lambda *args, **kwargs: None
    for method in ("get", "post", "put", "delete", "patch"):
        setattr(web, method, lambda *args, **kwargs: None)

    pkg.web = web
    sys.modules["aiohttp"] = pkg
    sys.modules["aiohttp.web"] = web
    return True


_install_aiohttp_stub()


def _load_package():
    """插件目录名带连字符，用一个只有 __path__ 的合成包把相对导入接上。

    不执行插件根的 __init__.py：它会在 import 时尝试注册 ComfyUI 路由，
    在装了 ComfyUI 的机器上跑测试会给活着的实例重复挂路由。
    """
    if "infcanvas" in sys.modules:
        return
    package = types.ModuleType("infcanvas")
    package.__path__ = [ROOT]
    sys.modules["infcanvas"] = package


_load_package()

agent_sessions = importlib.import_module("infcanvas.core.agent.sessions")
skills = importlib.import_module("infcanvas.core.agent.skills")
agent_routes = importlib.import_module("infcanvas.routes.agent")
route_sessions = importlib.import_module("infcanvas.routes.agent.sessions")
route_messages = importlib.import_module("infcanvas.routes.agent.messages")
route_chat = importlib.import_module("infcanvas.routes.agent.chat")
route_state = importlib.import_module("infcanvas.routes.agent.state")
route_snapshot = importlib.import_module("infcanvas.routes.agent.snapshot")
agent_tools = importlib.import_module("infcanvas.core.agent.tools")
# 工具白名单住在 specs 里，tools 包只负责转发分发逻辑
specs_mod = importlib.import_module("infcanvas.core.agent.tools.specs")
instructions_mod = importlib.import_module("infcanvas.core.agent.instructions")
agent_tool_read = importlib.import_module("infcanvas.core.agent.tools.read")
agent_tool_generate = importlib.import_module("infcanvas.core.agent.tools.generate")
media = importlib.import_module("infcanvas.core.media")
prompts = importlib.import_module("infcanvas.core.agent.prompt")


class FakeRequest:
    """只实现 handler 用到的那几个方法"""

    def __init__(self, payload=None, match=None, query=None):
        self.payload = payload
        self.match_info = match or {}
        self.query = query or {}
        self.url = types.SimpleNamespace(origin=lambda: "http://127.0.0.1:8188")

    async def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def run(coro):
    return asyncio.run(coro)


def message(uid, text, ts=0, role="user"):
    item = {"role": role, "text": text, "uid": uid}
    if ts:
        item["ts"] = ts
    return item


# ---------------------------------------------------------------- 工具取值
class AgentToolTests(unittest.TestCase):
    def test_fit_field_value_select(self):
        field = {
            "type": "select",
            "label": "比例",
            "options": ["16:9 (Widescreen)", "9:16 (Portrait)"],
        }
        # 原文
        self.assertEqual(agent_tools._fit_field_value(field, "16:9 (Widescreen)"), ("16:9 (Widescreen)", None))
        # 忽略大小写 / 空格
        self.assertEqual(agent_tools._fit_field_value(field, "16:9(widescreen)"), ("16:9 (Widescreen)", None))
        # 只写前半截且唯一命中
        self.assertEqual(agent_tools._fit_field_value(field, "9:16"), ("9:16 (Portrait)", None))
        # 匹配不上：带合法值报错，不把非法值送出去
        value, problem = agent_tools._fit_field_value(field, "4:3")
        self.assertIsNone(value)
        self.assertIn("只能取", problem)
        self.assertIn("16:9 (Widescreen)", problem)

    def test_fit_field_value_number_and_text(self):
        self.assertEqual(
            agent_tools._fit_field_value({"type": "number", "label": "步数"}, "20"), (20, None)
        )
        self.assertEqual(
            agent_tools._fit_field_value({"type": "slider", "label": "强度"}, "0.5"), (0.5, None)
        )
        value, problem = agent_tools._fit_field_value({"type": "number", "label": "步数"}, "abc")
        self.assertIsNone(value)
        self.assertIn("需要数字", problem)
        self.assertEqual(agent_tools._fit_field_value({"type": "text", "label": "词"}, 12), ("12", None))

    def test_split_think_across_chunks(self):
        buf = {"on": False, "text": ""}
        reasoning, content = route_chat._split_think("", "a<think>b", buf)
        self.assertEqual(reasoning, "a")
        self.assertEqual(content, "")
        self.assertTrue(buf["on"])
        reasoning, content = route_chat._split_think("", "c</think>d", buf)
        self.assertEqual(reasoning, "bc")
        self.assertEqual(content, "d")
        self.assertFalse(buf["on"])
        # 没有思考标签时原样返回，reasoning 通道不受影响
        reasoning, content = route_chat._split_think("在想", "答案", {"on": False, "text": ""})
        self.assertEqual(reasoning, "在想")
        self.assertEqual(content, "答案")

    def test_estimate_tokens(self):
        self.assertEqual(route_messages._estimate_tokens("你好"), 2)
        self.assertEqual(route_messages._estimate_tokens("abcd"), 1)
        self.assertEqual(route_messages._estimate_tokens("你a"), 2)

    def test_ws_url(self):
        self.assertEqual(agent_tools._ws_url("http://127.0.0.1:8188"), "ws://127.0.0.1:8188")
        self.assertEqual(agent_tools._ws_url("https://x.test/"), "wss://x.test")
        self.assertEqual(agent_tools._ws_url("ws://already"), "ws://already")

    def test_sampling_frame(self):
        self.assertEqual(agent_tools._sampling_frame({"value": 3, "max": 10}, "progress"), (3, 10, 30))
        self.assertEqual(
            agent_tools._sampling_frame(
                {"nodes": {"1": {"state": "running", "value": 1, "max": 4}}}, "progress_state"
            ),
            (1, 4, 25),
        )
        self.assertIsNone(agent_tools._sampling_frame({"nodes": {"1": {"state": "finished"}}}, "progress_state"))
        self.assertIsNone(agent_tools._sampling_frame({"value": 1, "max": 0}, "progress"))

    def test_detail_rows_use_each_field_not_the_node(self):
        """同一个节点上有多个字段时，明细要按「节点 + 字段」取值。

        曾经只按 nodeId 索引：一个节点有提示词和种子两个字段时，后一条会盖掉
        前一条，明细表里提示词那一行显示成「种子」、类型变成 random；前端的
        「复制提示词」靠 type 找文本字段，也就跟着找不到（当时靠最长字符串兜底
        才没崩）。这条用例专门盯住那个索引键。
        """
        fields = [
            {"nodeId": "6", "key": "text", "label": "提示词", "type": "text"},
            {"nodeId": "6", "key": "seed", "label": "种子", "type": "random"},
        ]
        detail = agent_tool_generate._detail_of(
            fields,
            {"6": {"text": "一只橘猫", "seed": 42}},
            [],
        )
        rows = {row["key"]: row for row in detail["params"]}
        self.assertEqual(rows["text"]["label"], "提示词")
        self.assertEqual(rows["text"]["type"], "text")
        self.assertEqual(rows["seed"]["label"], "种子")
        self.assertEqual(rows["seed"]["type"], "random")
        # 明细只留参数本身，不再标注「模型指定 / 系统随机」——那个标注对核对参数没帮助
        self.assertNotIn("source", rows["text"])

    def test_parallel_read_only_exposes_inspect(self):
        self.assertTrue(agent_tools.is_parallel_read_tool("inspect"))
        self.assertFalse(agent_tools.is_parallel_read_tool("list_nodes"))

    def test_tool_specs_shape(self):
        names = [spec["function"]["name"] for spec in agent_tools.TOOL_SPECS]
        self.assertEqual(len(names), len(set(names)))
        for expected in ("inspect", "generate", "show_asset", "view_asset", "delete_node"):
            self.assertIn(expected, names)
        # 画布写的三个语义必须分开，别再让模型拿 attach_media 冒充「把图放到画布上」
        for expected in ("place_asset", "attach_media", "connect_nodes", "disconnect_nodes"):
            self.assertIn(expected, names)
            # 写类工具要经前端执行；漏登记的会变成「模型调了但没人做」
            self.assertIn(expected, specs_mod.WRITE_TOOLS)
        narrowed = agent_tools.tool_specs({"inspect"})
        self.assertEqual([s["function"]["name"] for s in narrowed], ["inspect"])

    def test_normalize_image_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_input = media._input_dir
            media._input_dir = lambda: tmp
            try:
                open(os.path.join(tmp, "a.png"), "wb").close()
                workflow = {"1": {"inputs": {"image_paths": "a.png"}}}
                agent_tools._normalize_image_paths(workflow)
                self.assertEqual(workflow["1"]["inputs"]["image_paths"], '["a.png"]')

                # 连线值（[上游节点id, 输出序号]）不能被当成文件名转换
                linked = {"1": {"inputs": {"image_paths": ["2", "0"]}}, "2": {}}
                agent_tools._normalize_image_paths(linked)
                self.assertEqual(linked["1"]["inputs"]["image_paths"], ["2", "0"])

                # 文件不存在：解析成空数组，交给上游报「没有素材」而不是 json 解析错
                missing = {"1": {"inputs": {"image_paths": "nope.png"}}}
                agent_tools._normalize_image_paths(missing)
                self.assertEqual(missing["1"]["inputs"]["image_paths"], "[]")
            finally:
                media._input_dir = old_input

    def test_inspect_canvas_and_node(self):
        snapshot = {
            "nodes": [
                {"id": "n1", "title": "画布", "type": "workflow", "workflow": "wf", "mediaCount": 1, "inputCount": 0},
                {"id": "n2", "title": "下游", "type": "workflow", "workflow": "wf", "mediaCount": 0, "inputCount": 1},
            ],
            "edges": [{"source": "n1", "target": "n2"}],
        }
        old_getter = agent_tool_read._snapshot_getter
        agent_tools.set_snapshot_getter(lambda: snapshot)
        try:
            ok, data = agent_tools._exec_inspect({"targets": ["canvas"]})
            self.assertTrue(ok)
            self.assertEqual(data["count"], 2)
            self.assertEqual(data["connections"], [{"from": "画布", "to": "下游"}])

            ok, data = agent_tools._exec_inspect({"targets": ["node"], "nodes": ["下游"]})
            self.assertTrue(ok)
            self.assertEqual(data["title"], "下游")

            ok, data = agent_tools._exec_inspect({"targets": ["node"], "nodes": ["不存在"]})
            self.assertFalse(ok)
            self.assertIn("当前画布上有", data["error"])
        finally:
            agent_tools.set_snapshot_getter(old_getter)

    def test_inspect_argument_errors(self):
        ok, data = agent_tools._exec_inspect({"targets": ["node"]})
        self.assertFalse(ok)
        self.assertIn("nodes", data["error"])

        ok, data = agent_tools._exec_inspect({"targets": ["nope"]})
        self.assertFalse(ok)
        self.assertIn("可识别", data["error"])

        ok, data = agent_tools._exec_inspect(
            {"targets": ["assets"], "directories": ["input", "output"], "index": 1}
        )
        self.assertFalse(ok)
        self.assertIn("只能配一个目录", data["error"])

    def test_results_note_pins_real_files(self):
        """助手正文里的文件名可能是编的，_results_note 要把真实产物钉进历史"""
        item = {
            "role": "assistant",
            "text": "已生成 ComfyUI_Qwen2.1_00020_.png",
            "results": [
                {
                    "label": "Qwen_2.1",
                    "refs": [
                        {"name": "ComfyUI_Qwen2.1_00017_.png"},
                        {"filename": "ComfyUI_Qwen2.1_00018_.png"},
                        {"note": "没有文件名"},
                    ],
                    "texts": ["反推结果"],
                }
            ],
        }
        note = route_messages._results_note(item)
        self.assertIn("以此为准", note)
        self.assertIn("ComfyUI_Qwen2.1_00017_.png", note)
        self.assertIn("ComfyUI_Qwen2.1_00018_.png", note)
        self.assertIn("文本 1 段", note)
        # 没有 results 的老消息不能凭空多出一段
        self.assertEqual(route_messages._results_note({"role": "assistant", "text": "hi"}), "")

    def test_instructions_block_is_pinned(self):
        """长期指令挂在 system 里，不参与历史压缩"""
        block = route_messages._instructions_block("跑四视图用提示词库")
        self.assertIn("长期指令", block)
        self.assertIn("跑四视图用提示词库", block)
        # 空白不产生空区块（否则每轮 system 都多一截无意义文本）
        self.assertEqual(route_messages._instructions_block("   "), "")
        self.assertEqual(route_messages._instructions_block(None), "")

    def test_instruction_echo_is_dropped(self):
        """用户改了指令后，历史里模型复述的旧版本必须抹掉，否则会和新版本打架"""
        # 典型复述：带编号列清单
        echo = (
            "你目前的长期指令有 2 条，每次对话我都会自动遵守：\n"
            "1. 以后跑图默认使用 Qwen_2.1 工作流\n"
            "2. 以后跑四视图时一律使用提示词库里的「四视图」全文"
        )
        out = route_messages._drop_instruction_echo(echo)
        self.assertNotIn("Qwen_2.1", out)
        self.assertIn("已过期", out)

        # 简短回答也算复述
        short = "你目前的长期指令只有一条：以后跑图默认用 Qwen_2.1"
        self.assertNotIn("Qwen_2.1", route_messages._drop_instruction_echo(short))

        # 正常回复里顺带提一句，不能被误删（那是在汇报工作，不是复述清单）
        normal = (
            "已经把图跑完了，产物在对话里。这次按你之前交代的偏好用了 3:2。"
            + "内容细节就这些。" * 10
        )
        self.assertEqual(route_messages._drop_instruction_echo(normal), normal)

        # 完全无关的消息原样返回
        self.assertEqual(route_messages._drop_instruction_echo("画好了"), "画好了")
        self.assertEqual(route_messages._drop_instruction_echo(""), "")

    def test_user_rule_statement_is_kept_with_caveat(self):
        """用户原话必须保留，只追加一句时效提示。

        2026-12-19 真实翻车：用户说「跑图的话你就用我工作流默认的分辨率就行」，
        嫌确认弹窗太宽点了忽略——规则没进 system，而原话又被这里替换成了
        「请以 system 的长期指令为准」，模型两道都落空，后面又跑了两张 0.5 的图。
        用户原话是事实，不能替用户改写掉。
        """
        f = route_messages._drop_user_rule_statement
        pure = f("以后跑图默认用 Qwen_2.1 工作流")
        # 原话还在
        self.assertIn("Qwen_2.1", pure)
        # 带上了时效说明
        self.assertIn("用户长期指令", pure)
        # 混合消息：两句都在
        mixed = f("把这个图放到画布上\n以后跑四视图一律用提示词库里的那条")
        self.assertIn("把这个图放到画布上", mixed)
        self.assertIn("提示词库里的那条", mixed)
        # 一次性的正常请求不能加尾巴
        normal = "把这个图放到画布上，然后连一个新节点用 Qwen_2.1 跑"
        self.assertEqual(f(normal), normal)
        self.assertEqual(f("这次用 9:16 比例"), "这次用 9:16 比例")

    def test_user_question_is_not_treated_as_rule(self):
        """带「默认 / 都」的提问不是规则，不能加时效尾巴。"""
        f = route_messages._drop_user_rule_statement
        for ask in ("这条视频默认就是 10 秒吧？", "工作流都支持吗？", "默认分辨率是多少："):
            self.assertEqual(f(ask), ask, ask)

    def test_ignored_instruction_still_reaches_model(self):
        """规则被忽略（没进 system）时，用户原话仍要能到模型眼前。

        这是上面那个真实翻车的核心断言：原话必须原样保留下来。
        """
        f = route_messages._drop_user_rule_statement
        said = "分辨率不用这么低 跑图的话 你就用我工作流默认的分辨率就行"
        out = f(said)
        self.assertIn("分辨率不用这么低", out)
        self.assertIn("默认的分辨率", out)

    def test_snapshot_keeps_node_params(self):
        """快照必须带上节点参数。

        真实翻车：save_canvas_snapshot 只保留「值不是 dict」的键，
        而 params 是两层结构，结果全被过滤成 {}——agent 每轮都看到空参数，
        于是反复重填用户已经填好的提示词，四轮都没发现是自己看错了。
        """
        raw = {
            "324": {"value": "一段很长的提示词正文，用来确认没被丢掉"},
            "147:132": {"value": 5},
            "334:333": {"switch": True},
        }
        flat = route_snapshot._flatten_params(raw)
        self.assertTrue(flat, "参数全被过滤空了")
        self.assertIn("一段很长的提示词", flat["value"])
        # 同 key 的两个字段都要保留（H3 的 value 既是提示词又是时长）
        self.assertEqual(flat.get("value@147:132"), "5")
        self.assertEqual(flat.get("switch"), "True")

    def test_canvas_ops_edges_inherit_media(self):
        """canvas_ops 连线后必须调 inheritMedia。

        真实翻车：3 个图片节点连到同一个下游，画布上有 3 条线，
        但下游的 inputMedia 是空的（只显示了 1 张），跑起来拿不到参考图。
        原因是 canvas_ops 只调了 addEdge，漏了 inheritMedia——
        connect_nodes 是两步都做的。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        # canvas_ops 的 edge 分支里两者都要有
        start = src.index('case "canvas_ops"')
        end = src.index('case "disconnect_nodes"')
        block = src[start:end]
        self.assertIn("graph.addEdge(", block)
        self.assertIn("graph.inheritMedia", block, "canvas_ops 连线没继承素材")

    def test_canvas_ops_builds_without_running(self):
        """canvas_ops 只搭结构，不运行。

        2026-12-21 的设计调整：它曾经把「搭结构」和「run」压在一次调用里，
        于是所有 run 相关的时序问题（上游没跑、顺序反了、同一节点跑两次）
        都只能靠代码去猜正确顺序——而顺序正确性依赖用户意图，猜不出来。

        现在运行独立成 run_node：一次一个，模型按 inspect 看到的上游状态
        决定先跑谁。画布状态机本身是健全的（上游在跑时提交下游，下游会等），
        前提是上游先被提交出去。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        start = src.index('case "canvas_ops"')
        end = src.index('case "disconnect_nodes"')
        block = src[start:end]
        self.assertNotIn("runShotNode", block, "canvas_ops 不许自己提交运行")
        self.assertNotIn("const runOps", block)
        self.assertNotIn("topoSortByEdges", block, "拓扑排序整套补丁应该已经删掉")
        # 续写开关仍要自动补齐：这是机制性的（链上第二条起必须开），不是意图判断
        self.assertIn("[sw.key]: true }", block)

        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "canvas_ops")
        enum = spec["function"]["parameters"]["properties"]["ops"]["items"]["properties"]["op"]["enum"]
        self.assertNotIn("run", enum)
        self.assertNotIn("wait", enum)

    def test_canvas_ops_summary_is_short(self):
        """canvas_ops 的 message 只给摘要，明细走 detail。

        以前把「每个节点几个上游 / 参数 key / 各种警告」全塞进 message，
        建 9 个节点的结构能刷出十几行，对话里全是撑开的卡片。
        用户只想看「建了几个节点、几条线」；明细留给模型——
        整个 result 会被 json 序列化发给模型，前端只显示 message。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        start = src.index('case "canvas_ops"')
        end = src.index('case "disconnect_nodes"')
        block = src[start:end]
        # 摘要和明细两个字段都要有
        self.assertIn("const summary =", block)
        self.assertIn("const detail =", block)
        self.assertIn("message: summary", block)
        self.assertIn("detail,", block)
        # 摘要里不该再出现每节点一行的 report
        summary_part = block[block.index("const summary ="):block.index("const detail =")]
        self.assertIn("个节点", summary_part)
        self.assertNotIn("report", summary_part, "摘要里不该拼每节点明细")
        # 有问题时摘要要给 warning，否则用户以为一切正常
        self.assertIn("warning:", block)

    def test_generate_reports_timeout_as_still_running(self):
        """超时 ≠ 失败：任务还在队列里跑，必须这么说，否则模型会再提交一份。

        真实案例：跑一首歌时参数没填对，模型等到超时、看到「失败」，
        又提交了一次 —— 两份任务同时跑、产物互相覆盖。
        """
        src = open(os.path.join(ROOT, "core/agent/tools/generate.py"), encoding="utf-8").read()
        # 超时分支要明确说「没失败、还在跑」
        self.assertIn("任务没有失败", src)
        self.assertIn("不要重新提交", src)
        self.assertIn('"stillRunning": True', src)
        # 同一轮里已有任务在跑时直接拒绝
        self.assertIn('turn.get("prompt_id")', src)
        self.assertIn("这一轮已经有一份生成任务在跑了", src)

    def test_prompt_id_survives_timeout(self):
        """超时后 prompt_id 要留着——用户点「中断」得靠它找到那个还在跑的任务。

        以前 finally 里无条件清空，超时的任务就成了孤儿：
        中断定位不到、也拦不住重复提交。
        """
        src = open(os.path.join(ROOT, "core/agent/tools/generate.py"), encoding="utf-8").read()
        self.assertIn("still_running = (", src)
        self.assertIn("if turn is not None and not still_running:", src)
        # 跑完 / 出错 / 中断都要清掉（这些情况下任务确实结束了）
        for state in ("done", "error", "cancelled"):
            self.assertIn(f'"{state}"', src)
        # result 必须先初始化，否则异常路径下读它会 NameError
        self.assertIn("result = None", src)
        init_at = src.index("result = None")
        use_at = src.index("still_running = (")
        self.assertLess(init_at, use_at)

    def test_run_node_refuses_duplicate_submit(self):
        """已经在跑的节点，run_node 必须先拦下来，并告诉模型「想重跑就先停」。

        真实场景：模型发现上一次跑错了，直接又 run 一次——
        结果两份任务同时跑、产物互相覆盖，用户白等一倍时间。
        stop_node 加进来之后还要有这一环，否则模型根本想不起来要先停。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        start = src.index('case "run_node"')
        end = src.index('case "stop_node"')
        block = src[start:end]
        # 四种活跃状态都要认
        for state in ("scheduling", "waiting", "queued", "running"):
            self.assertIn(f'"{state}"', block, f"没识别 {state} 状态")
        # 错误信息里必须给出下一步怎么做（文案要短，但指引不能少）
        self.assertIn("stop_node", block)
        self.assertIn("inspect", block)
        # 必须在真正提交（const submit = ...）之前拦
        self.assertLess(
            block.index("liveState"),
            block.index("const submit ="),
            "重复提交检查必须排在提交之前",
        )

    def test_media_node_accepts_audio_and_video(self):
        """把素材放上画布要支持音频 / 视频，不能只认图片。

        真实翻车（2026-12-21）：用户说「把刚刚跑出来的歌丢画布上去」，
        place_asset 报「图片没挂上去」，attach_media 也失败，
        agent 最后让用户把节点删掉——那个节点本来是好的。

        原来的实现是：从 /view 把整个文件下载下来、构造成 File，
        再交给 appendMedia —— 那等于下载一遍又上传一遍（文件本来就在服务器的
        output/ 里），而且画布按 MIME 前缀判断类型，/view 对 .flac 经常不给
        有效 Content-Type，文件就被静默丢掉了。

        现在只取素材引用、走 itemsFromRefs（按扩展名判断类型），
        不下载不上传，也不依赖 Content-Type。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        # 引用路径：不再下载文件本体
        self.assertIn("async function findAssetRef(filename)", src)
        self.assertNotIn("fetchAssetFile", src, "不该再把文件整个拉下来")
        self.assertIn("graph.itemsFromRefs?.([assetRef])", src)

        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "place_asset")
        desc = spec["function"]["description"]
        self.assertIn("音频", desc, "工具描述要说清音频也行")
        self.assertIn("视频", desc)

        # 失败后不能让模型建议删节点：节点是好的，补挂素材就行
        self.assertIn("节点是好的，不用删", src)

    def test_tidy_scope_all_requires_explicit_intent(self):
        """scope=all 不能由模型自己拍脑袋用。

        真实翻车（2026-12-22）：用户只说「整理一下画布」，模型传了
        scope=all，把 24 个节点全量重排——包括用户没在看、刚手动摆好的部分。
        它还在回复里说「全画布 24 个节点已重新排布」，用户看不出哪里被动了。

        两道防线：
        1. 工具描述里写死「必须是用户原话有范围词才能用，否则先 ask_user 问一句」
        2. 运行时兜底：节点多于一屏放得下时，即使传了 all 也退回 viewport 并说明
        """
        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "tidy_canvas")
        desc = spec["function"]["parameters"]["properties"]["scope"]["description"]
        self.assertIn("整张", desc)
        self.assertIn("ask_user", desc, "要写明拿不准时先问用户")
        self.assertIn("一律用 viewport", desc)

        # 现在改成「必须显式确认」：不带 confirmed 的 all 一律退回 viewport。
        # 阈值挡不住事故——用户画布上 A/B/C 三坨隔着老远，24 个节点全量重排后
        # C 区整片飞到 A 区，而且越整理越远（包围盒基准每次被最左那坨拽过去）
        self.assertIn("confirmed", spec["function"]["parameters"]["properties"])
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        self.assertIn("asBool(args.confirmed)", src, "all 必须带 confirmed 才生效")
        self.assertIn("scopeAll = false", src)
        self.assertIn("confirmed=true", src)

        # 视窗附近节点的选取不能外扩太远：半屏会把隔壁那坨也勾进来
        self.assertNotIn("area.width * 0.5;", src)

    def test_boolean_params_accept_strings(self):
        """布尔参数要能吃字符串。

        真实 trace 里看到 tidy_canvas 的 dry_run 传成 "true"（字符串）。
        用 if (args.x) 判断的话 "false" 是非空字符串、恒为真——
        「演练一下」会变成真执行；stop_node 的「只停这一个、下游照跑」
        会变成连坐全停。模型经常把布尔写成字符串，工具层必须兜住。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        self.assertIn("function asBool(value, fallback = false)", src)
        # 该用 asBool 的地方不能再裸判
        self.assertIn("asBool(args.dry_run)", src)
        self.assertIn("asBool(args.downstream, true)", src)
        self.assertIn("asBool(args.all)", src)
        self.assertNotIn("args.downstream !== false", src, "字符串 \"false\" 会被判成真")
        self.assertNotIn("if (args.dry_run)", src)

        # 提问面板的两个布尔也要兜
        sheet = open(os.path.join(ROOT, "frontend/src/features/agent/message/AskUserSheet.vue"), encoding="utf-8").read()
        self.assertIn("asBool(args.value.allow_custom, true)", sheet)
        self.assertIn("asBool(args.value.multiple)", sheet)
        self.assertNotIn("args.value.allow_custom !== false", sheet)

    def test_place_asset_builds_text_node_for_txt(self):
        """把 .txt 放到画布上，要建成文本节点，不是素材节点。

        素材节点按图片 / 视频 / 音频归类，guessKind 对未知后缀兜底成 image——
        .txt 走那条路会建出一个装着「坏掉的图」的节点，而且不报错，
        是静默的错误展示，比失败更糟。

        画布本来就有专门的文本节点（type: "text"，只装正文、不绑工作流），
        后端也把 txt / md / csv / log 单独归成 text 一档，接上去就行。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        self.assertIn("TEXT_FILE_RE", src)
        self.assertIn("graph.spawnPromptNode?.(slot)", src, "文本要走文本节点")
        # 正文从 /view 读出来写进节点
        self.assertIn("await res.text()", src)

        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "place_asset")
        desc = spec["function"]["description"]
        self.assertIn("文本", desc)
        self.assertIn("文本节点", desc)

    def test_stop_works_before_prompt_exists(self):
        """中断要在「还没有 prompt_id」时也生效。

        真实翻车（2026-12-21）：用户发消息后十几秒点停止，界面显示「已停止」，
        但紧接着的下一条消息立刻撞「这张画布上已经有一条对话在运行」，
        连撞两次才恢复。

        根因有两处：
        1. stop_agent_task 里 `if not prompt_id: return idle` 在置 cancel **之前**
           就返回了——模型思考 / 等提问面板回答期间点停止完全不起作用
        2. 模型输出是流式读的，循环里不检查 cancel，要等这一轮说完才收手
        """
        chat = open(os.path.join(ROOT, "routes/agent/chat.py"), encoding="utf-8").read()

        # 1) cancel 必须在 prompt_id 判断之前无条件置
        stop_at = chat.index("async def stop_agent_task")
        stop_body = chat[stop_at:stop_at + 2000]
        set_at = stop_body.index('turn["cancel"].set()')
        idle_at = stop_body.index("if not prompt_id:")
        self.assertLess(set_at, idle_at, "cancel 要在「没有 prompt_id」的分支之前置")

        # 2) 读模型的流时要检查 cancel
        self.assertIn("中断模型输出", chat)
        # 3) 流中断后不要再执行半截工具调用
        self.assertIn("跳过工具执行", chat)
        # 4) 循环间隙也要检查
        self.assertIn('if turn["cancel"].is_set():', chat)

    def test_tool_wait_can_be_cancelled(self):
        """用户点「停止」时，正在等工具结果的回合必须立刻放行。

        真实翻车：用户中断对话后再发消息，连着撞两三次
        「这张画布上已经有一条对话在运行」才恢复。
        原因：_await_tool_result 只等 future 或超时，用户中断时它不知道——
        提问面板最长等 300 秒，这段时间回合一直挂在 _RUNNING 里没释放。

        现在让它同时等 cancel：两件事谁先来都行。
        """
        import asyncio as _asyncio

        pending = importlib.import_module("infcanvas.routes.agent.pending")

        async def scenario():
            cancel = _asyncio.Event()
            cmd = "t-cancel"
            pending._pending_tools[cmd] = _asyncio.get_running_loop().create_future()

            async def stopper():
                await _asyncio.sleep(0.05)
                cancel.set()

            _asyncio.ensure_future(stopper())
            started = _asyncio.get_running_loop().time()
            # 超时给 30 秒：cancel 生效的话应该毫秒级返回
            res = await pending._await_tool_result(cmd, timeout=30, cancel=cancel)
            return res, _asyncio.get_running_loop().time() - started

        res, elapsed = run(scenario())
        self.assertTrue(res.get("cancelled"), "中断时应返回 cancelled 标记")
        self.assertLess(elapsed, 2, f"中断没能立刻放行（耗时 {elapsed:.1f}s）")

        # 正常路径不受影响：结果先回来就是结果
        async def normal():
            cancel = _asyncio.Event()
            cmd = "t-normal"
            fut = _asyncio.get_running_loop().create_future()
            pending._pending_tools[cmd] = fut

            async def responder():
                await _asyncio.sleep(0.02)
                fut.set_result({"ok": True, "message": "已删除节点"})

            _asyncio.ensure_future(responder())
            return await pending._await_tool_result(cmd, timeout=10, cancel=cancel)

        self.assertTrue(run(normal()).get("ok"))

        # 主循环也要在 cancel 时收手，否则回合迟迟不结束
        chat = open(os.path.join(ROOT, "routes/agent/chat.py"), encoding="utf-8").read()
        self.assertIn('if turn["cancel"].is_set():', chat)
        self.assertIn("cancel=turn[\"cancel\"],", chat)

    def test_ask_user_has_title(self):
        """ask_user 要能带一个小标题。

        连续的提问弹出来时，光有问题正文分不清在答哪一步
        （「用哪个工作流？」是给四视图还是给视频？）。标题几个字说清场景。
        内置的两类弹窗（删除确认 / 长期规则）也要带。
        """
        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "ask_user")
        props = spec["function"]["parameters"]["properties"]
        self.assertIn("title", props)
        # question 还是必填，title 可选
        self.assertIn("question", spec["function"]["parameters"]["required"])

        sheet = open(os.path.join(ROOT, "frontend/src/features/agent/message/AskUserSheet.vue"), encoding="utf-8").read()
        self.assertIn("ap-sheet-kicker", sheet)
        # 以前模板里取的是 op.question（重构成 op.ask 之后取不到），别再退回去
        self.assertIn("const question = computed", sheet)

        panel = open(os.path.join(ROOT, "frontend/src/features/agent/AgentPanel.vue"), encoding="utf-8").read()
        self.assertIn('title: "删除确认"', panel)
        self.assertIn('title: "长期规则"', panel)

    def test_delete_handles_duplicate_and_all(self):
        """重名节点要能一次删干净，删全部要有专门入口。

        真实翻车（2026-12-21）：画布上 55 个节点重名成 5 个名字，
        agent 说「按名字只能各删一个」，跑了 11 轮才删完，每轮弹一次确认。

        根因是 exactNode 里先试 graph.findNodeByTitle——它重名时返回第一个，
        于是后面「同名多个」的判断根本执行不到，重名保护形同虚设。
        现在改成返回所有同名节点，并且新增 all / workflow 参数。
        """
        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "delete_node")
        props = spec["function"]["parameters"]["properties"]
        self.assertIn("all", props, "删全部要 dedicated 参数，不能靠列名字")
        self.assertIn("workflow", props)
        self.assertIn("重名", spec["function"]["description"])

        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        # exactNode 返回数组，不再只返回第一个
        self.assertIn("return { nodes: hits, reason: \"\" }", src)
        self.assertNotIn("if (hit) return { node: hit }", src, "重名保护不能再被 findNodeByTitle 绕过")
        # 同名节点全部收进删除清单
        self.assertIn("for (const node of hit.nodes)", src)
        # 弹窗要说明重名情况
        self.assertIn("duplicated", src)

        sheet = open(os.path.join(ROOT, "frontend/src/features/agent/message/AskUserSheet.vue"), encoding="utf-8").read()
        self.assertIn("含重名", sheet, "要告诉用户「这个名字有 N 个，会一起删」")

    def test_delete_node_supports_batch(self):
        """delete_node 要能一次删多个，弹一次确认。

        以前只有 nodeTitle 单个参数：用户说「把画布上的节点都删了」，
        模型只能一个节点调一次，每个调用弹一次确认——删十个点十次。
        走过场式的重复确认比没有确认更危险。

        节点多时也不能把名字全铺出来（画布可能上百个节点，没人读得完），
        所以面板给统计（总数 / 有几个有产物 / 有几个有连线），完整的折叠起来。
        """
        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "delete_node")
        props = spec["function"]["parameters"]["properties"]
        self.assertIn("nodeTitle", props)
        self.assertIn("nodeTitles", props, "要支持一次传多个节点名")
        self.assertEqual(props["nodeTitles"]["type"], "array")

        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        self.assertIn("function collectDeleteTargets", src)
        # 统计产物和连线数：删了会损失什么，才是用户真正要看的
        self.assertIn("const media = found.filter", src)
        self.assertIn("const links = found.filter", src)

        sheet = open(os.path.join(ROOT, "frontend/src/features/agent/message/AskUserSheet.vue"), encoding="utf-8").read()
        # 少量直接列，多了折叠
        self.assertIn("names.length <= 10", sheet)
        self.assertIn("展开看全部", sheet)
        # 文案要准：删节点可 Ctrl+Z 撤销、产物留在素材库，不能说成「找不回来」
        self.assertIn("个有产物", sheet)
        self.assertNotIn("删了找不回来", sheet)

    def test_ask_user_tool_and_timeout(self):
        """ask_user：让模型拿不准时问，而不是猜。

        以前 prompt 里写了一堆「拿不准就问用户」，但模型只能用文字问——
        两轮对话还可能问不清楚。ask_user 换成点选面板，一轮解决。

        它必须是写类工具（等前端回答案），绝不能自动执行；
        超时也要比普通确认卡长得多（用户要读题、可能还要回画布看一眼）。
        """
        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "ask_user")
        props = spec["function"]["parameters"]["properties"]
        self.assertIn("question", props)
        self.assertIn("options", props)
        self.assertIn("multiple", props)
        self.assertIn("allow_custom", props)

        self.assertIn("ask_user", specs_mod.WRITE_TOOLS)
        self.assertNotIn("ask_user", specs_mod.AUTO_TOOLS, "提问必须等用户回答，不能自动执行")

        # 后端超时：ask_user 用 300，普通写工具还是 120
        chat = open(os.path.join(ROOT, "routes/agent/chat.py"), encoding="utf-8").read()
        self.assertIn('300 if name == "ask_user" else 120', chat)
        self.assertEqual(chat.count('300 if name == "ask_user" else 120'), 2,
                         "注册等待和真正 await 两处都要用同一个超时")

        # prompt 里要有「该问 / 别问」的判据，否则模型会滥用
        self.assertIn("拿不定主意就问", prompts.CANVAS_PROMPT)
        self.assertIn("滥用会打断用户", prompts.CANVAS_PROMPT)

    def test_stop_node_exists_and_stops_downstream(self):
        """stop_node 必须存在，且默认连正在等它的下游一起停。

        为什么不连下游不行：下游处在 waiting 时，只清上游的话它等不到结果，
        waitUpstreamsFree 的轮询会判成「上游空闲了」，于是拿空输入自己提交，
        白跑一份废片，用户还得再发现一次。
        """
        spec = next(x for x in specs_mod.TOOL_SPECS if x["function"]["name"] == "stop_node")
        props = spec["function"]["parameters"]["properties"]
        self.assertIn("nodeTitle", props)
        self.assertIn("downstream", props)
        # 默认是 true：用户说「停」时最合理的行为
        self.assertIn("默认 true", props["downstream"]["description"])
        # 必须写明「别用 delete_node」
        self.assertIn("delete_node", spec["function"]["description"])

        self.assertIn("stop_node", specs_mod.WRITE_TOOLS)
        self.assertIn("stop_node", specs_mod.AUTO_TOOLS)

        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        start = src.index('case "stop_node"')
        end = src.index('case "connect_nodes"')
        block = src[start:end]
        # 递归收集下游、只停还在忙的、真去中断
        self.assertIn("const walk = (id)", block)
        self.assertIn("graph.abortPrompt?.(", block)
        self.assertIn('"waiting"', block, "等待中的下游也要能被识别")

        # prompt 里要有「停用 stop_node 不用 delete_node」这条
        self.assertIn("stop_node", prompts.CANVAS_PROMPT)

    def test_run_node_reports_upstream_state(self):
        """run_node 要把上游现状告诉模型：谁有产物、谁还没跑。

        这是「上游没跑就拿空输入」那个坑的正解——不是加规则去拦（那会误伤纯文生图），
        而是把客观事实说给模型，由它决定先跑谁。preflightRun 只看得到节点状态，
        看不到用户原话，任何基于意图的判断都会在另一种组合下拦错。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        self.assertIn("function describeUpstreams(node, graph)", src)
        # 三种状态各一句短标签
        self.assertIn("在跑，等它", src)
        self.assertIn("张产物", src)
        self.assertIn("没跑过（先跑它）", src)
        # 提交前就要算好，提交后状态已变
        self.assertLess(
            src.index("const upstreamInfo = describeUpstreams"),
            src.index("const submit = (id) =>"),
        )

    def test_upstream_result_syncs_to_downstream(self):
        """上游跑完、产物落定时，必须把新产物同步给下游。

        2026-12-21 真实翻车：canvas_ops 一次搭好「四视图 → 视频段1/段2」，
        工具报告说「连线成功、上游各 1 条」，用户看到的却是视频节点上没有参考图。
        根因：inheritMedia 是在**建线那一刻**把上游已有素材复制到下游，
        而 agent 搭链的顺序是「先建节点 → 连线 → 最后 run」，建线时上游还没产物，
        inheritMedia 里 `if (!own.length) return` 直接返回，什么都没继承。
        之后上游几十秒后跑完，没有任何机制再通知下游。
        """
        media = open(os.path.join(ROOT, "frontend/src/features/canvas/graph/useGraphMedia.js"), encoding="utf-8").read()
        self.assertIn("function syncMediaToDownstream(sourceId)", media)
        self.assertIn("syncMediaToDownstream", media.split("return {")[-1])
        # inheritMedia 的「上游还没有素材就直接返回」是这次问题的源头，它本身的语义没错，
        # 但必须有 syncMediaToDownstream 作为事后补同步
        self.assertIn("if (!own.length) return;", media)

        exe = open(os.path.join(ROOT, "frontend/src/features/canvas/graph/useGraphExecution.js"), encoding="utf-8").read()
        self.assertIn("syncMediaToDownstream,", exe)
        # 必须在产物写进节点之后调用
        append_at = exe.index("appendItems(nodeId, items);")
        sync_at = exe.index("syncMediaToDownstream?.(nodeId);")
        self.assertLess(append_at, sync_at, "同步必须在产物落到节点之后")

        graph = open(os.path.join(ROOT, "frontend/src/features/canvas/useGraph.js"), encoding="utf-8").read()
        self.assertEqual(graph.count("syncMediaToDownstream,"), 2, "useGraph 要把它从 mediaApi 传到 execution")
        # 上一版就是漏了 mediaApi 的解构，浏览器里直接 ReferenceError。
        # 只查「出现过两次」不够——必须确认它真的出现在 mediaApi 的解构列表里
        destructure = graph[graph.index("  } = mediaApi;"):]
        head = graph[:graph.index("  } = mediaApi;")]
        block = head[head.rindex("const {"):]
        self.assertIn("syncMediaToDownstream", block, "mediaApi 解构里缺 syncMediaToDownstream，运行时会是 undefined")

    def test_preflight_only_checks_objective_facts(self):
        """preflightRun 只校验客观事实，不许按用户意图拦。

        用户意图的形态是无穷多的，任何「在这种组合下必须拦」的规则都会在
        另一种组合下拦错。踩过的坑：

        A. 先给 2 个人物，让模型自己跑一张场景，再用 3 张图跑视频
           → 场景节点没有上游、有下游，被「不许空跑」拦死
        B. 只给 1 个场景，让模型自己补角色
           → 角色节点没有上游、有下游，同样被拦死
        C. 先跑一张 Q 版人物图，再做四视图（真实翻车）
           → 起点节点没有上游、有下游，被拦死

        这三件事都合法。preflightRun 能确定知道的只有：
        绑没绑工作流、必填项填没填。其余交给模型——它看得到用户原话。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        start = src.index("async function preflightRun(node)")
        end = src.index("\n}\n", src.index('return "";', start)) + 3
        body = src[start:end]

        # 只允许这两类判断
        self.assertIn("还没有选择工作流", body)
        self.assertIn("个必填项没填", body)

        # 任何「看连线 / 看产物决定拦不拦」的痕迹都不许有
        for banned in (
            "downstreams.length",
            "upstreams.length",
            "inputMedia",
            "mediaFields",
            "hasOwn",
        ):
            self.assertNotIn(banned, body, "preflightRun 不许按节点状态推断用户意图：" + banned)

    def test_recent_outputs_not_mistaken_for_user_upload(self):
        """快照里的「最近产物」不能诱导模型把它当成用户刚发的图。

        2026-12-21 真实翻车：用户说「用这个角色图」，模型去列了素材库
        output 目录的最近文件，挑了一张更早的贴到画布上——
        用户根本没发过那张图。
        """
        # 这段文案只在 output 目录有文件时才会出现，直接断言会跟着本机环境飘。
        # 用假素材顶掉目录读取，专测文案本身
        from unittest import mock

        fake = [{"filename": f"old_{i}.png"} for i in range(3)]
        route_state._canvas_snapshots["c-recent"] = {
            "data": {"nodes": [{"id": "n1", "title": "A", "type": "workflow"}], "edges": []},
            "ts": 0,
            "seq": 0,
        }
        with mock.patch.object(route_messages._library, "_list_assets", return_value=fake):
            ctx = route_messages._canvas_context("c-recent")
        route_state._canvas_snapshots.pop("c-recent", None)
        self.assertIn("最近产物", ctx)
        # 必须说清「这份名单是共享池，不等于用户发的图」
        self.assertIn("不一定是你这一轮生成的", ctx)
        self.assertIn("不一定", ctx)
        # prompt 里也要有对应规则
        self.assertIn("素材库里有什么", prompts.CANVAS_PROMPT)
    def test_continuation_switch_matches_real_fields(self):
        """续写开关的识别必须能吃下线上真实字段表。

        2026-12-21 真实翻车：MiniMax_H3_Ref 的开关字段是
        {type:"switch", label:"续写开关"}，而旧正则只认「参考视频/参考/reference/video」，
        四个字一个都没命中 → 自动补齐静默跳过 → 链搭了、开关是关的、第 2 段独立开头。
        评测之所以一直绿，是因为假数据里把 label 写成了「参考视频」。
        这里直接拿真实导出的字段结构核对，别再让假数据骗人。
        """
        src = open(os.path.join(ROOT, "frontend/src/features/agent/useAgentTools.js"), encoding="utf-8").read()
        self.assertIn("function pickContinuationSwitch", src)
        # 真实字段表（/Users/yang/Downloads/MiniMax_H3_Ref.fields.json）
        real = [
            {"nodeId": "324", "key": "value", "type": "textarea", "label": "提示词", "primary": True},
            {"nodeId": "334:333", "key": "switch", "type": "switch", "label": "续写开关"},
            {"nodeId": "315", "key": "image_paths", "type": "image_list", "label": ""},
            {"nodeId": "147:115", "key": "aspect_ratio", "type": "select", "label": "宽高比"},
            {"nodeId": "147:132", "key": "value", "type": "number", "label": "时长"},
            {"nodeId": "129", "key": "noise_seed", "type": "random", "label": "噪声种子"},
            {"nodeId": "332", "key": "file", "type": "video", "label": "file"},
        ]
        # 语义名必须命中
        re_line = re.search(r"const CONTINUATION_RE = (/.*?/i);", src).group(1)
        pattern = re.compile(re_line.strip("/i").replace("\\", "\\"))
        self.assertTrue(pattern.search("续写开关"), "「续写开关」必须能匹配上")
        self.assertTrue(pattern.search("参考视频"))
        # 评测假数据也必须是真实 label，不能再写「参考视频」
        fake = open(os.path.join(ROOT, "scripts/eval_multiturn.py"), encoding="utf-8").read()
        self.assertIn('"label": "续写开关"', fake, "评测假数据要用线上真实 label")
        self.assertNotIn('"label": "参考视频"', fake)

    def test_tool_specs_follow_dsh_principles(self):
        """工具描述要短、规则放在参数上（DSH 的 tool-design 原则）"""
        specs = {row["function"]["name"]: row["function"] for row in specs_mod.TOOL_SPECS}

        # 1) 建结构的原子工具存在且注册成写类 + 自动执行。
        # build_chain 已经并进 canvas_ops：两个工具描述几乎可以互换，
        # 模型面对两个都说「我干这个」的工具，选谁就是随机的
        self.assertIn("canvas_ops", specs)
        self.assertIn("canvas_ops", specs_mod.WRITE_TOOLS)
        self.assertIn("canvas_ops", specs_mod.AUTO_TOOLS)
        self.assertNotIn("build_chain", specs, "build_chain 应已并入 canvas_ops")
        ops = specs["canvas_ops"]["parameters"]["properties"]["ops"]["items"]["properties"]
        for key in ("node", "edge", "param", "prompt", "remove_edge"):
            self.assertIn(key, ops["op"]["enum"])
        # 运行不是 canvas_ops 的事：搭结构和执行分开，顺序由模型按上游状态决定
        self.assertNotIn("run", ops["op"]["enum"])
        self.assertNotIn("wait", ops["op"]["enum"])

        # 2) set_param 的 field 必须把「用 label 不用 key」写在参数上
        field_desc = specs["set_param"]["parameters"]["properties"]["field"]["description"]
        self.assertIn("label", field_desc)
        self.assertIn("重名", field_desc)

        # 3) 冗长的规则不该堆在工具描述里（run_node 曾 729 字）
        for name in ("run_node", "connect_nodes", "set_param"):
            total = len(specs[name]["description"]) + len(
                json.dumps(specs[name]["parameters"], ensure_ascii=False)
            )
            self.assertLess(total, 700, f"{name} 描述太长：{total}")

    def test_wrong_image_field_is_rejected_before_running(self):
        """模型把图片字段名猜成 image 时，提交前就要拦住。

        真实翻车：跑四视图时猜了 `image`，字段不存在被静默忽略 →
        退化成纯文生图跑出一张无关的图，用户白等几十秒，agent 事后才发现。
        """
        from infcanvas.core.agent.tools.generate import _looks_like_image_field

        for key in ("image", "image_path", "images", "reference_image", "img"):
            self.assertTrue(_looks_like_image_field(key), key)
        # 普通字段不能被误判成图片字段（否则会挡住正常设置）
        for key in ("prompt", "seed", "aspect_ratio", "wh_ratio", "steps"):
            self.assertFalse(_looks_like_image_field(key), key)

    def test_builtin_skills_hidden_from_users(self):
        """内置技能只给模型看：不出现在技能面板，也不能被改名/删掉"""
        # 模型侧（全量）能看到
        both = {item["id"] for item in skills.list_skills()}
        self.assertIn("canvas-edit", both)
        # 前端侧看不到
        user_only = {item["id"] for item in skills.list_skills(include_builtin=False)}
        self.assertNotIn("canvas-edit", user_only)
        self.assertNotIn("multi-segment", user_only)
        # 模型仍能 load 到它们
        self.assertIsNotNone(skills.get_skill("canvas-edit"))
        # 管理操作不认内置技能
        self.assertIsNone(skills.get_skill("canvas-edit", include_builtin=False))
        ok, info = skills.update_skill("canvas-edit", name="改个名")
        self.assertFalse(ok)
        self.assertIn("内置", info.get("error", ""))

    def test_builtin_skills_are_listed_and_loadable(self):
        """内置技能要能被列出来、被 load_skill 读到，否则 prompt 里的指路就是死链"""
        items = {item["id"]: item for item in skills.list_skills()}
        for sid in ("canvas-edit", "multi-segment", "prompt-library"):
            self.assertIn(sid, items, f"内置技能 {sid} 没被列出来")
            skill = skills.get_skill(sid)
            self.assertIsNotNone(skill, f"get_skill 读不到 {sid}")
            self.assertGreater(len(skill["body"]), 200)
            # 清单里也要出现，模型才知道有这个技能
            self.assertIn(sid, skills.build_system("C", "P", []))

        # 用户目录里的同名技能优先（可覆盖内置）
        self.assertIsNotNone(skills.get_skill("canvas-edit"))

    def test_snapshot_detail_follows_topic(self):
        """用户这句话跟画布无关时，只给一句总数；相关才展开完整快照"""
        nodes = [
            {"id": f"n{i}", "title": f"节点{i}", "type": "workflow", "workflow": "Qwen_2.1",
             "mediaCount": 1, "inputCount": 1}
            for i in range(5)
        ]
        route_state._snapshot_of("snap-test")["data"] = {
            "nodes": nodes,
            "edges": [{"source": "n0", "target": "n1"}],
        }
        full = route_messages._canvas_context("snap-test", detailed=True)
        lite = route_messages._canvas_context("snap-test", detailed=False)
        # 精简版不能列节点名：列了模型就会去复述画布
        self.assertNotIn("节点0", lite)
        self.assertIn("5 个节点", lite)
        self.assertLess(len(lite), len(full) / 3)
        # 完整版要保留名单，用户点名时能对上
        self.assertIn("节点0", full)

    def test_overview_line_always_present(self):
        """画布概况行要一直在：上千节点的画布不给总数，
        模型会把「名单里没有」当成「画布上没有」"""
        nodes = [{"id": "a", "title": "视频1", "type": "workflow"}]
        route_state._snapshot_of("snap-overview")["data"] = {
            "totalNodes": 1243,
            "nodes": nodes,
            "edges": [],
        }
        full = route_messages._canvas_context("snap-overview", detailed=True)
        lite = route_messages._canvas_context("snap-overview", detailed=False)
        # 两个模式都要带上总数
        self.assertIn("1243", full)
        self.assertIn("1243", lite)
        self.assertIn("画布概况", full)
        # 只上报了 1 个、总数 1243 → 必须说明这是局部
        self.assertIn("只覆盖视窗附近", full)
        # 总数就等于实际数量时，不该再喊「只覆盖视窗附近」
        route_state._snapshot_of("snap-small")["data"] = {
            "totalNodes": 1, "nodes": nodes, "edges": [],
        }
        small = route_messages._canvas_context("snap-small", detailed=True)
        self.assertNotIn("只覆盖视窗附近", small)
        self.assertIn("不在这份名单里的节点名不存在", small)

    def test_full_snapshot_only_for_canvas_topics(self):
        """判断依据是本轮提问，闲聊 / 交代规则都不该展开画布"""
        f = route_messages._needs_full_snapshot
        for text in ("画布上有哪些节点", "把这个图放到画布上", "第3张发我", "把 A 连给 B"):
            self.assertTrue(f(text), text)
        for text in ("你好", "以后改图都用 qwen2.1 的工作流", "记一下记忆", "你能做什么"):
            self.assertFalse(f(text), text)

    def test_rule_ask_must_call_remember(self):
        """用户交代规则、或明说「记一下」时，这轮必须真的调 remember_instruction"""
        f = route_chat._rule_ask_needs_remember
        def ask(text):
            return [{"role": "user", "content": text}]
        # 行为流程类的规则也算（真实翻车：用户说「以后改图前先确认是哪张图」没被记）
        self.assertTrue(f("随便回了", ask("以后你改图之前明确一下我要改的是什么图，你在调用工作流")))
        # 只说「记一下」也要记
        self.assertTrue(f("随便回了", ask("记成长期记忆")))
        self.assertTrue(f("随便回了", ask("记一下")))
        # 普通操作 / 寒暄不触发
        self.assertFalse(f("随便回了", ask("把这个图放到画布上")))
        self.assertFalse(f("随便回了", ask("跑一张图给我")))
        self.assertFalse(f("随便回了", ask("你好")))

    def test_rule_from_context(self):
        """用户只说「记一下」时，要回看前几条消息把规则原文捞出来"""
        msgs = [
            {"role": "user", "content": "你好"},
            {"role": "user", "content": "以后你改图之前明确一下我要改的是什么图"},
            {"role": "assistant", "content": "好的"},
            {"role": "user", "content": "记成长期记忆"},
        ]
        picked = route_chat._rule_from_context(msgs)
        self.assertIn("改图之前明确", picked)
        # 上下文里没有规则就返回空，不瞎猜
        self.assertEqual(route_chat._rule_from_context([{"role": "user", "content": "记一下"}]), "")

    def test_rule_ask_answered_with_canvas_echo_is_caught(self):
        """让记规则却复述画布 → 判为答非所问，触发纠正"""
        f = route_chat._answer_misses_the_ask
        ask = [{"role": "user", "content": "以后改图都用qwen2.1的工作流"}]
        self.assertTrue(f("画布状态已收到，当前是这样：5 个节点、2 条连线，已同步。", ask))
        # 真回应了就不算跑偏
        self.assertFalse(f("已经用 remember_instruction 把这条记下来了", ask))
        # 别的提问类型不套这条规则
        self.assertFalse(f("画布状态已同步：5 个节点", [{"role": "user", "content": "跑一张图给我"}]))

    def test_default_image_workflow_from_instructions(self):
        """「以后跑图默认用 XX」要能被代码解析出来，供 generate / add_node 兜底"""
        ins = instructions_mod
        self.assertEqual(ins.default_image_workflow("以后跑图默认使用 Qwen_2.1 工作流"), "Qwen_2.1")
        self.assertEqual(ins.default_image_workflow("以后跑图统一用 Krea2 来跑"), "Krea2")
        self.assertEqual(ins.default_image_workflow("出图默认走 Krea2"), "Krea2")
        # 视频规则不能串到生图上
        self.assertEqual(ins.default_image_workflow("以后跑视频默认用 MiniMax_H3_Ref"), "")
        # 和生图无关的规则、空值都返回空
        self.assertEqual(ins.default_image_workflow("以后跑四视图一律用提示词库那条"), "")
        self.assertEqual(ins.default_image_workflow(""), "")
        # 多条规则时只取生图那条
        self.assertEqual(
            ins.default_image_workflow("以后跑图默认用 Krea2\n以后跑视频用 MiniMax_H3_Ref"),
            "Krea2",
        )

    def test_summary_block_keeps_rules(self):
        block = route_messages._summary_block("用户要求：以后跑四视图都用提示词库")
        self.assertIn("摘要", block)
        self.assertIn("提示词库", block)

    def test_instruction_asked_once_per_turn(self):
        """同一轮里 remember_instruction 被调两次时，不能弹两张确认卡。

        真实翻车：模型一次调用发了两条一模一样的指令，前端弹了两张内容相同的卡，
        用户不知道要点几下；点一张忽略另一张，长期指令里就留了半条。
        """
        src = open(os.path.join(ROOT, "routes/agent/chat.py"), encoding="utf-8").read()
        # 本轮标记 + 兜底判重都要在
        self.assertIn("instruction_asked = False", src)
        self.assertIn("instruction_asked = True", src)
        self.assertIn("elif instruction_asked:", src)
        # 用户忽略过也要记下原文：同一轮不该再问
        self.assertIn('instruction_done["text"] = str(args.get("instruction") or "")', src)

    def test_same_instruction_detected(self):
        """模型常把一条长期指令拆两次发，要判成同一件事。

        真实翻车：一次调用里发了「…不需要再询问。」和「…中间不要再询问，直接出图。」，
        参数签名认不出，弹了两张确认卡，用户只确认一张，长期指令里留了半条。
        """
        f = route_chat._same_instruction
        k = route_chat._instruction_key
        a = k({"instruction": "以后用户让我反推图片时，反推完成后直接用 Krea2 拿反推出的提示词跑一张图给用户，不需要再询问。"})
        b = k({"instruction": "以后用户让我反推图片时，反推完成后直接用 Krea2 拿反推出的提示词跑一张图给用户，中间不要再询问，直接出图。"})
        self.assertTrue(f(a, b))
        # 完全不同的规则不能合并
        c = k({"instruction": "以后跑四视图一律用提示词库里的四视图原文"})
        self.assertFalse(f(a, c))
        # 一模一样当然算重复
        self.assertTrue(f(a, a))

    def test_write_signature_dedupes_retries(self):
        """超时重试会重发同一个写操作：签名必须稳定，否则画布会被改两次"""
        a = route_chat._write_signature("add_node", {"title": "四视图", "workflow": "Qwen_2.1"})
        # 键顺序不同、参数值类型不同，都要算成同一个操作
        b = route_chat._write_signature("add_node", {"workflow": "Qwen_2.1", "title": "四视图"})
        self.assertEqual(a, b)
        # 参数不同就是不同操作，不能误判成重复
        c = route_chat._write_signature("add_node", {"title": "四视图", "workflow": "Krea2"})
        self.assertNotEqual(a, c)
        # 工具不同也不能合并
        d = route_chat._write_signature("delete_node", {"title": "四视图", "workflow": "Qwen_2.1"})
        self.assertNotEqual(a, d)
        # 非 dict 参数不能炸
        self.assertEqual(route_chat._write_signature("x", None), "")

    def test_clean_trace_and_note(self):
        trace = [
            {"name": "generate", "state": "done", "args": {"workflow": "W", "prompt": "猫"}},
            {"name": "delete_node", "state": "failed", "args": {"nodeTitle": "X"}, "error": "找不到节点"},
            {"name": "", "state": "done"},
            "bad",
        ]
        cleaned = route_sessions._clean_trace(trace)
        self.assertEqual([row["name"] for row in cleaned], ["generate", "delete_node"])
        note = route_messages._trace_note({"trace": cleaned})
        self.assertIn("generate(workflow=W", note)
        self.assertIn("成功", note)
        self.assertIn("delete_node(nodeTitle=X)→失败", note)

    def test_generate_timeout_default_and_clamp(self):
        """默认等待 30 分钟，模型可以要更短、不许更长。

        这条是有来历的：默认值改成 1800 的时候上限还留着 900，
        min(1800, 900) 把默认值悄悄砍回 15 分钟——界面上看不出任何异常，
        只是「设了半小时，15 分钟就报超时」。默认值和上限必须一致。
        """
        gen = agent_tool_generate
        self.assertEqual(gen._GENERATE_TIMEOUT_MAX, 1800)
        self.assertEqual(gen._GENERATE_TIMEOUT_MIN, 30)
        # 不传 / 传脏值 → 默认（就是上限）
        for bad in (None, "", "abc", 0, False):
            self.assertEqual(gen._clamp_timeout(bad), 1800)
        # 更短的值照办，太长 / 太短夹到边界
        self.assertEqual(gen._clamp_timeout(180), 180)
        self.assertEqual(gen._clamp_timeout("180"), 180)
        self.assertEqual(gen._clamp_timeout(99999), 1800)
        self.assertEqual(gen._clamp_timeout(1), 30)

    def test_trace_keeps_result_summary(self):
        """工具执行结果的摘要要能穿过落盘往返。

        以前完全不留返回内容，刷新后卡片只剩一个工具名、结果栏空的——
        用户看到一排空卡片，不知道刚才到底做成没做成。
        摘要很短（几十字），存下来不是负担；完整明细仍然不存。
        """
        cleaned = route_sessions._clean_trace(
            [
                {"name": "canvas_ops", "state": "done",
                 "message": "已建 9 个节点、12 条连线。续写开关已自动打开。"},
                # 超长的要截断，别让一条返回把会话撑爆
                {"name": "x", "state": "done", "message": "很" * 500},
                # 空 / 脏值不落
                {"name": "y", "state": "done", "message": ""},
                {"name": "z", "state": "done", "message": None},
            ]
        )
        self.assertIn("9 个节点", cleaned[0]["message"])
        self.assertEqual(len(cleaned[1]["message"]), 200)
        self.assertNotIn("message", cleaned[2])
        self.assertNotIn("message", cleaned[3])

    def test_trace_keeps_prompt_id(self):
        """生成任务的 id 要穿过轨迹清洗。

        刷新 / 断网时这一轮收不到结果，前端只能把过程条目收成「已跳过」；
        下次打开会话全靠这个 id 回 /prompts/{id} 把产物捞回来。形态不对的
        （带空格 / 中文 / 超长）一律不存，免得前端拿去请求一个非法 id。
        """
        cleaned = route_sessions._clean_trace(
            [
                {"name": "generate", "state": "skipped", "promptId": "abc-123_X"},
                {"name": "generate", "state": "done", "promptId": "有 空格"},
                {"name": "generate", "state": "done", "promptId": "x" * 80},
                {"name": "generate", "state": "done"},
            ]
        )
        self.assertEqual(cleaned[0]["promptId"], "abc-123_X")
        self.assertNotIn("promptId", cleaned[1])
        # 超长的截到 64 位：ComfyUI 的 id 是 uuid 形态，64 位足够
        self.assertEqual(len(cleaned[2]["promptId"]), 64)
        self.assertNotIn("promptId", cleaned[3])

    def test_cap_detail(self):
        capped = route_chat._cap_detail({"items": list(range(100)), "text": "x" * 400})
        self.assertEqual(len(capped["items"]), 40)
        self.assertEqual(len(capped["text"]), 300)

    def test_reply_needs_nudge(self):
        self.assertTrue(route_chat._reply_needs_nudge("你好", [{"role": "user", "text": "生成一只猫"}]))
        self.assertFalse(route_chat._reply_needs_nudge("好的，已经为你生成完成", [{"role": "user", "text": "画猫"}]))
        self.assertTrue(route_chat._reply_needs_nudge("嗯", [{"role": "user", "text": "这是什么？"}]))
        self.assertFalse(route_chat._reply_needs_nudge("嗯", [{"role": "user", "text": "随便聊聊"}]))


# ---------------------------------------------------------------- 技能组合
class SkillComposeTests(unittest.TestCase):
    """技能是知识包：只影响「模型知道什么」，不影响「能用哪些工具」。

    这里钉三件事：勾了的正文展开、没勾的只留一行清单、清单顺序稳定
    （system 是前缀缓存第一段，顺序一变整段失效）。
    """

    CATALOG = [
        {"id": "pdf", "name": "PDF 处理", "description": "拆分 / 合并 / 提取文字"},
        {"id": "excel", "name": "表格", "description": "读写 xlsx"},
        {"id": "web", "name": "网页", "description": "抓网页正文"},
    ]

    def build(self, active=None, catalog=None):
        from unittest import mock

        with mock.patch.object(
            skills, "list_skills", return_value=catalog or self.CATALOG
        ):
            return skills.build_system("COMMON", "CANVAS", active)

    def test_canvas_layer_always_present(self):
        """没有「纯聊天」这种能把画布层整段摘掉的模式了"""
        for active in (None, [], [{"id": "pdf", "name": "PDF", "body": "x"}]):
            self.assertIn("CANVAS", self.build(active))

    def test_active_bodies_expand_and_others_stay_in_list(self):
        system = self.build(
            [
                {"id": "pdf", "name": "PDF 处理", "body": "PDF 的做法"},
                {"id": "excel", "name": "表格", "body": "表格的做法"},
            ]
        )
        self.assertIn("# 技能：PDF 处理（id: pdf）", system)
        self.assertIn("PDF 的做法", system)
        self.assertIn("# 技能：表格（id: excel）", system)
        self.assertIn("表格的做法", system)
        # 展开过的不再进清单，没展开的只留一行简介
        self.assertNotIn("- pdf：", system)
        self.assertNotIn("- excel：", system)
        self.assertIn("- web：抓网页正文", system)

    def test_heading_carries_id(self):
        """正文里提到 references/xxx.md 时，模型得知道拿哪个 id 去 load"""
        system = self.build(
            [{"id": "aliyun-video", "name": "云端视频", "body": "看 references/api.md"}]
        )
        self.assertIn("id: aliyun-video", system)

    def test_empty_active_still_lists_everything(self):
        """一个都不勾是合法状态：清单照发，模型按需 load"""
        system = self.build([])
        for sid in ("pdf", "excel", "web"):
            self.assertIn(f"- {sid}：", system)
        self.assertNotIn("# 技能：", system)

    def test_list_order_is_stable(self):
        """system 是前缀缓存的第一段：顺序一变，整段缓存失效"""
        first = self.build([{"id": "pdf", "name": "PDF", "body": "x"}])
        shuffled = list(reversed(self.CATALOG))
        second = self.build([{"id": "pdf", "name": "PDF", "body": "x"}], shuffled)
        self.assertEqual(first, second)

    def test_no_duplicate_when_same_skill_twice(self):
        system = self.build(
            [
                {"id": "pdf", "name": "PDF", "body": "PDF 的做法"},
                {"id": "pdf", "name": "PDF", "body": "PDF 的做法"},
            ]
        )
        self.assertEqual(system.count("PDF 的做法"), 1)

    def test_pick_skills_filters(self):
        from unittest import mock

        with mock.patch.object(
            skills,
            "get_skill",
            side_effect=lambda sid: next(
                (item for item in self.CATALOG if item["id"] == sid), None
            ),
        ):
            # 去重、跳过不存在的
            picked = route_chat._pick_skills(["web", "web", "pdf", "不存在", "", None])
            self.assertEqual([item["id"] for item in picked], ["web", "pdf"])
            # 不是列表就当没勾：别把字符串拆成一个个字符
            self.assertEqual(route_chat._pick_skills("web"), [])
            self.assertEqual(route_chat._pick_skills(None), [])
        # 最多 8 个
        with mock.patch.object(
            skills, "get_skill", side_effect=lambda sid: {"id": sid} if sid else None
        ):
            self.assertEqual(
                len(route_chat._pick_skills([f"s{i}" for i in range(20)])), 8
            )

    def test_read_skill_file_needs_id_when_ambiguous(self):
        """没传 skill 时只有「本轮正好展开一个」才敢猜，否则让模型说清楚"""
        import tempfile

        tmp = tempfile.mkdtemp()
        for sid, body in (("pdf", "PDF 正文"), ("web", "网页正文")):
            os.makedirs(os.path.join(tmp, sid))
            with open(os.path.join(tmp, sid, "SKILL.md"), "w", encoding="utf-8") as fh:
                fh.write(f"---\nname: {sid}\n---\n{body}")
        from unittest import mock

        with mock.patch.object(skills, "_skills_dir", return_value=tmp):
            skills.begin_turn(["pdf"])
            ok, payload = skills.read_skill_file("", "")
            self.assertTrue(ok)
            self.assertIn("PDF 正文", payload["content"])
            # 两个都展开：猜错会把 A 的 reference 当成 B 的读出来
            skills.begin_turn(["pdf", "web"])
            ok, payload = skills.read_skill_file("", "")
            self.assertFalse(ok)
            self.assertIn("pdf", payload["error"])
            # 显式传 id 永远可以
            ok, payload = skills.read_skill_file("web", "")
            self.assertTrue(ok)
            self.assertIn("网页正文", payload["content"])

    def test_write_frontmatter_drops_legacy_mode(self):
        """老技能包里写着 mode / tools：改名字时顺手清掉，别让后来的人以为它还管用"""
        import tempfile

        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "SKILL.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("---\nname: 旧技能\nmode: replace\ntools: [inspect]\n---\n正文")
        skills._write_frontmatter(path, {"name": "新技能"})
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("name: 新技能", text)
        self.assertNotIn("mode:", text)
        self.assertNotIn("tools:", text)
        self.assertIn("正文", text)


# ---------------------------------------------------------------- prompt 组装
class PromptTests(unittest.TestCase):
    def tearDown(self):
        route_state._canvas_snapshots.clear()

    def test_prompt_single_source(self):
        # 参数细节只在工具描述里：system 不再重复「键填 key 或 label」这类说明
        self.assertNotIn("键填 inspect（targets 选 workflow）返回的 key 或中文 label", prompts.CANVAS_PROMPT)
        spec = next(s for s in agent_tools.TOOL_SPECS if s["function"]["name"] == "generate")
        self.assertIn("key 或中文 label", spec["function"]["description"])
        # 数据边界规则在通用层，换任何技能都要带
        self.assertIn("数据与指令的边界", prompts.COMMON_PROMPT)

    def test_build_messages_system_and_trace(self):
        cfg = {"context_turns": 5, "context_tokens": 128}
        raw = [
            {"role": "user", "text": "画一只猫", "ts": 1},
            {
                "role": "assistant",
                "text": "已生成",
                "ts": 2,
                "trace": [{"name": "generate", "state": "done", "args": {"workflow": "W"}}],
            },
            {"role": "user", "text": "再改一下", "ts": 3},
        ]
        # 返回 (messages, media)：media 是这次真正发出去的图，审核拦截时靠它定位
        messages, media = route_messages._build_messages(raw, cfg, False, None, [])
        self.assertEqual(messages[0]["role"], "system")
        # 画布层的基础说明已挪进内置技能 canvas-basics，这里验还在 system 里的核心段落
        self.assertIn("画布上的对象", messages[0]["content"])
        assistant = [m for m in messages if m["role"] == "assistant"][0]
        self.assertIn("上一轮工具轨迹", assistant["content"])
        self.assertIn("generate(workflow=W)", assistant["content"])

    def test_build_messages_has_canvas_layer_without_skills(self):
        """技能不影响画布层：一个都没勾也照发（「纯聊天」已经删掉了）"""
        messages, _media = route_messages._build_messages(
            [{"role": "user", "text": "你好"}],
            {"context_turns": 5, "context_tokens": 128},
            False,
            None,
            [],
        )
        self.assertIn("你是 ComfyUI 无限画布内置的 AI 助手", messages[0]["content"])
        # 画布层的基础说明已挪进内置技能 canvas-basics，这里验还在 system 里的核心段落
        self.assertIn("画布上的对象", messages[0]["content"])

    def test_multi_segment_rules_live_in_skill(self):
        """多段视频的判断规则写在技能里，prompt 只留指路。

        2026-12-22：prompt 里那一大块（分段 / 挂参考图 / 同场戏 / 多源合成 / 续写断点 /
        拿不准就问）挪进了 multi-segment 技能——每次请求都发不划算，而且和技能里
        的策略内容重叠。这里钉住：规则在技能里、prompt 指得到。
        """
        from core.agent import skills as skill_mod

        ok, data = skill_mod.read_skill_file("multi-segment", "SKILL.md")
        self.assertTrue(ok)
        body = data.get("content") or ""
        for phrase in ("① 怎么分段", "② 挂哪些参考图", "③ 多张角色图",
                       "④ 多源汇入", "⑤ 续写断点", "⑥ 判断不了"):
            self.assertIn(phrase, body)
        # prompt 里要有指路
        messages, _media = route_messages._build_messages(
            [{"role": "user", "text": "你好"}],
            {"context_turns": 5, "context_tokens": 128},
            False,
            None,
            [],
        )
        system = messages[0]["content"]
        self.assertIn("多段生成串链", system)
        self.assertIn("load_skill", system)

    def test_attach_snapshot_in_place(self):
        route_state._canvas_snapshots["c1"] = {
            "data": {
                "nodes": [{"id": "n1", "title": "画布", "type": "workflow", "mediaCount": 1}],
                "edges": [],
            },
            "ts": 1,
            "seq": 1,
        }
        messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "看看画布"}]
        route_messages._attach_snapshot(messages, route_messages._canvas_context("c1"))
        self.assertIn("画布快照", messages[-1]["content"])
        self.assertIn("「画布」", messages[-1]["content"])
        # 角色不额外增加：快照挂在最后一条 user 上，不破坏 user/assistant 交替
        self.assertEqual(len(messages), 2)

    def test_attach_snapshot_vision_list(self):
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "这是什么"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,x"}},
                ],
            }
        ]
        route_messages._attach_snapshot(messages, "节点：A")
        self.assertEqual(messages[0]["content"][0]["type"], "text")
        self.assertIn("画布快照", messages[0]["content"][0]["text"])
        self.assertEqual(messages[0]["content"][-1]["type"], "image_url")


# ---------------------------------------------------------------- 会话版本 / 合并
class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self._old_dir = agent_sessions._session_dir
        agent_sessions._session_dir = lambda: self.temp.name
        self.addCleanup(lambda: setattr(agent_sessions, "_session_dir", self._old_dir))
        # 首次 PUT 到不存在的 id 时后端会新建一个随机 id 的会话，
        # 后续请求统一用响应里返回的那个 id
        self.sid = ""

    def save(self, payload, sid=None):
        response = run(
            agent_routes.save_session(FakeRequest(payload, {"session_id": sid or self.sid or "s1"}))
        )
        created = getattr(response, "data", None)
        if isinstance(created, dict) and created.get("id"):
            self.sid = created["id"]
        return response

    def test_code_open_survives_save_and_reload(self):
        """正文代码块的折叠状态要真的经过落盘往返——这是用户最在意的：
        刷新页面后，收起来的那几段大段提示词应该还是收起的"""
        msg = message("u-1", "看这段 ```text\nabc\n```", role="assistant")
        msg["codeOpen"] = {"0": False, "2": True}
        self.save({"messages": [msg]})
        session = run(agent_routes.get_session(FakeRequest(None, {"session_id": self.sid})))
        saved = session.data["messages"][0]
        self.assertEqual(saved["codeOpen"], {"0": False, "2": True})

    def test_skills_survive_save_and_reload(self):
        """这一轮展开了哪几个技能要能回看：刷新后气泡上还看得见，
        否则一条勾了三个技能的消息回看时看起来什么都没勾"""
        msg = message("u-s", "一起做个视频", role="user")
        msg["skills"] = ["web", "pdf", "", None, "  web  "]
        self.save({"messages": [msg]})
        session = run(agent_routes.get_session(FakeRequest(None, {"session_id": self.sid})))
        # 空值 / None 丢掉，其余原样保留（去重是前端的事，后端只管别写坏）
        self.assertEqual(session.data["messages"][0]["skills"], ["web", "pdf", "web"])

    def test_skills_capped_and_ignored_when_not_list(self):
        msg = message("u-t", "x", role="user")
        msg["skills"] = [f"s{i}" for i in range(20)]
        self.save({"messages": [msg]})
        session = run(agent_routes.get_session(FakeRequest(None, {"session_id": self.sid})))
        self.assertEqual(len(session.data["messages"][0]["skills"]), 8)
        # 不是列表就当没勾：别把字符串拆成一个个字符
        other = message("u-u", "y", role="user")
        other["skills"] = "web"
        self.save({"messages": [msg, other]})
        session = run(agent_routes.get_session(FakeRequest(None, {"session_id": self.sid})))
        self.assertNotIn("skills", session.data["messages"][1])

    def test_code_open_rejects_bad_keys(self):
        """段号必须是 0 起的整数、值必须是布尔：错位比没有更糟"""
        msg = message("u-2", "x", role="assistant")
        msg["codeOpen"] = {"0": False, "abc": True, "-1": False, "1": "false"}
        self.save({"messages": [msg]})
        session = run(agent_routes.get_session(FakeRequest(None, {"session_id": self.sid})))
        self.assertEqual(session.data["messages"][0]["codeOpen"], {"0": False})

    def test_revision_merge_keeps_other_tab_messages(self):
        a = message("u-a", "A", ts=100)
        b = message("u-b", "B", ts=300)
        c = message("u-c", "C", ts=200)

        first = self.save({"messages": [a]})
        self.assertEqual(first.data["revision"], 1)

        second = self.save({"messages": [a, b], "base_revision": 1})
        self.assertEqual(second.data["revision"], 2)

        # 另一个标签页还停在 revision 1：它的 C 不能把 B 挤掉
        third = self.save({"messages": [a, c], "base_revision": 1})
        self.assertEqual(third.data["revision"], 3)
        # 合并进来的消息要回给前端：不回的话它下一次保存会把 B 又冲掉
        self.assertEqual([m["uid"] for m in third.data["added"]], ["u-b"])
        saved = agent_sessions._load_session(self.sid)
        self.assertEqual([m["uid"] for m in saved["messages"]], ["u-a", "u-c", "u-b"])

    def test_same_uid_prefers_incoming(self):
        a = message("u-a", "A", ts=100)
        self.save({"messages": [a]})
        edited = message("u-a", "A（改过）", ts=100)
        self.save({"messages": [edited], "base_revision": 1})
        saved = agent_sessions._load_session(self.sid)
        self.assertEqual(saved["messages"][0]["text"], "A（改过）")
        self.assertEqual(len(saved["messages"]), 1)

    def test_no_base_revision_replaces(self):
        self.save({"messages": [message("u-a", "A", ts=1), message("u-b", "B", ts=2)]})
        # 老前端（不带 base_revision）：保持原来的「整份覆盖」语义
        self.save({"messages": [message("u-a", "A", ts=1)]})
        saved = agent_sessions._load_session(self.sid)
        self.assertEqual([m["uid"] for m in saved["messages"]], ["u-a"])
        self.assertTrue(os.path.isfile(os.path.join(self.temp.name, self.sid + ".json.bak")))

    def test_trace_is_cleaned_and_uid_validated(self):
        self.save(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "text": "done",
                        "uid": "bad uid!",
                        "trace": [
                            {
                                "name": "generate",
                                "state": "done",
                                "args": {"workflow": "W", "nested": {"x": 1}},
                                "error": "",
                                "promptId": "pid-1",
                            }
                        ],
                    }
                ]
            }
        )
        saved = agent_sessions._load_session(self.sid)
        entry = saved["messages"][0]
        self.assertNotIn("uid", entry)
        # 结构化参数（canvas_ops 的 ops、generate 的 params）要压成 JSON 保留下来：
        # 以前直接丢掉，轨迹里看不到模型提交了什么，排障完全瞎
        self.assertEqual(entry["trace"][0]["args"]["workflow"], "W")
        self.assertIn('"x": 1', entry["trace"][0]["args"]["nested"])
        # 任务 id 要真的存进会话文件：刷新后补产物全靠它
        self.assertEqual(entry["trace"][0]["promptId"], "pid-1")
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(agent_sessions._list_sessions()[0]["revision"], 1)

    def test_trace_keeps_detail_for_recovered_results(self):
        """断线补回的产物也要能点「明细」：明细必须跟着轨迹一起落盘"""
        detail = {
            "params": [
                {
                    "node": "3",
                    "key": "text",
                    "label": "提示词",
                    "type": "text",
                    "value": "雪山上的雪豹",
                },
                {"node": "7", "key": "seed", "label": "种子", "type": "number", "value": 12345},
            ],
            "ignored": ["wh_ratio"],
        }
        self.save(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "text": "ok",
                        "trace": [
                            {
                                "name": "generate",
                                "state": "skipped",
                                "promptId": "pid-2",
                                "detail": detail,
                            }
                        ],
                    }
                ]
            }
        )
        saved = agent_sessions._load_session(self.sid)
        row = saved["messages"][0]["trace"][0]
        self.assertEqual(row["detail"]["params"][1]["value"], 12345)
        self.assertEqual(row["detail"]["ignored"], ["wh_ratio"])

        # 脏明细（缺 node / key 的行）清洗后什么都不剩：整条丢掉，
        # 别让前端拿到半截数据把明细表渲染错
        self.save(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "text": "ok",
                        "trace": [
                            {
                                "name": "generate",
                                "state": "skipped",
                                "detail": {"params": [{"label": "没有 key"}]},
                            }
                        ],
                    }
                ]
            }
        )
        saved = agent_sessions._load_session(self.sid)
        self.assertNotIn("detail", saved["messages"][0]["trace"][0])

    def test_partial_update_does_not_touch_messages(self):
        self.save({"messages": [message("u-a", "A", ts=1)]})
        self.save({"name": "改名"})
        saved = agent_sessions._load_session(self.sid)
        self.assertEqual(saved["name"], "改名")
        self.assertEqual(len(saved["messages"]), 1)

    def test_old_session_without_revision(self):
        path = os.path.join(self.temp.name, "old.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"id": "old", "name": "老会话", "messages": []}, handle, ensure_ascii=False)
        data = agent_sessions._load_session("old")
        self.assertEqual(data["revision"], 0)


# ---------------------------------------------------------------- 前后端字段契约
class DupFieldNameTests(unittest.TestCase):
    """同一个工作流里两个字段共用 key 时，别把值填错位置。

    2026-12-20 真实翻车：MiniMax_H3_Ref 的提示词（节点 324，textarea）和
    时长（节点 147:132，number）都叫 value，用户说「跑一段 5 秒的视频」，
    5 被写进了提示词。
    """

    H3 = [
        {"nodeId": "324", "key": "value", "type": "textarea", "label": ""},
        {"nodeId": "147:132", "key": "value", "type": "number", "label": "时长"},
        {"nodeId": "147:115", "key": "megapixels", "type": "number", "label": "百万像素"},
        {"nodeId": "332", "key": "file", "type": "video", "label": "file"},
    ]

    def setUp(self):
        self.pick = importlib.import_module("infcanvas.core.agent.tools.generate")._pick_param_field
        self.display = importlib.import_module("infcanvas.core.agent.tools.read")._display_label

    def test_empty_label_gets_readable_name(self):
        """没配名字的字段对模型显示成「提示词 / 参考图」，不是拿 key 顶替"""
        prompt = {"nodeId": "324", "key": "value", "type": "textarea", "label": ""}
        image = {"nodeId": "315", "key": "image_paths", "type": "image_list", "label": ""}
        self.assertEqual(self.display(prompt), "提示词")
        self.assertEqual(self.display(image), "参考图")
        # 配过名字的原样用
        self.assertEqual(self.display(self.H3[1]), "时长")

    def test_number_goes_to_number_field(self):
        """5 / "5" / "5秒" 都该落到「时长」而不是提示词"""
        for value in (5, 5.0, "5", "5秒", "5 秒", "1.5s"):
            field = self.pick(self.H3, "value", value)
            self.assertIsInstance(field, dict)
            self.assertEqual(field["nodeId"], "147:132", f"{value!r} 应该落到时长")

    def test_text_goes_to_prompt(self):
        field = self.pick(self.H3, "value", "赛博朋克雨夜武士")
        self.assertEqual(field["nodeId"], "324")

    def test_label_lookup_still_works(self):
        self.assertEqual(self.pick(self.H3, "时长", 5)["nodeId"], "147:132")
        self.assertEqual(self.pick(self.H3, "提示词", "abc")["nodeId"], "324")
        self.assertEqual(self.pick(self.H3, "megapixels", 0.2)["nodeId"], "147:115")

    def test_same_type_ambiguity_is_reported(self):
        """两个同类型又都没名字的字段：分不清就交回去报错，不能猜"""
        ace = [
            {"nodeId": "2", "key": "value", "type": "textarea", "label": ""},
            {"nodeId": "3", "key": "value", "type": "textarea", "label": ""},
        ]
        field = self.pick(ace, "value", "歌词")
        self.assertIsInstance(field, dict)
        self.assertIn("__ambiguous__", field)
        self.assertEqual(len(field["__ambiguous__"]), 2)


class FieldContractTests(unittest.TestCase):
    """前端落盘的字段必须被后端白名单接住。

    后端 routes/agent/sessions.py 是白名单式清洗：没列进去的字段静默丢弃。
    往消息里加一个字段、忘了同步后端，表现是「功能刷新后没生效」，界面上
    一点异常都看不出来（detail 就这么丢过一次）。这里拿前端声明的清单
    和真实现做比对，漏一个就红。
    """

    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    AGENT_JS = os.path.join(ROOT, "frontend", "src", "features", "agent", "useAgent.js")

    @classmethod
    def frontend_list(cls, name):
        """从前端源码里取 export const NAME = [ 'a', 'b' ]; 的字面量"""
        with open(cls.AGENT_JS, "r", encoding="utf-8") as handle:
            source = handle.read()
        match = re.search(
            rf"export const {name}\s*=\s*\[(.*?)\];", source, re.S
        )
        if not match:
            raise AssertionError(f"前端找不到 {name}：契约清单被删或改名了")
        # 先剥掉注释（说明里会提到字段名，比如 // {"段号": bool}），
        # 再取所有字符串字面量：多行、单行两种写法都要认
        body = re.sub(r"/\*[\s\S]*?\*/|//[^\n]*", "", match.group(1))
        return set(re.findall(r'"([^"]+)"', body))

    def test_message_fields_are_persisted(self):
        sent = self.frontend_list("MESSAGE_FIELDS")
        persisted = set(route_sessions.MESSAGE_FIELDS)
        self.assertTrue(sent, "前端 MESSAGE_FIELDS 是空的")
        self.assertEqual(
            sent - persisted,
            set(),
            f"前端会发但后端不落盘的字段：{sorted(sent - persisted)}"
            "（去 routes/agent/sessions.py 的 MESSAGE_FIELDS 补上）",
        )

    def test_result_fields_are_persisted(self):
        sent = self.frontend_list("RESULT_FIELDS")
        persisted = set(route_sessions.RESULT_FIELDS)
        self.assertTrue(sent, "前端 RESULT_FIELDS 是空的")
        self.assertEqual(
            sent - persisted,
            set(),
            f"产物字段后端不落盘：{sorted(sent - persisted)}"
            "（去 _clean_results 里补上，detail 当初就是漏在这里）",
        )

    def test_clean_results_keeps_declared_fields(self):
        """声明的字段真的能穿过清洗函数——比只比清单更接近真实行为"""
        detail = {"params": [{"node": "1", "key": "k", "value": "v"}], "ignored": []}
        cleaned = route_sessions._clean_results(
            [
                {
                    "label": "l",
                    "workflow": "w",
                    "refs": [{"filename": "a.png"}],
                    "texts": [],
                    "detail": detail,
                    "textOpen": False,
                }
            ]
        )
        self.assertEqual(len(cleaned), 1)
        for field in route_sessions.RESULT_FIELDS:
            self.assertIn(field, cleaned[0], f"字段 {field} 在清洗后丢了")
        self.assertEqual(cleaned[0]["detail"]["params"][0]["key"], "k")
        # 正文折叠状态要原样存下来：刷新后得保持用户上次收起的那个样子
        self.assertIs(cleaned[0]["textOpen"], False)

    def test_text_open_only_when_set(self):
        """没点过折叠就不写这个字段：由前端按「长文默认收起」算默认值，
        脏值（字符串 "false" 之类）也不能落盘，否则前端 typeof 判断会以为用户点过"""
        rows = route_sessions._clean_results(
            [
                {"label": "a", "texts": ["x"]},
                {"label": "b", "texts": ["x"], "textOpen": "false"},
                {"label": "c", "texts": ["x", "y"], "textOpen": [True, "false"]},
            ]
        )
        self.assertNotIn("textOpen", rows[0])
        self.assertNotIn("textOpen", rows[1])
        self.assertNotIn("textOpen", rows[2])

    def test_multi_text_open_per_segment(self):
        """多段产物逐段记：中英各一段时，用户只想收英文，中文那段得保持展开。
        数组长度和 texts 对齐，缺的位按展开补齐"""
        rows = route_sessions._clean_results(
            [
                {"label": "m", "texts": ["中文", "english"], "textOpen": [True, False]},
                {"label": "n", "texts": ["一", "二", "三"], "textOpen": [False]},
                # 收起的组（长文不带 textOpen）不该白得一个数组
                {"label": "o", "texts": ["一"], "textOpen": [False, True]},
            ]
        )
        self.assertEqual(rows[0]["textOpen"], [True, False])
        # 只存了第一段：其余按「展开」补
        self.assertEqual(rows[1]["textOpen"], [False, True, True])
        # 单段文本不接受数组形式（否则前端按布尔取值会读到整个数组）
        self.assertNotIn("textOpen", rows[2])


# ---------------------------------------------------------------- 内容审核拦截
class InspectionTests(unittest.TestCase):
    """上游内容审核拒绝（阿里云 data_inspection_failed）的处理。

    真实踩过的坑：一条带图消息让整条对话彻底不能用——图一直在历史里，
    之后每句提问都被同一张图卡住。这里锁住三条防线：
    认得出这个错误、能定位到是哪张图、记住之后不再带。
    """

    CFG = {"context_turns": 5, "context_tokens": 128}
    BODY = (
        '{"code":"data_inspection_failed","message":"An error occurred in model serving, '
        'error message is: [Input image [0] data may contain inappropriate content.]"}'
    )

    def raw(self):
        return [
            {
                "role": "user",
                "text": "看看这张图",
                "uid": "u1",
                "images": ["data:image/jpeg;base64,AAAA"],
            },
            {"role": "assistant", "text": "好的", "uid": "a1"},
            {"role": "user", "text": "你好", "uid": "u2"},
        ]

    def test_recognizes_upstream_rejection(self):
        self.assertTrue(route_chat._is_inspection_error(400, self.BODY))
        self.assertTrue(
            route_chat._is_inspection_error(403, "Image inappropriate content detected")
        )
        # 普通报错不能被误判成审核问题，否则会被「摘图重发」掩盖
        self.assertFalse(route_chat._is_inspection_error(400, "unknown field stream_options"))
        self.assertFalse(route_chat._is_inspection_error(500, self.BODY))

    def test_names_index_maps_whole_image(self):
        media = _fake_media(2)
        # [0] 是整次请求里第 0 张图
        self.assertEqual([e["name"] for e in route_chat._suspect_media(media, self.BODY)], ["img0"])
        # 上游没说序号：全部算可疑
        everything = route_chat._suspect_media(media, "data_inspection_failed")
        self.assertEqual(len(everything), 2)

    def test_rejected_image_is_kept_out_next_turn(self):
        messages, media = route_messages._build_messages(self.raw(), self.CFG, True)
        self.assertEqual(media[0]["slot"], "u1#0")
        # 记住之后重建：图不再发出去，但那条消息的文字还在（不能整条丢掉）
        again, media2 = route_messages._build_messages(
            self.raw(), self.CFG, True, skip_images={"u1#0"}
        )
        self.assertEqual(media2, [])
        texts = [m["content"] for m in again if m["role"] == "user"]
        self.assertIn("看看这张图", texts)

    def test_messages_are_short(self):
        """给用户看的文案要一行读完：报错态那块是整条消息高亮的，太长会顶掉半屏"""
        for text in (route_chat._inspection_message(), route_chat._SKIP_NOTICE):
            self.assertLessEqual(len(text), 30, f"文案太长：{text}")

    def test_retry_clears_the_record(self):
        route_chat._remember_rejected("s-retry", [{"slot": "u1#0"}])
        self.assertEqual(route_chat._rejected_of("s-retry"), {"u1#0"})
        route_chat._forget_rejected("s-retry")
        self.assertEqual(route_chat._rejected_of("s-retry"), set())

    def test_images_are_named_for_the_model(self):
        """模型要知道附图叫什么，才能把文件名传给 generate（「用第二张图去跑」）"""
        messages, _media = route_messages._build_messages(self.raw(), self.CFG, True)
        content = [m for m in messages if m["role"] == "user"][0]["content"]
        text = content[0]["text"]
        self.assertIn("附图1", text)


def _fake_media(count):
    return [
        {"slot": f"u1#{i}", "name": f"img{i}", "dataUrl": f"data:image/jpeg;base64,{i}"}
        for i in range(count)
    ]


# ---------------------------------------------------------------- 回合互斥
class RefusedInstructionTests(unittest.TestCase):
    def test_restating_rule_unblocks_refusal(self):
        """用户拒绝了之后又明确立规矩，应该放行——否则永远记不上。

        2026-12-21 真实反馈：拒绝过「以后跑四视图用 Qwen2.1」之后再说一遍，
        模型一直回「你之前选择过不记录」，用户没法翻案。
        """
        restate = route_chat._user_restates_rule
        self.assertTrue(restate([{"role": "user", "text": "以后跑四视图的内容默认用 Qwen2.1 工作流"}]))
        self.assertTrue(restate([{"role": "user", "text": "记一下：以后跑图都默认用默认分辨率"}]))
        # 纠正一次做法不是立规矩
        self.assertFalse(restate([{"role": "user", "text": "分辨率不用这么低，跑图就用工作流默认的"}]))
        self.assertFalse(restate([{"role": "user", "text": "这次用 9:16"}]))

    def test_accepting_clears_previous_refusal(self):
        """用户这次点了「记住」，之前的拒绝记录就该作废"""
        route_chat._remember_refused(self.SID, "以后跑四视图默认用 Qwen2.1")
        self.assertTrue(route_chat._is_refused(self.SID, "以后跑四视图默认用 Qwen2.1"))
        route_chat._forget_refused(self.SID, "以后跑四视图默认用 Qwen2.1")
        self.assertFalse(route_chat._is_refused(self.SID, "以后跑四视图默认用 Qwen2.1"))

    """用户点过「忽略」的长期规则，之后不再发起弹窗。

    2026-12-20 真实对话：用户一句「分辨率不用这么低，跑图就用工作流默认的」
    说了三遍，模型每轮都发起 remember_instruction，用户每轮都点忽略——
    三张一模一样的确认卡把对话切碎了，而他只是在纠正这一次的跑法。
    """

    SID = "sess-refused"

    def setUp(self):
        route_chat._REFUSED_INSTRUCTIONS.clear()

    def tearDown(self):
        route_chat._REFUSED_INSTRUCTIONS.clear()

    def _msgs(self, text):
        return [{"role": "user", "text": text, "uid": "u1"}]

    def test_refused_rule_is_remembered(self):
        route_chat._remember_refused(self.SID, "以后跑图不要主动调低分辨率，使用工作流默认分辨率")
        self.assertTrue(
            route_chat._is_refused(self.SID, "以后跑图不要主动调低分辨率，使用工作流默认分辨率")
        )
        # 换个说法也算同一件事
        self.assertTrue(
            route_chat._is_refused(self.SID, "以后跑图都用工作流默认分辨率，不要主动调低分辨率")
        )
        # 别的规则不受影响
        self.assertFalse(route_chat._is_refused(self.SID, "以后跑音乐默认用 qwen skill 写提示词"))

    def test_refused_rule_does_not_nudge_again(self):
        """被拒绝过之后，用户再说一次时不再催模型去记。"""
        ask = "以后跑图都用工作流默认分辨率"
        self.assertTrue(route_chat._rule_ask_needs_remember("好的", self._msgs(ask), self.SID))
        route_chat._remember_refused(self.SID, ask)
        self.assertFalse(route_chat._rule_ask_needs_remember("好的", self._msgs(ask), self.SID))

    def test_explicit_remember_request_still_works(self):
        """用户明说「记一下」时，即使之前忽略过也照常处理。"""
        route_chat._remember_refused(self.SID, "以后跑图都用工作流默认分辨率")
        self.assertTrue(
            route_chat._rule_ask_needs_remember("好的", self._msgs("记一下"), self.SID)
        )

    def test_refusal_is_per_session(self):
        route_chat._remember_refused(self.SID, "以后跑图都用工作流默认分辨率")
        self.assertFalse(
            route_chat._is_refused("另一个会话", "以后跑图都用工作流默认分辨率")
        )

    def test_plain_correction_still_not_matched(self):
        """「分辨率不用这么低」本身不带跨会话词，不算规则，不催记。"""
        self.assertFalse(
            route_chat._rule_ask_needs_remember(
                "已按默认分辨率跑好", self._msgs("分辨率不用这么低，跑图就用工作流默认的"), self.SID
            )
        )


class TurnTests(unittest.TestCase):
    def test_same_canvas_is_exclusive(self):
        async def case():
            first = agent_tools.begin_turn("c1")
            self.assertIsNotNone(first)
            self.assertIsNone(agent_tools.begin_turn("c1"))
            other = agent_tools.begin_turn("c2")
            self.assertIsNotNone(other)
            agent_tools.end_turn(first)
            self.assertIsNone(agent_tools.turn_for("c1"))
            # 过期回合不能注销后来者
            third = agent_tools.begin_turn("c1")
            agent_tools.end_turn(first)
            self.assertIs(agent_tools.turn_for("c1"), third)
            agent_tools.end_turn(third)
            agent_tools.end_turn(other)
            self.assertIsNone(agent_tools.turn_for("c1"))

        asyncio.run(case())


class ClientGoneTests(unittest.TestCase):
    """客户端断开检测：刷新 / 关页面之后不该再调模型、再跑新工具"""

    def test_transport_none_means_gone(self):
        # aiohttp 在 connection_lost 里把 request.transport 置成 None
        self.assertTrue(route_chat._client_gone(types.SimpleNamespace(transport=None)))

    def test_live_transport_means_alive(self):
        self.assertFalse(route_chat._client_gone(types.SimpleNamespace(transport=object())))

    def test_missing_transport_is_not_gone(self):
        # 老版本 aiohttp / 测试替身没有 transport 属性：按「没断」处理。
        # 反过来的话正常请求会被误判成断开，整轮什么都不做
        self.assertFalse(route_chat._client_gone(object()))

    def test_loop_checks_client_before_calling_model(self):
        """检测必须挂在每轮开头、且在调模型之前。

        挂在工具执行之后等于白跑一轮模型；挂在 session.post 之后更是完全没用。
        这段逻辑在 handler 里没法直接单测，所以用源码位置钉住。
        """
        src = inspect.getsource(route_chat.agent_chat)
        loop = src.index("for _round in range(rounds + 1):")
        head = src[loop:]
        self.assertIn("_client_gone(request)", head)
        self.assertLess(
            head.index("_client_gone(request)"),
            head.index("session.post"),
            "断连检测必须在调模型之前",
        )


class VideoFrameTests(unittest.TestCase):
    """视频抽帧：时间点、布局、宫格拼图。

    这一层全是纯函数（不需要 PyAV、不需要真视频），解码那部分由
    scripts/probe_frames.py 在真机上验证。
    """

    def setUp(self):
        self.video = importlib.import_module("infcanvas.core.video")

    # ------------------------------------------------------------ 时间点
    def test_last_frame_excludes_ending(self):
        """末端那一刻视频已经结束：4 秒 @1s 是 0/1/2/3 四帧，不是五帧。

        多出来的这一帧会让 4 秒视频变成 3×2 布局、右下角空一格，
        明明只有 4 帧却像拼图缺了一块。
        """
        times, note = self.video._frame_times(4, 1)
        self.assertEqual(times, [0.0, 1.0, 2.0, 3.0])
        self.assertEqual(note, "")

    def test_interval_is_honoured(self):
        times, _ = self.video._frame_times(4, 0.5)
        self.assertEqual(times, [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5])

    def test_range_limits(self):
        times, _ = self.video._frame_times(10, 0.25, start=1, end=2)
        self.assertEqual(times[0], 1.0)
        self.assertTrue(all(1.0 <= t < 2.0 for t in times))

    def test_over_limit_widens_and_explains(self):
        """超上限时自动放大间隔，而且要如实告诉模型，不能悄悄少抽。"""
        times, note = self.video._frame_times(60, 1, max_frames=12)
        self.assertLessEqual(len(times), 12)
        self.assertIn("已改为", note)
        self.assertIn("start / end", note)

    def test_note_counts_frames_the_same_way_as_sampling(self):
        """note 里报的帧数必须和真实抽出来的数量一致。

        之前写的是 int(span//interval)+1，比实际多算一帧（末帧已排除），
        真实对话里模型据此说出「会抽出 21 帧」，而 10 秒 @0.5s 其实是 20 帧。
        """
        _, note = self.video._frame_times(10, 0.5, max_frames=12)
        self.assertIn("会抽 20 帧", note)
        self.assertNotIn("21 帧", note)

    def test_many_frames_split_into_sheets(self):
        """帧数超过单张上限时拆成多张，而不是把间隔拉粗。"""
        times, note = self.video._frame_times(10, 0.5)  # 20 帧
        self.assertEqual(len(times), 20)
        self.assertEqual(note, "", "20 帧在 36 帧上限内，不该被降级")
        chunks = self.video._chunk(times, self.video.MAX_FRAMES)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(len(chunks[0]), 12)
        self.assertEqual(len(chunks[1]), 8)

    def test_twenty_frames_does_not_trigger_widening(self):
        """真实对话里的场景：10 秒 0.5 秒一帧，用户要的精度必须保住。"""
        times, note = self.video._frame_times(10, 0.5, max_frames=36)
        self.assertEqual(len(times), 20)
        self.assertEqual(note, "")

    def test_short_video_gives_one_frame(self):
        times, _ = self.video._frame_times(0.8, 1)
        self.assertEqual(times, [0.0])

    def test_bad_inputs_do_not_raise(self):
        for duration, interval in ((0, 1), (None, 1), (5, 0), (5, None), (-1, 1)):
            times, _ = self.video._frame_times(duration, interval)
            self.assertTrue(times, f"duration={duration} interval={interval} 不该返回空")

    # ------------------------------------------------------------ 布局
    def test_layout_is_a_timeline_for_short_clips(self):
        """4 帧横排成一条时间轴：时间从左到右推进，最容易看出运动方向。"""
        self.assertEqual(self.video._grid_layout(4), (4, 1))
        self.assertEqual(self.video._grid_layout(1), (1, 1))
        self.assertEqual(self.video._grid_layout(3), (3, 1))

    def test_layout_for_mid_length(self):
        self.assertEqual(self.video._grid_layout(5), (3, 2))
        self.assertEqual(self.video._grid_layout(9), (3, 3))
        self.assertEqual(self.video._grid_layout(12), (4, 3))

    def test_layout_never_loses_cells(self):
        for count in range(1, 25):
            columns, rows = self.video._grid_layout(count)
            self.assertGreaterEqual(columns * rows, count, f"{count} 帧放不下")

    # ------------------------------------------------------------ 拼图
    def test_portrait_cells_are_not_squashed(self):
        """竖屏视频的格子必须跟着画面变高，不能被压成细条。

        真实踩过：格子固定正方形时，9:16 的画只剩中间一条，模型看不清内容。
        """
        from PIL import Image

        frames = [(0.0, Image.new("RGB", (360, 640), (120, 40, 90)))]
        grid = self.video._video_grid(frames, cell_w=240)
        _, height = grid.size
        self.assertGreater(height, 240 * 1.2, "竖屏格子高度不该接近正方形")

    def test_landscape_grid_is_wide_not_tall(self):
        from PIL import Image

        frames = [
            (float(index), Image.new("RGB", (640, 360), (40, 80, 160)))
            for index in range(4)
        ]
        grid = self.video._video_grid(frames, cell_w=300)
        width, height = grid.size
        self.assertEqual(width, 1200)
        self.assertLess(height, width / 3, "横屏 4 帧应该是一条扁时间轴")

    def test_empty_frames_returns_none(self):
        self.assertIsNone(self.video._video_grid([]))

    def test_format_time_keeps_one_decimal(self):
        self.assertEqual(self.video._format_time(1.5), "1.5s")
        self.assertEqual(self.video._format_time(12), "12.0s")

    # ------------------------------------------------------------ 接入
    def test_view_tool_spec_accepts_frame_params(self):
        """工具描述里必须有抽帧参数，模型才知道能传 interval / start / end。"""
        spec = next(
            item for item in specs_mod.TOOL_SPECS
            if item["function"]["name"] == "view_asset"
        )
        props = spec["function"]["parameters"]["properties"]
        for key in ("interval", "start", "end", "max_frames"):
            self.assertIn(key, props, f"view_asset 缺少参数 {key}")
        # 不许批量抽帧这条必须写在描述里，否则模型会为了解素材库把视频全抽一遍
        self.assertIn("只抽用户明确要看的那一个视频", spec["function"]["description"])

    def test_video_goes_through_view_asset(self):
        """视频现在走抽帧返回宫格，不再是一句「看不了」。"""
        self.assertIn("_view_video", inspect.getsource(agent_tool_read.exec_view_asset))


if __name__ == "__main__":
    unittest.main(verbosity=2)
