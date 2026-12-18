<template>
  <div class="ap-msg" :class="`is-${msg.role}`" :data-msg-i="index">
  <div v-if="hasBubble(msg)" class="ap-bubble" :class="{ 'is-error': msg.error }">
    <!-- 附件缩略图：点开走系统里的全屏预览，和产物是同一套缩放 / 拖动；
         拖到画布时用统一的堆叠拖拽影像，和素材库 / 产物卡一样 -->
    <div v-if="attachmentItems(msg).length" class="ap-attachments">
      <button
        v-for="(img, j) in attachmentItems(msg)"
        :key="j"
        type="button"
        class="ap-attachment"
        draggable="true"
        :title="`查看 ${img.name}`"
        @click="openAttachment(msg, img)"
        @dragstart="onAttachmentDragStart($event, img)"
      >
        <img :src="img.url" :alt="img.name" draggable="false" />
      </button>
    </div>
    <!-- 附件：视频 / 音频只列名字（文件在 input 目录里），
         粘贴的长文本收成一张卡片（正文随消息发给模型，这里不铺开） -->
    <div v-if="msg.files && msg.files.some((f) => f.kind !== 'image')" class="ap-file-list">
      <template v-for="(f, j) in msg.files" :key="j">
        <span v-if="f.kind === 'text'" class="ap-file-card">
          <span class="ap-file-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="19" height="19">
              <path
                d="M7.5 2.5h6.2L19 7.8V19a2 2 0 0 1-2 2H7.5a2 2 0 0 1-2-2V4.5a2 2 0 0 1 2-2z"
                fill="currentColor"
                opacity=".85"
              />
              <path d="M13.7 2.5 19 7.8h-5.3z" fill="currentColor" opacity=".45" />
              <path
                d="M9.5 10.6h5M12 10.6v5.4"
                stroke="var(--c-surface-3)"
                stroke-width="1.8"
                stroke-linecap="round"
              />
            </svg>
          </span>
          <span class="ap-file-body">
            <span class="ap-file-name">{{ f.name }}</span>
            <span class="ap-file-meta">{{ textMeta(f) }}</span>
          </span>
        </span>
        <!-- 视频 / 音频：只露文件名，点开同样走全屏预览（有播放控件） -->
        <button
          v-else-if="f.kind !== 'image'"
          type="button"
          class="ap-file-chip"
          :disabled="!f.ref"
          :title="f.ref ? `查看 ${f.name}` : f.name"
          @click="openAttachment(msg, f)"
        >
          <svg viewBox="0 0 24 24" width="11" height="11" aria-hidden="true">
            <path
              v-if="f.kind === 'video'"
              d="M4 6.5h11a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 15 17.5H4A1.5 1.5 0 0 1 2.5 16V8A1.5 1.5 0 0 1 4 6.5zm12.5 3.2l5-3v10.6l-5-3z"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linejoin="round"
            />
            <path
              v-else
              d="M9 18V6l10-2v12M9 18a3 3 0 1 1-3-3 3 3 0 0 1 3 3zm10-2a3 3 0 1 1-3-3 3 3 0 0 1 3 3z"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linejoin="round"
            />
          </svg>
          {{ f.name }}
        </button>
      </template>
    </div>
    <!-- 这一轮展开了哪几个技能：只做记录，点不了。
         技能后来被删了就直接显示 id -->
    <div v-if="msg.role === 'user' && msg.skills && msg.skills.length" class="ap-msg-skills">
      <span class="ap-msg-skills-ico" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="10" height="10">
          <path
            d="M13 4.2 19.8 11l-2.4 2.4L10.6 6.6zM12.4 9.6l2 2L6 20l-2-2z"
            fill="none"
            stroke="currentColor"
            stroke-width="1.9"
            stroke-linejoin="round"
            stroke-linecap="round"
          />
        </svg>
      </span>
      <span v-for="id in msg.skills" :key="id" class="ap-msg-skill">{{ skillLabel(id) }}</span>
    </div>
    <!-- 过程流：思考 + 工具调用按时间排成一块。流式期间自动展开、
         实时写「正在思考…」「正在查看信息 · 工作流」，回复一开口就收成一行摘要 -->
    <ProcessFlow :msg="msg" @toggle="emit('scroll')" />
    <!-- 正文：去掉 canvas_ops 代码块，只展示给用户看的部分 -->
    <span
      v-if="msg.streaming && !msg.text && !(msg.process && msg.process.length)"
      class="ap-typing"
      aria-label="生成中"
    >
      <i /><i /><i />
    </span>
    <!-- 正文：普通段落直接铺在面板上；``` 围栏渲染成代码块（语言标签 + 复制） -->
    <template v-if="msg.role === 'assistant'">
      <template v-for="(part, pi) in msgParts(msg)" :key="pi">
        <div v-if="part.kind === 'code'" class="ap-code">
          <div class="ap-code-head">
            <span class="ap-code-lang">{{ part.lang || "text" }}</span>
            <!-- 折叠开关：AI 常在正文里整段贴提示词，几千字铺开会把对话顶穿。
                 放在语言标签**右边**、和标题贴着（和产物卡片「反推 ⌄」一致）；
                 状态存在 msg.codeOpen[段号] 里跟着消息落盘 -->
            <button
              class="ap-code-fold"
              type="button"
              :class="{ 'is-open': isCodeOpen(msg, pi) }"
              :title="isCodeOpen(msg, pi) ? '收起这段' : '展开这段'"
              :aria-expanded="isCodeOpen(msg, pi) ? 'true' : 'false'"
              @click="toggleCode(msg, pi)"
            >
              <svg viewBox="0 0 24 24" width="10" height="10" aria-hidden="true">
                <path
                  d="M6 9l6 6 6-6"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2.6"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              </svg>
            </button>
            <button
              class="ap-code-copy"
              type="button"
              title="复制"
              aria-label="复制这段文本"
              @click="copyCode(part.text)"
            >
              <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
                <rect
                  x="9"
                  y="9"
                  width="11"
                  height="11"
                  rx="2"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.7"
                />
                <path
                  d="M15 6.5v-1a2 2 0 0 0-2-2H5.5a2 2 0 0 0-2 2V13a2 2 0 0 0 2 2h1"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.7"
                  stroke-linecap="round"
                />
              </svg>
            </button>
          </div>
          <pre
            class="ap-code-body"
            :class="{ 'is-collapsed': !isCodeOpen(msg, pi) }"
            :ref="(el) => setCodeBody(pi, el)"
            @scroll.passive="onCodeScroll(pi, $event)"
          >{{ part.text }}</pre>
        </div>
        <span v-else class="ap-plain" v-text="part.text" />
      </template>
    </template>
    <span v-else-if="displayText(msg)" v-text="displayText(msg)" />
    <!-- 写操作确认卡：需要用户点头的节点操作挂在这里 -->
    <PendingOps
      v-if="msg.pendingOps && msg.pendingOps.length"
      :ops="msg.pendingOps"
      @scroll="emit('scroll')"
    />
  </div>
  <!-- 用户消息的操作行：悬停时在气泡下方露出时间和复制按钮。
       绝对定位挂在气泡下沿，不占高度、不会把下一条消息往下挤 -->
  <div v-if="msg.role === 'user'" class="ap-msg-acts">
    <span v-if="formatTime(msg.ts)" class="ap-msg-time">{{ formatTime(msg.ts) }}</span>
    <button
      v-if="msg.text"
      class="ap-msg-act"
      type="button"
      title="复制这条消息"
      aria-label="复制这条消息"
      @click.stop="copyMsgText(msg)"
    >
      <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
        <rect
          x="9"
          y="9"
          width="11"
          height="11"
          rx="2"
          fill="none"
          stroke="currentColor"
          stroke-width="1.7"
        />
        <path
          d="M15 6.5v-1a2 2 0 0 0-2-2H5.5a2 2 0 0 0-2 2V13a2 2 0 0 0 2 2h1"
          fill="none"
          stroke="currentColor"
          stroke-width="1.7"
          stroke-linecap="round"
        />
      </svg>
    </button>
  </div>
  <ResultGrid :msg="msg" />
  <!-- 服务端提示：图片被内容审核拦下这类「不影响继续对话」的说明。
       不标红、不放进正文气泡，免得像是模型说的话 -->
  <div v-if="msg.notices && msg.notices.length" class="ap-notice-list">
    <p v-for="(note, j) in msg.notices" :key="j" class="ap-notice">{{ note }}</p>
    <button
      v-if="msg.imagesSkipped"
      class="ap-notice-act"
      type="button"
      title="清掉「这张图被拒过」的记录，把这张图重新带上发一次"
      @click="$emit('retry-images')"
    >
      重试带图
    </button>
  </div>
  <!-- 这条回复用了哪几个技能、哪个模型：切换后历史里仍标着当时那个。
       时间跟在后面，悬停整条消息时才露出来 -->
  <div
    v-if="msg.role === 'assistant' && (msg.model || (msg.skills && msg.skills.length) || msg.ts)"
    class="ap-msg-model"
  >
    <span v-if="msg.model || (msg.skills && msg.skills.length)" class="ap-msg-model-name">{{
      [...(msg.skills || []).map(skillLabel), msg.model].filter(Boolean).join(" · ")
    }}</span>
    <span v-if="formatTime(msg.ts)" class="ap-msg-time">{{ formatTime(msg.ts) }}</span>
  </div>
</div>
</template>

<script setup>
import { nextTick, watch } from "vue";
import { toast } from "../../../shared/useToast.js";
import { flushMessages, skillLabel, viewUrlOf, thumbUrlOf } from "../useAgent.js";
import { openPreviewItems } from "../useAgentPreview.js";
import { FILE_ASSET_DRAG_TYPE } from "../../../shared/assetDrag.js";
import { setDragPreview } from "../../../shared/dragPreview.js";
import {
  copyText,
  displayText,
  formatTime,
  hasBubble,
  msgParts,
  textMeta,
} from "../utils/agentText.js";
// 文本卡片的图标 / 名字 / 行数体积和输入区共用，放全局
import "../styles/files.css";
// 过程流 / 写操作确认卡 / 生成产物各自独立，消息卡片只负责按顺序摆好
import ProcessFlow from "./ProcessFlow.vue";
import PendingOps from "./PendingOps.vue";
import ResultGrid from "./ResultGrid.vue";

const props = defineProps({
  // 一条消息：user / assistant
  msg: { type: Object, required: true },
  // 在 messages 里的下标：跳轮次靠 [data-msg-i] 定位
  index: { type: Number, default: 0 },
});

// 子块高度变了（展开轨迹、执行完工具）由父组件决定要不要重新贴底
// retry-images：用户点了提示条上的「重试带图」，由面板把上一条提问重发一次
const emit = defineEmits(["scroll", "retry-images"]);

// 用户发的附件：新消息只存文件引用（files 里的 ref），这里拼成 /view 地址；
// 老消息存的是 data URL，原样用。消息里不再带 base64，否则悬停就露一串
// data:image/png;base64，会话文件也被撑大。
const MEDIA_KINDS = ["image", "video", "audio"];

/** 消息里所有能预览的附件（图片 / 视频 / 音频），按附件顺序。
 *  返回预览组件认的形状（name / kind / url / ref），整组一起给才能左右切 */
function mediaItems(msg) {
  const list = [];
  for (const f of msg.files || []) {
    if (!MEDIA_KINDS.includes(f.kind)) continue;
    const url = f.ref && f.ref.filename ? viewUrlOf(f.ref) : f.url || "";
    if (!url) continue;
    list.push({
      name: f.name || (f.ref && f.ref.filename) || "",
      kind: f.kind,
      url,
      // 缩略图：有文件引用就走后端缩略图接口（视频取一帧当封面）。
      // 不给 thumbUrl 的话，预览底部素材条会把视频原地址塞进 <img>，直接裂图
      thumbUrl: f.ref && f.ref.filename ? thumbUrlOf(f.ref) : "",
      ref: f.ref || null,
    });
  }
  if (list.length) return list;
  // 上传失败、没有文件引用的兜底：只有 data URL，名字只能用序号
  return (msg.images || []).map((url, i) => ({
    name: `附件 ${i + 1}`,
    kind: "image",
    url,
    ref: null,
  }));
}

/** 缩略图网格只要图片：视频 / 音频在下面按文件名列，铺成格子太占地方 */
function attachmentItems(msg) {
  return mediaItems(msg).filter((item) => item.kind === "image");
}

/** 点缩略图 / 文件条：走产物那套全屏预览，不再开新标签页。
 *  target 可能是 mediaItems 里的项，也可能是 msg.files 里的原始附件——
 *  统一按 url 找下标，因为缩略图网格只显示图片，下标和整组对不上 */
function openAttachment(msg, target) {
  const list = mediaItems(msg);
  const url =
    target?.url || (target?.ref && target.ref.filename ? viewUrlOf(target.ref) : "");
  const at = list.findIndex((item) => item.url === url);
  openPreviewItems(list, at < 0 ? 0 : at);
}

/** 拖图到画布：载荷和素材库 / 产物卡同一种，影子也走同一套堆叠影像 */
function onAttachmentDragStart(event, item) {
  const ref = item?.ref;
  if (!ref || !ref.filename || !event.dataTransfer) return;
  event.dataTransfer.effectAllowed = "copy";
  event.dataTransfer.setData("text/plain", ref.filename);
  event.dataTransfer.setData(
    FILE_ASSET_DRAG_TYPE,
    JSON.stringify([
      { filename: ref.filename, subfolder: ref.subfolder || "", type: ref.type || "input" },
    ])
  );
  // 传 url 而不是元素：统一影像那边会按 96px 铺一张 cover 的缩略图，
  // 和从素材库 / 产物卡拖出来的观感一致
  setDragPreview(event, [item.url]);
}

// ---------------------------------------------------------------- 正文代码块折叠
// AI 经常在正文里整段贴提示词（``` 围栏 → 代码块），几千字铺满对话。
// 状态记在 msg.codeOpen 里，键是代码块在正文里的段号 pi（=== 与 :key 一致），
// 不要用「块里的数组下标」——正文重新渲染时两者顺序可能对不上。
//
// **不按长度自动收起，只认用户点过没有**：
// 这些块是 AI 正在写的正文，用户要边写边看。按长度判会在流式途中某一帧
// 突然把正读的内容抽走；等流式结束再判，又等于「刚看完就被收起来」。
// 既然两种情况都别扭，就干脆不自动判——箭头在标题旁，要看全就点开。
// 收起时露几行由 CSS 的 max-height 决定（见 .ap-code-body.is-collapsed）。
function isCodeOpen(msg, pi) {
  const stored = msg.codeOpen && msg.codeOpen[pi];
  // 没点过 = 展开；点过就按存下来的值
  return typeof stored === "boolean" ? stored : true;
}

/** 点一下：只翻这一块，其余块不动。数组按段号存，缺的位交给 isCodeOpen 算默认。
 *  改完立刻落盘：消息平时只在发消息 / 切会话时保存，不主动存的话
 *  「点完箭头就刷新」会把这次点击丢掉（用户实测踩到过） */
function toggleCode(msg, pi) {
  const next = { ...(msg.codeOpen || {}) };
  next[pi] = !isCodeOpen(msg, pi);
  msg.codeOpen = next;
  flushMessages();
  // 展开时如果这一块还在跟随输出，直接落到最新内容：
  // 展开的目的就是看最新的那几行，停在开头等于没展开
  if (isCodeOpen(msg, pi) && msg.streaming && codeFollow.get(pi) !== false) {
    nextTick(() => scrollCodeToEnd(pi));
  }
}

// ---------------------------------------------------------------- 代码块跟随输出
// 代码块有 420px 限高，超出后内部滚动。流式输出时内容一直往下长，
// 不跟着滚的话用户看到的一直是开头几行，会以为已经输出完了。
//
// 跟随是有条件的：用户往上翻过就不再拽回来（和对话区那个「回到底部」同一个道理），
// 自己滚回底部后自动恢复。
const codeBodies = new Map(); // 段号 -> <pre>
const codeFollow = new Map(); // 段号 -> 是否跟随底部（没记录过 = 跟随）

function setCodeBody(pi, el) {
  if (!el) {
    codeBodies.delete(pi);
    return;
  }
  // Vue 3 的函数式 ref 每次 patch 都会调，只有第一次挂载才需要主动落底
  const first = !codeBodies.has(pi);
  codeBodies.set(pi, el);
  if (first && props.msg.streaming) nextTick(() => scrollCodeToEnd(pi));
}

function scrollCodeToEnd(pi) {
  const el = codeBodies.get(pi);
  if (el) el.scrollTop = el.scrollHeight;
}

function onCodeScroll(pi, event) {
  const el = event.currentTarget;
  // 8px 容差：亚像素滚动位置会把「正好在底部」判成 false，跟随就被误关了
  codeFollow.set(pi, el.scrollHeight - el.scrollTop - el.clientHeight <= 8);
}

// 正文一变就滚。flush: "post" 保证跑在 DOM 更新之后——
// 否则量到的还是上一帧的 scrollHeight，永远差一行
watch(
  () => (props.msg.streaming ? displayText(props.msg) : ""),
  () => {
    for (const pi of codeBodies.keys()) {
      if (codeFollow.get(pi) !== false) scrollCodeToEnd(pi);
    }
  },
  { flush: "post" },
);

async function copyCode(text) {
  const ok = await copyText(text);
  if (ok) toast("已复制");
  else toast.error("复制失败，请手动选中");
}

// 悬停操作行里的复制：整条消息的正文（不含 canvas_ops 这类内部块）
async function copyMsgText(msg) {
  const ok = await copyText(String(msg.text || ""));
  if (ok) toast("已复制");
  else toast.error("复制失败，请手动选中");
}
</script>

<style scoped>
/* 操作确认卡 */

.ap-msg {
  display: flex;
  /* 用户消息的操作行绝对定位挂在气泡下沿，靠它当定位参照 */
  position: relative;
}

.ap-msg.is-user {
  justify-content: flex-end;
}

/* 助手消息竖排：气泡下面还要挂生成产物，图片网格得占满面板宽度，
   塞进 86% 宽的气泡里只能看到一条缝 */
.ap-msg.is-assistant {
  flex-direction: column;
  align-items: flex-start;
}

.ap-bubble {
  /* 面板变宽后气泡也要收着点：一行 90 多个字读起来很累，超过 560px 就折行 */
  max-width: min(86%, 560px);
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--c-inset);
  color: var(--c-text);
  font-size: 12.5px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
}

/* 助手回复不套底色：正文直接铺在面板上（读起来像文档），
   只有代码块 / 产物 / 确认卡这些「特殊内容」才各自带框。
   拉满宽度是因为里面还要挂工具轨迹和卡片，按 86% 收着右边会空出一条 */
.ap-msg.is-assistant .ap-bubble {
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: none;
}

/* 出错仍要显眼：留一块淡红底，不然错误信息混在正文里看不出来 */
.ap-msg.is-assistant .ap-bubble.is-error {
  padding: 8px 10px;
  border: 1px solid color-mix(in srgb, var(--c-danger) 35%, transparent);
  border-radius: 10px;
  background: color-mix(in srgb, var(--c-danger) 10%, transparent);
}

/* 普通段落：保留原文换行，段落之间用外边距隔开 */
.ap-plain {
  display: block;
  white-space: pre-wrap;
  word-break: break-word;
}

/* 代码块：语言标签 + 复制按钮 + 等宽正文。
   提示词这类内容整段要复制走，包在正文里只能手动框选 */
.ap-code {
  margin: 8px 0;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-inset);
  overflow: hidden;
}

.ap-code-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 8px 5px 10px;
  border-bottom: 1px solid color-mix(in srgb, var(--c-text) 7%, transparent);
  color: var(--c-muted);
  font-size: 11px;
  line-height: 1;
}

.ap-code-lang {
  /* 不参与伸缩：否则语言名一长就把右边的折叠箭头推离标签，
     看着像两个不相干的东西 */
  flex: none;
  min-width: 0;
  /* 再长也不超过标题栏的六成，超出省略号；箭头永远紧跟标签 */
  max-width: 60%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-transform: lowercase;
  letter-spacing: 0.02em;
}

/* 折叠开关：和产物卡片里那个小箭头同一套视觉 */
.ap-code-fold {
  flex: none;
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  /* 紧跟语言标签：head 的 gap 是 8px，这里往左收 4px，看起来才是「标签 + 箭头」一组 */
  margin-left: -4px;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
  transition: transform 0.16s ease, color 0.12s;
}

.ap-code-fold.is-open {
  transform: rotate(180deg);
}

.ap-code-fold:hover {
  color: var(--c-text);
}

.ap-code-copy {
  flex: none;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  margin-left: auto;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
  transition: background 0.12s, color 0.12s;
}

.ap-code-copy:hover {
  background: color-mix(in srgb, var(--c-text) 10%, transparent);
  color: var(--c-text);
}

.ap-code-body {
  margin: 0;
  padding: 10px 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  line-height: 1.65;
  color: var(--c-text);
  white-space: pre-wrap;
  word-break: break-word;
  /* 长提示词（几千字）不把整段对话顶出屏幕，框内滚动，复制走按钮 */
  max-height: 420px;
  overflow: auto;
}

/* 收起：只露前几行，底部渐隐。行高 1.65 × 11.5px ≈ 19px，
   8 行 ≈ 152px，再加 10px 上下内边距里的 10 → 160px，
   取 168 让第 8 行完整露出来，额外的 8px 是给「还有内容」的暗示留白 */
.ap-code-body.is-collapsed {
  max-height: 168px;
  overflow: hidden;
  -webkit-mask-image: linear-gradient(to bottom, #000 76%, transparent 100%);
  mask-image: linear-gradient(to bottom, #000 76%, transparent 100%);
}

/* 用户消息：中性灰底，不套主题色——黄色底上正文发灰、附件卡片和底色糊成一片，
   主题色留给按钮和强调元素，对话本身保持安静 */
.ap-msg.is-user .ap-bubble {
  background: color-mix(in srgb, var(--c-text) 7%, transparent);
  border: 1px solid color-mix(in srgb, var(--c-text) 10%, transparent);
}

/* 这一轮挂了哪些附加技能：压在正文上方，弱化处理——
   是给用户回看的记录，不是要吸引注意力的信息 */
.ap-msg-skills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  margin-bottom: 6px;
}

.ap-msg-skills-ico {
  display: inline-flex;
  color: var(--c-accent);
  opacity: 0.75;
}

.ap-msg-skill {
  padding: 0 5px;
  border: 1px dashed color-mix(in srgb, var(--c-accent) 42%, transparent);
  border-radius: 5px;
  color: var(--c-muted);
  font-size: 10.5px;
  line-height: 15px;
  /* 技能名可能很长（「视频生成（火山引擎）」这种）：撑不破气泡就省略号，
     overflow 同时让 flex 的 min-width:auto 退化成 0，否则根本缩不下来 */
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 出错的消息：红色调，提示可重试 */
.ap-bubble.is-error {
  background: color-mix(in srgb, var(--c-danger) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--c-danger) 35%, transparent);
  color: var(--c-danger);
}

/* ------------------------------------------------------------ 生成产物 */

.ap-typing {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  vertical-align: middle;
}

.ap-typing i {
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--c-muted);
  animation: ap-typing 1.2s ease-in-out infinite;
}

.ap-typing i:nth-child(2) {
  animation-delay: 0.15s;
}

.ap-typing i:nth-child(3) {
  animation-delay: 0.3s;
}

@keyframes ap-typing {
  0%,
  60%,
  100% {
    opacity: 0.35;
    transform: translateY(0);
  }
  30% {
    opacity: 1;
    transform: translateY(-2px);
  }
}

/* 消息气泡里的附件缩略图 */

.ap-attachments {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-bottom: 6px;
}

.ap-attachment {
  width: 64px;
  height: 64px;
  padding: 0;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid var(--c-line);
  background: none;
  display: block;
  cursor: zoom-in;
}

.ap-attachment:hover {
  border-color: var(--c-accent);
}

.ap-attachment img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

/* 气泡里的视频 / 音频附件：只列文件名 */
.ap-file-list {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-bottom: 6px;
}

.ap-file-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  padding: 3px 7px;
  border: none;
  border-radius: 6px;
  background: color-mix(in srgb, var(--c-text) 8%, transparent);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: zoom-in;
}

.ap-file-chip:disabled {
  cursor: default;
}

.ap-file-chip:not(:disabled):hover {
  color: var(--c-text);
  background: color-mix(in srgb, var(--c-text) 14%, transparent);
}

.ap-file-chip svg {
  flex: none;
}

/* 气泡里的文本卡片：和待发送区同一套视觉，尺寸收一点。
   底色比气泡再抬 5%，边框用正文色的 14%——气泡改成中性灰之后，
   原来那条 --c-line 细边在中灰底上几乎看不见 */
.ap-file-card {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  max-width: 100%;
  padding: 6px 9px 6px 8px;
  border-radius: 9px;
  border: 1px solid color-mix(in srgb, var(--c-text) 14%, transparent);
  background: color-mix(in srgb, var(--c-text) 6%, transparent);
}

.ap-file-card .ap-file-name {
  max-width: 200px;
}

/* 助手回复用的模型：气泡下方一行小字 */

.ap-msg-model {
  margin-top: 4px;
  padding-left: 2px;
  color: var(--c-muted);
  font-size: 10.5px;
  letter-spacing: 0.02em;
  /* 时间跟在模型名后面同一行 */
  display: flex;
  align-items: center;
  gap: 8px;
}

/* 用户消息的操作行：时间 + 复制按钮，挂在气泡下沿，悬停整条消息才出现 */
.ap-msg-acts {
  position: absolute;
  top: calc(100% + 3px);
  right: 2px;
  display: flex;
  align-items: center;
  gap: 4px;
  opacity: 0;
  /* 隐藏时点不到，免得挡住下一条消息 */
  pointer-events: none;
  transition: opacity 0.12s;
  /* 热区（::after）是 .ap-msg 的最后一个子元素，默认会画在这一行上面、
     把复制按钮的点击吞掉；提一层让它压在热区之上 */
  z-index: 1;
}

/* 悬停热区：气泡下面那一带（放时间和复制按钮的地方）也算进 hover 范围。
   .ap-msg 的高度只到气泡底部，操作行在它外面 —— 没有这层垫子时，
   鼠标从气泡往下挪 3px 就掉出 .ap-msg，操作行瞬间隐藏，根本点不到复制。
   绝对定位，不占布局高度，也不会挡住下一条消息（离它还有 2px） */
.ap-msg.is-user::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  top: 100%;
  height: 26px;
}

.ap-msg:hover .ap-msg-acts,
.ap-msg-acts:focus-within {
  opacity: 1;
  pointer-events: auto;
}

.ap-msg-act {
  width: 20px;
  height: 20px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
  transition: background 0.12s, color 0.12s;
}

.ap-msg-act:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

/* 消息时间：用户那条在操作行里，助手那条跟在「技能 · 模型」后面 */
.ap-msg-time {
  color: var(--c-muted);
  font-size: 10.5px;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

/* 助手脚注里的时间平时不显示，悬停整条消息才露出来，
   不抢「技能 · 模型」的注意力 */
.ap-msg-model .ap-msg-time {
  opacity: 0;
  transition: opacity 0.12s;
}

.ap-msg:hover .ap-msg-model .ap-msg-time {
  opacity: 1;
}

/* 切换技能的分隔线：老消息在新设置之前，视觉上切一刀 */
/* 服务端提示（图片被审核拦下等）：和正文气泡区分开，居中一条细线文字 */
.ap-notice-list {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  margin: 2px 0 6px;
  padding: 6px 10px;
  border-left: 2px solid var(--c-accent);
  border-radius: 6px;
  background: var(--c-surface-2);
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--c-muted);
}

.ap-notice {
  margin: 0;
  flex: 1 1 100%;
}

.ap-notice-act {
  margin-left: auto;
  padding: 1px 8px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  font-size: 10.5px;
  cursor: pointer;
}

.ap-notice-act:hover {
  border-color: var(--c-accent);
  color: var(--c-accent);
}
</style>
