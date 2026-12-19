"""用「普通用户」的口吻测 agent：不提字段名、不提开关、不提工作流名。

真实用户不知道 H3 的 prompt 字段和时长字段都叫 value，也不知道续写要开
「参考视频」开关。这些坑应该由 agent 自己处理掉，而不是等用户指出来。

判定看**最终画布状态**，不看它嘴上怎么说：
- 每个段节点的提示词是不是一段真正的描述（不是 "5"、不是空）
- 时长 / 分辨率有没有真的设上
- 第二段起的「参考视频」开关有没有打开（续写的前提）
- 参考图有没有连到每一段

用法：
    python3 scripts/live_smart.py                 # 全部场景
    python3 scripts/live_smart.py video           # 只跑名字含 video 的
    python3 scripts/live_smart.py --canvas 画布id  # 指定画布（默认 live-smart）
"""

import argparse
import json
import sys
import time

sys.path.insert(0, "scripts")
import importlib.util

_spec = importlib.util.spec_from_file_location("live_probe", "scripts/live_probe.py")
_lp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_lp)

push_canvas = _lp.push_canvas
chat = _lp.chat
canvas_state = _lp.canvas_state


def workflow_fields(name):
    """真实字段定义：用来核对「参数到底写没写进去」"""
    try:
        _status, raw = _lp._call(f"/workflows/{name}/fields", timeout=30)
        return json.loads(raw.decode("utf-8")).get("fields") or []
    except Exception:  # noqa: BLE001
        return []


def read_node_params(canvas):
    """从画布快照里读每个节点的 params，转成 {节点名: {label: value}}"""
    state = canvas_state(canvas)
    nodes = state.get("nodes") or []
    # 快照里 params 是 {nodeId: {key: value}}；这里按节点名归并
    out = {}
    for node in nodes:
        title = node.get("title") or ""
        if not title:
            continue
        # 后端已经把 params 展开成一层 {字段: 值}（见 _flatten_params），
        # 兼容老的两层结构，两种都认
        params = node.get("params") or {}
        flat = {}
        for key, value in params.items():
            if isinstance(value, dict):
                for inner_key, inner_value in value.items():
                    flat[inner_key] = inner_value
            else:
                flat[key] = value
        out[title] = {
            "params": flat,
            "mediaCount": node.get("mediaCount") or 0,
            "inputCount": node.get("inputCount") or 0,
        }
    return out


def is_real_prompt(text):
    """是不是一段像样的提示词，而不是 "5" / "5秒" / 空"""
    body = str(text or "").strip()
    if len(body) < 12:
        return False
    if body.replace(".", "").replace(" ", "").isdigit():
        return False
    return True


def check_video_scene(canvas, before_nodes):
    """核对多段视频的最终状态，返回 (是否通过, 问题列表, 明细)"""
    nodes = read_node_params(canvas)
    # 看全量而不是「本次新增」：模型会复用上一轮建好的段节点，
    # 只数新增会把「复用」误判成「没建」
    segments_all = sorted(nodes.items())
    # 判定标准：节点上带视频类参数（时长 / 百万像素 / 参考视频 任一）。
    # 不能按名字匹配——模型会自己起名（「视频段1」「Video Part 1」…）
    video_marks = ("时长", "百万像素", "参考视频", "switch", "megapixels")
    video_segs = [
        (t, i) for t, i in segments_all
        if any(any(m in str(k) for m in video_marks) for k in i["params"])
    ]
    problems = []
    detail = []

    if len(video_segs) < 2:
        problems.append(f"画布上只有 {len(video_segs)} 个视频段节点，没到 2 段")
        return False, problems, detail

    segments = video_segs
    for idx, (title, info) in enumerate(segments):
        params = info["params"]
        # 提示词：优先取名为 prompt / value 的键；都没有就取最长的那段文本
        prompt = ""
        for key, value in params.items():
            if not isinstance(value, str):
                continue
            if str(key).lower() in ("prompt", "value") or "提示词" in str(key):
                prompt = value
                break
        if not prompt:
            for value in params.values():
                if isinstance(value, str) and len(value) > len(prompt):
                    prompt = value
        detail.append(f"{title}：提示词 {len(prompt)} 字，参数 {list(params)}")

        is_image_node = not any("时长" in str(k) or "switch" in str(k) for k in params)
        if not is_image_node and not is_real_prompt(prompt):
            problems.append(f"「{title}」的提示词不像话（内容：{prompt[:30]!r}）")

        # 第二段起：续写必须打开参考视频开关。
        # 快照里的键是底层字段 key（switch），但也可能有 label 形态，两种都认
        if idx > 0 and not is_image_node:
            switch_keys = [k for k in params if "switch" in str(k).lower() or "参考视频" in str(k)]
            switch_on = any(
                params.get(k) in (True, "true", "True", 1, "1", "on") for k in switch_keys
            )
            if not switch_on:
                problems.append(
                    f"「{title}」没打开「参考视频」开关（续写接不上上一段）；"
                    f"当前参数：{list(params)}"
                )

    # 参考图必须连到每一段：看连线拓扑
    state = canvas_state(canvas)
    edges = state.get("edges") or []
    seg_titles = [t for t, _i in segments]
    for title in seg_titles:
        incoming = [e.get("source") for e in edges if e.get("target") == title]
        if len(incoming) < 1:
            problems.append(f"「{title}」没有任何上游连线（参考图和上一段都没连）")

    return not problems, problems, detail


def check_image_node(canvas, before_nodes):
    """轻场景：画一张图并放到画布上（不跑视频，几十秒就能验完链路）"""
    nodes = read_node_params(canvas)
    new_nodes = [k for k in nodes if k not in before_nodes]
    if not new_nodes:
        return False, ["画布上没有新节点"], []
    return True, [], [f"新节点：{new_nodes}"]


SCENES = [
    {
        # 先跑这个：验证「出图 → 放到画布」的完整链路，几十秒出结果
        "name": "image_to_canvas_plain",
        "say": "画一张全身的人物图，然后放到画布上",
        "check": check_image_node,
        "timeout": 300,
    },
    {
        "name": "video_multi_plain",
        # 完全普通用户的说法：不提字段、不提开关、不提工作流名
        "say": (
            "先画一张全身的人物图，放到画布上。"
            "然后用这个图做 2 段视频，每段 5 秒，第二段接着第一段继续。"
        ),
        "check": check_video_scene,
        "timeout": 900,
    },
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("filter", nargs="?", default="")
    parser.add_argument("--canvas", default="live-smart")
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()

    if args.fresh:
        push_canvas(args.canvas, [], [])
        print("已清空画布")

    before = set(read_node_params(args.canvas))
    print(f"画布：{args.canvas}  已有节点：{len(before)} 个\n")

    scenes = [s for s in SCENES if not args.filter or args.filter in s["name"]]
    passed = failed = 0
    for scene in scenes:
        started = time.time()
        print(f"=== {scene['name']}")
        print(f"  用户说：{scene['say']}")
        # 实时报进度：这个脚本一跑就是几分钟，憋到最后才输出等于没反馈
        def _log(line, transient=False):
            sys.stdout.write(("\r" + line.rstrip()) if transient else ("\n" + line))
            sys.stdout.flush()

        try:
            calls, text, error = chat(
                args.canvas, scene["say"], timeout=scene.get("timeout", 600), on_event=_log
            )
            print()
        except Exception as exc:  # noqa: BLE001
            print(f"  ⚠️ 请求失败：{type(exc).__name__}: {exc}")
            failed += 1
            continue

        print(f"  调用 {len(calls)} 次：{' → '.join(n for n, _a in calls)[:200]}")
        if error:
            print(f"  ⚠️ {error}")

        ok, problems, detail = scene["check"](args.canvas, before)
        for line in detail:
            print(f"    · {line}")
        for line in problems:
            print(f"    ❌ {line}")
        print(f"  {'✅ PASS' if ok else '❌ FAIL'}  用时 {round(time.time() - started)}s")
        if ok:
            passed += 1
        else:
            failed += 1
            if text:
                print(f"  它说：{text[:300]}")

    print(f"\n合计：{passed} 通过 / {failed} 失败")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())