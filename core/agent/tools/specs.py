"""工具 schema（OpenAI function calling 格式）与名单判定。

工具的「说明怎么写」只在这里维护：system 提示词里不再重复参数细节，
见 core/agent/prompt.py 的模块说明。
"""

from ...settings import DEFAULT_TOOL_ROUNDS


# 工具循环上限：防止模型失控连续调用。
# 只是兜底：正常走每个连接配置里的 tool_rounds，默认值统一由
# core.settings.DEFAULT_TOOL_ROUNDS 决定，不要在这里另写数字
MAX_TOOL_ROUNDS = DEFAULT_TOOL_ROUNDS


# ---------------------------------------------------------------- 工具 schema
# 给上游的 tools 参数（OpenAI function calling 格式）
TOOL_SPECS = [
    # ------------------------------------------------------------ 读类
    {
        "type": "function",
        "function": {
            "name": "inspect",
            "description": (
                "只读查看，不改画布。一次把要看的都填进 targets，"
                "同一类有好几个也一次列全——不要为几件事反复调用本工具。"
                "各 target 返回什么、参数怎么填，见下面的参数说明。"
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
                "看素材库里某个文件的实际内容。"
                "图片返回画面缩略图（画里有什么、人物长相、颜色、构图）；"
                "文本文件（.txt / .json，比如反推、打标工作流的产物）直接返回完整正文；"
                "视频返回带时间戳的宫格图（按顺序采样的若干帧拼在一起），能看出内容、构图、"
                "色调和镜头运动的大致走向，但看不到精确的运镜曲线，也没有声音。"
                "帧多时会拆成多张宫格按顺序返回，每张顶部标了「第几片 / 覆盖哪一段」。"
                "只在需要判断内容时用，一次一个文件，每轮对话最多看 10 张图。"
                "如果只是要把素材交给工作流当输入，直接用文件名，不需要调用它。"
                "**视频抽帧**：默认 1 秒一帧；用户说「0.5 秒抽一次」就传 interval=0.5。"
                "想只看某一段（「看看第 2 到 3 秒」）传 start / end，再配合更小的 interval 才看得细。"
                "一张宫格最多 12 帧，实际会按需拆成多张；总共超过上限才放大间隔并在结果里说明。"
                "**只抽用户明确要看的那一个视频**：不要为了解素材库或挑素材而批量抽帧，"
                "需要知道有哪些视频时用 inspect（targets 选 assets）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "description": "素材库里真实存在的文件名，先用 inspect（targets 选 assets）确认",
                    },
                    "type": {
                        "type": "string",
                        "enum": ["input", "output"],
                        "description": "素材目录，默认 input（聊天里发的素材在 input）",
                    },
                    "interval": {
                        "type": "number",
                        "description": "仅视频：抽帧间隔（秒），默认 1。用户明确说「0.5 秒一帧」就填 0.5",
                    },
                    "start": {
                        "type": "number",
                        "description": "仅视频：从第几秒开始看，默认从头",
                    },
                    "end": {
                        "type": "number",
                        "description": "仅视频：看到第几秒，默认到结尾",
                    },
                    "max_frames": {
                        "type": "integer",
                        "description": (
                            "仅视频：这次最多抽几帧，默认 36（最多 4 张宫格）。"
                            "用户要更密的间隔时把间隔调小即可，不用传更大的值"
                        ),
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
                "⚠️ 不要用它来「把一张图放到画布上」——那个用 place_asset，"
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
            "description": "设置节点工作流的某个参数（时长 / 分辨率 / 开关 / 比例等），不影响提示词。",
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {"type": "string", "description": "节点名"},
                    "field": {
                        "type": "string",
                        "description": (
                            "**用 inspect 返回的 label（中文名），不要用 key**。"
                            "同一工作流里 key 会重名——H3 的「value」既是提示词又是「时长」，"
                            "传 key 会把值写进错误的位置（真实翻车：时长 5 覆盖了提示词）。"
                            "例：field「时长」而不是 field「value」。"
                        ),
                    },
                    "value": {
                        "description": (
                            "参数值。数字字段传数字（5 而不是「5秒」）；"
                            "开关用 true/false；下拉框传 inspect 返回的选项原文"
                        )
                    },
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
                "运行指定节点，只跑这一个。提交是异步的，调用立刻返回，"
                "不要因为「还没看到产物」就停下来等。"
                "点名一个就跑一个；点名多个或说「整条链跑通」就连着调多次，"
                "下游会自动等上游落定再提交，不用手动排序。"
                "**已经在这个节点上跑着的，不能再提交**（会变成两份任务）——"
                "要重做先 stop_node，看进度用 inspect。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {
                        "type": "string",
                        "description": (
                            "要运行的节点名。用户说「把 A 连给 B 然后跑」时填 B——"
                            "连线已经把 A 的产物放进 B 的输入了，不要跑 A"
                        ),
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["dispatch", "rerun"],
                        "description": (
                            "默认 rerun：原地重跑，新结果覆盖本节点（绝大多数情况用这个）。"
                            "dispatch：派一个新下游节点出来，原节点保留，画布上会多一个节点——"
                            "只有用户明确说「接着往下生成」才用。"
                            "用户说「弄个新的 / 再来一个」时别调本工具，改用 add_node 或 canvas_ops。"
                        ),
                    },
                },
                "required": ["nodeTitle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rename_node",
            "description": (
                "给画布上的节点改名（只改显示名，不动节点里的文件和参数）。\n"
                "什么时候用：\n"
                "  · 节点标题是素材文件名（ComfyUI_Krea2_00001_.png / A_guideVideo.mp4），"
                "看不出是什么，先改成「人物图1」「视频1」这类\n"
                "  · 建完一批节点后统一编号，方便用户指认\n"
                "  · 用户直接说「把 X 改名叫 Y」\n"
                "改名之后 tidy_canvas 能按标题把它们分到对应的区里。\n"
                "用户没要求时不要乱改名——标题是他自己的标识。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {
                        "type": "string",
                        "description": "当前节点名（精确匹配；拿不准先 inspect）",
                    },
                    "newTitle": {
                        "type": "string",
                        "description": "新名字。短一点，能一眼看出是什么（「人物图1」「视频3」）",
                    },
                },
                "required": ["nodeTitle", "newTitle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tidy_canvas",
            "description": (
                "把画布上的节点按区域重新摆整齐：人物、四视图、场景分开列，"
                "视频按「一条链一排」排下去，链与链之间留出间隔。\n"
                "**什么时候该调**——只有用户明确说了才调：\n"
                "  · 「整理一下 / 摆整齐 / 太乱了 / 排一下 / 对一下齐」这类要求\n"
                "**别调的情况**（重要，不要自作主张）：\n"
                "  · 用户没说要整理——就算你一次建了 10 个节点、有链式结构、看着乱，"
                "也不要去排。他可能已经摆好了自己的布局，整理会把他的排法打乱\n"
                "  · 你只是建了节点 / 填了提示词 / 跑了任务——布局不归你管\n"
                "分区按节点标题认：标题里带「人物/角色」的归人物区，带「四视图」的归四视图区，"
                "带「场景」的归场景区，带「视频/片段」的归视频区；认不出来的放最后。\n"
                "尺寸按节点绑定工作流的「宽高比」字段推算——9:16 的节点会比 16:9 高很多，"
                "这样排出来不会互相遮挡。\n"
                "整次整理只算一步撤销，用户按一次 Ctrl+Z 就能全部回到原位。\n"
                "**排布一律用它，不要用 canvas_ops 的 move 手动摆**：\n"
                "  · move 要的是画布绝对坐标，你不知道节点在哪就会从 (0,0) 开始编，"
                "   结果把节点从原位置拽到画布原点，用户看到整片内容消失\n"
                "  · tidy_canvas 自己会以「这批节点现在的位置」为基准排，不会搬走它们\n"
                "  · 用户说「排一行」→ layout=row；「排一列」→ layout=column；"
                "「排两排」→ columns={区名: 2} 或 columns=2；「整理一下」→ 不传，用默认 lanes"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "layout": {
                        "type": "string",
                        "enum": ["lanes", "zones", "chain", "row", "column", "auto"],
                        "description": (
                            "lanes：按人物 / 四视图 / 场景 / 视频分成几列，数据流从左往右（默认，推荐）；"
                            "zones：每个区各占一行、整块往下叠（人物一行、四视图一行）——"
                            "用户说「人物一行、四视图一行」「每个区各排一行」时用这个，"
                            "它和 lanes 的区别是横着分行而不是竖着分列；"
                            "chain：把每条视频链排成一块，其他区分行排在前面。**只在用户明确说「只整理视频链 / 把视频排一排」时用**，用户说「整理画布 / 整理节点」一律用 lanes；"
                            "row：所有节点横排成一条直线，不分区也不折行；"
                            "column：所有节点竖排成一列；"
                            "auto：节点多且有明显链式结构时按 lanes，否则只按链排。"
                            "用户说「横过来排 / 排成一条线」用 row，「竖着排」用 column"
                        ),
                    },
                    "columns": {
                        "type": "object",
                        "description": (
                            "指定每个区一行放几个，不填就按可用宽度自动算。"
                            "键是区名（人物 / 四视图 / 场景 / 图片 / 视频素材 / 视频），值是列数。"
                            "用户说「图片排两排」→ {\"图片\": 2}；"
                            "「全部 3 列」→ 用一个数字代替对象也可以。"
                        ),
                        "additionalProperties": {"type": "integer"},
                    },
                    "zones": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "只整理这几个区，其他区的节点原地不动。"
                            "用户说「把图片排一下、视频先别动」时传 [\"图片\"]；"
                            "不填就是整张画布一起排"
                        ),
                    },
                    "gap": {
                        "type": "integer",
                        "description": "节点之间的间距（像素），默认 72。用户嫌挤或嫌散时调这个",
                    },
                    "scope": {
                        "type": "string",
                        "enum": ["viewport", "all"],
                        "description": (
                            "整理范围，默认 viewport（只整理当前视窗附近的节点）。\n"
                            "**all 有硬性前提**：必须是用户原话里明确出现了「整张 / 全部 / 所有 / 整个画布 / 全部节点」"
                            "这类范围词才能用——用户只说「整理一下」「整理一下画布」时**一律用 viewport**，"
                            "「画布」这个词本身不算范围词。\n"
                            "**否则必须先调 ask_user 问一句**：「要整理眼前这一块，还是整张画布？」"
                            "得到明确答复之后再决定用哪个。\n"
                            "为什么这么严：全量重排会把用户没在看的地方也翻个底朝天，"
                            "上百个节点时又慢又容易把刚手动摆好的结构冲掉，而且很难看出改了哪些。"
                        ),
                    },
                    "confirmed": {
                        "type": "boolean",
                        "description": (
                            "只有 scope=all 时才需要。用 all 之前必须先让用户明确同意"
                            "（他原话里说了「整张 / 全部」，或者你调 ask_user 问过并拿到肯定答复），"
                            "然后把这里设成 true。**没带这个参数时 scope=all 会被忽略、退回 viewport**——"
                            "因为全量重排会把用户没在看的地方也翻个遍，"
                            "三坨相隔很远的节点会互相拖拽，整理完可能整片跑到别处去"
                        ),
                    },
                    "dry_run": {
                        "type": "boolean",
                        "description": "只算不挪：返回打算怎么排，不动画布。排障时用，平时别传",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop_node",
            "description": (
                "停止节点：中断正在跑的、把它从 ComfyUI 队列里撤掉、取消还在等上游的。\n"
                "**默认连它的下游一起停**——这一点很重要，别只停一个：\n"
                "下游如果还在「等上游」，只停上游的话它等不到结果，会拿空输入自己跑起来，"
                "等于白跑一份废片。所以停 A 时要把排着队等 A 的 B 也一起停掉。\n"
                "用户说「停一下 / 别跑了 / 中断 / 取消」时用它，不要用 delete_node——"
                "那是把节点和连线一起删掉，用户要的通常只是停下来。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {
                        "type": "string",
                        "description": (
                            "要停的节点名。它的下游只要还在等着，会一并停掉。"
                            "用户说「全停 / 都停掉」时，把每个在跑或排队中的节点各调一次"
                        ),
                    },
                    "downstream": {
                        "type": "boolean",
                        "description": (
                            "是否连同正在等它的下游一起停。默认 true。"
                            "只有用户明确说「只停这一个，后面照跑」时才传 false"
                        ),
                    },
                },
                "required": ["nodeTitle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user",
            "description": (
                "向用户提问，等他选了再往下走。用户点一下就行，不用打字。\n"
                "**什么时候该问**——满足任一条：\n"
                "  · 有几个都说得通的选择，选错要重跑几十秒以上（用哪个工作流 / 哪个角色 / 哪种风格）\n"
                "  · 用户的话里确实缺了关键信息，而你猜错了整条链就白搭\n"
                "  · 要动的东西可能造成不可逆损失，先确认一下\n"
                "**什么时候别问**——这条更重要，滥用会打断用户：\n"
                "  · 用户已经说清楚了（说了工作流名、说了角色、说了时长）\n"
                "  · 有显而易见的默认（工作流列表里只有一个能干这事）\n"
                "  · 只是执行细节：分几段、怎么连线、先跑哪个、参数怎么填——这些你自己定，别反问\n"
                "**问就一次问完**：能合并的问题合成一次调用，别一个节点弹一次。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": (
                            "面板顶部的小标题，几个字说清这次在确认什么事，例如「选工作流」「角色风格」「删除确认」。"
                            "不填就用「请确认」"
                        ),
                    },
                    "question": {
                        "type": "string",
                        "description": "问题本身，一句话说清在问什么。别把选项重复写进问题里",
                    },
                    "options": {
                        "type": "array",
                        "description": (
                            "可选项。用户能直接从这些里挑，所以文案要能独立看懂。"
                            "单选时至少 2 个；多选时至少 2 个"
                        ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {
                                    "type": "string",
                                    "description": "选项标题，短（几个字到十几个字），例如「Qwen_2.1」",
                                },
                                "value": {
                                    "type": "string",
                                    "description": "选中后真正用的值。不填就用 label",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "一句话说明这个选项意味着什么，帮用户判断",
                                },
                                "recommended": {
                                    "type": "boolean",
                                    "description": "你推荐这个时传 true，会标上「推荐」。只有一个能标",
                                },
                            },
                            "required": ["label"],
                        },
                    },
                    "multiple": {
                        "type": "boolean",
                        "description": "是否允许多选。默认 false（单选）",
                    },
                    "allow_custom": {
                        "type": "boolean",
                        "description": (
                            "是否允许用户自己输入选项之外的内容。默认 true——"
                            "除非选项是穷举的（比如「要删除吗：是 / 否」），否则别关"
                        ),
                    },
                },
                "required": ["question", "options"],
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
                "**用户说「连给 B」只说了一半：只要句子里还有「跑 / 生成 / 出图 / 看看」，"
                "就必须在同一轮里接着 run_node(B)**——只连线不跑，用户还得再催一次。"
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
            "name": "canvas_ops",
            "description": (
                "**搭画布结构**：建节点、连线、设参数、填提示词、断线、删节点。\n"
                "这是画布上**唯一**的批量建结构工具——多节点结构用它一次表达出来：\n"
                "  · 多段视频：建 6 个节点 + 参考图连到每段 + 段间串链 + 填参数提示词\n"
                "  · 平行链：3 个源各建一个下游、各自连自己的源\n"
                "  · 复杂编排：每段用不同参考图、续写关系任意中断\n"
                "全部操作在**一次调用里原子执行**：先整体校验，有一条不合法就全都不动，"
                "不会建一半留个烂摊子。执行完返回每个节点的实际状态，并自动补齐"
                "续写链的参考视频开关。\n"
                "**它只搭结构，不运行**（没有 run 操作）。要出结果再用 run_node 逐个提交——"
                "先跑上游、再跑下游，这样下游才等得到上游的产物。\n"
                "**不要**用 add_node / connect_nodes 一个一个手动搭多节点结构——"
                "十几个调用里必错一处；单个没接线的节点才用 add_node。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ops": {
                        "type": "array",
                        "description": "要执行的操作，按数组顺序依次执行",
                        "items": {
                            "type": "object",
                            "properties": {
                                "op": {
                                    "type": "string",
                                    "enum": ["node", "edge", "param", "prompts", "prompt",
                                             "copy", "remove_edge", "remove_node", "move"],
                                    "description": (
                                        "操作类型。move = 把单个节点挪到指定位置，"
                                        "用来微调或按用户说的顺序摆（整理整张画布用 tidy_canvas）"
                                    ),
                                },
                                "id": {
                                    "type": "string",
                                    "description": "node 操作专用：给新节点起一个引用 id，后面用 from/node 引用它",
                                },
                                "workflow": {"type": "string", "description": "node 操作：绑定的工作流"},
                                "title": {"type": "string", "description": "node 操作：节点显示名"},
                                "ref": {
                                    "type": "string",
                                    "description": "node 操作：可选，表示这是个素材节点（图片 / 视频 / 音频）并挂这份素材文件名",
                                },
                                "from": {"type": "string", "description": "edge / remove_edge：上游节点名或 id"},
                                "to": {"type": "string", "description": "edge / remove_edge：下游节点名或 id"},
                                "node": {"type": "string", "description": "param / prompt / run / remove_node：目标节点名或 id"},
                                "field": {
                                    "type": "string",
                                    "description": (
                                        "param 操作：字段的 **label**（如「时长」「百万像素」「参考视频」），"
                                        "不要用 key——同一工作流里 key 会重名"
                                    ),
                                },
                                "value": {"description": "param 操作：值（数字字段传数字，开关传 true/false）"},
                                "text": {"type": "string", "description": "prompt 操作：提示词正文"},
                                "timeout": {
                                    "type": "integer",
                                    "description": "wait 操作：最多等多少秒（默认 180，上限 900）",
                                },
                                "nodes": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": (
                                        "prompts 操作：一次给多个节点填同一个提示词；"
                                        "copy 操作：要复制的源节点名"
                                    ),
                                },
                                "titleFrom": {
                                    "type": "string",
                                    "description": "copy 操作：复制后的节点名；不填则在原名后加「-副本」",
                                },
                                "x": {
                                    "type": "number",
                                    "description": (
                                        "move 操作：目标位置的 x（画布绝对坐标）。"
                                        "**不知道节点当前在哪就先用 inspect 看「位置」**，"
                                        "在它基础上加减——从 (0,0) 开始铺会把节点从原来的地方"
                                        "拽到画布原点，用户看到的就是整片内容消失。"
                                        "**要整体排开请用 tidy_canvas，不要拿一堆 move 手排**"
                                    ),
                                },
                                "y": {
                                    "type": "number",
                                    "description": "move 操作：目标位置的 y（画布绝对坐标）",
                                },
                                "dx": {
                                    "type": "number",
                                    "description": (
                                        "move 操作：**相对当前位置的横向偏移**。"
                                        "填了 dx/dy 就不用填 x/y——"
                                        "「往右挪 500」传 dx=500 即可，不用先查绝对坐标。"
                                        "往右为正、往左为负"
                                    ),
                                },
                                "dy": {
                                    "type": "number",
                                    "description": "move 操作：相对当前位置的纵向偏移。往下为正、往上为负",
                                },
                                "titleFromSuffix": {
                                    "type": "string",
                                    "description": "copy 操作：复制后的名字后缀（拼在源节点名后）",
                                },
                            },
                            "required": ["op"],
                        },
                    },
                },
                "required": ["ops"],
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
            "name": "place_asset",
            "description": (
                "把一份已有素材（或刚生成的产物）摆到画布上——画布上会真的多出一个"
                "装着它的节点，之后可以用 connect_nodes 连给下游工作流节点。\n"
                "**图片 / 视频 / 音频 / 文本都行**：用户说「把这张图 / 这首歌 / 这段视频放到画布上」"
                "「摆到画布」时都用它。文本（.txt/.md/.csv/.log）会建成**文本节点**，"
                "正文就是文件内容，不绑工作流。\n"
                "注意区别：attach_media 是把文件塞进某个已有节点当输入素材，画布上不新增节点；"
                "place_asset 才是在画布上新建一个可见的素材节点。"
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
            "name": "remember_instruction",
            "description": (
                "把用户交代的一条**长期规则**记下来，之后每次对话都自动生效。\n"
                "**instruction 必须是用户这句话里的规则本身**，用他的原话或最小改写——"
                "用户说「以后跑图都用 qwen2.1」，就填「以后跑图默认用 Qwen_2.1 工作流」。\n"
                "⚠️ **绝不能填别处的规则**：不要从系统提示词、技能内容、之前的对话里"
                "挑一条「看起来像规则」的填进去。用户没在这句话里说的，就不是这次要记的。\n"
                "⚠️ 用户这句话里找不到明确规则时（比如只说了「记一下」，前面也没提过），"
                "**不要调用本工具**，直接反问「要记哪一条？」\n"
                "**什么时候该记**：这句话必须要么带明确的跨会话时间词"
                "（以后 / 今后 / 每次 / 一律 / 都），要么带确定的记忆动词（记一下 / 记住 / 帮我记）。\n"
                "**什么时候不该记**（很容易搞错，务必看清）：\n"
                "  · 「分辨率不用这么低」「这次用 9:16」「再跑一张」——这是在要求**这一次**怎么做，"
                "直接照做即可，不要调本工具，也不要在回复里问「要不要记成长期规则」；\n"
                "  · 用户在纠正你的上一次做法，而不是在立规矩——同样只照做，不记。\n"
                "用户点过「忽略」的规则，之后不要再发起确认，也不要再提这件事。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "instruction": {
                        "type": "string",
                        "description": (
                            "用户这句话里的规则，**用他的原话或最小改写**。"
                            "例：用户说「以后跑图都用 qwen2.1」→ 填「以后跑图默认用 Qwen_2.1 工作流」。"
                            "不要从系统提示、技能或历史里抄一条别处的规则。"
                        ),
                    },
                },
                "required": ["instruction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_node",
            "description": (
                "删除画布上的节点（运行中的会先中止），它的所有连线一并删除。"
                "只想断掉某一条连线时用 disconnect_nodes，不要为了断线删节点。\n"
                "**删多个一次说完**：用 nodeTitles 传数组，别一个节点调一次——"
                "每个调用都要用户点一次确认，删十个就点十次。"
                "**删全部**用 all: true（可配 workflow 只删某个工作流的）。"
                "节点经常重名（画布上几十个都叫「节点1」），按名字删不干净，这种时候必须用 all。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nodeTitle": {"type": "string", "description": "要删的节点名（删一个时用）"},
                    "nodeTitles": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要删的多个节点名。删多个时用这个，一次确认全部",
                    },
                    "all": {
                        "type": "boolean",
                        "description": (
                            "删画布上的**全部**节点。用户说「都删了 / 清空画布 / 全部删除」时用它，"
                            "不要一个一个报名字——画布上可能上百个节点，而且经常重名，"
                            "按名字根本删不干净"
                        ),
                    },
                    "workflow": {
                        "type": "string",
                        "description": "只删绑了这个工作流的节点（配合 all 用，比如「把 Krea2 的都删了」）",
                    },
                },
                "required": [],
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
                "生成要几十秒到几分钟，一次只调用一次，不要为了「多试几张」连续调用。""等待超时不等于失败——任务还在队列里跑，这种情况不要重新提交，再提交会变成两份任务同时跑；参数确实填错了要先跟用户确认再重做。"
                "**种子**：用户要「换一张 / 重抽 / 再来一版」→ 不要传上次的种子（种子相同+提示词相同=出图相同）；"
                "用户说「用刚才那个种子」→ 把上次返回的 seed 原样填进 params；没提种子就什么都别传。"
                "**字段自查**：工作流名和字段名由 generate 自己校验，不要为了确认字段先 inspect 一遍 workflow，"
                "选错了它会报错，那时再 inspect。"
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
                            "其余字段（开关 / 时长 / 分辨率 / 参考图 / 参考视频）都放这里，"
                            "键用 inspect 返回的 label（如「时长」「像素比例」「参考视频」），"
                            "值用界面上的原文。图片字段直接填素材库文件名，单个或数组都行。"
                            "种子：说「换一张 / 重抽」时不要传（相同种子=同一张图）；"
                            "说「用刚才那个种子」时把上次返回的 seed 原样填进来；没提就别传"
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
    "stop_node",
    "ask_user",
    "connect_nodes",
    "disconnect_nodes",
    "delete_node",
    "attach_media",
    "place_asset",
    "remember_instruction",
    "canvas_ops",
    "tidy_canvas",
    "rename_node",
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
    "place_asset",
    # 建结构 = 把上面这些手动操作打包成一次调用，同样进撤销栈，一起放开
    "canvas_ops",
    # 跑工作流也不损失数据，只是耗时，一起放开
    "run_node",
    # 停止只是让任务别跑了，不进撤销栈、也不丢数据
    "stop_node",
    # 整理画布只挪位置，进一条撤销记录，整次一起退
    "tidy_canvas",
    # 改名只是换个显示名，不丢数据，进撤销栈
    "rename_node",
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
