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
agent_tools = importlib.import_module("infcanvas.core.agent.tools")
# 工具白名单住在 specs 里，tools 包只负责转发分发逻辑
specs_mod = importlib.import_module("infcanvas.core.agent.tools.specs")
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
        for expected in ("add_image_node", "attach_media", "connect_nodes", "disconnect_nodes"):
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
        self.assertIn("画布是什么", messages[0]["content"])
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
        self.assertIn("画布是什么", messages[0]["content"])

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
        self.assertEqual(entry["trace"][0]["args"], {"workflow": "W"})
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
