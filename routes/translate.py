"""提示词翻译：百度翻译开放接口的服务端代理，配置存 canvas_settings.json。

为什么必须走后端：签名要用密钥算，浏览器直连既过不了 CORS 也会把密钥暴露给
页面脚本。前端只把文本发过来，密钥由后端从落盘配置里解密使用
（加密在 core/secret，文件里只有 enc:v1: 密文）。

接口：
  GET  /translate/config   读配置（不回传密钥明文，只给「是否已配置」和遮码）
  POST /translate/config   存配置（secret 传空串 = 保留原密钥不动）
  POST /translate          翻译 {text} -> {text}；空串 = 已是目标语言
"""

import hashlib
import random

from aiohttp import web, ClientSession, ClientTimeout

from ..core.secret import decrypt_secret, encrypt_secret, mask_secret
from ..core.settings import _load_settings, _save_settings

_TIMEOUT = ClientTimeout(total=12)
# 百度通用版单次上限 6000 字节（汉字 UTF-8 一个占 3 字节约合 2000 个），按 2000 字符设卡
_MAX_TEXT = 2000


def _config_view():
    """给前端的配置视图：密钥只给遮码，明文永远不出后端。"""
    translate = _load_settings()["translate"]
    secret = decrypt_secret(translate["secret"])
    return {
        "appid": translate["appid"],
        "enabled": translate["enabled"],
        "secretSet": bool(secret),
        "secretMask": mask_secret(secret) if secret else "",
    }


async def get_translate_config(request):
    return web.json_response(_config_view())


async def save_translate_config(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    current = _load_settings()["translate"]
    new_secret = payload.get("secret")
    secret = current["secret"]
    # 传了非空 secret 才换密钥；空串 / 没传 = 保留原来的
    if isinstance(new_secret, str) and new_secret.strip():
        secret = encrypt_secret(new_secret.strip())
    _save_settings(
        translate={
            "appid": payload.get("appid", current["appid"]),
            "secret": secret,
            "enabled": payload.get("enabled", current["enabled"]),
        }
    )
    return web.json_response(_config_view())


# ---------------------------------------------------------------- 百度翻译

_BAIDU_URL = "https://fanyi-api.baidu.com/api/trans/vip/translate"
_BAIDU_ERRORS = {
    "52001": "请求超时，请重试",
    "52002": "系统错误，请稍后重试",
    "52003": "不支持的目标语言",
    "52004": "未开通桌面版翻译",
    "54000": "必填参数为空",
    "54001": "签名错误，请检查 AppID 与密钥",
    "54003": "缓存未开通，请稍后重试",
    "54004": "账号不存在，请检查 AppID",
    "54005": "子账号限制，请到百度翻译开放平台检查",
    "58001": "用户无写权限",
    "58002": "被流量控制拦截，请稍后重试",
    "58003": "用户并发超过限制",
    "58004": "服务器正在升级维护",
    "6": "签名错误，请检查 AppID 与密钥",
    "9": "账号过期，请检查账户状态",
}


async def _baidu_translate(appid, secret, text):
    salt = str(random.getrandbits(31))
    sign = hashlib.md5(f"{appid}{text}{salt}{secret}".encode("utf-8")).hexdigest()
    params = {
        "q": text,
        "from": "auto",
        "to": "auto",
        "appid": appid,
        "salt": salt,
        "sign": sign,
    }
    async with ClientSession(timeout=_TIMEOUT) as session:
        # 用 POST 表单而不是 GET：中文 URL 编码后 1 个字符膨胀成 9 个，
        # 长文本走 GET 会把 URL 撑到几万字符，容易被服务端按长度掐掉
        async with session.post(_BAIDU_URL, data=params) as resp:
            data = await resp.json(content_type=None)
    if not isinstance(data, dict):
        raise RuntimeError("返回内容无法解析")
    code = data.get("error_code")
    if code:
        raise RuntimeError(_BAIDU_ERRORS.get(str(code), f"错误码 {code}"))
    parts = data.get("trans_result") or []
    return "\n".join(str(item.get("dst", "")) for item in parts if isinstance(item, dict))


# ---------------------------------------------------------------- 入口

async def translate_text(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "请求体不是合法 JSON"}, status=400)
    text = payload.get("text") if isinstance(payload, dict) else None
    if not isinstance(text, str) or not text.strip():
        return web.json_response({"error": "没有要翻译的文本"}, status=400)
    if len(text) > _MAX_TEXT:
        return web.json_response({"error": f"文本太长（单次最多 {_MAX_TEXT} 字）"}, status=400)
    translate = _load_settings()["translate"]
    secret = decrypt_secret(translate["secret"])
    if not translate["appid"] or not secret:
        return web.json_response({"error": "尚未配置翻译 API，请先在菜单里填写"}, status=400)
    try:
        result = await _baidu_translate(translate["appid"], secret, text)
    except Exception as exc:  # 网络 / 签名 / 配额错误统一转成人话
        return web.json_response({"error": f"翻译失败：{exc}"}, status=502)
    # 结果和原文一样 = 已是目标语言，前端提示而不是覆盖
    return web.json_response({"text": result})