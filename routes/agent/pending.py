"""写类工具的挂起 / 唤醒。

写类工具要经前端确认卡执行：后端生成 command_id 推给前端，自己挂起等结果；
前端执行完 POST /agent/tool-result，这里 set_result 唤醒对应的等待。
"""

import asyncio


# ---------------------------------------------------------------- 写类工具的挂起 / 唤醒
# 写类工具要经前端确认卡执行：后端生成 command_id 推给前端，自己挂起等结果。
# 前端执行完 POST /agent/tool-result，这里 set_result 唤醒对应等待。
_pending_tools = {}  # command_id -> asyncio.Future
# 等前端执行写类工具的上限：用户点一次确认秒回；等满基本意味着页面已经崩了 / 挂了。
# 不用 45 秒这种短超时——用户可能离开一会儿再回来点确认，超时后卡片还能点，
# 但模型那边已经拿到「超时」，界面上会出现「删了但对话说没删」的错位。
# 真正该走快路径的是「用户忽略」和「SSE 断连」，这两条都会立刻回传 / 清理。
# 提问（ask_user）要等用户读完问题、看清楚选项、可能还要回画布上确认一下，
# 比「点一下确认」慢得多，单独给一个更长的上限
_ASK_TOOL_TIMEOUT = 300

_WRITE_TOOL_TIMEOUT = 120


def _wait_tool_result(command_id, timeout=_WRITE_TOOL_TIMEOUT):
    """注册一个等待中的写类工具，返回 (command_id, future)"""
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    _pending_tools[command_id] = future
    return command_id, future


def resolve_tool_result(command_id, result):
    """前端回传写类工具的执行结果，唤醒挂起的循环"""
    future = _pending_tools.pop(command_id, None)
    if future is None or future.done():
        return False
    future.set_result(result)
    return True


async def _await_tool_result(command_id, timeout=_WRITE_TOOL_TIMEOUT, cancel=None):
    """等前端把工具结果送回来。

    cancel 是这个回合的 asyncio.Event（用户点「停止」时被 set）。
    必须一起等：否则用户中断后，主循环还卡在这里等前端——
    提问面板最长等 300 秒，这段时间回合一直挂在 _RUNNING 里没释放，
    用户再发消息就会撞上「这张画布上已经有一条对话在运行」，
    连撞两三次直到那个等待自己超时才恢复（2026-12-21 真实反馈）。
    """
    future = _pending_tools.get(command_id)
    if future is None:
        return {"error": "工具等待已失效"}
    waiter = future
    try:
        if cancel is not None and not cancel.is_set():
            # 两个事件谁先来都行：结果回来了，或者用户喊停
            stop = asyncio.ensure_future(cancel.wait())
            done, _pending = await asyncio.wait(
                {future, stop}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
            )
            if stop in done and future not in done:
                _pending_tools.pop(command_id, None)
                return {"error": "用户已停止这一轮，工具没有执行", "cancelled": True}
            if not stop.done():
                stop.cancel()
            # 走到这里要么 future 完成，要么整体超时，交给下面的 wait_for 收尾
        return await asyncio.wait_for(waiter, timeout=timeout)
    except asyncio.TimeoutError:
        _pending_tools.pop(command_id, None)
        return {"error": "等待前端执行超时"}
    except asyncio.CancelledError:
        _pending_tools.pop(command_id, None)
        raise
