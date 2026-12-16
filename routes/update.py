"""版本更新：检查 GitHub 最新 release，尝试 git pull 更新，失败时返回项目地址供手动更新。"""

import os
import re
import subprocess
from pathlib import Path

from aiohttp import web

PLUGIN_DIR = Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/YangShu2103/ComfyUI-Infinite-Canvas"
REPO_API = "https://api.github.com/repos/YangShu2103/ComfyUI-Infinite-Canvas"


def _current_version():
    """从 pyproject.toml 读当前版本号（兼容 Python 3.9+，无 tomllib 时用正则）。"""
    try:
        text = (PLUGIN_DIR / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
        return m.group(1) if m else "0.0.0"
    except Exception:
        return "0.0.0"


def _parse_version(v):
    """把 '0.9.18' 拆成 (0, 9, 18) 元组，非数字段当 0。"""
    parts = []
    for p in v.split("."):
        m = re.match(r"\d+", p)
        parts.append(int(m.group()) if m else 0)
    return tuple(parts)


def _is_git_repo():
    return (PLUGIN_DIR / ".git").is_dir()


def _git_status_clean():
    """工作区是否干净（无未提交修改）。"""
    try:
        r = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=PLUGIN_DIR, capture_output=True, text=True, timeout=10
        )
        return r.returncode == 0 and not r.stdout.strip()
    except Exception:
        return False


async def _fetch_latest_release():
    """调 GitHub API 拿最新 release 信息。
    优先级：releases/latest → tags → 从 commit message 解析版本号。
    """
    import aiohttp
    try:
        async with aiohttp.ClientSession() as session:
            # 1. 先试 releases/latest
            async with session.get(f"{REPO_API}/releases/latest", timeout=aiohttp.ClientTimeout(total=8)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    tag = data.get("tag_name", "").lstrip("v")
                    if tag:
                        return {
                            "version": tag,
                            "changelog": data.get("body", "") or "",
                            "url": data.get("html_url", REPO_URL),
                        }
            # 2. 没有 release 时，拿最新 tag
            async with session.get(f"{REPO_API}/tags", timeout=aiohttp.ClientTimeout(total=8)) as resp2:
                if resp2.status == 200:
                    tags = await resp2.json()
                    if tags and len(tags) > 0:
                        tag = tags[0].get("name", "").lstrip("v")
                        if tag:
                            return {
                                "version": tag,
                                "changelog": "",
                                "url": REPO_URL,
                            }
            # 3. 最后 fallback：从最新 commit message 解析 "release: vX.Y.Z"
            async with session.get(
                f"{REPO_API}/commits?per_page=1",
                timeout=aiohttp.ClientTimeout(total=8)
            ) as resp3:
                if resp3.status == 200:
                    commits = await resp3.json()
                    if commits and len(commits) > 0:
                        msg = commits[0].get("commit", {}).get("message", "")
                        m = re.search(r"release:\s*v(\d+\.\d+\.\d+)", msg)
                        if m:
                            return {
                                "version": m.group(1),
                                "changelog": msg,
                                "url": REPO_URL,
                            }
    except Exception:
        pass
    return None


async def check_update(request):
    """检查是否有新版本。"""
    current = _current_version()
    latest_info = await _fetch_latest_release()

    if latest_info:
        latest = latest_info["version"]
        has_update = _parse_version(latest) > _parse_version(current)
        return web.json_response({
            "current": current,
            "latest": latest,
            "hasUpdate": has_update,
            "changelog": latest_info["changelog"],
            "url": latest_info["url"],
            "isGitRepo": _is_git_repo(),
            "repoUrl": REPO_URL,
        })
    else:
        # GitHub 访问失败，只返回本地版本
        return web.json_response({
            "current": current,
            "latest": None,
            "hasUpdate": False,
            "changelog": "",
            "url": REPO_URL,
            "isGitRepo": _is_git_repo(),
            "repoUrl": REPO_URL,
            "error": "无法连接 GitHub，请检查网络",
        })


async def apply_update(request):
    """尝试 git pull 更新。失败时返回详细错误和项目地址。"""
    if not _is_git_repo():
        return web.json_response({
            "success": False,
            "error": "当前安装不是 git 仓库，无法自动更新",
            "repoUrl": REPO_URL,
            "manual": True,
        }, status=400)

    if not _git_status_clean():
        return web.json_response({
            "success": False,
            "error": "本地有未提交的修改，请先处理（提交或 stash）后再更新",
            "repoUrl": REPO_URL,
            "manual": True,
        }, status=400)

    try:
        # 先 fetch 看有没有更新
        fetch = subprocess.run(
            ["git", "fetch", "origin", "main"],
            cwd=PLUGIN_DIR, capture_output=True, text=True, timeout=30
        )
        if fetch.returncode != 0:
            raise RuntimeError(f"git fetch 失败: {fetch.stderr.strip()}")

        # 检查本地是否落后
        rev_list = subprocess.run(
            ["git", "rev-list", "--count", "HEAD..origin/main"],
            cwd=PLUGIN_DIR, capture_output=True, text=True, timeout=10
        )
        behind = int(rev_list.stdout.strip() or "0")
        if behind == 0:
            return web.json_response({
                "success": True,
                "message": "已是最新版本",
                "updated": False,
            })

        # 执行 pull
        pull = subprocess.run(
            ["git", "pull", "origin", "main"],
            cwd=PLUGIN_DIR, capture_output=True, text=True, timeout=60
        )
        if pull.returncode != 0:
            raise RuntimeError(f"git pull 失败: {pull.stderr.strip()}")

        new_version = _current_version()
        return web.json_response({
            "success": True,
            "message": f"更新成功，已更新 {behind} 个提交",
            "updated": True,
            "newVersion": new_version,
            "needRestart": True,
        })

    except subprocess.TimeoutExpired:
        return web.json_response({
            "success": False,
            "error": "git 操作超时，请检查网络或手动更新",
            "repoUrl": REPO_URL,
            "manual": True,
        }, status=500)
    except Exception as e:
        return web.json_response({
            "success": False,
            "error": f"更新失败: {str(e)}",
            "repoUrl": REPO_URL,
            "manual": True,
        }, status=500)