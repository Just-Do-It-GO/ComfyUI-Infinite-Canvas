"""工具 schema（OpenAI function calling 格式）与名单判定。

工具的「说明怎么写」只在这里维护：system 提示词里不再重复参数细节，
见 core/agent/prompt.py 的模块说明。
"""


# 工具循环上限：防止模型失控连续调用。
# 这里只是兜底：正常走每个连接配置里的 tool_rounds（routes/agent/config.py），
# 两处默认值要一起改
MAX_TOOL_ROUNDS = 12


# ---------------------------------------------------------------- 工具 schema
# 给上游的 tools 参数（OpenAI function calling 格式）
TOOL_SPECS = [
    # ------------------------------------------------------------ 读类
    {
        "type": "function",
        "function": {
            "name": "inspect",
            "description": (
                "查看信息，只读、不改画布。要看的都塞进同一个调用：targets 选类型，"
                "后面的列表填具体名字；名字留空就返回该类型的全量列表。"
                "同一个请求不要为这几件事反复调用这个工具，同一类有好几个也一次填进列表。\n"
                "canvas：画布上的节点与连线；\n"
                "node：节点的参数与素材（要填 nodes）；\n"
                "workflow：填了 workflows 返回这些工作流的可填字段，不填就只列名字；\n"
                "prompt：提示词库，填了 prompts 返回完整原文，不填出列表（可用 query / prompt_type 过滤）；\n"
                "assets：素材库文件，按修改时间倒序带 1 起始的 index，和素材库面板顺序一致——"
                "用户说「第 N 张」就把 index 填 N，不要自己数。\n"
                "directories 只对 assets 生效：input 是用户上传的素材（默认），output 是工作流产物，"
                "两边都要看就一起填。文本文件（.txt / .json，比如反推产物）的正文会直接带在文件条目里。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "targets": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["canvas", "node", "workflow", "prompt", "assets"]},
                        "description": '要看的内容，可多选，例如 ["workflow", "assets"]',
                    },
                    "nodes": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "targets 含 node 时的节点标题，可填多个",
                    },
                    "workflows": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "工作流名称，可填多个：填了返回字段，不填只列名字",
                    },
                    "prompts": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "提示词名字，可填多个，返回完整原文",
                    },
                    "query": {"type": "string", "description": "assets / prompt 的文件名或正文关键字"},
                    "prompt_type": {
                        "type": "string",
                        "enum": ["通用", "风格模块", "反推模版"],
                        "description": "提示词类型过滤",
                    },
                    "directories": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["input", "output"]},
                        "description": "assets 目录，默认 input，input 和 output 可以一起填",
                    },
                    "index": {
                        "type": "integer",
                        "description": "assets：只看第 N 个（从 1 开始，按修改时间倒序），"
                        "只能配单个目录用；input 和 output 都要看时别填它，用 query 定位",
                    },
                },
                "required": ["targets"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "view_asset",
            "description": (
                "看素材库里某个文件的实际内容。图片返回画面缩略图（画里有什么、人物长相、颜色、构图）；"
                "文本文件（.txt / .json，比如反推、打标工作流的产物）直接返回完整正文。"
                "只在需要判断图片内容或读取文本正文时用，一次一个文件，每次对话最多看 4 张图。"
                "如果只是要把图交给工作流当输入，直接用文件名，不需要调用它。"
                "视频 / 音频没有画面可看，传进来只会报错；续写、参考视频这类需求直接用文件名即可。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "description": "素材库里真实存在的图片文件名，先用 inspect（targets 选 assets）确认",
                    },
                    "type": {
                        "type": "string",
                        "enum": ["input", "output"],
                        "description": "素材目录，默认 input（聊天里发的图在 input）",
                    },
                },
                "required": ["filename"],
            },
        },
    },
    # ------------------------------------------------------------ 写类
    {
        "type": "function",
        "function": {
            "name": "add_node",
            "description": (
                "在画布上新建一个**工作流节点**（会自动绑定一个工作流，用来跑图/跑视频）。"
                "⚠️ 不要用它来「把一张图放到画布上」——那个用 add_image_node，"
                "每张图有且只有这一种正确的创建方式。"
                "用户点名的节点如果画布上已经有了，不要用这个工具重复创建，直接用那个节点；"
                "同名节点已存在时会复用已有节点，不会建出第二个。"
                "可选 prompt 参数在建好时直接填入提示词。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "新节点名称"},
                    "prompt": {"type": "string", "description": "可选：建好即填入的提示词"},
                    "workflow": {"type": "string", "description": "可选：指定工作流名称，默认用列表第一个"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_prompt",
            "description": "设置画布节点的提示词。",
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {"type": "string"},
                    "text": {"type": "string", "description": "提示词内容"},
                },
                "required": ["nodeTitle", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_param",
            "description": "设置节点工作流的某个参数。field 必须是 inspect（targets 选 workflow）返回的真实字段名，不要编造。",
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {"type": "string"},
                    "field": {"type": "string"},
                    "value": {"description": "参数值（字符串或数字）"},
                },
                "required": ["nodeTitle", "field", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_node",
            "description": (
                "运行 nodeTitle 指定的这一个节点（出图/跑视频），不会去跑别的节点。"
                "用户说「把 A 的图拉线给 B 然后运行」时要运行 B，不要运行上游的 A——"
                "连线已经自动把 A 的产物放进 B 的输入素材了。"
                "用户一次点名多个节点（或要求整条链跑通）时，就按顺序连续调用多次 run_node，"
                "不必等上一个跑完：下游会先进入排队，上游产物落定后自动提交。"
                "只点名一个时就只跑那一个，不要连带跑它的上下游。"
                "提交是异步的，调用立刻返回，不要因为「还没看到产物」就停下来等用户。"
                "mode=rerun（默认，推荐）：原地重跑，新结果覆盖到这个节点本身。"
                "节点上已有的旧产物会被丢弃——用户要的就是「这个节点重新出图」，"
                "这是绝大多数情况该用的模式。"
                "mode=dispatch：节点自身已有产物时派发一个新的下游节点运行，"
                "产物落在新节点、原节点保留（画布上会多出一个节点，用户经常会问「怎么多了个节点」）。"
                "只有用户明确说「接着往下生成 / 在它的结果上继续做一步」时才用 dispatch。"
                "⚠️ 用户说「弄一个新的 / 再来一个 / 另一个 / 新建一条链」时**不要调这个工具**："
                "那是要 add_node 建新节点，rerun 会把旧产物覆盖掉、旧内容就没了。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": ["dispatch", "rerun"],
                        "description": "dispatch=派发下游（默认）；rerun=原地重跑并丢弃已有产物",
                    },
                },
                "required": ["nodeTitle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "connect_nodes",
            "description": (
                "把上游节点连到下游节点，上游产物（图片/视频）自动流入下游作为输入素材。"
                "连上之后直接运行下游节点即可，不需要为了把图传给下游先运行上游"
                "（下游会自动等上游跑完再提交）。"
                "**多段串行生成时，参考图节点要连到每一个下游节点，不能只连第一个**："
                "字段按类型取素材，只连第一个的话第二段起参考图就丢了。"
                "要断掉已有连线用 disconnect_nodes。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "from": {"type": "string", "description": "上游节点名称"},
                    "to": {"type": "string", "description": "下游节点名称"},
                },
                "required": ["from", "to"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "disconnect_nodes",
            "description": (
                "断掉画布上两个节点之间的一条连线，这条上游不再给下游供输入素材"
                "（它之前贡献的输入素材会一并移除）。"
                "换参考图、用户说「那条线不要了 / 别把那张图算进去」时用它；"
                "断线不需要也不应该删节点。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "from": {"type": "string", "description": "上游节点名称"},
                    "to": {"type": "string", "description": "下游节点名称"},
                },
                "required": ["from", "to"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_image_node",
            "description": (
                "把一张已有素材（或刚生成的产物）作为图片节点放到画布上——画布上会真的多出一个"
                "装着这张图的节点，之后可以用 connect_nodes 连给下游工作流节点。"
                "用户说「把这张图放到画布上 / 摆到画布 / 先在画布上放张图再连」时用它。"
                "注意区别：attach_media 是把文件塞进某个已有节点当输入素材，画布上不新增节点；"
                "add_image_node 才是在画布上新建一个可见的图片节点。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "description": "素材文件名，必须是 inspect（targets 选 assets）返回或最近产物名单里的真实文件名",
                    },
                    "title": {"type": "string", "description": "可选：节点名称，不填就用文件名"},
                },
                "required": ["filename"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_node",
            "description": (
                "删除画布上的节点（运行中的会先中止），它的所有连线一并删除。"
                "只想断掉某一条连线时用 disconnect_nodes，不要为了断线删节点。"
            ),
            "parameters": {
                "type": "object",
                "properties": {"nodeTitle": {"type": "string"}},
                "required": ["nodeTitle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "attach_media",
            "description": (
                "把素材库里的某个文件挂到节点作为输入素材。filename 必须是 inspect"
                "（targets 选 assets）返回的真实文件名。"
                "注意：只会追加输入素材，不会替换节点已有的素材；"
                "想换参考图应该调整连线（disconnect_nodes 断旧的、connect_nodes 连新的），"
                "往连着多条上游的节点上挂素材只会让输入越来越混。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {"type": "string"},
                    "filename": {"type": "string"},
                },
                "required": ["nodeTitle", "filename"],
            },
        },
    },
    # ------------------------------------------------------------ 生成类
    {
        "type": "function",
        "function": {
            "name": "generate",
            "description": (
                "直接调用 ComfyUI 工作流生成内容（出图 / 跑视频 / 续写视频 / 改图），产物直接显示在对话里。"
                "用户要的是「一个产物」时都用它：画一张、生成一段、续写 / 延长这个视频、改成某风格、"
                "用某个工作流出结果。"
                "工作流的其它字段（开关 / 时长 / 分辨率 / 参考视频 / 图片素材）用 params 一起传，"
                "键填 inspect（targets 选 workflow）返回的 key 或中文 label 都行，素材字段直接填文件名。"
                "图片类字段（image_list / image）填素材库文件名即可，单个文件名或数组都行，"
                "后端会转成节点要的格式并接进 input 目录，不需要先复制。"
                "所以「用 X 工作流续写这个视频，打开续写开关，提示词填跳舞，5 秒，0.2 分辨率」"
                "就是一个 generate 调用，不要先 add_node + set_param + attach_media 再 run_node。"
                "它只生成、不动画布：不建节点、不连线。只有用户明确要改画布时才用 add_node 那组工具。"
                "生成要几十秒到几分钟，一次只调用一次，不要为了「多试几张」连续调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "提示词，会填进工作流的主提示词字段"},
                    "workflow": {
                        "type": "string",
                        "description": "工作流名称。不填就用列表第一个；不确定先用 inspect（targets 选 workflow）列出来",
                    },
                    "params": {
                        "type": "object",
                        "description": (
                            "其他参数都放这里：开关 / 时长 / 分辨率 / 参考视频 / 图片素材等，"
                            "键用 inspect 返回的 key 或中文 label，值用界面上的原文。"
                            "随机种子（random 类型）不用传：不传就会每次重新随机；"
                            "只有用户明确要求固定某个种子时才传"
                        ),
                    },
                    "timeout": {
                        "type": "integer",
                        "description": (
                            "可选：最长等待秒数，默认 1800（30 分钟，视频类任务很慢）。"
                            "只有明确知道这个工作流很快、不想干等时才传更小的值，最大 1800"
                        ),
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    # ------------------------------------------------------------ 展示类
    {
        "type": "function",
        "function": {
            "name": "show_asset",
            "description": (
                "把素材库里已有的文件（图片 / 视频 / 音频 / 文本）直接显示在对话里，不重新生成。"
                "用户说「发给我」「贴出来看看」「把刚才那张给我」「让我看看」时用它。"
                "filename 必须是 inspect（targets 选 assets）返回的真实文件名；不确定就先 inspect 查"
                "（工作流产出的图在 output 目录，type 传 output）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filenames": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要显示的文件名，可一次传多个（最多 8 个）",
                    },
                    "type": {
                        "type": "string",
                        "enum": ["input", "output"],
                        "description": "文件所在目录，默认 output",
                    },
                },
                "required": ["filenames"],
            },
        },
    },
    # ------------------------------------------------------------ 技能
    {
        "type": "function",
        "function": {
            "name": "load_skill",
            "description": (
                "读取某个技能的说明文件。系统提示词里只给了技能的一句话简介，"
                "具体做法都在这份说明里：先不传 file 读 SKILL.md，"
                "再按它提到的 references/xxx.md 用 file 逐个按需读取。"
                "skill 传技能 id；「其他可用技能」里的条目必须显式传 id。"
                "本轮已经展开正文的技能，标题里写着它的 id。"
                "同一次回答里同一个文件不要重复读。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file": {
                        "type": "string",
                        "description": "技能目录里的相对路径，例如 references/style.md；留空读 SKILL.md",
                    },
                    "skill": {
                        "type": "string",
                        "description": "技能 id。留空只在「本轮正好展开了一个技能」时才有效",
                    },
                },
            },
        },
    },
]

# 生成类工具：后端直接执行，产物通过 SSE 推给前端展示
GENERATE_TOOLS = {"generate"}

# 展示类工具：同样直接执行并把产物推给前端，但不跑工作流（秒回）
SHOW_TOOLS = {"show_asset"}

# 看图类工具：把素材压成缩略图交给模型（不是给用户看），需要视觉模型
VIEW_TOOLS = {"view_asset"}

# 写类工具名单：这些要经前端执行
WRITE_TOOLS = {
    "add_node",
    "set_prompt",
    "set_param",
    "run_node",
    "connect_nodes",
    "disconnect_nodes",
    "delete_node",
    "attach_media",
    "add_image_node",
}

# 低风险写操作：等价于手动点一下，而且每个操作都进了撤销栈（Ctrl+Z 能退），
# 直接执行、不再逐个弹确认卡，避免「建节点 → 连线 → 填词 → 跑」要点四五次
AUTO_TOOLS = {
    "add_node",
    "set_prompt",
    "set_param",
    "connect_nodes",
    "disconnect_nodes",
    "attach_media",
    "add_image_node",
    # 跑工作流也不损失数据，只是耗时，一起放开
    "run_node",
}
# 仍然要用户点头的只有删节点：容易删错，且删完不易发现


def is_auto_tool(name):
    return name in AUTO_TOOLS


def tool_specs(names=None):
    """返回给上游的 tools 数组。

    names 为 None 表示全量；传名单时只保留名单里的工具（技能的 replace 模式
    用白名单收窄工具集，画布基础工具一个都不在名单里就真的一个都不发）。
    """
    if names is None:
        return TOOL_SPECS
    wanted = set(names)
    return [spec for spec in TOOL_SPECS if spec["function"]["name"] in wanted]


def is_write_tool(name):
    return name in WRITE_TOOLS


def is_generate_tool(name):
    return name in GENERATE_TOOLS


def is_show_tool(name):
    return name in SHOW_TOOLS


def is_view_tool(name):
    return name in VIEW_TOOLS


# 同一轮里可以并发执行的读工具：彼此没有依赖，串行只是白等。
# 合并成 inspect 之后，对模型只暴露这一个读工具；下面的 exec_read_tool
# 仍按旧名字分发，那是 inspect 内部复用的实现，不是对外工具
_PARALLEL_READ = {"inspect"}


def is_parallel_read_tool(name):
    return name in _PARALLEL_READ
