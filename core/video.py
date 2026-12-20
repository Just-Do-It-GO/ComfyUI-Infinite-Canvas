"""视频抽帧：把一段视频变成「带时间戳的宫格图」，让只看得到图片的模型理解视频内容。

为什么要这一层：市面上的 agent 里，只有 Gemini 系的 API 原生收视频（而且服务端
一样是按 fps 抽帧）；OpenAI 兼容协议、本地 vLLM / Ollama / llama.cpp 都没有
video_url 这种 content part。所以「看懂视频」这件事必须在本地做——抽帧，再按
图片发出去。

设计要点：

- 时间点计算（_frame_times）与解码（_decode_frames）分开：前者是纯数学，能在
  没有视频、没有 PyAV 的环境里单测；后者才依赖 PyAV。
- 宫格按帧数自动布局：4 帧横排成一整条时间轴，比 2×2 更看得出「动作在推进」。
  格数固定 3×3 会让 4 秒的视频空掉 5 格。
- 每格按原始比例缩放、留边补齐，绝不拉伸；左上角标时间戳。
- 缓存只存拼好的宫格，不存单帧——模型拿到的就是宫格，单帧是中间产物。
"""

import hashlib
import os
import tempfile
import time

from .paths import _data_dir

# 一张宫格最多放几帧。再多格子就小到看不清运镜了——从这一刻起改成拆成多张，
# 而不是继续往一张里塞。
MAX_FRAMES = 12

# 一次抽帧总共给模型看几帧。超过才放大间隔（并如实说明）——悄悄少抽会让模型
# 以为「它就是只有这些帧」，比报错更糟。36 = 最多 3 张宫格。
MAX_TOTAL_FRAMES = 36

# 抽帧上限：视频再长也不按用户给的间隔抽满，只抽覆盖到 max_frames 为止。
DEFAULT_INTERVAL = 1.0

# 单个格子最长边。太小看不清运镜，太大 token 涨得快。
_CELL_SIZE = 480

# 时间戳信息带的高度占格子高度的比例（字号跟着格子大小走）
_LABEL_BAND = 0.12

# 单格高度相对宽度的上下限：竖屏视频不能把格子拉成细条，横屏也不能压成一条线
_CELL_ASPECT_MIN = 0.42
_CELL_ASPECT_MAX = 1.9

_GRID_QUALITY = 82

_FRAME_MAX_BYTES = 100 * 1024 * 1024

_FRAME_MAX_FILES = 2000

_FRAME_PRUNE_INTERVAL = 60

_last_frame_prune_at = 0.0


def _frames_dir():
    # 和 _thumb_dir() 不同：抽帧目录按需建，没抽过视频就不在数据目录里留空文件夹
    return os.path.join(_data_dir(), "frames")


def _frame_hash(real_path):
    return hashlib.md5(real_path.encode("utf-8")).hexdigest()[:16]


def _frame_cache_path(real_path, stamp, size, spec):
    """缓存名：源文件身份 + 抽帧参数。参数一变就是另一个文件，不会读到旧帧"""
    name = f"{_frame_hash(real_path)}__{int(stamp)}__{int(size)}__{spec}.webp"
    return os.path.join(_frames_dir(), name)


# ---------------------------------------------------------------- 时间点（纯函数）
def _frame_times(duration, interval=DEFAULT_INTERVAL, start=None, end=None,
                 max_frames=MAX_TOTAL_FRAMES):
    """算出要抽哪些时间点（秒）。

    返回 (times, note)：
      times  [float, ...] 按时间先后
      note   给模型看的说明；间隔被自动放大时非空，否则是空串

    规则：
      - 范围默认整段；start / end 可以只截一段
      - 第一帧总是 range 开头；末端那一刻视频已经结束，所以时间点严格小于末尾。
        4 秒 @1s 因此是 0/1/2/3 四帧，正好横排成一条时间轴，而不是 5 帧空一格
      - 超过 max_frames 就把间隔按整倍数放大到刚好装下，并如实报出来
    """
    try:
        duration = float(duration or 0)
    except (TypeError, ValueError):
        duration = 0.0
    note = ""

    lo = 0.0
    if start is not None:
        try:
            lo = max(0.0, float(start))
        except (TypeError, ValueError):
            lo = 0.0
    hi = duration
    if end is not None:
        try:
            hi = min(duration, float(end))
        except (TypeError, ValueError):
            hi = duration
    if hi <= 0 or (duration > 0 and hi > duration):
        hi = duration
    if hi <= lo:
        hi = lo + 0.1

    try:
        interval = float(interval or DEFAULT_INTERVAL)
    except (TypeError, ValueError):
        interval = DEFAULT_INTERVAL
    if interval <= 0:
        interval = DEFAULT_INTERVAL

    def _sample(step):
        count = int((hi - lo) // step) + 1
        picked = [lo + index * step for index in range(count)]
        picked = [t for t in picked if t < hi - 1e-6]
        return picked or [lo]

    span = max(hi - lo, 0.0)
    times = _sample(interval)
    raw_count = len(times)

    if raw_count > max_frames:
        # 整倍数放大：保持「每段都从同一个起点开始等距」，比重新均分更好解释
        step = max(1, int(-(-(raw_count / float(max_frames)) // 1)))
        coarse = interval * step
        times = _sample(coarse)[:max_frames]
        sheets = -(-len(times) // MAX_FRAMES)
        note = (
            f"按 {interval:g} 秒一帧会抽 {raw_count} 帧，超过这次能给的 {max_frames} 帧，"
            f"已改为 {coarse:g} 秒一帧（共 {len(times)} 帧"
            + (f"，分 {sheets} 张宫格" if sheets > 1 else "")
            + "）。想看更细的某一段，用 start / end 缩小范围再调小 interval"
        )
    return [round(t, 3) for t in times], note


# 帧数 → (列, 行)。少帧数横排成一条时间轴：时间从左到右推进，模型最容易
# 看出运动方向。这是宫格相对「分开发 N 张图」的核心优势——顺序由空间位置表达。
_GRID_LAYOUT = {
    1: (1, 1),
    2: (2, 1),
    3: (3, 1),
    4: (4, 1),
    5: (3, 2),
    6: (3, 2),
    7: (3, 3),
    8: (3, 3),
    9: (3, 3),
    10: (4, 3),
    11: (4, 3),
    12: (4, 3),
}


def _grid_layout(count):
    """帧数 → (列, 行)，表里没有的按 4 列折行"""
    if count in _GRID_LAYOUT:
        return _GRID_LAYOUT[count]
    if count <= 0:
        return (1, 1)
    return (4, (count + 3) // 4)


def _format_time(seconds):
    """0.0s / 1.5s / 12.0s：保留一位小数，间隔小于 1 秒时才看得出差别"""
    return f"{seconds:.1f}s"


# ---------------------------------------------------------------- 解码（依赖 PyAV）
def _probe_video(src_path):
    """读元数据：时长 / 宽高 / 帧率。读不到就返回空 dict，交给调用方降级"""
    try:
        import av

        with av.open(src_path) as container:
            streams = [s for s in container.streams if s.type == "video"]
            if not streams:
                return {}
            stream = streams[0]
            duration = 0.0
            if container.duration:
                duration = float(container.duration) / 1e6
            elif stream.duration and stream.time_base:
                duration = float(stream.duration * stream.time_base)
            fps = 0.0
            if stream.average_rate:
                fps = float(stream.average_rate)
            return {
                "duration": round(duration, 3),
                "width": int(stream.codec_context.width or 0),
                "height": int(stream.codec_context.height or 0),
                "fps": round(fps, 2),
            }
    except Exception:
        return {}


def _decode_frames(src_path, times):
    """按给定时间点解码出 PIL 图片，返回 [(时间戳, image), ...]。

    **顺序解码一次全片，按 pts 挑帧**，不做逐点 seek。

    为什么不 seek（2026-12-20 实测翻车）：
      container.seek() 的 offset 单位跟 stream.time_base 绑在一起，而不是
      微秒。这个视频的 time_base 是 1/12288，传 seek(int(秒 * 1e6)) 进去
      等于让它跳到几万秒之后——要么落回开头附近，要么停在某个关键帧，
      结果 12 次 seek 拿到的是同一帧（宫格里整片定格，和原片完全对不上）。
      更稳的是老老实实解一遍：10 秒 24fps 才 243 帧，比 12 次 seek 还快。

    返回的帧可能少于 times（视频比预期短 / 解码出错），调用方按缺帧处理。
    """
    try:
        import av  # noqa: F401
    except Exception as exc:
        raise RuntimeError(f"抽帧需要 PyAV（pip install av）：{exc}")

    targets = sorted({round(float(t), 3) for t in times})
    if not targets:
        return []

    frames = []
    cursor = 0
    with av.open(src_path) as container:
        streams = [s for s in container.streams if s.type == "video"]
        if not streams:
            raise RuntimeError("文件里没有视频轨")
        stream = streams[0]
        base = float(stream.time_base or 0) or 0.0

        for frame in container.decode(stream):
            if cursor >= len(targets):
                break
            if frame.pts is None:
                continue
            pts = float(frame.pts) * base
            # 取「pts 到达目标时刻的第一帧」：和逐点 seek 时 pts >= target 的
            # 判据一致，只是这里沿时间轴一路推过去
            while cursor < len(targets) and pts + 1e-3 >= targets[cursor]:
                try:
                    image = frame.to_image()
                except Exception:
                    image = None
                if image is not None:
                    frames.append((targets[cursor], image))
                cursor += 1
        return frames


# ---------------------------------------------------------------- 宫格拼图
def _cell_aspect(frames):
    """取一组的画面宽高比，限制在 [MIN, MAX] 之间。

    竖屏 9:16（0.56）放进正方形格子只剩一条细竖条，模型看不清；
    横屏 16:9（1.78）压进正方形又上下大片黑边。让格子高度跟着画面走，
    同组画面比例一致（来自同一个视频），套用第一帧就够了。
    """
    if not frames:
        return 1.0
    image = frames[0][1]
    try:
        width, height = image.size
    except Exception:
        return 1.0
    if not width or not height:
        return 1.0
    aspect = height / float(width)
    return min(_CELL_ASPECT_MAX, max(_CELL_ASPECT_MIN, aspect))


def _cell_image(image, cell_w, cell_h):
    """一帧 → 一格：等比缩进 (cell_w × cell_h)，留边补黑，绝不拉伸"""
    from PIL import Image

    image = image.convert("RGB")
    width, height = image.size
    if width <= 0 or height <= 0:
        return Image.new("RGB", (cell_w, cell_h), (18, 18, 18))
    scale = min(cell_w / float(width), cell_h / float(height))
    new_w = max(1, int(width * scale))
    new_h = max(1, int(height * scale))
    resized = image.resize((new_w, new_h), Image.LANCZOS)
    canvas = Image.new("RGB", (cell_w, cell_h), (18, 18, 18))
    canvas.paste(resized, ((cell_w - new_w) // 2, (cell_h - new_h) // 2))
    return canvas


def _font(size):
    """优先用系统里的粗体无衬线字体；一个都没有就退回 PIL 内置"""
    from PIL import ImageFont

    # 带中文字形的排前面：DejaVu 这类西文字体命中后，中文会被画成方块
    for candidate in (
        "NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc", "msyhbd.ttc",
        "msyh.ttc", "simhei.ttf", "PingFang.ttc", "Hiragino Sans GB.ttc",
        "Arial Unicode.ttf",
        "DejaVuSans-Bold.ttf", "Arial Bold.ttf", "Arial.ttf", "Helvetica.ttc",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size)
    except Exception:
        return ImageFont.load_default()


def _draw_band(canvas, x, y, cell_w, band, text):
    """在格子顶部画一条信息带：半透明黑底 + 白字，盖住整格宽度"""
    from PIL import ImageDraw

    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.rectangle([x, y, x + cell_w, y + band], fill=(0, 0, 0, 200))
    size = max(10, int(band * 0.68))
    draw.text(
        (x + max(4, int(cell_w * 0.04)), y + max(0, (band - size) // 2)),
        text, fill=(255, 255, 255), font=_font(size),
    )


def _video_grid(frames, cell_w=_CELL_SIZE, part=1, total_parts=1, caption=""):
    """把 [(时间戳, PIL.Image)] 拼成一张宫格图。

    每格上方一条信息带写时间戳，下方是等比缩放的画面。格子高度跟着画面
    宽高比走（竖屏格子是竖的，横屏格子是扁的），帧数决定行列（见
    _grid_layout），空格补底色，不拉伸任何一帧。

    拆成多片时（part / total_parts）顶部多一条标题带，写明这是第几片、
    覆盖哪一段——多张图同时进来时，模型得能分清先后顺序。
    """
    from PIL import Image

    if not frames:
        return None
    count = len(frames)
    columns, rows = _grid_layout(count)
    cell_h = int(cell_w * _cell_aspect(frames))
    band = max(14, int(cell_h * _LABEL_BAND))
    pitch = cell_h + band
    width = columns * cell_w
    head = max(18, int(band * 1.15)) if caption else 0
    canvas = Image.new("RGB", (width, rows * pitch + head), (18, 18, 18))
    if head:
        _draw_caption(canvas, 0, 0, width, head, caption)
    offset = head
    for index, (seconds, image) in enumerate(frames):
        x = (index % columns) * cell_w
        y = offset + (index // columns) * pitch
        _draw_band(canvas, x, y, cell_w, band, _format_time(seconds))
        canvas.paste(_cell_image(image, cell_w, cell_h), (x, y + band))
    return canvas


def _draw_caption(canvas, x, y, width, height, text):
    """顶部标题带：深灰底 + 白字，写「1/2 · 0.0s-4.5s」（纯 ASCII，见调用处说明）"""
    from PIL import ImageDraw

    draw = ImageDraw.Draw(canvas)
    draw.rectangle([x, y, x + width, y + height], fill=(48, 48, 52))
    size = max(11, int(height * 0.6))
    draw.text((x + max(5, int(width * 0.012)), y + max(0, (height - size) // 2)),
              text, fill=(255, 255, 255), font=_font(size))


# ---------------------------------------------------------------- 缓存与清理
def _prune_frame_cache():
    """抽帧缓存超量时按最旧的先删。Windows 上删不掉的文件直接跳过"""
    global _last_frame_prune_at
    now = time.time()
    if now - _last_frame_prune_at < _FRAME_PRUNE_INTERVAL:
        return
    _last_frame_prune_at = now

    cache_dir = _frames_dir()
    try:
        entries = []
        total = 0
        with os.scandir(cache_dir) as it:
            for entry in it:
                if not entry.is_file():
                    continue
                try:
                    stat = entry.stat()
                except OSError:
                    continue
                entries.append((stat.st_mtime, stat.st_size, entry.path))
                total += stat.st_size

        if len(entries) <= _FRAME_MAX_FILES and total <= _FRAME_MAX_BYTES:
            return

        entries.sort()
        removed = 0
        for _, fsize, fpath in entries:
            if len(entries) - removed <= _FRAME_MAX_FILES and total <= _FRAME_MAX_BYTES:
                break
            try:
                os.remove(fpath)
                total -= fsize
                removed += 1
            except OSError:
                # Windows 上文件被占用会抛 PermissionError，跳过这一个
                pass
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"[Infinite-Canvas] 抽帧缓存清理失败: {exc}")


def _touch(path):
    """命中缓存时刷新 mtime，避免常用视频的宫格被当「最旧」清掉"""
    try:
        os.utime(path, None)
    except OSError:
        pass


def _write_grid(canvas, dest_path):
    """先写临时文件再原子替换，避免半截文件被别的进程读到"""
    cache_dir = os.path.dirname(dest_path)
    os.makedirs(cache_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=cache_dir, suffix=".webp")
    os.close(fd)
    try:
        canvas.save(tmp_path, format="WEBP", quality=_GRID_QUALITY, method=4)
        os.replace(tmp_path, dest_path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _chunk(items, size):
    return [items[index:index + size] for index in range(0, len(items), size)]


def _grid_for_video(src_path, interval=DEFAULT_INTERVAL, start=None, end=None,
                    max_frames=MAX_TOTAL_FRAMES):
    """抽帧并拼宫格，带缓存。帧多时拆成多张，返回 grids 列表。

    一张宫格最多 MAX_FRAMES 帧：再多格子就小到看不清了，所以宁可多给几张，
    而不是把间隔拉粗——用户明确要求「0.5 秒抽一次」时，保持住精度比少给图重要。

    返回 dict：
      ok        是否成功
      grids     [{"gridPath","width","height","times","caption"}, ...] 按时间顺序
      meta      视频元数据（时长 / 宽高 / fps）
      times     全部时间点
      note      间隔被自动放大时的说明（可能为空串）
      error     失败原因
    """
    try:
        real_path = os.path.realpath(src_path)
        stat = os.stat(real_path)
    except OSError as exc:
        return {"ok": False, "error": f"读不到文件：{exc}"}

    meta = _probe_video(real_path)
    duration = meta.get("duration") or 0.0
    if not duration:
        return {"ok": False, "error": "读不出这个视频的时长，可能不是有效的视频文件"}

    times, note = _frame_times(duration, interval, start, end, max_frames)
    chunks = _chunk(times, MAX_FRAMES)
    total = len(chunks)

    spec_base = f"i{interval:g}_s{start if start is not None else 0:g}" \
                f"_e{end if end is not None else 0:g}_n{max_frames}"
    spec_base = spec_base.replace(".", "p")

    # 先看缓存：每一片都在才算命中，缺一片就重新解码整段
    dests = [
        _frame_cache_path(real_path, stat.st_mtime, stat.st_size, f"{spec_base}_p{index + 1}")
        for index in range(total)
    ]
    if all(os.path.isfile(dest) for dest in dests):
        for dest in dests:
            _touch(dest)
    else:
        try:
            frames = _decode_frames(real_path, times)
        except RuntimeError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "error": f"抽帧失败：{exc}。可能是不支持的编码格式，转成 H.264 的 mp4 再试",
            }
        if not frames:
            return {"ok": False, "error": "没能从视频里解出任何帧"}
        # 帧可能比请求的少（末尾 seek 不到）：按时间点归属到对应那一片
        by_time = {round(t, 3): image for t, image in frames}
        for index, chunk in enumerate(chunks):
            picked = [(t, by_time[t]) for t in chunk if t in by_time]
            if not picked:
                continue
            caption = ""
            if total > 1:
                # 纯 ASCII：宫格图是在服务器上渲染的，容器里通常只有 DejaVu
                # 这类西文字体，写「第 N/M 片」会渲染成方块（2026-12-20 实测）
                caption = (
                    f"{index + 1}/{total}  "
                    f"{_format_time(picked[0][0])}-{_format_time(picked[-1][0])}"
                )
            canvas = _video_grid(picked, part=index + 1, total_parts=total, caption=caption)
            if canvas is None:
                continue
            try:
                _write_grid(canvas, dests[index])
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"写缓存失败：{exc}"}
        _prune_frame_cache()

    from PIL import Image

    grids = []
    for index, (dest, chunk) in enumerate(zip(dests, chunks)):
        if not os.path.isfile(dest):
            continue
        with Image.open(dest) as image:
            width, height = image.size
        caption = ""
        if total > 1:
            caption = f"{index + 1}/{total}  {_format_time(chunk[0])}-{_format_time(chunk[-1])}"
        grids.append({
            "gridPath": dest,
            "width": width,
            "height": height,
            "times": list(chunk),
            "caption": caption,
        })
    if not grids:
        return {"ok": False, "error": "拼宫格失败"}
    return {
        "ok": True,
        "grids": grids,
        "meta": meta,
        "times": times,
        "note": note,
    }