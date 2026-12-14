# ComfyUI-Infinite-Canvas

> **许可提示**：本项目采用 [PolyForm Noncommercial License 1.0.0](LICENSE)，允许个人使用、修改与非商业分发，**禁止任何商业用途**（包括封装成付费产品 / 插件 / 会员服务）。商业使用需获得作者书面授权，详见 [NOTICE.md](NOTICE.md)。

把 ComfyUI 变成一块「无限画布」：每个节点绑定一条工作流，在画布上直接跑图、出视频，产出的素材还能拖到下一个节点继续用。

前端是 Vue 3 + Vue Flow，后端是一个轻量 aiohttp 扩展，只负责托管页面、读写配置、代理执行与缩略图生成。

画布内自带一个**能动手的 AI 助手**：说一句话就出图，能读画布、查素材库和提示词收藏，也能建节点、改参数、跑工作流；支持安装技能（Skill）给它补上领域知识。

![ComfyUI 页面右侧的 Infinite-Canvas 悬浮入口](docs/images/entry.png)

![画布总览与 AI 助手面板](docs/images/canvas.jpg)

## 功能

**AI 智能助手**

- 底部工具栏右侧的机器人按钮唤起，对话面板从左侧滑出；接 **OpenAI 兼容协议**，回复流式输出，生成中可随时停止

- **说一句话就出图**：「画一只橘猫，赛博朋克风格」——助手自己挑工作流、填提示词、跑节点，产物（图片 / 视频 / 文本）直接铺在对话里；右上角「加到画布」把这次结果摆成新节点，产物也能直接拖到画布或已有节点上。生成任务能真正停掉：排队中从队列删除，执行中发中断；任务卡上实时显示排队位置与采样百分比

- **真的能操作画布**：读类工具（看画布节点、工作流字段、素材库、提示词收藏）后端直接执行；写类工具（建节点 / 改提示词 / 改参数 / 连线 / 挂素材 / 跑节点）直接执行，每一步都能 `Ctrl+Z` 撤回；只有删节点会弹确认卡，卡上写出实际命中的节点名，名字对不上时标红

- **多条对话互不踩**：同一张画布同一时刻只允许一条对话在跑，第二个标签页直接提示等待；不同标签页写同一条会话时按消息 uid 合并，不会整份覆盖丢历史

- **一张图被内容审核拦下，不会废掉整条对话**：通义 DashScope 的 `data_inspection_failed` 是整次请求被拒，历史里带着那张图时之后每句提问都会失败。助手认得这个错误，本轮自动换成不带图的版本重发并挂一条说明，之后的提问默认不再带它（记录随会话落盘，重启也不复发），换图后点「重试带图」即可恢复

- **多模型 + 思考强度**：走的就是 **OpenAI 兼容协议**——各家主流 API（OpenAI、通义 DashScope、DeepSeek、智谱、Kimi…）和**本地部署**的 Strata、llama.cpp、Ollama、LM Studio、vLLM 都能接手，只填 `Base URL` + `API Key` 即可。配置分「连接 + 模型」两层，一个连接下可以挂多个模型；对话框下方按连接分组切换，鼠标停在模型行上可在右侧切思考强度（参数名、可选值、默认档都可改，支持 `reasoning.effort` 这类点号嵌套）

- **对话管理**：左上角对话名点开是对话列表，可新建（先起名字）、改名、删除；每条对话记住当时用的连接、模型和勾选的技能，切回去原样恢复

- **技能（Skill）**：从「+ → 安装技能」上传 `.zip` / `.md` 装一份知识包（兼容 Anthropic 技能包格式：`SKILL.md` + `references/`）。技能就是「模型该知道什么」，不影响它能用哪些工具——画布能力恒在。敲 `/` 勾选，勾上的几个这一轮把正文整段展开，没勾的只在系统提示词里留一行简介、由模型自己 `load_skill` 按需读；输入框上方常驻 chip 显示这一轮展开了哪几份，点 × 就撤掉

- **对话体验**：消息悬停显示时间、可一键复制；回复里的代码块带语言标签与复制按钮；滚上去浮出「回到底部」，右侧轮次圆点定位；粘贴整段日志自动折成文件卡片；右下角实时显示上下文用量，点开能看系统提示词 / 工具 / 历史各占多少

- **长文本不顶穿对话**：正文里的代码块、产物里的文本（反推 / 打标常出几千字）各自带一个折叠箭头——产物文本按渲染高度超过一屏自动收起，多段产物逐段独立折叠，正文代码块不自动收（正在读的内容不该被抽走）。折叠状态随消息落盘，刷新、换设备打开都保持上次的样子

- **产物参数明细**：每张产物卡片上的「明细」列出这次实际提交了什么——提示词、种子、比例逐条列出，并标明这个值是模型指定、系统随机还是工作流默认。种子是每次重新抽的，想复现某一版就照这里抄回去

- API Key 落盘前加密（`enc:v1:…`，主密钥在 `secret.key`），`canvas_settings.json` 里没有明文；前端拿到的是密文，二次保存原样回传、不会覆盖真实 key

![模型配置：各家主流 API 与本地部署](docs/images/model-config.jpg)

**画布**

- 无限平移 / 缩放，支持全览与单节点聚焦

- 多画布管理：新建、重命名、删除（支持批量）、切换，改动自动保存

- 节点素材可以拖出画布空白处新建节点，拖到别的节点上则作为素材追加

- 撤销：`Ctrl/Cmd + Z` 回退上一步（新建 / 删除节点、连线、拖动、改参数、粘贴等，最多 40 步，连续输入合并为一步）

- 复制粘贴：`Ctrl/Cmd + C` / `V` 复制选中节点（连同选中节点之间的内部连线；不带上游连线）

- 按住 `Ctrl`（macOS 也可用 `Option`）在空白处拖出一条红线，划过的连线直接切断

**节点**

- 一个节点 = 一条 ComfyUI **API 格式**工作流，运行时整个节点变成进度条（排队 / 进度 / 报错）

- 节点面板：切换工作流、填写提示词、按字段类型自动渲染控件（文本、数字、滑块、下拉、开关）

- 工作流里哪些字段暴露到画布，由「工作流配置」逐条勾选

- 支持图片 / 视频 / 音频结果，多条素材以扇形卡片堆叠展示

**预览与图像编辑**

- 悬停节点出现扇形操作：裁切 / 扩图 / 预览 / 宫格 / 下载 / 全部下载，音频、视频按可用性自动禁用

- 裁切、扩图支持自由、原图比例与 1:1 / 4:3 / 3:4 / 16:9 / 9:16 固定比例：拖动边框时锁定比例，切换比例自动补齐画布，扩图只加边、不裁掉原图

- 裁切、扩图、镜像应用后直接覆盖节点原图，不额外生成节点

- 预览支持滚轮缩放（50%–800%）、放大后拖动平移、全屏、底部素材缩略条，以及与上游素材的对比视图

- 水平 / 垂直镜像先只翻转预览，确认后点右下角「应用」才生成新图；换素材或退出面板会自动丢弃未应用的翻转

- 绘制：直接在预览图上画笔 / 橡皮 / 抓手，支持撤销重做；蒙板模式可调强度、显示隐藏与反相，应用后节点载入合成图，原图保留以便再次编辑

- 宫格：分割按行列切图并在节点旁生成新节点；拼接支持拖动素材吸附到网格后合并

- 视频可导出首帧 / 当前帧 / 尾帧，在源节点旁生成一个不连线的新节点

**时间线**

- 画布空白处右键「时间线节点」新建：V2 / V1 两条视频轨、A1 / A2 两条音频轨，素材拖进去即可剪辑

- 视频拖到视频轨会自动把声音放到配对音频轨并保持联动（V2→A2、V1→A1），解锁后可分开移动

- 片段支持拖动、双向裁剪、分割、删除与跨轨移动；落点覆盖旧内容，压住一头裁一头、压中间裂两段

- 项目帧率自动跟随第一段视频，时间精确到帧；播放头拖动会吸附片段首尾，单击片段定位到开头、再点一次定位到末尾

- 导出走 ComfyUI 自带的 PyAV（ffmpeg），输出 H.264 + AAC 的 MP4，产物直接生成下游节点，可继续接力工作流

**资产库**

- 读取ComfyUI `input` / `output` 目录，可切分 图片 / 视频 / 音频

- 分页懒加载（每页 60 条，滚动到底自动加载下一页）

- 服务端生成并缓存 WebP 缩略图，视频自动抽帧做封面，网格只加载缩略图

- 悬停气泡快速预览（图片用缩略图秒开，视频原片静音循环）

- 拖到画布空白处新建节点、拖到节点上追加素材 —— 拖出来用的始终是**原图 / 原文件**，缩略图只用于面板展示

**资产管理**

- 底部工具栏「资产管理」打开全屏面板，按 `input` / `output` 两个 Tab 管理 ComfyUI 的真实文件

- 左侧按 全部 / 图片 / 视频 / 音频 分类并显示数量，中间网格分页加载，支持关键字搜索与刷新

- 右侧上方预览原文件并显示大小、修改时间，下方读取文件内嵌的 ComfyUI 工作流 JSON（PNG / WebP / 视频 元数据）

- 批量管理模式下可勾选任意素材，批量删除或打包下载（后端打成一个 zip）

- 画布上删除节点 / 删除素材只移除引用，不会删除 `input` / `output` 里的文件；需要清理磁盘空间时在资产管理面板里勾选删除

![资产管理面板](docs/images/asset-manager.jpg)

**提示词库**

- 手动收藏、持久化保存

- 节点提示词框里输入 `@` 打开资产库、`/` 打开提示词库，点击条目直接插入

**快捷键**

- 画布、节点、鼠标手势、时间线、预览与对比、提示词输入框的全部快捷键集中在右上角「快捷键」页签，可切 Windows / Mac 两套键位显示

- 点键帽即录制，按新键生效，`Esc` 取消、`Backspace` 恢复这一条；改过的条目高亮并带单独复位，顶部还有一键「恢复默认」

- 四条「修饰键 + 拖拽」手势（框选 / 切线 / 拖出素材 / 拖出副本）只改修饰键；框选和删除节点的键位同步给 Vue Flow，改完立刻生效

- 键位跟着账号走：除了浏览器本地缓存，还写进 `canvas_settings.json`，换浏览器打开还是自己那套；右下角可导出 / 导入 JSON

**底部工具栏**

| 图标    | 作用                       |
| ----- | ------------------------ |
| 纸飞机   | 恢复默认缩放，并把当前（或上一次点击的）节点居中 |
| 全览    | 缩放到能看到整块画布               |
| 画布管理  | 多画布的增删改与切换               |
| 资产管理  | 管理 `input` / `output` 文件：预览、查看工作流、批量删除/下载 |
| 工作流配置 | 上传 / 排序 / 配置工作流字段        |
| 机器人   | 唤起 AI 助手对话面板（挂在工具栏右侧，打开时图标点亮） |

**右上角菜单胶囊**

主题切换 / 释放显存 / 连线流光 / 退出画布，和「快捷键 / 提示词 / 资产库 / 日志」排成一行，点「菜单」向下展开。

| 菜单项        | 作用                                                       |
| ---------- | -------------------------------------------------------- |
| 亮色 / 暗色模式 | 切换画布主题                                                   |
| 释放显存       | 后端转发 ComfyUI 的 `POST /free`，卸载已加载模型并清空显存 / 内存缓存，下次运行自动重新加载 |
| 连线流光       | 开关连线上的流动动画                                               |
| 退出画布       | 关闭画布弹窗；独立打开时返回上一页或 ComfyUI 首页                            |

## 安装

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/YangShu2103/ComfyUI-Infinite-Canvas.git ComfyUI-Infinite-Canvas
```

重启 ComfyUI，页面右侧会出现悬浮的 `Infinite-Canvas` 圆形入口，点击即可打开画布。

- 前端构建产物已随仓库提交（`frontend/dist`），**普通用户不需要 Node.js 环境**。

### 可选依赖

| 用途    | 依赖                     | 说明                                   |
| ----- | ---------------------- | ------------------------------------ |
| 图片缩略图 | Pillow                 | ComfyUI 自带，必需                        |
| 视频封面  | `av` 或 `opencv-python` | 二选一即可（`pip install av`）；都没有时视频显示占位图标 |

## 使用

1. 打开入口 → **工作流配置**：上传 ComfyUI 导出的 **API 格式** 工作流 JSON（`Workflow → Export (API)`），并勾选要暴露到画布的字段。

   ![工作流配置](docs/images/workflow-config.jpg)

2. 画布空白处双击新建节点，在参数面板左侧工作流列表选择一条工作流。

3. 在节点面板里填提示词、调参数，点运行，产出会直接出现在节点上。

4. 把节点上的素材拖到下一个节点，即可衔接下一条工作流。

### AI 助手（可选）

1. 点底部工具栏右侧的机器人按钮打开面板，点右上角齿轮打开「模型配置」填 **API Key**（`Base URL` / 模型已预填通义 DashScope + `qwen-plus`，换别家 OpenAI 兼容服务改这两项即可；一个连接下可以加多个模型）。

2. 保存后直接说「画一只橘猫，赛博朋克风格」，助手会挑一条工作流跑，产物显示在对话里。

3. 想把它摆到画布上继续加工，点产物区右上角的「加到画布」，或者直接把产物拖到画布。

4. 想换模型：点对话框下方的模型名，按连接分组选；鼠标停在模型行上还能切思考强度。

5. 想补知识：敲 `/` 勾选技能，或点输入框左下角「+ → 安装技能」上传 `.zip` / `.md` 技能包。勾上的技能这一轮会把正文展开，没勾的模型也会自己按需读取。

## 推荐搭配：[ComfyUI\_image\_picker](https://github.com/YangShu2103/ComfyUI_image_picker)

工作流里需要一次性接收 **多张图（图像列表）** 时，推荐配合 [ComfyUI\_image\_picker](https://github.com/YangShu2103/ComfyUI_image_picker) 节点使用：

![Image Picker 字段配置](docs/images/image-picker.jpg)

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/YangShu2103/ComfyUI_image_picker.git ComfyUI_image_picker
```

- 它提供 `img_1` … `img_9` 共 9 个 `IMAGE` 输出，正好对应画布节点上追加的多张素材（按素材顺序依次送入）

- 带可视化的图库弹窗（`input` / `output` 多选、缩略图、拖拽排序），不用为每张图单独挂一个 `LoadImage`

## 数据存放

插件的持久化数据不在节点目录里，而是放在 ComfyUI 的用户目录下，重装 / 更新节点不会丢：

```
<user_directory>/ComfyUI-Infinite-Canvas/
├── canvas_settings.json   # 画布设置、工作流排序、快捷键、AI 助手配置（含 API Key）
├── prompts.json           # 提示词库
├── workflows/             # API 格式工作流 + <名称>.fields.json
├── canvases/              # 画布
├── agent_sessions/        # AI 助手的历史对话，一个会话一个 JSON
├── skills/                # 安装的技能包（每个技能一个目录，内含 SKILL.md + references/）
├── secret.key             # API Key 加密用的主密钥（0600，别删：删了旧 key 解不开，重新填一次即可）
└── thumbs/                # 缩略图缓存（可随时整目录删除，会自动重建）
```

`<user_directory>` 即 `folder_paths.get_user_directory()` 返回的目录（通常是 `ComfyUI/user`）。

缩略图按「源文件路径哈希 + 修改时间 + 大小」命名，源文件变了会自动生成新缓存；缓存总量超过 10000 个文件或 200MB 时，按最旧优先清理。

## 开发

```bash
cd frontend
npm install
npm run dev     # 本地调试：http://localhost:5173
npm run build   # 构建到 frontend/dist，ComfyUI 直接加载
```

- 本地调试要连别的 ComfyUI（含线上）时，在 `frontend/.env.local` 里写 `COMFYUI_URL=http://host:8188`，dev server 会把它当作 `/infinite_canvas/api`、`/view`、`/ws` 的代理目标；不写就默认 `127.0.0.1:8188`。这个文件在 `.gitignore` 里，不会进仓库

- 改完前端记得 `npm run build`；改 `web/infinite_canvas.js` 或 `__init__.py` 需要**重启 ComfyUI**。

- AI 助手的改动跑一遍单元测试（不需要 ComfyUI / aiohttp，临时目录隔离数据）：

  ```bash
  python3 scripts/test_agent.py
  ```

- 大改后端（拆文件、搬函数）前后用等价性校验，确认路由表 / 函数体 / 常量没被意外改动：

  ```bash
  python3 scripts/verify_backend.py snapshot /tmp/before.json
  # 改完
  python3 scripts/verify_backend.py snapshot /tmp/after.json
  python3 scripts/verify_backend.py compare /tmp/before.json /tmp/after.json
  ```

### 目录结构

```
ComfyUI-Infinite-Canvas/
├── __init__.py            # 扩展入口：注册路由、启动时打印目录
├── core/                  # 后端实现（按域分模块）
│   ├── paths.py           #   目录常量
│   ├── settings.py        #   设置读写
│   ├── secret.py          #   API Key 加密（enc:v1:）与主密钥
│   ├── library.py         #   资产库与提示词库
│   ├── property.py        #   收藏夹
│   ├── workflows.py       #   工作流与字段
│   ├── canvases.py        #   画布
│   ├── media.py           #   素材落盘
│   ├── comfy.py           #   队列与执行
│   ├── timeline.py        #   时间线导出
│   └── agent/             #   AI 助手（后端里体量最大的一块，单独成包）
│       ├── sessions.py    #     会话存储：uid 合并 / revision / 备份
│       ├── prompt.py      #     system 提示词（通用层 + 画布层 + 纠偏）
│       ├── skills.py      #     技能包扫描、安装与按需读取
│       └── tools/         #     画布工具
│           ├── specs.py   #       工具 schema 与名单判定
│           ├── turn.py    #       回合互斥（同画布同时只允许一条对话）
│           ├── fields.py  #       字段取值对齐
│           ├── read.py    #       读类执行：inspect / 看图 / 展示素材
│           └── generate.py#       生成类执行：跑工作流 + 采样进度
├── routes/                # 接口层，handler 按域分文件
│   └── agent/             #   AI 助手接口：sessions / state / snapshot / config / messages / chat / pending / tool_result / skills
├── scripts/               # 开发用校验脚本（不随插件发布）
├── web/infinite_canvas.js # 前端扩展：页面右侧悬浮入口 + iframe 弹窗
├── docs/images/           # README 里的截图
├── frontend/              # Vue 3 + Vue Flow 源码
│   ├── src/App.vue        #   装配层：Vue Flow、provide 画布接口、画布存取
│   ├── src/features/      #   按功能分区，一个功能的组件 / composable / 弹窗放同一目录
│   │   ├── canvas/        #     画布：useGraph + graph/ 子模块 + node/ 节点组件
│   │   ├── agent/         #     AI 助手面板：组件 + composable + 工具渲染
│   │   ├── library/       #     资产库 / 提示词 / 收藏夹 / 日志
│   │   └── workflow/      #     工作流配置与字段预览
│   ├── src/shared/        #   跨功能共用：快捷键、媒体、主题、弹窗状态、工具函数
│   │   └── api/           #     接口请求底座（client）+ 键位 / 队列 / 工作流接口
│   ├── src/ui/            #   通用 UI：浮窗、快捷键面板、Toast、二次确认、滑块
│   └── dist/              #   构建产物（ComfyUI 托管 /infinite_canvas/app）
├── README.md
└── LICENSE
```

### 主要接口

| 方法              | 路径                                             | 说明             |
| --------------- | ---------------------------------------------- | -------------- |
| GET             | `/infinite_canvas/api/settings`                | 读取画布设置         |
| GET/POST        | `/infinite_canvas/api/fab-position`            | 悬浮球位置读写        |
| GET/POST        | `/infinite_canvas/api/keymap`                  | 快捷键键位读写        |
| GET/POST        | `/infinite_canvas/api/agent/config`            | AI 服务配置读写（Key 不回传明文） |
| POST            | `/infinite_canvas/api/agent/models`            | 拉取连接下可用的模型列表 |
| POST            | `/infinite_canvas/api/agent/chat`              | 对话（SSE 流式，可调用画布工具，可指定展开哪几个技能） |
| POST            | `/infinite_canvas/api/agent/stop`              | 停止当前生成（排队中删队列，执行中发中断） |
| GET             | `/infinite_canvas/api/agent/skills`            | 技能列表（已安装） |
| POST            | `/infinite_canvas/api/agent/skills/install`    | 上传技能包并解析（临时目录，不落盘） |
| POST            | `/infinite_canvas/api/agent/skills/commit`     | 确认安装（改名 / 冲突处理） |
| GET/PATCH/DELETE | `/infinite_canvas/api/agent/skills/{id}`      | 详情 / 改名 / 删除 |
| GET             | `/infinite_canvas/api/agent/skills/{id}/file`  | 读取技能目录内的文件 |
| POST            | `/infinite_canvas/api/agent/tool-result`       | 前端回传写类工具的执行结果 |
| GET/POST        | `/infinite_canvas/api/agent/sessions`          | 会话列表 / 新建      |
| GET/PUT/DELETE  | `/infinite_canvas/api/agent/sessions/{id}`     | 读取 / 保存 / 删除会话 |
| GET/POST        | `/infinite_canvas/api/agent/canvas`            | 画布快照上报 / 读取（注入助手提示词） |
| GET/POST        | `/infinite_canvas/api/workflows`               | 工作流列表 / 上传     |
| PUT             | `/infinite_canvas/api/workflows/order`         | 拖动排序           |
| GET/PUT         | `/infinite_canvas/api/workflows/{name}/fields` | 字段配置读写         |
| GET/POST        | `/infinite_canvas/api/canvases`                | 画布列表 / 新建      |
| GET/PUT         | `/infinite_canvas/api/canvases/{id}`           | 读取 / 保存画布      |
| GET             | `/infinite_canvas/api/library/assets`          | 资产列表（分页 + 分类）  |
| GET             | `/infinite_canvas/api/library/thumb`           | 素材缩略图（WebP 缓存） |
| GET/POST        | `/infinite_canvas/api/library/prompts`         | 提示词库（单条改 / 删走 `/{entry_id}`） |
| POST            | `/infinite_canvas/api/execute`                 | 提交工作流执行        |
| GET             | `/infinite_canvas/api/prompts/{id}`            | 查询执行结果         |
| POST            | `/infinite_canvas/api/free`                    | 卸载模型并释放显存 / 内存（转发 ComfyUI 的 `/free`） |
| POST            | `/infinite_canvas/api/timeline/export`         | 时间线导出 MP4（后台渲染，返回任务 id） |
| GET             | `/infinite_canvas/api/timeline/export/{id}`    | 查询导出进度 / 结果 |
| POST            | `/infinite_canvas/api/timeline/export/{id}/cancel` | 取消导出 |

## 常见问题

**找不到入口？**
入口是页面右侧（默认约 58% 高度）的圆形按钮，可拖动到任意位置，位置会记住，悬停有 `Infinite-Canvas` 提示。若没有出现，重启 ComfyUI 并查看浏览器控制台的 `[Infinite-Canvas]` 日志。

**缩略图不更新？**
缓存按源文件 mtime + 大小失效，正常会自行重建；必要时直接删掉 `thumbs/` 目录。

## 许可证

自 **v0.5.2** 起，本项目采用 [PolyForm Noncommercial License 1.0.0](LICENSE)：

- **允许**：个人学习 / 研究 / 娱乐、非商业组织使用、修改与二开、非商业分发（需保留协议与版权声明）
- **禁止**：任何商业用途，包括将本项目或其衍生作品封装进付费产品、付费插件、付费会员、代部署收费，或售卖源码与构建产物
- **商业授权**：商业使用请联系作者 [@YangShu2103](https://github.com/YangShu2103) 获取书面授权

v0.5.1 及更早版本按 MIT 发布，已获得的副本仍适用 MIT，无法追溯撤回。
完整说明见 [NOTICE.md](NOTICE.md)。

© 2026 YangShu2103
