"""服务配置接口：连接 / 模型 / API Key 读写，以及拉取上游模型列表。"""

import aiohttp
from aiohttp import web

from ...core import secret as _secret
from ...core.settings import DEFAULT_TOOL_ROUNDS, _load_settings, _save_settings


def _merge_api_key(incoming, old):
    """api_key 三种情况，别搞混：

    1. 空串        -> 用户没动这个框，保留原来的 key
    2. enc:v1: 开头 -> 前端把我们发下去的密文又传回来了（用户没改），保留原值：
                      既不能当新 key 存，也不能再加密一层
    3. 其它        -> 用户手输了新 key，加密后覆盖
    """
    typed = str(incoming or "").strip()
    old_key = str(old or "")
    if not typed:
        return old_key
    if _secret.is_secret(typed):
        return old_key or typed
    return _secret.encrypt_secret(typed)


def _config_payload():
    """所有连接 + 默认模型。

    api_key 发的是密文：前端把它放回输入框（圆点显示），二次保存时原样回传，
    后端凭 enc:v1: 前缀认出「这是自己的密文」而保持原样。前端手里永远没有明文 key。
    """
    agent = _load_settings().get("agent", {})
    return {
        "providers": [
            {
                "id": provider["id"],
                "name": provider.get("name", ""),
                "base_url": provider.get("base_url", ""),
                "api_key": provider.get("api_key", ""),
                "models": list(provider.get("models") or []),
                # 思考模式是模型级的：这里面列出的模型才发 enable_thinking
                "thinking_models": list(provider.get("thinking_models") or []),
                "vision": bool(provider.get("vision")),
                "context_turns": int(provider.get("context_turns", 10)),
                "context_tokens": int(provider.get("context_tokens", 128)),
                # 高级参数：0 / null 表示不传，前端按「留空」显示
                "max_tokens": int(provider.get("max_tokens") or 0),
                "tool_rounds": int(provider.get("tool_rounds") or DEFAULT_TOOL_ROUNDS),
                "temperature": provider.get("temperature"),
                "top_p": provider.get("top_p"),
                "top_k": int(provider.get("top_k") or 0),
                "thinking_param": provider.get("thinking_param", "enable_thinking"),
                "thinking_values": list(provider.get("thinking_values") or []),
                "thinking_default": provider.get("thinking_default", ""),
                "has_key": bool(provider.get("api_key")),
            }
            for provider in (agent.get("providers") or [])
        ],
        "default": dict(agent.get("default") or {}),
        # 长期指令：整个 agent 共享的一份，不属于某个连接
        "instructions": _load_settings().get("agent_instructions") or "",
    }


async def get_agent_config(request):
    return web.json_response(_config_payload())


async def save_agent_config(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"error": "请求体不是对象"}, status=400)
    agent = _load_settings().get("agent", {})
    stored = {provider["id"]: provider for provider in agent.get("providers") or []}
    items = payload.get("providers")
    if not isinstance(items, list):
        return web.json_response({"error": "缺少 providers"}, status=400)
    default = payload.get("default") if isinstance(payload.get("default"), dict) else {}
    providers = []
    for index, item in enumerate(items[:20]):
        if not isinstance(item, dict):
            continue
        provider_id = str(item.get("id") or f"p{index + 1}").strip()[:40]
        provider = dict(item)
        provider["id"] = provider_id
        # key 只按 id 对旧值合并：用户没动就保留原密文，动了才加密覆盖
        provider["api_key"] = _merge_api_key(item.get("api_key"), stored.get(provider_id, {}).get("api_key"))
        providers.append(provider)
    if not providers:
        return web.json_response({"error": "至少保留一个连接"}, status=400)
    kwargs = {"agent": {"providers": providers, "default": default}}
    # 带了这个字段才覆盖：前端旧版本不带时不能把用户已存的长期指令清空
    if isinstance(payload.get("instructions"), str):
        kwargs["agent_instructions"] = payload["instructions"]
    _save_settings(**kwargs)
    return web.json_response(_config_payload())


async def list_models(request):
    """拉取某个连接下的模型列表（OpenAI 兼容的 GET {base}/models）。

    DeepSeek、通义兼容模式、OpenAI、vLLM、llama.cpp、Ollama 的 /v1 都实现了这个接口；
    base_url 带不带 /v1 两种写法都试一遍，省得用户还要猜。
    请求体里的 provider / base_url / api_key 优先级高于已保存的值：
    设置面板里常常是「刚改完地址还没保存」就点了拉取。
    """
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    agent = _load_settings().get("agent", {})
    providers = {provider["id"]: provider for provider in agent.get("providers") or []}
    provider = providers.get(str(payload.get("provider") or "")) or {}
    base_url = str(provider.get("base_url") or "").strip().rstrip("/")
    api_key = _secret.decrypt_secret(str(provider.get("api_key") or ""))
    base_url = str(payload.get("base_url") or base_url).strip().rstrip("/")
    typed = str(payload.get("api_key") or "").strip()
    # 空串 = 用已存的；密文 = 前端把已存的那份原样回传了，同样用已存的明文
    if typed and not _secret.is_secret(typed):
        api_key = typed
    if not base_url:
        return web.json_response({"error": "先填 Base URL"}, status=400)
    if not api_key:
        return web.json_response({"error": "先填 API Key"}, status=400)

    candidates = [f"{base_url}/models"]
    if not base_url.endswith("/v1"):
        candidates.append(f"{base_url}/v1/models")
    errors = []
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        for url in candidates:
            try:
                async with http.get(url, headers={"Authorization": f"Bearer {api_key}"}) as upstream:
                    if upstream.status != 200:
                        errors.append(str(upstream.status))
                        continue
                    data = await upstream.json(content_type=None)
            except Exception as exc:
                errors.append(type(exc).__name__)
                continue
            # OpenAI 风格是 data[]；Ollama 原生 /api/tags 是 models[]，一并兼容
            raw = data.get("data") if isinstance(data, dict) else None
            if raw is None and isinstance(data, dict):
                raw = data.get("models")
            names = []
            for item in raw or []:
                name = item.get("id") if isinstance(item, dict) else item
                name = str(name or "").strip()
                if name:
                    names.append(name)
            if names:
                # 去重 + 排序：各家返回顺序不稳定，下拉里乱序很难找
                return web.json_response(
                    {"models": sorted(set(names), key=str.lower)[:300], "base_url": base_url}
                )
    detail = "、".join(dict.fromkeys(errors)) or "没有返回模型"
    return web.json_response({"error": f"拉不到模型列表（{detail}）"}, status=502)
