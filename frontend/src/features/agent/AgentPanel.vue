<template>
  <section
    class="agent-panel"
    @click.stop
    @keydown.stop
    @keydown.esc="liveOpen = false"
    @dragover.prevent
    @drop.prevent
  >
    <header class="ap-head">
      <div class="ap-title">
        <SessionMenu />
      </div>
      <div class="ap-head-actions">
        <button
          v-if="messages.length"
          class="ap-icon"
          type="button"
          title="清空消息"
          aria-label="清空消息"
          @click.stop="confirmClear"
        >
          <!-- 橡皮擦而不是垃圾桶：这里只清掉当前对话的消息，对话本身还在列表里，
               用垃圾桶会让人以为要点「删除这条对话」 -->
          <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
            <path
              d="M7 21 2.7 16.7c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21"
              fill="none"
              stroke="currentColor"
              stroke-width="1.7"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
            <path
              d="M22 21H7M5 11l9 9"
              fill="none"
              stroke="currentColor"
              stroke-width="1.7"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </button>
        <button
          class="ap-icon"
          type="button"
          title="模型配置"
          aria-label="模型配置"
          @click="openSettings"
        >
          <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
            <circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="1.8" />
            <path
              d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.7 1.7 0 0 0 .34-1.87 1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09a1.7 1.7 0 0 0 1.55-1 1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.7 1.7 0 0 0 1.87.34h.09a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.55h.09a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.87v.09a1.7 1.7 0 0 0 1.55 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.55 1z"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </button>
        <button class="ap-close" type="button" title="关闭" aria-label="关闭" @click="emit('close')">
          <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
          </svg>
        </button>
      </div>
    </header>

    <div class="ap-main">
      <!-- 正在跑的这一轮：过程行被顶出消息区之后才 affix 到顶部；
           没顶出去时它自己就在眼前，上面不再重复一遍 -->
      <Transition name="ap-affix">
        <div v-if="liveReply && liveAffixed" class="ap-live">
          <div v-if="liveOpen" class="ap-live-mask" @click="liveOpen = false"></div>
          <button class="ap-live-bar" type="button" @click="liveOpen = !liveOpen">
            <span class="ap-live-spin" aria-hidden="true"></span>
            <span class="ap-live-title">{{ liveTitle }}</span>
            <span class="ap-live-more">{{ liveOpen ? "收起" : "过程" }}</span>
          </button>
          <Transition name="ap-live-pop">
            <div v-if="liveOpen" class="ap-live-pop">
              <ProcessItems :items="liveReply.process || []" follow tall />
            </div>
          </Transition>
        </div>
      </Transition>
      <div ref="bodyEl" class="ap-body" @scroll.passive="onBodyScroll" @wheel.passive="onBodyWheel">
        <div v-if="!messages.length" class="ap-empty">
          <p>我可以帮你操作画布：建节点、填参数、跑图、跑视频、改图。</p>
          <p class="ap-empty-hint">
            说「画一只橘猫」直接出图；说「把刚才那张发给我」会贴到对话里；说「建个节点叫 X」才动画布。
          </p>
        </div>
        <!-- 消息卡片：气泡、工具轨迹、写操作确认卡、生成产物都在里面 -->
        <MessageItem
          v-for="(msg, i) in messages"
          :key="i"
          :msg="msg"
          :index="i"
          @scroll="onMessageGrew"
          @retry-images="retryWithImages"
        />
      </div>

      <!-- 右侧轮次圆点：每轮一颗，点一下跳过去；滚动时由它自己算停在哪一轮 -->
      <TurnRail ref="railRef" :body="bodyEl" @jump="onTurnJump" />

      <!-- 滚上去了：在输入框正上方居中给一个「回到底部」 -->
      <Transition name="ap-jump">
        <button
          v-if="!atBottom"
          class="ap-jump"
          :class="{ 'is-above-skills': activeSkills.length }"
          type="button"
          title="回到底部"
          aria-label="回到底部"
          @click="jumpToBottom"
        >
          <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
            <path
              d="M12 4v13M6.5 12.5 12 18l5.5-5.5"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </button>
      </Transition>
    </div>

    <!-- 输入区：附件、技能 chip、模型切换、上下文用量、发送都在里面 -->
    <InputBar
      ref="inputRef"
      @send="send"
      @stop="stopStream"
    />

    <!-- 提问面板：从面板底部升起，盖住输入区。
         盖住输入框是有意的——正在等用户回答时，输入框本来也用不上，
         而它占的那块高度正好让选项排得开。不盖整个页面：
         用户经常要一边看画布一边决定用哪个工作流 / 哪个角色 -->
    <AskUserSheet
      v-if="askReply"
      :op="askReply.askOp"
      @answer="(ans) => onAskAnswer(askReply, ans)"
      @skip="(ans) => onAskAnswer(askReply, ans)"
    />
  </section>

  <PreviewOverlay />
</template>

<script setup>
import { computed, inject, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import {
  currentId,
  imagesDenied,
  messages,
  streaming,
  draft,
  pendingFiles,
  usage,
  rememberUsage,
  abortStream,
  setStreamController,
  clearMessages,
  loadSessions,
  switchSession,
  flushMessages,
  viewUrlOf,
  thumbUrlOf,
  itemsFromResultRefs,
  currentProvider,
  currentModel,
  loadAgentConfig,
  currentThinking,
  loadSkills,
  activeSkills,
  nextUid,
} from "./useAgent.js";
import { toast } from "../../shared/useToast.js";
import { confirm } from "../../shared/confirm.js";
import { openDialog } from "../../shared/dialogState.js";
import { hasOverlay } from "../../shared/overlayLayers.js";
import { parseOps } from "./utils/legacyOps.js";
// 工具执行（改画布 + 回传结果）和产物预览：子组件和这里共用同一套
import AskUserSheet from "./message/AskUserSheet.vue";
import { useAgentTools } from "./useAgentTools.js";
import { chatStream, stopAgent } from "./api.js";
// 断线后补产物：拿生成任务 id 回 ComfyUI 查结果
import { fetchPromptResult } from "../canvas/api.js";
import { processStatus, traceText } from "./utils/agentTools.js";
import { preview, closePreview } from "./useAgentPreview.js";
// 对话列表（含新建对话）：会话切换 / 改名 / 删除都收在子组件里
import SessionMenu from "./SessionMenu.vue";
// 输入区：附件、技能 chip、模型切换、上下文用量、发送
import InputBar from "./InputBar.vue";
// 消息卡片 / 全屏预览浮层 / 右侧轮次圆点
import MessageItem from "./message/MessageItem.vue";
// 过程条目：顶部状态条的浮层和消息里的折叠块共用一份渲染
import ProcessItems from "./message/ProcessItems.vue";
import PreviewOverlay from "./message/PreviewOverlay.vue";
import TurnRail from "./message/TurnRail.vue";
// 弹窗里的表单样式（.an-*）三个弹窗共用；浮层动画、文件卡样式也是多组件共用，都放全局
import "./styles/dialog.css";
import "./styles/transitions.css";
import "./styles/files.css";

const graph = inject("canvasGraph");
// 自动执行的写类工具（后端标了 auto）在流式过程中直接跑，这里拿一份即可
const { answerAsk, answerConfirm, finishToolResult, runToolOp, resolveNodeTitle } = useAgentTools();

const emit = defineEmits(["close"]);

// draft / pendingFiles 来自 useAgent（模块级）：收起面板再打开，没发出去的草稿和
// 待发送附件还在；换会话 / 新建会话时由 clearComposer() 清空
const bodyEl = ref(null);
// 右侧圆点：滚动时把「算当前轮」转给它，跳轮次也要读 bodyEl，所以 body 从这边传进去
const railRef = ref(null);

// ---------------------------------------------------------------- 顶部实时状态
// 只有「当前这条还在生成」的回复才上状态条：它不参与消息滚动，
// 正文 / 产物再长也顶不走，一眼能看到模型在思考还是在调工具
const liveReply = computed(() => {
  const last = messages.value[messages.value.length - 1];
  return last && last.role === "assistant" && last.streaming ? last : null;
});
// 点开的浮层：默认收起；文案和消息里的过程块是同一套说法
const liveOpen = ref(false);
// 过程行被「完全」顶出消息区顶部时才 affix：在此之前它自己就在眼前，
// 顶部再抄一份就是截图里那种两行「正在思考…」
const liveAffixed = ref(false);
const liveTitle = computed(() => (liveReply.value ? processStatus(liveReply.value.process, true) : ""));
// 这一轮结束状态条就没了，浮层跟着收起来，下次生成重新从收起开始
watch(liveReply, (reply) => {
  if (!reply) {
    liveOpen.value = false;
    liveAffixed.value = false;
  }
});

function updateLiveAffix() {
  if (!liveReply.value) {
    liveAffixed.value = false;
    return;
  }
  const root = bodyEl.value;
  if (!root) return;
  const msgEl = root.querySelector(`[data-msg-i="${messages.value.length - 1}"]`);
  const sumEl = msgEl && msgEl.querySelector(".ap-flow-sum");
  const rootTop = root.getBoundingClientRect().top;
  // 过程行是这条消息最上面那块，以它为准；还没产生过程条目时退化成整条消息
  const anchor = sumEl || msgEl;
  liveAffixed.value = !!anchor && anchor.getBoundingClientRect().bottom <= rootTop + 1;
  // 顶部状态条收起来了，展开的过程浮层也一并收起
  if (!liveAffixed.value) liveOpen.value = false;
}

// 正文 / 过程条目在长：高度一变就可能把过程行顶出去，跟着重算
watch(
  () => [
    liveReply.value ? String(liveReply.value.text || "").length : 0,
    liveReply.value ? (liveReply.value.process || []).length : 0,
    messages.value.length,
  ],
  () => nextTick(updateLiveAffix)
);

// 消息卡片里的子块变了高度（点开过程块 / 确认卡跑完）：这不是内容自己在长，
// 而是用户正看着的那一块变高了。只暂停一小下自动贴底，让视图留在点开的位置；
// 以前这里直接 scrollToEnd，在上方回看时点一下面板就被拽回最底部
let followPausedUntil = 0;
function onMessageGrew() {
  followPausedUntil = Date.now() + 400;
  // 展开 / 收起过程条目会改变高度，affix 判定跟着重算
  nextTick(updateLiveAffix);
}

// ---------------------------------------------------------------- 清空消息
// 清空不可撤销，点一下先问一句再执行（统一走全局确认框）
async function confirmClear() {
  const ok = await confirm({
    title: "清空当前对话的消息？",
    text: "对话本身会保留，清空后不能撤销。",
    confirmText: "清空",
    danger: true,
  });
  if (!ok) return;
  clearMessages();
  toast("已清空消息");
}

// 输入区的拖放落点挂在整个面板上（消息区 / 输入区都算），具体逻辑在 InputBar 里
const inputRef = ref(null);



// 顶栏齿轮：打开模型配置（输入区的模型菜单里也有同一个入口）
function openSettings() {
  openDialog("agent-settings");
}

// ---------------------------------------------------------------- 对话（SSE 流式）
// 消息与请求句柄都在 useAgent 的模块级状态里：关面板不丢对话、不断流
let controller = null;

// 视频 / 音频模型吃不下，但得让它知道有这些东西：拼一行说明进请求正文。
// 粘贴的长文本反过来——模型必须看到全文，只报个文件名等于没给。
// 只影响发给模型的 content，气泡里显示的仍然是用户原话
function withFileNote(msg) {
  const files = msg.files || [];
  if (!files.length) return msg.text;
  const notes = [];
  const texts = [];
  for (const f of files) {
    if (f.kind === "text") {
      texts.push(`--- ${f.name} ---\n${f.text || ""}`);
    } else if (f.kind === "image") {
      // 图已经落盘：把文件名告诉模型，工作流直接拿它当输入，不用再去目录里猜
      const dir = f.ref && f.ref.type === "output" ? "output" : "input";
      notes.push(`${f.name}（图片，已在 ${dir} 目录）`);
    } else {
      notes.push(`${f.name}（${f.kind === "video" ? "视频" : "音频"}，已上传到 input 目录）`);
    }
  }
  const parts = [];
  if (msg.text) parts.push(msg.text);
  if (texts.length) parts.push(texts.join("\n\n"));
  if (notes.length) parts.push(`[附件：${notes.join("、")}]`);
  return parts.join("\n\n");
}

// ---------------------------------------------------------------- 过程流
// 思考是分片推来的：连续几片接在同一条里；工具调用之间产生的思考另起一条，
// 界面上才能还原「想一段 → 查一下 → 再想一段」的真实顺序
function appendThought(reply, text) {
  const last = reply.process[reply.process.length - 1];
  if (last && last.kind === "think") {
    last.text += text;
    return;
  }
  reply.process.push({ kind: "think", text });
}

// 工具记录按 id 定位：tool_start 先占一条，tool_call / tool_done 原地更新同一条。
// 没收到 tool_start（老后端直接推 tool_done）时也能补出来
function upsertStep(reply, payload) {
  if (!payload || !payload.id) return null;
  let step = reply.process.find((item) => item.kind === "tool" && item.id === payload.id);
  if (!step) {
    step = {
      kind: "tool",
      id: payload.id,
      name: "",
      args: {},
      state: "running",
      error: "",
      text: "",
      open: false,
    };
    reply.process.push(step);
  }
  if (payload.name) step.name = payload.name;
  if (payload.args) step.args = payload.args;
  return step;
}

// retry 只在用户点「重试带图」时传 true：其余时候发出去的都是「别再带被拒图片」的版本
async function send(retry = false) {
  const text = draft.value.trim();
  // 图片正在落盘 / 视频音频正在上传时先别发：否则附件会被静默丢掉，模型只看到一句话
  if (pendingFiles.value.some((f) => f.pending)) return;
  // 只发「已经就绪」的附件：图片要有 data URL 且落盘结束，视频 / 音频要已经
  // 传进 input 目录，粘贴的文本卡片本身就是正文，不需要上传
  const attachments = pendingFiles.value.filter((f) =>
    f.kind === "image"
      ? !!f.dataUrl && !f.pending
      : f.kind === "text"
        ? !!f.text
        : !!f.ref && !f.error
  );
  if ((!text && !attachments.length) || streaming.value) return;
  // 只在真正发出请求时才带这个标记：被拦在发送前的调用不能清掉「别再带」的记录
  const retryImages = retry === true;
  // 发问前先强制上报一次画布：不等 2 秒防抖，避免后端拿着旧快照回答
  // 「画布是空的」这类和眼前不一致的话
  try {
    await graph.reportCanvasSnapshot?.();
  } catch {
    /* 上报失败不影响提问 */
  }
  const userMsg = { role: "user", text, ts: Date.now(), uid: nextUid() };
  // 图片只留文件引用（已经传进 input 目录），气泡按文件名拼 /view 地址，
  // 消息和会话文件里不再塞 base64。只有上传失败、拿不到引用的图才退回 data URL
  const images = attachments
    .filter((f) => f.kind === "image" && !f.ref)
    .map((f) => f.dataUrl);
  const files = attachments
    // 落盘失败的图只能当视觉输入，别给它编一个不存在的文件名
    .filter((f) => f.kind !== "image" || f.ref)
    .map((f) =>
      f.kind === "text"
        ? { name: f.name, kind: "text", size: f.size, lines: f.lines, text: f.text }
        : { name: (f.ref && f.ref.filename) || f.name, kind: f.kind, ref: f.ref }
    );
  if (images.length) userMsg.images = images;
  if (files.length) userMsg.files = files;
  // 这一轮展开了哪几个技能：跟着消息存，回看时才知道当时带了几份知识
  if (activeSkills.value.length) userMsg.skills = activeSkills.value.slice();
  messages.value.push(userMsg);
  draft.value = "";
  pendingFiles.value = [];
  // 占位的助手消息：流式过程中逐段追加 text
  const reply = reactive({
    role: "assistant",
    text: "",
    error: false,
    streaming: true,
    uid: nextUid(),
    // 回复开始的时间：悬停时显示在「技能 · 模型」脚注后面
    ts: Date.now(),
    // 这次回答用的模型：气泡下方标出来，切换模型后历史里仍能分清是谁答的
    model: currentModel.value,
    // 这一轮展开了哪几个技能：脚注上标出来
    skills: activeSkills.value.slice(),
    // 过程流：思考片段和工具调用按发生顺序排。
    // 流式期间实时追加 / 原地更新，回复结束后整块收成一行摘要
    process: [],
    // 待确认的写类工具：[{commandId, name, args, state, result}]
    // 正在跑的工作流（generate 工具）：{name, args}
    generating: null,
    // 点了「中断」正在等后端响应：按钮变「中断中…」，防重复点
    stopping: false,
    // 生成产物：[{workflow, items: [{url, thumbUrl, name, kind}], texts: [], refs: []}]
    results: [],
  });
  messages.value.push(reply);
  nextTick(scrollToEnd);

  controller = new AbortController();
  setStreamController(controller);
  streaming.value = true;
  // 用户点了「停止」：这一轮的生成是主动掐掉的，别再去 ComfyUI 补产物
  let userStopped = false;
  try {
    const res = await chatStream(
      {
        // 画布 id：后端按画布取快照、按画布隔离挂起的工具
        canvas: graph.canvasIdOf?.() || "",
        // 会话 id：后端按它会话记住「哪张图被审核拒过」，换会话互不影响
        session: currentId.value,
        // 会话里被审核拒过的图（uid#序号）：进程重启后内存记录会丢，
        // 存在会话里这份不会丢，两边取并集。这个是 ref，取值必须写 .value
        images_denied: imagesDenied.value.slice(),
        // 用户点了「重试带图」：让后端清掉「别再带」的记录
        retry_images: retryImages,
        // 注意：图片是按 uid 上传的，刷新后老消息的图片文件名不变，
        // 所以「哪张图被拒」用 uid + 序号定位就够了
        // 对话框下方选的连接 / 模型：会话绑定，切换后立刻对后续消息生效
        provider: currentProvider.value,
        model: currentModel.value,
        // 思考强度：连接里自定义的可选值之一（default = 不发参数）
        thinking: currentThinking.value,
        // 本轮展开的技能：正文一起塞进 system，工具集恒为全量
        skills: activeSkills.value.slice(),
        messages: messages.value
          .filter((m) => !m.error && (m.text || (m.images && m.images.length) || (m.files && m.files.length)))
          .map((m) => ({ role: m.role, content: withFileNote(m), images: m.images, uid: m.uid })),
      },
      controller.signal
    );
    if (!res.ok || !res.body) {
      let errText = `请求失败（${res.status}）`;
      try {
        const data = await res.json();
        if (data.error) errText = data.error;
      } catch {
        /* 非 JSON 错误体 */
      }
      throw new Error(errText);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let sep;
      while ((sep = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, sep);
        buffer = buffer.slice(sep + 2);
        for (const line of frame.split("\n")) {
          if (!line.startsWith("data:")) continue;
          const payload = line.slice(5).trim();
          if (!payload) continue;
          let obj;
          try {
            obj = JSON.parse(payload);
          } catch {
            continue;
          }
          if (obj.error) throw new Error(obj.error);
          // 上下文用量：只用上游实测值（后端每轮结束后推一次），估算不显示。
          // 流式期间界面保持上一轮的数，不会先跳一个估的数字再改
          if (obj.usage && obj.usage.real) {
            usage.value = obj.usage;
            rememberUsage(obj.usage);
          }
          if (obj.reasoning) {
            appendThought(reply, obj.reasoning);
            followStream();
          }
          if (obj.delta) {
            reply.text += obj.delta;
            followStream();
          }
          // 生成进度：队列位置 / 采样百分比（后端从 ComfyUI 的 /ws 转出来）。
          // 只更新占位卡，不写进正文；生成要几分钟，没有百分比用户会以为卡死
          if (obj.progress) {
            const {
              id: progressId,
              promptId,
              detail: progressDetail,
              ...info
            } = obj.progress;
            // 任务 id 一提交就能拿到（排队阶段就有）：记进过程条目并立刻存盘。
            // 这一轮如果因为刷新 / 断网收不到 tool_done，下次打开会话靠它把产物捞回来
            if (progressId) {
              const step = reply.process.find(
                (item) => item.kind === "tool" && item.id === progressId
              );
              if (step) {
                let dirty = false;
                if (promptId && step.promptId !== promptId) {
                  step.promptId = promptId;
                  dirty = true;
                }
                // 参数明细跟第一帧一起下来（后端只发一次）：断线补回产物时
                // 靠它把「明细」按钮补出来，否则只剩一张图、参数全丢
                if (progressDetail && !step.detail) {
                  step.detail = progressDetail;
                  dirty = true;
                }
                if (dirty) flushMessages();
              }
            }
            if (!reply.generating) {
              reply.generating = { name: "generate", args: {} };
            }
            const next = { ...reply.generating, ...info };
            // 进度帧是增量合并的：离开排队 / 采样阶段后把上一个阶段的字段清掉，
            // 否则界面上会一直挂着「第 N 位」或停在旧的百分比
            if (info.status && info.status !== "queued") next.position = undefined;
            if (info.status && info.status !== "sampling") {
              next.pct = null;
              next.value = undefined;
              next.max = undefined;
            }
            reply.generating = next;
            followStream();
          }
          // 工具开始：过程流里立刻出现「正在查看信息 · 工作流 / 素材库」，
          // 读类工具是并发跑的，所以同屏可能同时挂着好几条
          if (obj.tool_start) {
            const step = upsertStep(reply, obj.tool_start);
            if (step) step.state = "running";
            // 生成类工具开跑：再挂个「正在跑工作流」的占位。
            // 生成要几十秒到几分钟，没有占位用户会以为对话卡死了
            if (obj.tool_start.name === "generate") {
              reply.generating = {
                name: obj.tool_start.name,
                args: obj.tool_start.args || {},
              };
            }
            followStream();
          }
          // 工具结束（读类 / 生成 / 写类统一在这里收尾）：原地改成完成态，
          // 点开能看到这次实际拿到了什么
          if (obj.tool_done) {
            const done = obj.tool_done;
            const step = upsertStep(reply, done);
            if (step) {
              step.state =
                done.ok === false ? (done.cancelled ? "skipped" : "failed") : "done";
              step.error = done.error || "";
              step.text = done.ok === false ? "" : traceText(done.name, done.detail);
              // 任务 id 落进过程条目：随消息一起存盘，刷新后靠它把产物补回来。
              // 主动中断的不记——那个任务已经被掐掉了，没有产物可补
              step.promptId = done.cancelled ? "" : done.promptId || "";
            }
            followStream();
          }
          // 写类工具：挂出确认卡，等用户执行后回传结果。
          // 过程流里同一条先标成「等待确认」，用户点头后再转「进行中」
          if (obj.tool_call) {
            const step = upsertStep(reply, obj.tool_call);
            if (step) step.state = obj.tool_call.auto ? "running" : "waiting";
            handleToolCall(reply, obj.tool_call);
          }
          // 生成 / 取素材的结果：图片、视频、文本直接铺在对话里
          if (obj.result) {
            reply.generating = null;
            reply.results = reply.results || [];
            const res = makeResult(obj.result);
            // 断线补产物可能已经先把同一份推回来了（面板重开那一下），别再推一遍
            if (!reply.results.some((item) => sameResult(item, res))) {
              reply.results.push(res);
            }
            followStream();
          }
          // 服务端提示：比如图片被内容审核拦下、这一轮改为不带图继续。
          // 不标红——对话还能正常进行，只是把发生了什么说清楚
          if (obj.notice) {
            reply.notices = reply.notices || [];
            reply.notices.push(obj.notice);
            followStream();
          }
          // 有图被内容审核拦下：记住是哪几张（uid#序号），不要每轮都去撞审核
          if (Array.isArray(obj.imagesDenied) && obj.imagesDenied.length) {
            reply.deniedSlots = [...(reply.deniedSlots || []), ...obj.imagesDenied];
          }
          // 会话里之前被拦下的图这次没带（后端摘掉了）：挂出「重试带图」
          if (obj.imagesSkipped) {
            reply.imagesSkipped = true;
            followStream();
          }
          // 生成失败（工作流报错、超时、没有产物）/ 找不到素材 / 用户中断
          if (obj.tool_fail) {
            reply.generating = null;
            reply.stopping = false;
            if (obj.tool_fail.cancelled) {
              // 主动中断不是错误：不标红，只留一句说明
              reply.text = reply.text || "（已中断生成）";
            } else {
              reply.error = true;
              const prefix = obj.tool_fail.name === "generate" ? "生成失败：" : "";
              reply.text = reply.text || `${prefix}${obj.tool_fail.error}`;
            }
            followStream();
          }
        }
      }
    }
  } catch (err) {
    if (err.name === "AbortError") {
      userStopped = true;
      reply.text = reply.text || "（已停止）";
    } else {
      reply.error = true;
      // 浏览器自己抛的 fetch 失败（network error / Failed to fetch / Load failed）
      // 对用户没有信息量：断了就是断了，而且补产物成功后这行会一直留在消息里，
      // 看着像还在出错。所以断线只说断线，带服务端文案的错误才保留原文（那才是线索）。
      // 后面这句固定文案必须能被认出来——刷新之后没有任何内存状态可依赖，
      // 补产物成功时只能靠它把正文换成「已取回」
      const raw = String(err?.message || "").trim();
      const offline = !raw || /network error|failed to fetch|load failed/i.test(raw);
      reply.text = reply.text ? reply.text + DROP_TAIL : offline ? DROP_TAIL : `${raw}${DROP_TAIL}`;
    }
  } finally {
    // 流断了（用户停止 / 网络断开）：还挂着的条目收成「已跳过」，
    // 否则过程流里会一直有一行在转圈
    for (const item of reply.process) {
      if (item.kind === "tool" && (item.state === "running" || item.state === "waiting")) {
        item.state = "skipped";
      }
    }
    reply.streaming = false;
    streaming.value = false;
    controller = null;
    setStreamController(null);
    // 流式结束后解析操作指令块
    parseOps(reply);
    // 这一轮有图被拦下：把后端报的那几张记进会话（随会话落盘），
    // 后端进程重启后重新加载会话，仍然知道哪些图要摘掉
    if (reply.deniedSlots && reply.deniedSlots.length) rememberDeniedImages(reply.deniedSlots);
    // 回复落盘（含图片消息），会话列表同步更新
    flushMessages();
    // 网络断了（不是用户主动停）：生成任务在 ComfyUI 那边还在跑，
    // 拿过程条目里记的任务 id 接着问，跑完把产物补回这条消息
    if (!userStopped) recoverLostResults();
  }
}

// 后端报上来的「被拒图片」（uid#序号）追加进会话级记录，随会话落盘。
// 具体是哪一张由后端按上游报的序号判定，前端只管存——
// 错记一两张的代价是「重试带图」才恢复；漏记的代价是整条对话继续发不出去。
function rememberDeniedImages(slots) {
  const merged = new Set(imagesDenied.value);
  for (const slot of slots) if (slot) merged.add(String(slot));
  imagesDenied.value = [...merged];
}

// 结果区的「重试带图」：清掉记录后把上一条提问重发一次（不新增用户气泡）
function retryWithImages() {
  if (streaming.value) return;
  imagesDenied.value = [];
  flushMessages();
  send(true);
}

function handleToolCall(reply, tc) {
  // auto 是后端标出来的低风险操作（建节点 / 连线 / 填提示词参数 / 挂素材）：
  // 等价于一次手动点击，而且都进了撤销栈，直接执行不再等用户点确认
  const op = {
    commandId: tc.command_id,
    name: tc.name,
    args: tc.args || {},
    state: "pending", // pending | running | done | dismissed
    result: null,
    auto: !!tc.auto,
  };
  // 删除是不可撤销的：包成一次提问，用户点「删除」才真删。
  // 用提问面板而不是确认卡，是因为它能顺手把「真正会删哪个节点」写进选项里
  //（模型给的名字可能只是前缀 / 带了说明）
  if (tc.name === "delete_node") {
    // 删节点不再在 handleToolCall 里拼弹窗：真正的解析和统计在
    // delete_node 的执行分支里（collectDeleteTargets），这里只负责
    // 先跑一遍拿到 pendingDelete，再转成提问面板
    runToolOp(op).then((result) => {
      const pend = result && result.pendingDelete;
      if (!pend) {
        // 解析失败（找不到 / 同名多个）：runToolOp 已经回传了错误，不用再弹
        followStream();
        return;
      }
      const many = pend.titles.length > 1;
      reply.askOp = {
        ...op,
        state: "waiting",
        askKind: "delete",
        deleteIds: pend.ids,
        deleteTarget: pend.titles.join("、"),
        ask: {
          title: "删除确认",
          question: many
            ? `删除这 ${pend.titles.length} 个节点吗？`
            : `删除节点「${pend.titles[0]}」吗？`,
          titles: pend.titles,
          media: pend.media,
          links: pend.links,
          duplicated: pend.duplicated || [],
          // 不提供「取消」选项：底部的「跳过」已经是取消。
          // 两个都不做的按钮并排出现，用户会犹豫到底有什么区别
          options: [
            { label: "删除", value: "yes", description: "可以 Ctrl+Z 撤销，产物仍在素材库里" },
          ],
          multiple: false,
          allow_custom: false,
        },
      };
      followStream();
    });
    return;
  }
  // 长期指令：包成一次提问。以前是确认卡，但「记 / 不记」本质就是个选择题，
  // 放提问面板上和其他选择统一
  if (tc.name === "remember_instruction") {
    const rule = String(tc.args?.instruction || "").trim();
    reply.askOp = {
      ...op,
      state: "waiting",
      askKind: "remember",
      ask: {
        title: "长期规则",
        question: "要记住这条长期规则吗？（之后每次对话都会生效）",
        options: [
          { label: rule || "（这条规则是空的）", value: "yes", description: "之后每次对话都遵守" },
          { label: "不用", value: "no", description: "这次不用，之后不再追问" },
        ],
        multiple: false,
        allow_custom: false,
      },
    };
    followStream();
    return;
  }
  // 提问：不走执行链，直接从底部升起一张问题面板。
  // 单独一条路的原因是它不改画布——答案本身就是工具结果
  if (tc.name === "ask_user") {
    // ask_user 的 args 本身就是弹窗数据，直接搬进 ask
    reply.askOp = { ...op, ask: op.args, state: "waiting" };
    followStream();
    return;
  }
  // 自动执行的操作直接跑，不进任何卡片 —— 上方的过程流（trace）里已经有记录，
  // 再挂一张卡就是同一件事显示两遍，而且卡片会插在正文中间把文字顶开
  if (op.auto) {
    runToolOp(op).then((result) => {
      // canvas_ops 想删「调用之前就存在」的节点：它有权限建和改，但删用户的东西要点头。
      // runToolOp 这时没有回传结果（挂起等确认），这里补一张删除面板
      const pend = result && Array.isArray(result.pendingDeletes) ? result.pendingDeletes : [];
      if (pend.length) {
        reply.askOp = {
          ...op,
          state: "waiting",
          askKind: "delete",
          deleteTarget: pend.map((p) => p.title).join("、"),
          pendingIds: pend.map((p) => p.id),
          ask: {
            title: "删除确认",
            question: `删除这 ${pend.length} 个节点吗？——它们在你这次操作之前就存在`,
            titles: pend.map((p) => p.title),
            media: pend.filter((p) => (graph.findNode?.(p.id)?.data?.media || []).length > 0).length,
            links: pend.filter((p) =>
              (graph.edges?.value || []).some((e) => e.source === p.id || e.target === p.id)
            ).length,
            options: [
              { label: "删除", value: "yes", description: "可以 Ctrl+Z 撤销，产物仍在素材库里" },
            ],
            multiple: false,
            allow_custom: false,
          },
        };
      }
      followStream();
    });
    return;
  }
  // 剩下的（删节点 / 记长期规则）都在上面转成了提问，走到这里说明是未知的
  // 非自动工具：直接执行，别让用户卡在一个没按钮的卡片上
  runToolOp(op).then(() => followStream());
}

// 用户在提问面板上做了选择：把答案回传后端，唤醒挂起的工具循环。
// 面板随后收起——它只在等答案的时候存在
// 正在等答案的那条消息（正常情况下同时只有一个）。
// 从后往前找：新的一轮进来后，旧的那条已经答过了
const askReply = computed(() => {
  for (let i = messages.value.length - 1; i >= 0; i -= 1) {
    const m = messages.value[i];
    if (m && m.askOp) return m;
  }
  return null;
});

function onAskAnswer(reply, answer) {
  const op = reply.askOp;
  reply.askOp = null;
  if (!op) return;
  // 删除的确认：点了「删除」才真的走执行链；点「取消」按跳过处理
  if (op.askKind === "delete") {
    const yes = !answer?.skipped && (answer?.picked || []).includes("yes");
    // 批量删除（delete_node 的 nodeTitles / canvas_ops 的 remove_node）：
    // op.args 里可能是 canvas_ops 的 ops，再跑一遍会重建节点，所以只删点过头的那些
    const ids = op.deleteIds || op.pendingIds;
    if (Array.isArray(ids)) {
      if (yes) {
        for (const id of ids) graph.deleteNode?.(id);
      }
      const names = op.deleteTarget || "";
      const count = ids.length;
      finishToolResult(op, {
        ok: true,
        message: yes
          ? `已删除 ${count} 个节点：${names}`
          : `用户选择保留 ${count} 个节点：${names}，没有删除`,
      }).then(() => followStream());
      return;
    }
    if (!yes) {
      // 复用 markToolResult 那条路：告诉后端用户不删，让循环继续
      answerAsk(op, { picked: [], custom: "用户选择不删除", skipped: false })
        .then(() => followStream());
      return;
    }
    // 只调 answerConfirm：它内部跑工具、并把**执行结果**回传。
    // 之前这里又叠了一次 answerAsk，等于回传两遍，模型收到「用户选了 yes」
    // 覆盖掉「已删除」，于是又删一遍（同一节点弹两次确认就是这个）
    answerConfirm(op).then(() => followStream());
    return;
  }
  // 长期指令：点「记住」才真的写进去；点「不用」按忽略处理，
  // 后端会记住「用户拒绝过」，之后不再追问同一件事
  if (op.askKind === "remember") {
    const yes = !answer?.skipped && (answer?.picked || []).includes("yes");
    if (!yes) {
      // 带 dismissed 回传：后端据此记进「用户拒绝过」，之后同一件事不再追问。
      // 以前这里发的是 custom: "用户选择不记住"，后端只当成普通回答——
      // 拒绝没被记住，模型还因为读到「用户回答」而说「记住了」
      answerAsk(op, { picked: [], custom: "", skipped: false, dismissed: true })
        .then(() => followStream());
      return;
    }
    answerConfirm(op).then(() => followStream());
    return;
  }
  answerAsk(op, answer).then(() => followStream());
}

// ---------------------------------------------------------------- 生成产物
// 地址拼法（viewUrlOf / thumbUrlOf）和落盘还原（resultsFromRefs）在 useAgent.js，
// 这里只负责把后端推来的一次结果整理成消息上的产物记录
//
// 后端推来的结果 -> 消息上的一条产物记录。
// version 用收到结果的时间戳：同名文件重新生成时绕开浏览器缓存里的旧图 / 旧视频
function makeResult(payload) {
  const version = String(Date.now());
  const refs = (payload.images || []).filter((item) => item && item.filename);
  return {
    // label 是产物区的标题：生成用工作流名，取素材用「素材」
    label: payload.title || payload.workflow || "",
    workflow: payload.workflow || "",
    // refs 只留引用，落盘用（url / thumbUrl 是运行时字段，刷新后按 refs 重建）
    refs: refs.map((item) => ({
      name: item.name || item.filename,
      filename: item.filename,
      subfolder: item.subfolder || "",
      type: item.type || "output",
      kind: item.kind || "image",
    })),
    // items 只放能渲染成图片 / 视频 / 音频的产物：纯文本文件（SaveText 落盘的 .txt）
    // 进 items 会在正文上方多出一个只写文件名的方块，和标题行重复一遍。
    // 过滤规则放在 useAgent 里，恢复旧消息时走的是同一个函数
    items: itemsFromResultRefs(refs).map((item) => ({
      ...item,
      url: viewUrlOf(item, version),
      thumbUrl: thumbUrlOf(item, version),
    })),
    texts: (payload.texts || []).filter((text) => typeof text === "string"),
    // 实际提交的参数明细：落盘后点「明细」就能核对提示词 / 种子 / 比例
    detail: payload.detail || null,
  };
}

/** 两张产物卡是不是同一份东西。
 *
 * 面板在生成中途收起再打开时，新挂上的补产物轮询和还在跑的实时流会各自拿到
 * 同一批文件（ComfyUI 的文件名不会重复，引用完全相同就是同一份），不去重
 * 对话里就会出两张一模一样的卡。工作流真的输出多个文件时，它们是同一组里
 * 的多个引用，不会被这里误判。
 */
function sameResult(a, b) {
  const key = (res) =>
    (res.refs || [])
      .map((ref) => `${ref.type || ""}/${ref.subfolder || ""}/${ref.filename || ""}`)
      .sort()
      .join("|") + `#${(res.texts || []).join("\u0000")}`;
  return key(a) === key(b);
}

// ---------------------------------------------------------------- 断线后补产物
// 生成任务的 id 在排队阶段就拿到了（后端 progress 帧里带回来），随消息落盘。
// 刷新 / 断网时这一轮收不到 tool_done，前端只能把过程条目收成「已跳过」——
// 但 ComfyUI 那边还在跑，跑完文件也照样落在 output 目录里。打开会话时拿这个 id
// 回 /prompts/{id} 问一次，跑完了就把产物补回这条消息。
const RECOVER_INTERVAL = 5000;
// 认账 35 分钟：后端自己最多等 30 分钟（慢机器跑视频真的能跑这么久），
// 比它再长一点，别在后端还在等的时候前端先放弃了。
// 再久多半是 ComfyUI 重启过、/history 里已经没有这条记录，一直问没有意义
const RECOVER_DEADLINE = 35 * 60 * 1000;
// 正在补的 promptId：面板收起再打开会重新扫一遍，靠它避免同一个任务起两个轮询
const recovering = new Set();
// 面板卸载（收起）后停掉轮询：消息状态在模块级，但继续轮询只会白跑请求
let panelAlive = true;
// 断线时追加在正文末尾的说明（固定文案，见 send 的 catch）。
// 补产物成功后把它换成「已取回」，红色错误态一并收掉
const DROP_TAIL = "（连接中断，正在尝试取回生成结果）";
const DROP_TAIL_OK = "（连接中断，生成结果已取回）";

/** 找所有「有任务 id 但没收到结果」的过程条目，挂上补产物轮询 */
function recoverLostResults() {
  // 面板已卸载（收起）时不起轮询：tick 进来就会退出，只会把过程条目改成
  // 「进行中」然后一直挂在那儿。重新打开面板时会再扫一遍
  if (!panelAlive) return;
  // 这一轮还在流式生成：产物由实时流推回来，补产物再推一份就成了两张一样的卡。
  // 真的断线时 streaming 已经落回 false，这里不会挡住该补的那一轮
  const live = streaming.value ? messages.value[messages.value.length - 1] : null;
  for (const msg of messages.value) {
    if (msg === live) continue;
    if (msg.role !== "assistant" || !Array.isArray(msg.process)) continue;
    for (const step of msg.process) {
      if (step.kind !== "tool" || !step.promptId) continue;
      // done 的说明结果已经拿到了；failed 是工作流自己报的错，重查也是同样的错。
      // 只有「还在跑」和「断线被收成已跳过」这两种才有补的价值
      if (step.state !== "running" && step.state !== "skipped") continue;
      if (recovering.has(step.promptId)) continue;
      recoverPrompt(msg, step);
    }
  }
}

function recoverPrompt(msg, step) {
  const id = step.promptId;
  const deadline = Date.now() + RECOVER_DEADLINE;
  recovering.add(id);
  // 先回到「进行中」：这一轮其实还在 ComfyUI 队列里跑，
  // 挂着「已跳过 / network error」会让用户以为彻底没救了
  step.state = "running";
  step.error = "";

  const tick = async () => {
    if (!panelAlive || !recovering.has(id)) return;
    let data = null;
    try {
      data = await fetchPromptResult(id);
    } catch {
      // 后端暂时连不上（重启中 / 网络抖动）：当「还没结束」，下个周期再问
      data = null;
    }
    if (data && data.status === "done") {
      recovering.delete(id);
      const res = makeResult({
        workflow: step.args?.workflow || "",
        images: data.images || [],
        texts: data.texts || [],
        // 明细在提交那一帧就落盘了（后端跟着第一次进度一起发）：
        // 补回来的产物照样能点开核对提示词 / 种子，而不是只剩一张图
        detail: step.detail || null,
      });
      // 一个产物都没有（工作流只往目录里写了文件）：别往对话里塞一张空卡
      if (res.items.length || res.texts.length) {
        msg.results = msg.results || [];
        // 实时流可能刚把同一份推回来了（收面板又打开的那一下），只留一张卡
        if (!msg.results.some((item) => sameResult(item, res))) {
          msg.results.push(res);
        }
      }
      step.state = "done";
      step.text = `${res.label || "工作流"} · ${res.items.length} 个产物 · 断线后取回`;
      // 正文那句「正在尝试取回」换掉，红色错误态收掉：东西已经拿回来了
      if (msg.text && msg.text.includes(DROP_TAIL)) {
        msg.text = msg.text.split(DROP_TAIL).join(DROP_TAIL_OK);
        msg.error = false;
      }
      // 立刻存盘：产物已经从「丢失」变成「在消息里」了，别等下一次发消息才落
      flushMessages();
      followStream();
      return;
    }
    if (data && data.status === "error") {
      recovering.delete(id);
      step.state = "failed";
      step.error = data.error || "生成失败";
      flushMessages();
      return;
    }
    if (Date.now() > deadline) {
      recovering.delete(id);
      step.state = "skipped";
      step.error = "断线后没能取回产物（ComfyUI 可能已重启，任务记录没了）";
      flushMessages();
      return;
    }
    setTimeout(tick, RECOVER_INTERVAL);
  };
  tick();
}

function stopStream() {
  // 先让后端把正在跑的工作流中断掉，再断 SSE：
  // 只断流的话 ComfyUI 里那个任务会继续跑到结束，白烧显卡
  stopAgent({ canvas: graph.canvasIdOf?.() || "" }).catch(() => {
    /* 后端没连上也要断流 */
  });
  // 流断了就收不到 tool_fail，「正在跑」得自己收掉，否则会一直挂在那儿
  const last = messages.value[messages.value.length - 1];
  if (last && last.role === "assistant") last.generating = null;
  // 必须用模块级的句柄：面板收起会卸载组件，再打开时本地的 controller 已经是 null，
  // 只有 useAgent 里那份还指着真正在跑的请求
  abortStream();
}

// 「回到底部」按钮：离开底部才出现。阈值比轮次高亮的 12px 松一点，
// 免得滚到离底还有十几像素时按钮还在闪
const atBottom = ref(true);
// 上一次滚动事件里的位置：用来区分「用户往上翻」和「内容变高把底部顶下去」。
// 流式文本是每帧长高的，滚动事件又是异步派发的：拿当前几何算「离底还有多少」，
// 会把刚被内容撑开的一瞬间误判成用户离开了底部，之后再加载图片就不跟了
let lastScrollTop = 0;

function isNearBottom(body) {
  return body.scrollTop + body.clientHeight >= body.scrollHeight - 24;
}

function updateAtBottom() {
  const body = bodyEl.value;
  if (!body) return;
  atBottom.value = isNearBottom(body);
  lastScrollTop = body.scrollTop;
}

function jumpToBottom() {
  const body = bodyEl.value;
  if (!body) return;
  body.scrollTo({ top: body.scrollHeight, behavior: "smooth" });
}

function scrollToEnd() {
  const el = bodyEl.value;
  if (!el) return;
  el.scrollTop = el.scrollHeight;
  // 贴到底了，「回到底部」按钮该收起来；内容还没排好时这里读到的是旧高度，
  // 后面那次真实的滚动事件会再纠正一次
  updateAtBottom();
}

// 流式内容继续追加（思考 / 正文 / 工具状态 / 产物）：只有用户还停在底部才跟随。
// 他已经往上翻、或点了轮次圆点回看上文时就不再抢滚动条——两边各滚各的会打架
function followStream() {
  if (!atBottom.value) return;
  // 等 DOM 更新的这一小会儿用户也可能刚好往上滚，落地前再确认一次
  nextTick(() => {
    if (!atBottom.value) return;
    scrollToEnd();
  });
}

// 往上滚（滚轮 / 触控板双指）立刻松开跟随：只等 scroll 事件会慢半拍，
// 这期间到达的 delta 会先把人拽回底部
function onBodyWheel(event) {
  if (event.deltaY >= 0) return;
  const body = bodyEl.value;
  if (!body) return;
  // 根本没有可滚动内容时（对话没超过一屏），往上拨也不会产生 scroll 事件，
  // 这里一旦置为「离开底部」就再没人能纠正回来，按钮会一直挂着
  if (body.scrollHeight <= body.clientHeight + 1) return;
  // 滚轮落在消息里的可滚动区域上时（操作卡片、展开的返回内容、代码块），
  // wheel 会冒泡到这里，但对话窗口本身没动，不能据此认定「用户在看上文」。
  // 不排掉的话在卡片里往上滚一下就会冒出「回到底部」，而且再也收不回去——
  // 内部元素滚动不会让 body 派发 scroll 事件，updateAtBottom 没有机会纠正
  for (let node = event.target; node && node !== body; node = node.parentElement) {
    // 横向能滚的元素（代码块、素材缩略图行）同样吞掉滚轮，但对话窗口不会动
    if (node.scrollHeight > node.clientHeight + 1 || node.scrollWidth > node.clientWidth + 1) return;
  }
  atBottom.value = false;
}

// 点右侧圆点跳去看上文：先松开跟随，否则 smooth 滚动途中到达的 delta 会把人拽回底部
function onTurnJump() {
  atBottom.value = false;
}

// 消息里的图片 / 视频是异步解码的：滚到底的那一刻它们还没有真实高度，
// 加载完会把最后一屏重新顶出可视区。所以常驻盯着每条消息的高度：
// 只要用户还停在底部就把滚动位置重新拉到底；用户自己往上翻（atBottom 为假）就不再跟。
let bodyObserver = null;

function observeMessageHeights() {
  const body = bodyEl.value;
  if (!body || typeof ResizeObserver === "undefined") return;
  if (!bodyObserver) {
    bodyObserver = new ResizeObserver(() => {
      // 用户刚点开 / 收起过面板：这次高度变化是他自己弄的，别抢滚动位置
      if (Date.now() < followPausedUntil) return;
      if (!atBottom.value) return;
      const el = bodyEl.value;
      if (el) el.scrollTop = el.scrollHeight;
    });
  }
  // 消息增删后重新挂一遍：v-for 按 index 复用节点，旧的观察对象要清掉
  bodyObserver.disconnect();
  for (const el of body.children) bodyObserver.observe(el);
}

// 新增消息 / 切换会话后节点数变了，补挂观察
watch(
  () => messages.value.length,
  () => nextTick(observeMessageHeights)
);

// 消息区滚动：贴底按钮这边算，右侧圆点的高亮归 TurnRail（滚动按帧节流都在那边）
function onBodyScroll() {
  const body = bodyEl.value;
  if (body) {
    const top = body.scrollTop;
    if (isNearBottom(body)) {
      atBottom.value = true;
    } else if (top < lastScrollTop - 2) {
      // 只有位置真的往后退了才算用户上翻；内容变高导致的离底变远不算
      atBottom.value = false;
    }
    lastScrollTop = top;
  }
  railRef.value?.handleScroll();
  // 滚动位置变了：过程行可能刚被顶出去或被拉回来
  updateLiveAffix();
}

onMounted(() => {
  window.addEventListener("keydown", onEsc, true);
  // 先拉模型配置和技能列表再拉会话：switchSession 恢复会话绑定的模型 / 技能时
  // 需要知道有哪些连接、哪些技能
  loadAgentConfig().then(() => loadSkills()).then(() => loadSessions()).then(async () => {
    // 内存里已经有对话就别再回拉：面板收起是卸载组件，重开时如果无脑 switchSession，
    // 它会 abort 掉进行中的请求、再用服务端历史盖掉内存里的实时消息（服务端这时还没存
    // 这一轮）。只有「刷新后第一次打开」（messages 为空）才需要从服务端恢复
    if (messages.value.length) {
      nextTick(() => {
        scrollToEnd();
        observeMessageHeights();
      });
      // 收起面板会卸载组件，补产物的轮询也跟着停了：重开时接着补
      recoverLostResults();
      return;
    }
    // 刷新后接着上次会话：loadSessions 已经把 currentId 填好了，这里必须强制拉一次消息，
    // 否则 switchSession 会认为「就是当前会话」直接返回，面板永远是空的
    // 必须等历史消息真正拉回来再滚，否则 nextTick 时列表还是空的，滚了个寂寞
    if (currentId.value) await switchSession(currentId.value, true);
    // 刷新前那一轮如果还在排队 / 运行，消息里只留下「已跳过」和任务 id：
    // 拿 id 回后端问一次，跑完了把产物补回这条消息
    recoverLostResults();
    nextTick(() => {
      scrollToEnd();
      // 滚完之后还要等图片 / 视频加载出真实高度，交给常驻观察器继续贴底
      observeMessageHeights();
    });
  });
});

// 切到别的会话：那条会话里可能也有断线掉的生成任务
watch(currentId, () => {
  nextTick(recoverLostResults);
});

onBeforeUnmount(() => {
  panelAlive = false;
  window.removeEventListener("keydown", onEsc, true);
  bodyObserver?.disconnect();
  bodyObserver = null;
});

function onEsc(event) {
  if (event.key !== "Escape") return;
  // 上层有浮窗（画布管理 / 工作流配置 / 技能详情等）时，Esc 归那一层，
  // 面板不响应，不然一次按键会把弹窗和下面的对话面板一起关掉
  if (hasOverlay()) return;
  // 预览开着时 Esc 只关预览，别顺手把整个面板也关了
  if (preview.value) {
    event.stopPropagation();
    closePreview();
    return;
  }
  // 浮层同理：先收浮层，再按一次才关面板。输入区的浮层（模型 / 用量 / 加号 / 技能）
  // 都归 InputBar，这边问一句「收到什么了吗」，收到就不再往下走
  if (inputRef.value?.closePopovers()) {
    event.stopPropagation();
    return;
  }
  emit("close");
}
</script>

<style scoped>
.agent-panel {
  position: absolute;
  /* 贴左侧通栏：面板从左边出来，右边留给「快捷键 / 提示词 / 资产库 / 日志」，
     两边不再抢位置 */
  left: 12px;
  top: 12px;
  bottom: 12px;
  z-index: 7;
  display: flex;
  flex-direction: column;
  /* 宽度按截图比例约视口 27%，上限 520px。
     下限给到 380px：320px 时气泡里一行只放得下十来个字，配置行的输入框也挤得没法看 */
  width: clamp(380px, 27vw, 520px);
  /* 窗口再窄（手机 / 半屏）就按视口让位，别顶出画布右侧 */
  max-width: calc(100vw - 24px);
  border: 1px solid var(--c-line);
  border-radius: 14px;
  background: color-mix(in srgb, var(--c-surface) 96%, transparent);
  box-shadow: 0 16px 40px var(--c-shadow);
  backdrop-filter: blur(12px);
  overflow: hidden;
}

.ap-head {
  position: relative;
  /* 对话列表气泡要盖在下面的消息区上，所以顶栏自己得有一层 */
  z-index: 5;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
}

/* 顶部实时状态：过程行被顶出消息区后浮在消息上方。
   用绝对定位而不是占一行高度，出现 / 消失时正文不会跳一下 */
.ap-live {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  z-index: 6;
  /* 顶部两个角收圆：这条吸在消息区（.ap-main）最上沿、紧贴标题栏下沿，
     方角时像个硬贴上去的补丁。圆角取 10px——和面板 14px 不同源也没关系，
     它不碰到面板外框，只要自己看起来是块圆角卡片即可。
     底部不收：展开时下面接着过程浮层，两块要连成一片 */
  border-radius: 10px 10px 0 0;
  /* 表层取主题色（半透明没关系，下面垫着磨砂面板底，见 ::before）；
     以前这里在底部渐变成 transparent 想让正文「淡入」，效果是两段话叠在一起
     （2026-12-20 实测）。宁可要一条干净的分界，也不要透字。 */
  background: var(--c-surface);
  /* 伪元素的 z-index: -1 要落在这条状态条自己后面而不是整块面板后面，
     没有独立层叠上下文时会被父级背景吞掉 */
  isolation: isolate;
  /* 和下面滚过的正文拉开一点层次，但别做成卡片 */
  box-shadow: 0 10px 18px -14px var(--c-shadow);
}

/* 主题给的 --c-surface 可能带 alpha（玻璃系 0.5~0.6），单靠 background
   挡不住正文。压一层「同色实底」在最下面。
   这里**不要再挂 backdrop-filter**：面板本身（.agent-panel::before）已经在做
   模糊，再嵌一层只会拿面板那层「半透明 + 已模糊」的结果重新取样，
   正文的浅色块还是能透上来。实底 + 面板级模糊就够了。 */
/* 底色用 --c-panel：#0a0d16 那种纯黑实底在玻璃主题下会黑成一块，
   和周围的玻璃卡片对不上。--c-panel 就是玻璃系气泡 / 弹窗那一档的半透明深色底
   （rgba(20,24,38,0.55)），配上磨砂后既能挡住正文，又保留玻璃的通透感。
   opacity 过渡已经去掉（见 .ap-affix-*），所以 backdrop-filter 从第一帧就生效 */
.ap-live::before {
  content: "";
  position: absolute;
  inset: 0;
  z-index: -1;
  background: var(--c-panel, var(--c-surface));
  backdrop-filter: blur(18px) saturate(140%);
  -webkit-backdrop-filter: blur(18px) saturate(140%);
  /* 跟随父级的圆角，否则实底会从圆角外沿「冒出来」，圆角就白做了 */
  border-radius: inherit;
  pointer-events: none;
}

/* 贴上来 / 退回去：不碰 opacity，只做极短的位移。
   以前是整体 opacity: 0 → 1 淡入，两个毛病（2026-12-20 实测）：
   1) 容器半透明期间下面的正文透上来，像「先闪一下透明」；
   2) backdrop-filter 在祖先 opacity < 1 时不生效，那 120ms 里根本没有模糊，
      走到 opacity: 1 才突然出现，观感就是「透明 → 一下变实」。
   现在背景和模糊从第一帧就是实底，只有位置轻微上移，不会再闪。
   文字另给一点淡入（见 .ap-live-bar 的动画），让出现不那么硬。 */
.ap-affix-enter-active,
.ap-affix-leave-active {
  transition: transform 0.14s cubic-bezier(0.32, 0.72, 0, 1);
}

.ap-affix-enter-from {
  transform: translateY(-4px);
}

.ap-affix-leave-to {
  transform: translateY(-2px);
}

.ap-live-bar {
  position: relative;
  z-index: 3;
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 6px 12px 10px;
  border: 0;
  background: none;
  color: var(--c-muted);
  font: inherit;
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
}

/* 只有内容淡入：容器本身始终不透明，所以不会看到「半透明的条 + 透出来的正文」 */
.ap-affix-enter-active .ap-live-bar {
  animation: ap-live-in 0.18s ease both;
}

@keyframes ap-live-in {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

.ap-live-bar:hover .ap-live-title {
  color: var(--c-text);
}

/* 一直转着：说明这轮还在跑 */
.ap-live-spin {
  flex: none;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  border: 1.5px solid color-mix(in srgb, currentColor 30%, transparent);
  border-top-color: currentColor;
  animation: ap-live-spin 0.8s linear infinite;
}

@keyframes ap-live-spin {
  to {
    transform: rotate(360deg);
  }
}

.ap-live-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ap-live-more {
  flex: none;
  padding: 1px 6px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  font-size: 10.5px;
  opacity: 0.9;
}

/* 过程浮层：贴在状态条下方盖住消息区，自己滚，不动对话 */
/* 展开的过程浮层：不自己画卡片，延用吸顶条那块底往下延伸，
   整体看起来是「一条状态条拉开成本子」，而不是条下面浮着一张独立卡片。
   所以：无边框、无独立背景，只在左下 / 右下收圆角。 */
.ap-live-pop {
  position: absolute;
  z-index: 2;
  top: 100%;
  left: 0;
  right: 0;
  padding: 6px 14px 10px;
  /* 不加分隔线：展开后它和上面的状态条是同一块面板，一条横线会把它们切回
     「条 + 卡片」两截。区分靠状态条自身的底色和一点留白 */
  border-radius: 0 0 12px 12px;
  /* 和 .ap-live::before 同一块底：玻璃系是半透明深色 + 磨砂 */
  background: var(--c-panel, var(--c-surface));
  backdrop-filter: blur(18px) saturate(140%);
  -webkit-backdrop-filter: blur(18px) saturate(140%);
  box-shadow: 0 12px 30px var(--c-shadow);
  color: var(--c-muted);
  font-size: 11.5px;
  line-height: 1.6;
}

/* 点浮层外面收起：铺满整个面板，但要压在状态条和浮层下面 */
.ap-live-mask {
  position: fixed;
  inset: 0;
  z-index: 1;
}

.ap-live-pop-enter-active,
.ap-live-pop-leave-active {
  transition: opacity 0.14s ease, transform 0.14s ease;
}

.ap-live-pop-enter-from,
.ap-live-pop-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

.ap-title {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--c-accent);
  font-size: 13px;
  font-weight: 600;
  min-width: 0;
}

.ap-head-actions {
  display: flex;
  align-items: center;
  gap: 2px;
}

.ap-icon,
.ap-close {
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

.ap-icon:hover,
.ap-close:hover {
  background: var(--c-hover);
  color: var(--c-strong-text);
}

.ap-icon.is-on {
  color: var(--c-accent);
  background: var(--c-accent-weak);
}

/* 思考过程：折叠区，弱化展示 */
.ap-main {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
}

/* 回到底部：贴在输入框上方居中，滚上去了才出现。
   用 margin 做水平居中，transform 留给进出动画（translateX 会被覆盖） */
.ap-jump {
  position: absolute;
  left: 50%;
  bottom: 10px;
  /* 有技能条时抬高：技能条是绝对定位浮在输入框上沿的，会往上探 23px，
     不抬的话这个圆钮正好压在 chip 上 */
  transition: bottom 0.18s ease;
  margin-left: -13px;
  /* 层级压到 z2：模型列表等弹层看着是 z15，实际被困在 .ap-field-bar（z3）
     的堆叠上下文里，按钮比它高就会盖在弹层上；z2 仍高于正文、技能条 */
  z-index: 2;
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 1px solid color-mix(in srgb, var(--c-accent) 55%, transparent);
  border-radius: 50%;
  /* 底色用不透明的 surface 掺一点强调色：浮在正文上也不会透字，
     又能一眼看出是「高亮」的那个 */
  background: color-mix(in srgb, var(--c-accent) 14%, var(--c-surface-3));
  color: var(--c-accent);
  cursor: pointer;
  box-shadow: 0 6px 18px var(--c-shadow);
  transition: background 0.14s, color 0.14s, border-color 0.14s;
}

.ap-jump:hover {
  background: var(--c-accent);
  border-color: var(--c-accent);
  color: var(--c-surface);
}

.ap-jump-enter-active,
.ap-jump-leave-active {
  transition: opacity 0.16s ease, transform 0.16s cubic-bezier(0.2, 0.9, 0.3, 1);
}

.ap-jump.is-above-skills {
  bottom: 33px;
}

.ap-jump-enter-from,
.ap-jump-leave-to {
  opacity: 0;
  transform: translateY(6px) scale(0.9);
}

.ap-body {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  /* 提问面板要相对消息区定位（它是某条消息里挂出来的），
     没有这个定位祖先的话 absolute 会跑到整个面板上去 */
  position: relative;
  /* 底部比上面多留一截：技能条是绝对定位浮在输入框上沿的、不占文档流，
     滚到底时最后一行文字得停在它上面，否则会被压住。
     48px ≈ 一行技能条（32px）探进消息区的高度（22px）+ 一圈呼吸 */
  padding: 12px 12px 48px;
  display: flex;
  flex-direction: column;
  /* 一问一答之间留出呼吸：气泡本身不加高，靠消息间距拉开，
     上一条回复（含脚注）和用户气泡、用户气泡和下一条回复都隔开。
     28px 也是给用户消息的悬停操作行留的位置——那一行挂在气泡下沿 3px 处、
     高 20px，20px 间距时会压到下一条消息上 */
  gap: 28px;
}

/* 右侧轮次圆点：一列小点，宽度只占消息区的内边距（12px），不压住气泡。
   居中排布 + 固定间距：点之间不是「按消息真实高度」排的，拉满整列反而像刻度尺，
   两轮对话时一头一尾也看着别扭 */
.ap-empty {
  margin: auto;
  text-align: center;
  color: var(--c-muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.ap-empty-hint {
  margin-top: 6px;
  color: var(--c-muted-2);
  font-size: 11.5px;
}


</style>