"""AI 助手：会话存储、system 提示词、画布工具、技能包。

子模块：
- sessions.py  会话 JSON 存储（uid 合并 / revision / 备份）
- prompt.py    通用层 / 画布层 / 纠偏三段 system 提示词
- skills.py    技能包（知识包）扫描、安装与按需读取
- tools/       画布工具的定义与执行（回合互斥 / 工具定义 / 读类 / 生成类）

这里不做 re-export：调用方一律 `from ..core.agent.sessions import …` 显式取。
re-export 会把名字复制一份到包上，之后 `core.agent._session_dir = …` 这种
monkeypatch 只改到副本、改不到真正读它的那个模块，排查起来非常费劲。
"""
