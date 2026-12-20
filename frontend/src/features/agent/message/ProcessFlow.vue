<template>
  <!-- 过程流：思考片段和工具调用按发生顺序排在一起。
       流式期间自动展开、顶部实时写「正在思考…」「正在查看信息 · 工作流」；
       开始出正文后收成一行摘要，点开能回看每一步拿到了什么 -->
  <details v-if="items.length" class="ap-flow" :open="autoOpen" @toggle="emit('toggle')">
    <summary class="ap-flow-sum">
      <span v-if="streaming" class="ap-flow-spin" aria-hidden="true"></span>
      <span class="ap-flow-title">{{ title }}</span>
      <svg class="ap-flow-caret" viewBox="0 0 24 24" width="9" height="9" aria-hidden="true">
        <path
          d="M6 9l6 6 6-6"
          fill="none"
          stroke="currentColor"
          stroke-width="2.6"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </summary>
    <ProcessItems :items="items" :follow="autoOpen" @toggle="emit('toggle')" />
  </details>
</template>

<script setup>
import { computed } from "vue";
import { processStatus } from "../utils/agentTools.js";
import ProcessItems from "./ProcessItems.vue";

const props = defineProps({
  // 一条助手消息：只用到 process（过程条目）、streaming、text
  msg: { type: Object, required: true },
});
const emit = defineEmits(["toggle"]);

const items = computed(() => props.msg.process || []);
const streaming = computed(() => !!props.msg.streaming);
// 流式期间自动展开：一旦开始出正文就收起来，把版面让给回答
const autoOpen = computed(() => streaming.value && !props.msg.text);

// 标题：进行中显示「正在…」，结束后收成一行摘要（顶部状态条用的是同一套说法）
const title = computed(() => processStatus(items.value, streaming.value));
</script>

<style scoped>
.ap-flow {
  margin-bottom: 6px;
  color: var(--c-muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.ap-flow-sum {
  display: flex;
  align-items: center;
  gap: 6px;
  /* 不能是 fit-content：那样标题按内容宽度撑开，一旦超过 max-width
     就会把 nowrap 撑破、在词中间换行（「分析视频 · xxx.mp4 · 每 0.5s
     一帧」会被拆成两行）。用 100% 让标题走自己的省略号 */
  width: 100%;
  max-width: 100%;
  cursor: pointer;
  user-select: none;
  list-style: none;
}

/* 去掉浏览器默认的三角，换成自己的小箭头（展开时转 180°） */
.ap-flow-sum::-webkit-details-marker {
  display: none;
}

.ap-flow-title {
  /* flex: 1 + min-width: 0 是省略号生效的前提：只写 overflow 的话
     flex 子项的最小宽度是内容宽度，永远不会被压缩 */
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ap-flow-caret {
  flex: none;
  opacity: 0.7;
  transition: transform 0.16s ease;
}

.ap-flow[open] > .ap-flow-sum > .ap-flow-caret {
  transform: rotate(180deg);
}

/* 进行中的转圈：一眼看出这条还在跑 */
.ap-flow-spin {
  flex: none;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  border: 1.5px solid color-mix(in srgb, currentColor 30%, transparent);
  border-top-color: currentColor;
  animation: ap-flow-spin 0.8s linear infinite;
}

@keyframes ap-flow-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>