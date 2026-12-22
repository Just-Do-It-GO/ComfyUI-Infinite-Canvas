<template>
  <div class="tabbar-row">
    <div class="canvas-tabbar">
      <button
        class="tb-btn tb-btn--primary"
        type="button"
        title="聚焦节点（优先定位正在运行的节点，否则回到上次选择的节点）"
        @click="emit('focus')"
      >
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
          <path
            d="M2.6 2.6 21.4 10.4l-7.6 3.2-3.2 7.6L2.6 2.6z"
            fill="none"
            stroke="currentColor"
            stroke-width="1.5"
            stroke-linejoin="round"
          />
          <path
            d="M13.8 13.6 2.6 2.6"
            fill="none"
            stroke="currentColor"
            stroke-width="1.5"
            stroke-linecap="round"
          />
        </svg>
      </button>

      <button class="tb-btn" type="button" title="全览画布" @click="emit('fit')">
        <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true">
          <path
            d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
          <rect
            x="9"
            y="9"
            width="6"
            height="6"
            rx="1.2"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
          />
        </svg>
      </button>

      <!-- 吸附开关：搜索框左边第一个 -->
      <button
        class="tb-btn"
        type="button"
        :class="{ 'is-on': snap }"
        :aria-pressed="snap"
        :title="snap ? '吸附已开启：拖动节点会吸到邻近节点的边线（再点关闭）' : '吸附：拖动节点自动对齐邻近节点的边线'"
        @click="emit('toggleSnap')"
      >
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
          <!-- 马蹄形磁铁：开口朝下，两脚带磁极头 -->
          <path
            d="M6 4v8a6 6 0 0 0 12 0V4"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
          />
          <path
            d="M6 4h4v4H6zM14 4h4v4h-4z"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linejoin="round"
          />
          <path d="M3.5 21h17" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-dasharray="2.5 2.5" />
        </svg>
      </button>

      <!-- 连线显示：三态循环（全部 / 仅选中 / 隐藏）——隐藏态用红色警示 -->
      <button
        class="tb-btn"
        type="button"
        :class="{ 'is-on': edgeMode === 'selected', 'is-off': edgeMode === 'none' }"
        :title="edgeMode === 'all' ? '连线：显示全部（点击切换到「仅选中」）' : edgeMode === 'selected' ? '连线：仅显示选中节点的连线（点击切换到「全部隐藏」）' : '连线：全部隐藏（点击切换到「显示全部」）'"
        @click="emit('cycleEdgeMode')"
      >
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
          <!--
            和画布里的连线同一套视觉：
              左边是节点端口出来的小圆点、右边是接进去的圆点，中间一条贝塞尔弧线。
            三种状态：
              全部   → 画线
              仅选中 → 画线 + 左边那个点实心（表示「只跟它有关」）
              隐藏   → 线变虚线，再加一道斜杠
          -->
          <circle
            cx="4.5"
            cy="9"
            r="1.6"
            :fill="edgeMode === 'selected' ? 'currentColor' : 'none'"
            stroke="currentColor"
            stroke-width="1.4"
          />
          <circle
            cx="19.5"
            cy="15"
            r="1.6"
            :fill="edgeMode === 'selected' ? 'currentColor' : 'none'"
            stroke="currentColor"
            stroke-width="1.4"
          />
          <path
            v-if="edgeMode !== 'none'"
            d="M6 9c4 0 8 6 12 6"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
          />
          <path
            v-if="edgeMode === 'none'"
            d="M6 9c4 0 8 6 12 6"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
            stroke-dasharray="2 2.4"
          />
          <path
            v-if="edgeMode === 'none'"
            d="M19 4L5 20"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
          />
        </svg>
      </button>

      <!-- 搜索节点：回车聚焦第一个匹配项，再回车依次跳到下一个 -->
      <input
        v-model="keyword"
        class="tb-search"
        type="search"
        name="ic-node-search"
        autocomplete="off"
        spellcheck="false"
        placeholder="搜索节点"
        @keydown.stop
        @keydown.enter.prevent="emit('locate', keyword)"
        @keydown.esc.prevent="keyword = ''"
      />

      <span class="tb-sep" />

      <button class="tb-btn" type="button" title="画布管理" @click="emit('canvas')">
        <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true">
          <path
            d="M12 3 3 7.5l9 4.5 9-4.5L12 3z"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linejoin="round"
          />
          <path
            d="M3 12.2 12 16.7l9-4.5M3 16.7 12 21.2l9-4.5"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
      </button>

      <button class="tb-btn" type="button" title="资产管理" @click="emit('assets')">
        <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true">
          <rect
            x="3.5"
            y="3.5"
            width="12"
            height="16"
            rx="2"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
          />
          <path
            d="M7 8h5M7 11.5h5M7 15h3"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
          />
          <path
            d="M18.5 6.5v11a2 2 0 0 1-2 2H8"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
          />
        </svg>
      </button>

      <button class="tb-btn" type="button" title="工作流配置" @click="emit('workflow')">
        <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true">
          <path
            d="M4 7h10M18 7h2M4 17h2M10 17h10"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
          />
          <circle cx="16" cy="7" r="2" fill="none" stroke="currentColor" stroke-width="1.6" />
          <circle cx="8" cy="17" r="2" fill="none" stroke="currentColor" stroke-width="1.6" />
        </svg>
      </button>
    </div>

    <!-- Agent 入口：紧挨工具栏右侧，和它一起被居中 -->
    <div class="agent-slot">
      <button
        class="agent-fab"
        type="button"
        :class="{ 'is-active': agentOpen }"
        title="AI 助手（对话操作画布）"
        aria-label="AI 助手"
        @click="emit('agent')"
      >
        <svg class="agent-bot" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <!-- 天线：轻微左右摆动 -->
          <g class="agent-antenna">
            <path d="M12 4.4V2.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
            <circle cx="12" cy="1.9" r="1.1" fill="currentColor" />
          </g>
          <rect x="3" y="6.4" width="18" height="12.6" rx="3.4" fill="none" stroke="currentColor" stroke-width="1.6" />
          <!-- 眼睛：呼吸式眨合 -->
          <circle class="agent-eye" cx="9" cy="12.4" r="1.5" fill="currentColor" />
          <circle class="agent-eye agent-eye--r" cx="15" cy="12.4" r="1.5" fill="currentColor" />
          <!-- 两侧耳朵：随呼吸同步缩放 -->
          <path
            class="agent-ear"
            d="M1.8 10.4v3.2M22.2 10.4v3.2"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
          />
        </svg>
      </button>
    </div>
  </div>
</template>

<script setup>
import { ref } from "vue";

defineProps({
  // Agent 面板是否展开：展开时入口按钮高亮
  agentOpen: { type: Boolean, default: false },
  // 拖拽吸附开关：开启时左端磁铁按钮高亮
  snap: { type: Boolean, default: false },
  // 连线显示模式：all（全部）/ selected（仅选中节点的连线）/ none（全部隐藏）
  edgeMode: { type: String, default: "all" },
});

const emit = defineEmits(["focus", "fit", "canvas", "assets", "workflow", "locate", "agent", "toggleSnap", "cycleEdgeMode"]);

const keyword = ref("");
</script>

<style scoped>
/* 工具栏 + Agent 入口整组在底部居中。
   Agent 入口以前是绝对定位挂在工具栏外侧的，那样「工具栏自己」是居中的，
   但两块加起来明显偏右——现在它是普通子元素，和工具栏一起被这层居中 */
.tabbar-row {
  position: absolute;
  left: 50%;
  /* 底边 16px，与右下角菜单（bottom 16px、40px 高）底边齐平 */
  bottom: 16px;
  z-index: 6;
  display: flex;
  align-items: center;
  gap: 8px;
  transform: translateX(-50%);
}

.agent-slot {
  display: flex;
  align-items: center;
}

.canvas-tabbar {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px;
  border: 1px solid var(--c-line);
  border-radius: 14px;
  background: color-mix(in srgb, var(--c-surface) 92%, transparent);
  box-shadow: 0 10px 28px var(--c-shadow);
  backdrop-filter: blur(10px);
}

.tb-btn {
  width: 34px;
  height: 34px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 10px;
  background: transparent;
  color: var(--c-text);
  transition: background 0.15s, color 0.15s;
}

.tb-btn:hover {
  background: var(--c-hover);
  color: var(--c-strong-text);
}

.tb-btn:active {
  color: var(--c-accent);
}

/* 聚焦按钮用主题色高亮，和其余工具区分开 */
.tb-btn--primary {
  color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 13%, transparent);
}

.tb-btn--primary:hover {
  color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 22%, transparent);
}

/* 开关型按钮的选中态（吸附磁铁）：主题色底 + 主题色图标 */
.tb-btn.is-on {
  color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 16%, transparent);
}

.tb-btn.is-on:hover {
  color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 26%, transparent);
}

/* 连线全部隐藏：用危险色警示——画布上很多线「突然没了」是容易被当成 bug 的 */
.tb-btn.is-off {
  color: var(--c-danger);
  background: color-mix(in srgb, var(--c-danger) 16%, transparent);
}
.tb-btn.is-off:hover {
  color: var(--c-danger);
  background: color-mix(in srgb, var(--c-danger) 26%, transparent);
}

.tb-sep {
  width: 1px;
  height: 18px;
  margin: 0 2px;
  background: var(--c-line);
}

/* 节点搜索：未激活只占「搜索节点」的宽度，聚焦后展开；胶囊圆角 */
.tb-search {
  width: 74px;
  height: 28px;
  margin: 0 4px;
  padding: 0 8px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: var(--c-input-bg);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
  transition: border-color 0.15s, width 0.18s ease;
}

.tb-search::placeholder {
  color: var(--c-muted);
}

.tb-search:focus {
  width: 120px;
  border-color: var(--c-accent);
}

/* 清掉浏览器自带的搜索框清除按钮，避免和主题样式打架 */
.tb-search::-webkit-search-cancel-button {
  appearance: none;
}

/* Agent 入口：方形，尺寸与工具栏按钮一致，主题色描边 */
.agent-fab {
  width: 42px;
  height: 42px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 1px solid color-mix(in srgb, var(--c-accent) 45%, var(--c-line));
  border-radius: 12px;
  background: color-mix(in srgb, var(--c-surface) 92%, transparent);
  color: var(--c-accent);
  box-shadow: 0 10px 28px var(--c-shadow);
  backdrop-filter: blur(10px);
  transition: transform 0.15s, background 0.15s, border-color 0.15s, box-shadow 0.15s;
}

.agent-fab:hover {
  transform: translateY(-1px);
  background: var(--c-accent-weak);
  border-color: var(--c-accent);
}

.agent-fab:active {
  transform: scale(0.96);
}

/* 面板展开时常亮，提示当前正在对话 */
.agent-fab.is-active {
  background: var(--c-accent-weak);
  border-color: var(--c-accent);
  box-shadow: 0 0 0 3px var(--c-accent-weak), 0 10px 28px var(--c-shadow);
}

.agent-bot {
  overflow: visible;
}

.agent-bot g,
.agent-bot circle,
.agent-bot path {
  transform-box: fill-box;
  transform-origin: center;
}

/* 待机呼吸：整个机器人上下轻浮，暗示可点击 */
.agent-bot {
  animation: agent-float 2.6s ease-in-out infinite;
}

.agent-antenna {
  animation: agent-antenna 2.2s ease-in-out infinite;
}

/* 眨眼：多数时间睁开，每轮末尾快速合一下 */
.agent-eye {
  animation: agent-blink 3.4s ease-in-out infinite;
}

.agent-eye--r {
  animation-delay: 0.06s;
}

.agent-ear {
  animation: agent-ear 2.6s ease-in-out infinite;
}

@keyframes agent-float {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-1.5px);
  }
}

@keyframes agent-antenna {
  0%,
  100% {
    transform: rotate(-8deg);
  }
  50% {
    transform: rotate(8deg);
  }
}

@keyframes agent-blink {
  0%,
  92%,
  100% {
    transform: scaleY(1);
  }
  95% {
    transform: scaleY(0.12);
  }
}

@keyframes agent-ear {
  0%,
  100% {
    transform: scaleY(1);
  }
  50% {
    transform: scaleY(0.72);
  }
}

/* 用户关闭动效时完全静止 */
@media (prefers-reduced-motion: reduce) {
  .agent-bot,
  .agent-antenna,
  .agent-eye,
  .agent-ear {
    animation: none;
  }
}
</style>