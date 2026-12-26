"""canvas_settings.json 的读写：ComfyUI 地址、工作区顺序、悬浮球位置、快捷键、AI 助手配置。"""

import json
import os
import threading
from .paths import _data_dir, _settings_path

# 工具调用轮数默认值：三处（本文件 / routes/agent/config.py / tools/specs.py）都引用这里，
# 别再各写一份数字——漏改一处就是「面板显示 12、实际跑 8」
DEFAULT_TOOL_ROUNDS = 12


def _clean_keymap(raw):
    """快捷键改键结果：{ts, overrides: {actionId: [token, ...]}}

    前端传什么都要过一遍：只留「动作 id -> 组合键数组」这种形状，
    脏数据直接丢掉，避免一份坏配置把面板打不开。
    """
    result = {"ts": 0, "overrides": {}}
    if not isinstance(raw, dict):
        return result
    try:
        result["ts"] = int(raw.get("ts") or 0)
    except (TypeError, ValueError):
        result["ts"] = 0
    items = raw.get("overrides")
    if not isinstance(items, dict):
        return result
    for action_id, combo in items.items():
        if not isinstance(action_id, str) or not action_id or len(action_id) > 64:
            continue
        if not isinstance(combo, list) or not combo or len(combo) > 4:
            continue
        if not all(isinstance(token, str) and 0 < len(token) <= 24 for token in combo):
            continue
        result["overrides"][action_id] = [str(token) for token in combo]
    return result


def _clamp_int(value, low, high, default):
    """配置里的数字统一走这里：脏值（"abc" / None / 空串）回落到默认值，
    不能让 int() 抛出去 —— _load_settings 是所有接口的入口，这里一炸整站 500"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, low), high)


# AI 助手的默认连接：第一次用的时候至少有一个可选的模型
_AGENT_DEFAULT_PROVIDER = {
    "id": "default",
    "name": "通义千问",
    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "api_key": "",
    "models": ["qwen-plus"],
    # 思考模式是模型级属性（同一个连接下可能既有推理模型又有非推理模型）：
    # 这里列出要发 enable_thinking 的模型名，空列表 = 全部走模型默认
    "thinking_models": [],
    # 视觉能力开关：开启后带图消息自动改用视觉模型（同一 key / 端点）
    "vision": False,
    # 上下文轮数：发给上游的历史消息轮数（1 轮 = user + assistant）
    "context_turns": 10,
    # 模型上下文长度（K tokens）：装填历史时的硬上限
    "context_tokens": 128,
    # ---------------- 高级参数：0 / 空 = 不传，完全用服务商默认 ----------------
    # 输出上限（tokens），0 = 不传
    "max_tokens": 0,
    # 工具调用轮数上限（一次提问里模型最多连续调几轮工具）
    "tool_rounds": DEFAULT_TOOL_ROUNDS,
    # 采样参数，None = 不传
    "temperature": None,
    "top_p": None,
    "top_k": 0,
    # 思考模式：参数名（支持点号嵌套，如 reasoning.effort）+ 可选值 + 默认值。
    # 值里写 default 表示「不发这个参数，走上游默认」。
    # 哪些模型会带这个参数由 thinking_models 决定。
    "thinking_param": "enable_thinking",
    "thinking_values": ["true", "false"],
    "thinking_default": "true",
}


# 自定义背景的透明度 / 亮度：全局一份，跟着 canvas_settings.json 走
_CUSTOM_BG_ADJUST_DEFAULTS = {"opacity": 100, "brightness": 100}
_CUSTOM_BG_ADJUST_RANGES = {"opacity": (10, 100), "brightness": (20, 150)}


def _clean_theme(raw):
    # 主题白名单在前端（useTheme.js 的 THEMES），后端只做清洗：
    # 非字符串归空，空字符串表示「没选过」，前端不会拿它覆盖本地首屏值
    if not isinstance(raw, str):
        return ""
    return raw.strip()[:24]


# 提示词翻译：百度凭据 + 开关。secret 存盘前由 routes/translate.py 加密
# （core/secret），这里只做形状清洗，原样保留密文。
_TRANSLATE_DEFAULTS = {"appid": "", "secret": "", "enabled": False}


def _clean_translate(raw):
    if not isinstance(raw, dict):
        raw = {}
    return {
        "appid": str(raw.get("appid") or "").strip()[:64],
        # 密文比明文长不少（enc:v1: 前缀 + base64），上限放宽到 512
        "secret": str(raw.get("secret") or "")[:512],
        "enabled": raw.get("enabled") is True,
    }


def _clean_bg_adjust(raw):
    """透明度 / 亮度钳成整数：脏值（None / 字符串 / 越界）回落默认或夹进范围"""
    if not isinstance(raw, dict):
        raw = {}
    result = {}
    for key, default in _CUSTOM_BG_ADJUST_DEFAULTS.items():
        low, high = _CUSTOM_BG_ADJUST_RANGES[key]
        try:
            number = int(raw.get(key))
        except (TypeError, ValueError):
            number = default
        result[key] = min(max(number, low), high)
    return result


def _clamp_float(value, low, high):
    """浮点参数：脏值 / 空串 / NaN 一律当成「没填」，返回 None 表示不传"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return min(max(number, low), high)


def _clean_models(raw):
    """模型名列表：去空、去重、限长；顺序保留，第一个当这个连接的默认模型"""
    models = []
    for item in raw if isinstance(raw, list) else []:
        name = str(item or "").strip()[:120]
        if name and name not in models:
            models.append(name)
    return models[:100]


def _clean_provider(raw, index=0):
    """单个连接（服务商）：一套 base_url / api_key，下挂多个模型名，同一把 key 只存一份"""
    if not isinstance(raw, dict):
        return None
    models = _clean_models(raw.get("models"))
    provider_id = str(raw.get("id") or "").strip()[:40] or f"p{index + 1}"
    name = str(raw.get("name") or "").strip()[:40]
    # 思考模式是模型级的：只有列在这里的模型才发 thinking_param
    thinking_models = raw.get("thinking_models")
    if isinstance(thinking_models, list):
        thinking_models = [item for item in _clean_models(thinking_models) if item in models]
    else:
        thinking_models = []
    # 思考参数名 / 可选值：默认值必须落在可选值里，否则退回第一个
    thinking_param = str(raw.get("thinking_param") or "enable_thinking").strip()[:60]
    thinking_values = _clean_models(raw.get("thinking_values")) or ["true", "false"]
    thinking_default = str(raw.get("thinking_default") or "").strip()[:120]
    if thinking_default not in thinking_values:
        thinking_default = thinking_values[0]
    return {
        "id": provider_id,
        "name": name or (models[0] if models else provider_id),
        "base_url": str(raw.get("base_url") or "").strip().rstrip("/")[:400],
        # api_key 原样保留（可能是 enc:v1: 密文，加密在 routes 层做）
        "api_key": str(raw.get("api_key") or ""),
        "models": models,
        "thinking_models": thinking_models,
        "vision": bool(raw.get("vision")),
        "context_turns": _clamp_int(raw.get("context_turns"), 1, 50, 10),
        "context_tokens": _clamp_int(raw.get("context_tokens"), 4, 2048, 128),
        # 高级参数：填了才发，没填就是服务商默认
        "max_tokens": _clamp_int(raw.get("max_tokens"), 0, 200000, 0),
        "tool_rounds": _clamp_int(raw.get("tool_rounds"), 1, 50, DEFAULT_TOOL_ROUNDS),
        "temperature": _clamp_float(raw.get("temperature"), 0.0, 2.0),
        "top_p": _clamp_float(raw.get("top_p"), 0.0, 1.0),
        "top_k": _clamp_int(raw.get("top_k"), 0, 100, 0),
        "thinking_param": thinking_param or "enable_thinking",
        "thinking_values": thinking_values,
        "thinking_default": thinking_default,
    }


def _clean_agent(raw):
    """规范化成 {providers: [...], default: {provider, model}}。"""
    providers = []
    items = raw.get("providers") if isinstance(raw, dict) else None
    if isinstance(items, list):
        for index, item in enumerate(items[:20]):
            provider = _clean_provider(item, index)
            if provider is None:
                continue
            # id 撞了（前端新建连接时按时间戳生成，理论上不会撞）：补后缀，别丢配置
            if any(exist["id"] == provider["id"] for exist in providers):
                provider["id"] = f"{provider['id']}-{index + 1}"
            providers.append(provider)
    if not providers:
        providers = [dict(_AGENT_DEFAULT_PROVIDER, models=list(_AGENT_DEFAULT_PROVIDER["models"]))]
    wanted = raw.get("default") if isinstance(raw, dict) else None
    pick = {"provider": "", "model": ""}
    if isinstance(wanted, dict):
        pick["provider"] = str(wanted.get("provider") or "").strip()[:40]
        pick["model"] = str(wanted.get("model") or "").strip()[:120]
    by_id = {provider["id"]: provider for provider in providers}
    # 默认指向的连接 / 模型被删了：退回第一个连接的第一个模型，别留一个悬空默认值
    if pick["provider"] not in by_id:
        pick["provider"] = providers[0]["id"]
    models = by_id[pick["provider"]]["models"]
    if pick["model"] not in models:
        pick["model"] = models[0] if models else ""
    return {"providers": providers, "default": pick}


def _load_settings():
    settings = {
        "workflow_order": [],
        # 工作流启用状态：{工作流名: bool}，未记录的工作流默认关闭。
        # 关闭后不会出现在画布节点的工作流选择器里，工作流库里仍可重新打开
        "enabled_workflows": {},
        "fab_position": None,
        "keymap": {"ts": 0, "overrides": {}},
        # AI 助手：多套服务商连接 + 默认模型（见 _clean_agent）
        "agent": _clean_agent(None),
        # 长期指令：用户交代的「以后都这样做」的规则，作为永久上下文注入，
        # 不参与历史压缩——对话摘要会失真，这类约定不能靠摘要记住
        "agent_instructions": "",
        # 自定义背景透明度 / 亮度（百分比）
        "custom_bg_adjust": dict(_CUSTOM_BG_ADJUST_DEFAULTS),
        # 全局开关：常驻显存胶囊 / 连线流光（默认与旧 localStorage 版一致）
        "mem_pill": False,
        "edge_flow": True,
        # 主题 id；空串 = 没选过，前端继续用本地首屏值
        "theme": "",
        # 提示词翻译配置（见 routes/translate.py）
        "translate": _clean_translate(_TRANSLATE_DEFAULTS),
    }
    path = _settings_path()
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:
            data = {}
        if isinstance(data, dict):
            order = data.get("workflow_order", [])
            if isinstance(order, list):
                settings["workflow_order"] = [str(name) for name in order if name]
            enabled = data.get("enabled_workflows")
            if isinstance(enabled, dict):
                settings["enabled_workflows"] = {
                    str(key): bool(value)
                    for key, value in enabled.items()
                    if key and isinstance(value, bool)
                }
            settings["keymap"] = _clean_keymap(data.get("keymap"))
            settings["agent"] = _clean_agent(data.get("agent"))
            settings["agent_instructions"] = str(data.get("agent_instructions") or "")[:20000]
            settings["custom_bg_adjust"] = _clean_bg_adjust(data.get("custom_bg_adjust"))
            settings["mem_pill"] = bool(data.get("mem_pill", False))
            settings["edge_flow"] = bool(data.get("edge_flow", True))
            settings["theme"] = _clean_theme(data.get("theme"))
            settings["translate"] = _clean_translate(data.get("translate"))
            fab = data.get("fab_position")
            if isinstance(fab, dict):
                try:
                    settings["fab_position"] = {
                        "fx": min(max(float(fab.get("fx")), 0.0), 1.0),
                        "fy": min(max(float(fab.get("fy")), 0.0), 1.0),
                        "ts": int(fab.get("ts") or 0),
                    }
                except (TypeError, ValueError):
                    settings["fab_position"] = None
    return settings


def _save_settings(workflow_order=None, fab_position=None, keymap=None, agent=None,
                   custom_bg_adjust=None, mem_pill=None, edge_flow=None, theme=None,
                   translate=None, agent_instructions=None, enabled_workflows=None):
    settings = _load_settings()
    if workflow_order is not None:
        settings["workflow_order"] = [str(name) for name in workflow_order if name]
    if enabled_workflows is not None:
        settings["enabled_workflows"] = {
            str(key): bool(value)
            for key, value in (enabled_workflows or {}).items()
            if key and isinstance(value, bool)
        }
    if fab_position is not None:
        settings["fab_position"] = fab_position
    if keymap is not None:
        settings["keymap"] = _clean_keymap(keymap)
    if agent is not None:
        settings["agent"] = _clean_agent(agent)
    if agent_instructions is not None:
        settings["agent_instructions"] = str(agent_instructions or "")[:20000]
    if custom_bg_adjust is not None:
        settings["custom_bg_adjust"] = _clean_bg_adjust(custom_bg_adjust)
    if mem_pill is not None:
        settings["mem_pill"] = bool(mem_pill)
    if edge_flow is not None:
        settings["edge_flow"] = bool(edge_flow)
    if theme is not None:
        settings["theme"] = _clean_theme(theme)
    if translate is not None:
        settings["translate"] = _clean_translate(translate)
    target = _settings_path()
    os.makedirs(_data_dir(), exist_ok=True)
    tmp = f"{target}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(settings, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
    return _load_settings()
