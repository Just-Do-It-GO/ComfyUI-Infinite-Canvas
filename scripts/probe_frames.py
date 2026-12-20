"""抽帧探测：在真机上验证 core/video.py 的抽帧与宫格效果。

和 test_agent.py 的区别：那个跑纯逻辑（时间点 / 布局），这个要真的解码视频。
所以必须有 PyAV 和一段真实视频，通常在你的 ComfyUI 机器上跑。

用法：
    # 用 ComfyUI input 目录里的视频（走 ComfyUI 的 /view 下载再抽）
    python3 scripts/probe_frames.py infinite_canvas_80f7c9918745c7ee.mp4

    # 指定间隔 / 范围
    python3 scripts/probe_frames.py xxx.mp4 --interval 0.5
    python3 scripts/probe_frames.py xxx.mp4 --start 1 --end 3 --interval 0.25

    # 直接给本地文件路径
    python3 scripts/probe_frames.py /path/to/video.mp4 --local

输出：
    - 控制台打印元数据 / 时间点 / 宫格尺寸
    - 宫格图写到 --out（默认 /tmp/ic_grid_<名字>.webp）

环境变量：
    COMFYUI_HOST   默认 http://127.0.0.1:8188
"""

import argparse
import os
import sys
import types
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HOST = os.environ.get("COMFYUI_HOST", "http://127.0.0.1:8188")


def _stub_folder_paths(temp_root):
    """core.paths 会 import folder_paths；没有 ComfyUI 时用临时目录顶着"""
    if "folder_paths" in sys.modules:
        return
    module = types.ModuleType("folder_paths")

    def _mk(name):
        path = os.path.join(temp_root, name)
        os.makedirs(path, exist_ok=True)
        return path

    module.get_user_directory = lambda: _mk("user")
    module.get_input_directory = lambda: _mk("input")
    module.get_output_directory = lambda: _mk("output")
    module.get_temp_directory = lambda: _mk("temp")
    sys.modules["folder_paths"] = module


def _download(name, source_type, dest):
    """从 ComfyUI 的 /view 拉一个文件，返回本地路径"""
    query = urllib.parse.urlencode({"filename": name, "type": source_type, "subfolder": ""})
    url = f"{HOST}/view?{query}"
    print(f"下载 {url}")
    with urllib.request.urlopen(url, timeout=120) as response, open(dest, "wb") as handle:
        while True:
            chunk = response.read(1 << 16)
            if not chunk:
                break
            handle.write(chunk)
    size = os.path.getsize(dest)
    print(f"  -> {dest}（{size / 1024 / 1024:.1f} MB）")
    return dest


def main():
    parser = argparse.ArgumentParser(description="抽帧探测：验证 core/video.py 在真视频上的效果")
    parser.add_argument("target", help="视频文件名（ComfyUI input/output 里）或本地路径（配 --local）")
    parser.add_argument("--local", action="store_true", help="target 是本地文件路径，不走 ComfyUI 下载")
    parser.add_argument("--type", default="input", choices=["input", "output"], help="ComfyUI 目录")
    parser.add_argument("--interval", type=float, default=1.0, help="抽帧间隔（秒），默认 1.0")
    parser.add_argument("--start", type=float, default=None, help="起始秒")
    parser.add_argument("--end", type=float, default=None, help="结束秒")
    parser.add_argument("--max-frames", type=int, default=12, help="最多几帧，默认 12")
    parser.add_argument("--out", default="", help="宫格图输出路径")
    args = parser.parse_args()

    import tempfile

    temp_root = tempfile.mkdtemp(prefix="ic_probe_")
    _stub_folder_paths(temp_root)

    try:
        import av  # noqa: F401
    except Exception as exc:
        print(f"[FAIL] 这台机器没有 PyAV：{exc}")
        print("       装一下再跑：pip install av")
        return 2

    try:
        from core import video
    except Exception as exc:
        print(f"[FAIL] 导入 core.video 失败：{exc}")
        return 2

    if args.local:
        src = args.target
        if not os.path.isfile(src):
            print(f"[FAIL] 本地文件不存在：{src}")
            return 2
    else:
        name = os.path.basename(args.target)
        local = os.path.join(temp_root, name)
        try:
            src = _download(name, args.type, local)
        except Exception as exc:
            print(f"[FAIL] 下载失败：{exc}")
            return 2

    print()
    print("=== 元数据 ===")
    meta = video._probe_video(src)
    if not meta:
        print("[FAIL] 读不出元数据（不是有效视频 / 不支持的编码）")
        return 1
    print(f"  时长  {meta.get('duration')} s")
    print(f"  分辨率 {meta.get('width')}x{meta.get('height')}")
    print(f"  帧率  {meta.get('fps')} fps")

    print()
    print("=== 抽帧参数 ===")
    print(f"  间隔 {args.interval}s  start={args.start}  end={args.end}  max={args.max_frames}")
    times, note = video._frame_times(
        meta.get("duration"), args.interval, args.start, args.end, args.max_frames
    )
    print(f"  时间点（{len(times)} 帧）：{times}")
    if note:
        print(f"  [注意] {note}")
    print(f"  布局 {video._grid_layout(len(times))}")

    print()
    print("=== 解码 ===")
    try:
        frames = video._decode_frames(src, times)
    except Exception as exc:
        print(f"[FAIL] 解码失败：{exc}")
        return 1
    print(f"  解出 {len(frames)} 帧")
    if not frames:
        print("[FAIL] 一帧都没解出来")
        return 1
    if len(frames) < len(times):
        missing = [t for t in times if t not in [f[0] for f in frames]]
        print(f"  [注意] 少抽了 {missing}")

    print()
    print("=== 拼宫格 ===")
    grid = video._video_grid(frames)
    if grid is None:
        print("[FAIL] 拼图失败")
        return 1
    stem = os.path.splitext(os.path.basename(src))[0][:40]
    out = args.out or os.path.join("/tmp", f"ic_grid_{stem}.webp")
    grid.save(out, format="WEBP", quality=82, method=4)
    size_kb = os.path.getsize(out) / 1024
    print(f"  尺寸 {grid.size[0]}x{grid.size[1]}  文件 {size_kb:.0f} KB")
    print(f"  已写出 {out}")

    print()
    print("=== 完整链路（含缓存与分片）===")
    result = video._grid_for_video(
        src, args.interval, args.start, args.end, args.max_frames
    )
    if not result.get("ok"):
        print(f"[FAIL] {result.get('error')}")
        return 1
    for index, sheet in enumerate(result["grids"], start=1):
        print(
            f"  片 {index}/{len(result['grids'])}  {sheet['width']}x{sheet['height']}"
            f"  {sheet['caption'] or '（单片）'}"
        )
        print(f"      {sheet['gridPath']}")
    print(f"  全部时间点 {len(result['times'])} 帧: {result['times']}")
    if result.get("note"):
        print(f"  [注意] {result['note']}")
    # 再跑一次，确认命中缓存（同一批路径）
    again = video._grid_for_video(src, args.interval, args.start, args.end, args.max_frames)
    same = (
        again.get("ok")
        and [g["gridPath"] for g in again["grids"]]
        == [g["gridPath"] for g in result["grids"]]
    )
    print(f"  二次调用命中缓存={same}")

    print()
    print("[OK] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())