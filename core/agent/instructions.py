"""长期指令的解析：把用户写的自然语言规则变成程序能用的默认值。

为什么要在代码里做一层：规则本身是给人看的句子，模型读到了也未必照着执行——
尤其历史里还留着一句「以后跑图默认用 Qwen_2.1」，而用户已经把它改成 Krea2 时，
模型有相当概率服从历史里的原话。这类「默认用哪个工作流」的规则应该由程序兜底：
调用方在模型没显式指定时来问一句，拿到的永远是最新设置里的那条，和对话历史无关。

解析失败就返回空 —— 宁可让模型自己选，也不要猜错一个工作流换来一张废图。
"""

import re

# 「以后 / 每次 / 一律 / 今后 / 默认」这类跨对话语气词，出现才算长期规则
_LONG_TERM = re.compile(r"以后|今后|每次|一律|默认|都(?:用|走|使用)|统一")

# 「跑图 / 出图 / 文生图…」说明这条规则管的是生图
_IMAGE_INTENT = re.compile(r"跑图|出图|生图|画图|文生图|做图|图片|图像")

# 明确的容器词，用来避免把「以后跑视频用 XXX」错当成生图规则
_VIDEO_INTENT = re.compile(r"视频|续写|音乐|歌曲|音频")

# 工作流名：允许中英文、数字、下划线、短横线、点，中间不夹空格
_NAME = r"[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_.\-\u4e00-\u9fff]*"

# 「默认使用 X 工作流」「用 X 来跑」「走 X」
_PATTERNS = (
    re.compile(rf"(?:默认|统一)(?:使用|用|走|调用)\s*(?:工作流\s*)?[「『\"']?({_NAME})[」』\"']?"),
    re.compile(rf"(?:使用|用|走|调用)\s*(?:工作流\s*)?[「『\"']?({_NAME})[」』\"']?\s*(?:工作流|来跑|去跑|跑)"),
    re.compile(rf"工作流[「『\"']?({_NAME})[」』\"']?"),
)

# 这些词不是工作流名，匹配到就丢弃（「默认使用 Qwen_2.1 工作流」里可能抓到「工作流」）
_STOPWORDS = {
    "工作流",
    "默认",
    "统一",
    "使用",
    "跑图",
    "出图",
    "生图",
    "文生图",
    "这个",
    "那个",
    "它",
    "我",
    "你",
}


def _clean_name(raw):
    name = str(raw or "").strip().strip("「」『』\"'“”")
    if not name or name in _STOPWORDS:
        return ""
    # 太短的（单字）几乎不可能是有意义的工作流名，放过它免得误配
    if len(name) < 2:
        return ""
    return name


def default_image_workflow(text):
    """从长期指令里取出「跑图默认用哪个工作流」。

    只在整条指令确实是在说生图时才返回；说视频 / 音乐的规则不会串到生图上。
    返回空串表示没有相关规则。
    """
    body = str(text or "")
    if not body.strip():
        return ""
    for line in body.splitlines():
        rule = line.strip()
        if not rule:
            continue
        if not _LONG_TERM.search(rule):
            continue
        if _VIDEO_INTENT.search(rule) and not _IMAGE_INTENT.search(rule):
            continue
        if not _IMAGE_INTENT.search(rule):
            continue
        for pattern in _PATTERNS:
            match = pattern.search(rule)
            if not match:
                continue
            name = _clean_name(match.group(1))
            if name:
                return name
    return ""


def all_default_workflows(text):
    """把规则里提到的默认工作流全列出来（生图 / 视频各一条），供调试与提示用"""
    out = []
    for line in str(text or "").splitlines():
        rule = line.strip()
        if not rule or not _LONG_TERM.search(rule):
            continue
        for pattern in _PATTERNS:
            match = pattern.search(rule)
            if not match:
                continue
            name = _clean_name(match.group(1))
            if name and name not in out:
                out.append(name)
            break
    return out