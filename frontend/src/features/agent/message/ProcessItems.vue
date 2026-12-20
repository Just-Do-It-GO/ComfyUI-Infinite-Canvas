<template>
  <!-- 过程条目：思考片段和工具步骤按发生顺序排在一起。
       消息里的折叠块和顶部浮层共用这一份渲染 -->
  <div ref="bodyEl" class="ap-flow-body" :class="{ 'is-tall': tall }">
    <template v-for="(item, k) in items" :key="k">
      <div v-if="item.kind === 'think'" class="ap-flow-think">{{ item.text }}</div>
      <div v-else class="ap-flow-step" :class="`is-${item.state}`">
        <div class="ap-flow-line">
          <span class="ap-flow-ico" aria-hidden="true"></span>
          <button
            class="ap-flow-label"
            :class="{ 'is-open': item.open }"
            type="button"
            :disabled="!stepText(item)"
            :title="item.error || stepTip(item)"
            @click="toggleStep(item)"
          >
            <span class="ap-flow-text">{{ stepSummary(item.name, item.args) }}</span>
            <span v-if="stateText(item)" class="ap-flow-state">{{ stateText(item) }}</span>
            <svg
              v-if="stepText(item)"
              class="ap-flow-caret"
              viewBox="0 0 24 24"
              width="9"
              height="9"
              aria-hidden="true"
            >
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
        </div>
        <div v-if="item.error" class="ap-flow-error" :class="{ 'is-muted': item.state === 'skipped' }">
          {{ item.error }}
        </div>
        <pre v-if="item.open && stepText(item)" class="ap-flow-detail">{{ stepText(item) }}</pre>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { stepSummary } from "../utils/agentTools.js";

const props = defineProps({
  // 过程条目：[{ kind: "think" | "tool", ... }]
  items: { type: Array, default: () => [] },
  // 内容在长的时候贴住底部，别让最新一行跑出可视区
  follow: { type: Boolean, default: false },
  // 顶部浮层用：放高一点，消息里的折叠块保持 260px
  tall: { type: Boolean, default: false },
});
const emit = defineEmits(["toggle"]);

function stateText(item) {
  if (item.state === "running") return "进行中";
  if (item.state === "waiting") return "等待确认";
  if (item.state === "failed") return "失败";
  if (item.state === "skipped") return "已跳过";
  return "";
}

// 点开看到的返回内容：后端 tool_done 里那行瘦身后的结果
function stepText(item) {
  return item.text || "";
}

// 悬停提示：行内文件名是中间省略过的，完整名只能靠这里看。
// 有返回内容时顺带提示可以点开
function stepTip(item) {
  const full = String((item.args && item.args.filename) || "").trim();
  const shown = stepText(item) ? "点开看这次调用返回了什么" : "";
  if (!full) return shown;
  return shown ? `${full}\n${shown}` : full;
}

// 轨迹标签点开 / 收起：没有返回内容（失败、老消息）时不做成可点的样子
function toggleStep(item) {
  if (!stepText(item)) return;
  item.open = !item.open;
  emit("toggle");
}

const bodyEl = ref(null);
const tail = computed(() => {
  const list = props.items;
  const last = list[list.length - 1];
  return `${list.length}:${last ? (last.text || last.error || "").length : 0}`;
});
watch(tail, async () => {
  if (!props.follow) return;
  await nextTick();
  const el = bodyEl.value;
  if (el) el.scrollTop = el.scrollHeight;
});
</script>

<style scoped>
.ap-flow-body {
  margin-top: 4px;
  padding: 2px 0 2px 8px;
  border-left: 2px solid var(--c-line-strong);
  max-height: 260px;
  overflow-y: auto;
}

/* 顶部浮层：比消息里的折叠块高，但别把整块画布盖住 */
.ap-flow-body.is-tall {
  margin-top: 0;
  max-height: min(46vh, 420px);
  padding-right: 4px;
}

.ap-flow-body > * + * {
  margin-top: 5px;
}

.ap-flow-think {
  white-space: pre-wrap;
  word-break: break-word;
}

.ap-flow-step {
  /* 一步 = 一行标题（.ap-flow-line）+ 可选的错误 / 详情块。
     外层用纵向排列，错误和展开内容自然占据下一行，不会被塞进标题那一行 */
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

/* 标题行：图标 + 「分析视频 · xxx.mp4 · 每 0.5s 一帧」+ 状态 + 箭头，
   全部挤在一行，超长用省略号，绝不换行（以前是 wrap，长标题折成两行，
   过程列表忽高忽低看不清结构） */
.ap-flow-line {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.ap-flow-ico {
  flex: none;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
  opacity: 0.4;
}

/* 正在执行 / 等确认的那一步给个呼吸的高亮，别和已完成的混成一条线 */
.ap-flow-step.is-running .ap-flow-ico,
.ap-flow-step.is-waiting .ap-flow-ico {
  opacity: 1;
  background: var(--c-accent);
  animation: ap-flow-pulse 1.1s ease-in-out infinite;
}

.ap-flow-step.is-failed .ap-flow-ico {
  opacity: 1;
  background: var(--c-danger);
}

.ap-flow-step.is-skipped {
  opacity: 0.6;
}

@keyframes ap-flow-pulse {
  0%,
  100% {
    transform: scale(0.85);
  }
  50% {
    transform: scale(1.35);
  }
}

.ap-flow-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  /* flex: 1 + min-width: 0：只写 min-width 的话 flex 子项仍然先按内容宽度撑开，
     撑到容器极限才折行。要让它先被压缩、再出省略号，两个都得有 */
  flex: 1;
  min-width: 0;
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

/* 真正装文本的那层：省略号必须落在它身上，写在 .ap-flow-label 上不生效
   （flex 容器的溢出归子项管） */
.ap-flow-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ap-flow-label:disabled {
  cursor: default;
}

.ap-flow-label:hover:not(:disabled) {
  color: var(--c-text);
}

.ap-flow-caret {
  flex: none;
  opacity: 0.7;
  transition: transform 0.16s ease;
}

.ap-flow-label.is-open .ap-flow-caret {
  transform: rotate(180deg);
}

.ap-flow-state {
  flex: none;
  font-size: 10.5px;
  opacity: 0.8;
}

.ap-flow-step.is-failed .ap-flow-label,
.ap-flow-step.is-failed .ap-flow-state {
  color: var(--c-danger);
}

/* 失败原因：折行显示，不占太多高度 */
.ap-flow-error {
  /* 外层是纵向 flex，错误信息自己占一行，不需要 flex-basis */
  color: var(--c-danger);
  font-size: 10.5px;
  word-break: break-word;
}

.ap-flow-error.is-muted {
  color: var(--c-muted);
}

/* 展开的返回内容：等宽、可滚动，不把对话顶走 */
.ap-flow-detail {
  width: 100%;
  margin: 0;
  padding: 6px 8px;
  max-height: 180px;
  overflow: auto;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: var(--c-inset);
  color: var(--c-text);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  line-height: 1.6;
  white-space: pre;
}
</style>