<template>
  <div
    class="text-node ic-node"
    :class="{ 'is-connecting': connecting }"
    :style="{ width: `${nodeW}px`, height: `${nodeH}px` }"
    @mouseenter="hovered = true"
    @mouseleave="hovered = false"
    @dragover.prevent.stop="onNodeDragOver"
    @drop.prevent.stop="onNodeDrop"
  >
    <!-- 标题在输入框上方，和参考图的文本节点一致；任务跑出来的文本带任务角标 -->
    <div class="text-head">
      <NodeTitle
        class="text-title"
        :title="title"
        :badge="data.fromPreprocess ? data.taskLabel || '预处理' : ''"
        @rename="renameNode"
      />
    </div>

    <div class="text-body-wrap">
      <!-- 未编辑时用普通文本块展示：可以单击拖动节点，也不会出现输入光标 -->
      <div
        v-if="!editing"
        class="text-body is-preview"
        title="双击输入内容"
        @dblclick.stop="beginEdit"
      >
        <template v-if="data.text && !textHidden">{{ data.text }}</template>
        <span v-else-if="!textHidden" class="text-placeholder">双击输入内容…</span>
      </div>
      <textarea
        v-else
        ref="bodyEl"
        class="text-body is-editing nodrag nowheel"
        :value="data.text || ''"
        placeholder="双击输入内容…"
        spellcheck="false"
        @input="onInput"
        @keydown="onBodyKeyDown"
        @blur="endEdit"
      />
      <!-- 翻译按钮：写回走和手输同一套 onInput（合成伪事件） -->
      <TranslateButton
        v-if="editing"
        :value="data.text || ''"
        @update="onInput({ target: { value: $event }, data: '' })"
      />

      <NodeControls
        :delete-visible="hovered || selected"
        :resize-visible="hovered || selected"
        @delete="removeNode"
        @resize-start="startResize"
      />
    </div>

    <!-- 左侧输入端口：承接上游产物（运行生成文本时自动连线），右侧是输出端口 -->
    <NodePorts
      :show-input="showInputPort"
      :show-output="showOutputPort"
      :input-connected="targetConnected"
      :output-connected="sourceConnected"
      passive-input
    />
  </div>
</template>

<script setup>
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useVueFlow } from "@vue-flow/core";
import NodeTitle from "./NodeTitle.vue";
import NodePorts from "./NodePorts.vue";
import NodeControls from "./NodeControls.vue";
import { useNodeShell } from "./composables/useNodeShell.js";
import { useLibrary } from "../../library/useLibrary.js";
import { PROMPT_DRAG_TYPE } from "../../../shared/assetDrag.js";
import { matchShortcut } from "../../../shared/keyboard/keymap.js";
import { toast } from "../../../shared/useToast.js";
import TranslateButton from "../../../shared/TranslateButton.vue";

const props = defineProps({
  id: { type: String, required: true },
  data: { type: Object, required: true },
  selected: { type: Boolean, default: false },
});

const flow = useVueFlow("canvas");
const graph = inject("canvasGraph");
const { open: openLibrary, registerTarget, unregisterTarget, savePrompt } = useLibrary();

// 节点名称：默认「文本n」，从提示词面板拖出来时用提示词标题
const title = computed(() => props.data.title || props.data.label || "文本节点");

function renameNode(name) {
  graph?.renameNode?.(props.id, name);
}
// 双击才进入编辑：未编辑时是普通文本块，单击仍然可以拖动节点
const editing = ref(false);
const bodyEl = ref(null);

// 缩得很小或移出视口时不渲染文本内容；阈值和预处理节点保持一致（25%），
// 选中 / 编辑中始终显示，避免看不到自己在改什么
const textHidden = computed(() => {
  if (props.selected || editing.value) return false;
  if ((Number(flow.viewport.value.zoom) || 1) < 0.25) return true;
  return graph?.visibleNodeIds ? !graph.visibleNodeIds.value.has(props.id) : false;
});

async function beginEdit() {
  editing.value = true;
  await nextTick();
  bodyEl.value?.focus();
}

function endEdit() {
  editing.value = false;
}

// 从提示词面板拖进来：直接替换正文；图片等其它拖拽一律不发生
function onNodeDragOver(event) {
  const types = Array.from(event.dataTransfer?.types || []);
  if (types.includes(PROMPT_DRAG_TYPE)) event.dataTransfer.dropEffect = "copy";
}

function onNodeDrop(event) {
  const raw = event.dataTransfer?.getData(PROMPT_DRAG_TYPE);
  if (!raw) return;
  let text = "";
  try {
    text = (JSON.parse(raw)?.text || "").trim();
  } catch {
    return;
  }
  if (!text) return;
  graph?.captureUndo?.(true);
  props.data.text = text;
}

function onBodyKeyDown(event) {
  // 编辑时不要触发画布快捷键（删除节点等）
  event.stopPropagation();
  if (event.key === "Escape") bodyEl.value?.blur();
  // Ctrl/⌘ + Enter：把这段文字直接收藏进提示词库，省掉开面板复制粘贴
  if (matchShortcut(event, "prompt") === "prompt.save") {
    event.preventDefault();
    collectPrompt();
  }
}

async function collectPrompt() {
  if (!String(props.data.text || "").trim()) {
    toast.error("提示词还是空的");
    return;
  }
  const ok = await savePrompt(props.data.text);
  if (ok) toast("已收藏到提示词库");
  else toast.error("收藏失败，请稍后再试");
}

// 提示词面板的写入目标：编辑中按光标插入，只是选中时追加到末尾
const libraryTarget = {
  isActive: () => editing.value && document.activeElement === bodyEl.value,
  insert: insertIntoText,
};

// 和普通节点一致：编辑中或选中时登记，点提示词面板的条目才能写进来
watch(
  [editing, () => props.selected],
  ([isEditing, isSelected]) => {
    if (isEditing || isSelected) registerTarget(props.id, libraryTarget);
    else unregisterTarget(props.id);
  },
  { immediate: true }
);

onBeforeUnmount(() => unregisterTarget(props.id));

function insertIntoText(text, useCaret = false) {
  const el = bodyEl.value;
  const value = props.data.text || "";
  graph?.captureUndo?.();
  if (!useCaret || !el) {
    // 没聚焦时追加到末尾；原有内容不以空白结尾就补一个空格，避免两段粘在一起
    props.data.text = value && !/\s$/.test(value) ? `${value} ${text}` : `${value}${text}`;
    return;
  }
  const start = el.selectionStart ?? value.length;
  const end = el.selectionEnd ?? start;
  props.data.text = value.slice(0, start) + text + value.slice(end);
  nextTick(() => {
    if (!bodyEl.value) return;
    const caret = start + text.length;
    bodyEl.value.focus();
    bodyEl.value.setSelectionRange(caret, caret);
  });
}

function onInput(event) {
  graph?.captureUndo?.();
  const value = event.target.value;
  // 输入 / 或 \ 直接呼出提示词面板，触发字符本身不留在文本里
  const trigger = event.data || "";
  if (trigger === "/" || trigger === "\\") {
    const caret = event.target.selectionStart ?? value.length;
    const text = value.slice(0, caret - trigger.length) + value.slice(caret);
    props.data.text = text;
    nextTick(() => {
      const el = bodyEl.value;
      if (!el) return;
      el.value = text;
      const pos = caret - trigger.length;
      el.setSelectionRange(pos, pos);
    });
    openLibrary("prompt");
    return;
  }
  props.data.text = value;
}

// 外壳公共逻辑：尺寸 / 端口 / 删除 / 缩放，和其余节点共用。
// 左侧入口是被动入口：只有运行产物自动连线时才露出灰点，不参与手动接线
const {
  hovered,
  nodeW,
  nodeH,
  startResize,
  connecting,
  sourceConnected,
  targetConnected,
  showInputPort,
  showOutputPort,
  removeNode,
} = useNodeShell(props, graph, {
  minW: 260,
  minH: 160,
  defaultW: 460,
  defaultH: 280,
  passiveInput: true,
});
</script>

<style scoped>
/* 文本节点没有外框，视觉主体就是那个大输入框（参考图的效果） */
.text-node {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
  height: 100%;
}

.text-head {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 2px 2px 4px;
  color: var(--c-muted);
  font-size: 11px;
  line-height: 16px;
  cursor: grab;
  user-select: none;
}

.text-title {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 输入框外层：删除按钮 / 缩放柄都相对它定位，和普通节点的相对位置一致 */
.text-body-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
}

.text-body {
  width: 100%;
  height: 100%;
  padding: 12px;
  border: 1px solid var(--c-line);
  border-radius: 20px;
  background: var(--c-panel-2);
  box-shadow: 0 6px 18px var(--c-shadow);
  color: var(--c-text);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.55;
  outline: none;
  resize: none;
}

/* 未编辑时的文本展示：单击拖动节点，双击才解锁输入 */
.text-body.is-preview {
  overflow: hidden;
  white-space: pre-wrap;
  word-break: break-word;
  cursor: grab;
  user-select: none;
}

.text-placeholder {
  color: var(--c-muted);
}

.text-body::placeholder {
  color: var(--c-muted);
}

.text-body.is-editing,
.text-body:focus {
  border-color: var(--c-accent);
}

/* 选中态和普通节点保持一致：只改变描边颜色 */
.vue-flow__node.selected .text-body {
  border-color: var(--c-accent);
}

/* 端口 / 删除 / 缩放由 NodePorts、NodeControls 统一渲染 */
</style>
