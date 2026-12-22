<template>
  <div class="align-bar">
    <span class="align-count">{{ count }}</span>
    <!-- 排列（Figma Distribute / Tidy up）：调间距、整理成网格
         放左边——批量摆节点时用的最多，最常找的操作放最顺手的位置 -->
    <div class="align-group" title="排列">
      <button
        v-for="action in arrangeActions"
        :key="action.kind"
        class="align-btn"
        type="button"
        :title="action.label"
        @click="emit('align', action.kind)"
      >
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
          <g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
            <path v-if="action.axis" :d="action.axis" />
            <rect v-for="(rect, i) in action.rects" :key="i" :x="rect[0]" :y="rect[1]" :width="rect[2]" :height="rect[3]" rx="1" />
          </g>
        </svg>
      </button>
    </div>
    <div class="align-sep" aria-hidden="true" />
    <!-- 对齐（Figma Align）：把边缘收到同一条基准线上 -->
    <div class="align-group" title="对齐">
      <button
        v-for="action in alignActions"
        :key="action.kind"
        class="align-btn"
        type="button"
        :title="action.label"
        @click="emit('align', action.kind)"
      >
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
          <g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
            <path v-if="action.axis" :d="action.axis" />
            <rect v-for="(rect, i) in action.rects" :key="i" :x="rect[0]" :y="rect[1]" :width="rect[2]" :height="rect[3]" rx="1" />
          </g>
        </svg>
      </button>
    </div>
  </div>
</template>

<script setup>
// 框选 2 个及以上节点时浮在画布顶部居中的对齐条。
// 每个按钮 = 一条基准线（axis）+ 几块被对齐的矩形（rects），纯图标即可读。
defineProps({
  // 框选中的节点数，显示在条子左端
  count: { type: Number, required: true },
});

const emit = defineEmits(["align"]);

// 对齐组（Figma Align）
const alignActions = [
  {
    kind: "left",
    label: "左对齐",
    axis: "M5 3v18",
    rects: [[7, 5, 12, 4], [7, 11, 8, 4], [7, 17, 10, 4]],
  },
  {
    kind: "hcenter",
    label: "水平居中",
    axis: "M12 3v18",
    rects: [[6, 5, 12, 4], [8, 11, 8, 4], [7, 17, 10, 4]],
  },
  {
    kind: "right",
    label: "右对齐",
    axis: "M19 3v18",
    rects: [[5, 5, 12, 4], [9, 11, 8, 4], [7, 17, 10, 4]],
  },
  {
    kind: "top",
    label: "顶对齐",
    axis: "M3 5h18",
    rects: [[5, 7, 4, 12], [11, 7, 4, 8], [17, 7, 4, 10]],
  },
  {
    kind: "vcenter",
    label: "垂直居中",
    axis: "M3 12h18",
    rects: [[5, 6, 4, 12], [11, 8, 4, 8], [17, 7, 4, 10]],
  },
  {
    kind: "bottom",
    label: "底对齐",
    axis: "M3 19h18",
    rects: [[5, 5, 4, 12], [11, 9, 4, 8], [17, 7, 4, 10]],
  },
];

// 排列组（Figma Distribute / Tidy up）
const arrangeActions = [
  {
    kind: "distribute-horizontal",
    label: "水平等距分布（首尾固定，中间均分）",
    axis: "M3 12h18",
    rects: [[4, 7, 5, 10], [9.5, 7, 5, 10], [15, 7, 5, 10]],
  },
  {
    kind: "distribute-vertical",
    label: "垂直等距分布（首尾固定，中间均分）",
    axis: "M12 3v18",
    rects: [[7, 4, 10, 5], [7, 9.5, 10, 5], [7, 15, 10, 5]],
  },
  {
    kind: "tidy",
    label: "整理（按排分组，排内排间等距）",
    axis: "",
    rects: [[4, 5, 7, 5], [13, 5, 7, 5], [4, 14, 7, 5], [13, 14, 7, 5]],
  },
];
</script>

<style scoped>
.align-bar {
  /* left / top / transform 由 App.vue 按框选包围盒实时传入 */
  position: absolute;
  z-index: 7;
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px 6px;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: color-mix(in srgb, var(--c-surface) 92%, transparent);
  box-shadow: 0 10px 28px var(--c-shadow);
  backdrop-filter: blur(10px);
}

.align-count {
  min-width: 20px;
  padding: 0 4px;
  color: var(--c-muted);
  font-size: 12px;
  text-align: center;
}

/* 两组：对齐（边缘贴线） / 排列（调间距、整理网格） */
.align-group {
  display: flex;
  align-items: center;
  gap: 2px;
}

.align-sep {
  width: 1px;
  height: 18px;
  margin: 0 4px;
  background: var(--c-line);
  flex: 0 0 auto;
}

.align-btn {
  width: 30px;
  height: 30px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--c-text);
  transition: background 0.15s, color 0.15s;
}

.align-btn:hover {
  background: var(--c-hover);
  color: var(--c-accent);
}

.align-btn:active {
  color: var(--c-accent);
}
</style>