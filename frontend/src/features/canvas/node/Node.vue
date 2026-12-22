<template>
  <div
    class="workflow-node ic-node"
    :class="{
      'is-connect-hot': connectHot,
      'is-connecting': connecting,
      'is-preview': preview,
    }"
    :style="{ width: `${nodeW}px`, height: `${nodeH}px` }"
    @mousedown="onRootMouseDown"
    @mouseenter="enterActions"
    @mouseleave="leaveActions"
  >
    <!-- 节点名称：左上角，可单击改名；预处理派发的节点在名字前带任务角标 -->
    <NodeTitle
      ref="titleRef"
      class="node-title-abs"
      :title="displayTitle"
      :badge="data.fromPreprocess ? data.taskLabel || '预处理' : ''"
      @rename="renameNode"
    />

    <NodePorts
      v-if="!preview"
      :output="false"
      :show-input="showInputPort"
      :input-connected="targetConnected"
    />

    <!-- 节点上方扇形操作：悬停 / 选中时出现 -->
    <NodeActions
      v-if="!preview"
      ref="actionsRef"
      :visible="actionsVisible"
      :node-id="id"
      :media="ownMedia"
      :input-media="inputMedia"
      :index="index"
      :label="data.title || data.label"
      @select="select"
    />
    <!-- <div class="node-head" :title="current ? current.name : data.label">
      {{ current ? current.name : data.label }}
    </div> -->

    <!-- 媒体预览：只显示本节点自己的素材；上游媒体只在面板里展示 -->
    <NodeMediaStack
      :items="ownMedia"
      :index="index"
      :culled="culled"
      :card-style="cardStyle"
      :video-thumb="videoThumb"
      :card-src="cardSrc"
      @select="select"
      @open-preview="openPreviewPanel"
      @thumb-error="onThumbError"
      @retry="retryItem"
      @remove="removeMediaAt"
    />

    <!-- 文本产物一律单独成文本节点，节点里不再内联展示文本 -->
    <!-- 没有自身素材时的空节点占位（素材由 NodeMediaStack 渲染） -->
    <div v-if="!culled && !showProgress && !ownMedia.length" class="node-empty">
      <!-- 只有这块虚线区域是上传热区，点节点其他地方只做选中/展开面板。
           预览节点（工作流配置右侧）不接管上传，所以整块热区都不给：
           留一个点不动的图标比留空更误导 -->
      <button
        v-if="!preview"
        class="node-upload"
        type="button"
        title="点击上传图片 / 视频 / 音频"
        @mousedown="onEmptyMouseDown"
        @click.stop="onEmptyClick"
      >
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <path
            d="M12 16V4M7.5 8.5L12 4l4.5 4.5M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
        <span>点击上传图片 / 视频 / 音频</span>
        <!-- 拖入文件是画布那层的处理（useGraph 的 onDrop），预览节点没有这一层 -->
        <span class="node-upload-hint">也可以直接拖入文件</span>
      </button>
    </div>

    <!-- 空节点点击时的系统文件选择框，上传后直接追加到本节点 -->
    <input
      ref="fileInput"
      class="node-file-input"
      type="file"
      multiple
      accept="image/*,video/*,audio/*"
      @change="onFilesPicked"
    />

    <!-- 生成中：边框进度环 + 运行态覆盖层（含采样实时预览） -->
    <NodeProgress
      :show="showProgress && !culled"
      :run-state="runState"
      :preview-frame="previewFrame"
      :progress-sub="progressSub"
      :queued-title="queuedTitle"
      :ring-has-progress="ringHasProgress"
      :ring-style="ringStyle"
    />

    <!-- 删除 / 缩放：和其余节点共用同一套外壳 -->
    <NodeControls
      :delete-visible="actionsVisible"
      :resize-visible="actionsVisible"
      @delete="removeNode"
      @resize-start="startResize"
    />

    <Transition name="panel-fade">
      <div
        v-if="panelOpen"
        ref="panelEl"
        class="node-panel"
        @pointerdown="onPanelPointerDown"
        @mousedown.stop
        @mouseup.stop
        @click.stop
        @dblclick.stop
        @wheel.stop
        @mouseenter="enterHover"
        @mouseleave="leaveHover"
        @focusout="onPanelFocusOut"
      >
    <!-- 悬浮工作流列表：鼠标移入面板时从面板向左弹出，移出时向右回收 -->
    <div
      v-if="!preview && workflowNames.length"
          ref="workflowListEl"
          class="panel-workflows"
          :class="{ 'is-open': panelHover }"
          @dragover.prevent
          @mouseenter="enterHover"
          @mouseleave="leaveHover"
        >
          <!-- 搜索框和它上方那条内边距一起做吸顶遮罩：只给输入框加背景的话，
               滚上去的胶囊会从它四周的缝隙里露出来 -->
          <div class="wf-search-wrap">
            <input
              v-model="wfQuery"
              class="wf-search"
              type="text"
              placeholder="搜索工作流"
              spellcheck="false"
              @mousedown.stop
              @click.stop
              @keydown.stop
              @keyup.stop
            />
          </div>
          <button
            v-for="name in filteredWorkflows"
            :key="name"
            class="wf-pill"
            :class="{ 'is-active': data.workflow === name }"
            type="button"
            :title="name"
            @mousedown.stop
            @click.stop="pickWorkflow(name)"
          >
            {{ name }}
          </button>
          <div v-if="!filteredWorkflows.length" class="wf-empty">无匹配工作流</div>
        </div>
    <!-- 面板媒体条（上游 + 自身，可拖动排序）+ 上游文本展示 + 悬停气泡 -->
    <NodePanelMedia
      :items="stripItems"
      :index="index"
      :preview="preview"
      :preview-card="previewCard"
      :upstream-prompts="upstreamPrompts"
      :video-thumb="videoThumb"
      :display-src="displaySrc"
      :is-dragging="isDragging"
      :is-over="isOver"
      :preview-thumb="previewThumb"
      @hover="openPreview"
      @leave="closePreview"
      @drag-start="onStripDragStart"
      @drag-over="onStripDragOver"
      @drop="onStripDrop"
      @drag-end="onStripDragEnd"
      @click="onStripClick"
      @remove="removeMediaAt"
      @thumb-error="onThumbError"
      @bubble-fit="fitPreview"
    />

    <!-- 提示词框：输入区与底部操作条同一个容器 -->
    <NodePromptBox
      ref="promptBoxRef"
      :value="promptField ? valueOf(promptField) : promptDraft"
      :placeholder="data.workflow ? '请输入提示词内容' : '请选择左侧的工作流'"
      :readonly="!data.workflow"
      :height="promptHeight"
      :resizing="promptResizing"
      :run-error="runError"
      :can-rerun="!!ownMedia.length"
      :is-busy="isBusy"
      :is-waiting="isWaiting"
      :is-uploading="isUploading"
      @input="onPromptInput"
      @keydown="onPromptKeyDown"
      @rerun="rerun"
      @run="onRunClick"
      @resize-start="startPromptResize"
    />

    <!-- 其余参数：按字段定义顺序换行排列（预览模式下可拖动调整顺序） -->
    <NodeFieldsGrid
      ref="fieldsGridRef"
      :fields="gridFields"
      :preview="preview"
      :drag-field-id="dragFieldId"
      :drop-index="dropIndex"
      :can-drop-field="canDropField"
      :field-resizing="fieldResizing"
      :value-of="valueOf"
      :field-height-of="fieldHeightOf"
      :options-of="optionsOf"
      :ratio-of="ratioOf"
      :is-random="isRandom"
      :to-number="toNumber"
      @dragover="onFieldsDragOver"
      @dragleave="onFieldsDragLeave"
      @drop="onFieldDrop"
      @grip-down="onFieldGripPointerDown"
      @label-click="onFieldLabelClick"
      @drag-start="onFieldDragStart"
      @drag-end="onFieldDragEnd"
      @set-value="setValue"
      @random-input="onRandomInput"
      @toggle-random="toggleRandom"
      @field-resize-start="startFieldResize"
    />

        <!-- 多 LoRA 加载器 + 边界框：整块占满面板宽度，固定排在参数网格之后 -->
        <NodePanelExtras
          :lora-fields="loraFields"
          :bbox-fields="bboxFields"
          :value-of="valueOf"
          :lora-open-of="loraOpenOf"
          :bbox-value="bboxValue"
          :bbox-size-of="bboxSizeOf"
          :bbox-background="bboxBackground"
          @set-value="setValue"
          @toggle-lora="setLoraOpen"
          @reset-value="resetValue"
          @save-bbox="saveBbox"
        />

        <div
          v-if="data.workflow && !gridFields.length && !loraFields.length && !bboxFields.length"
          class="panel-hint"
        >
          该工作流没有其他可调参数
        </div>
      </div>
    </Transition>
    <NodePorts
      v-if="!preview"
      :input="false"
      :show-output="showOutputPort"
      :output-connected="sourceConnected"
    />

    <!-- Alt/Option 拖动时跟随光标的虚拟副本，松手后才落成真实节点 -->
    <Teleport to="body">
      <div
        v-if="ghost.active"
        class="node-ghost"
        :style="{
          left: `${ghost.x}px`,
          top: `${ghost.y}px`,
          width: `${ghost.width}px`,
          height: `${ghost.height}px`,
        }"
      >
        <span class="node-ghost-label">{{ ghost.label }}</span>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, ref, watch } from "vue";
import { useVueFlow } from "@vue-flow/core";
import NodeActions from "./NodeActions.vue";
import NodeTitle from "./NodeTitle.vue";
import NodeMediaStack from "./NodeMediaStack.vue";
import NodeProgress from "./NodeProgress.vue";
import NodePromptBox from "./NodePromptBox.vue";
import NodeFieldsGrid from "./NodeFieldsGrid.vue";
import NodePanelMedia from "./NodePanelMedia.vue";
import NodePanelExtras from "./NodePanelExtras.vue";
import NodePorts from "./NodePorts.vue";
import NodeControls from "./NodeControls.vue";
import "./styles/panel-widgets.css";
import { gestureHeld } from "../../../shared/keyboard/keymap.js";
import { useNodeShell } from "./composables/useNodeShell.js";
import { useNodeMedia } from "./composables/useNodeMedia.js";
import { useNodeFields } from "./composables/useNodeFields.js";
import { useNodePanel } from "./composables/useNodePanel.js";
import { useNodeRun } from "./composables/useNodeRun.js";
import { useNodeRunState } from "./composables/useNodeRunState.js";

const props = defineProps({
  id: { type: String, required: true },
  data: { type: Object, required: true },
  selected: { type: Boolean, default: false },
  // 预览模式：工作流配置里右侧那块「节点在画布上的样子」。
  // 只保留节点本体和参数面板，去掉画布专用的操作入口（扇形按钮 / 删除 / 缩放抓手 / 工作流列表）
  preview: { type: Boolean, default: false },
  // 字段定义由外部直接给（工作流配置里还没保存的内存数据），传了就不再走接口
  fieldsOverride: { type: Array, default: null },
});

// 预览模式下拖动参数改了顺序，把新的顺序交回给工作流配置；
// 点参数名则要求中间的图形预览定位到对应节点
const emit = defineEmits(["reorder-fields", "focus-node"]);

const flow = useVueFlow("canvas");
const graph = inject("canvasGraph");

// 悬停节点时显示上方扇形操作；离开后延迟收起，留出走到按钮上的时间
const actionHover = ref(false);
let actionTimer = null;

// Shift 框选出来的节点只高亮：参数面板和上方操作条都不展开（框选一次会选中一片节点）；
// 点一下框选里的某个节点，App 会把它从集合里移除，面板/操作条随之展开。
// 预览模式下没有画布选中态，参数面板常驻展开
const panelOpen = computed(
  () => props.preview || (props.selected && !graph?.boxSelectedIds?.has(props.id))
);
const actionsVisible = computed(() => !props.preview && (actionHover.value || panelOpen.value));

function enterActions() {
  clearTimeout(actionTimer);
  actionHover.value = true;
}

function leaveActions() {
  clearTimeout(actionTimer);
  actionTimer = setTimeout(() => {
    actionHover.value = false;
  }, 260);
}

// 节点名称：优先手动/自动生成的名字，老数据退回 label
const displayTitle = computed(() => props.data.title || props.data.label || "节点");

function renameNode(name) {
  graph?.renameNode?.(props.id, name);
}

// Alt / Option 拖动节点 = 复制：拖动期间只跟一个虚拟副本，松手才落成真实节点
const ghost = ref({ active: false, x: 0, y: 0, width: 0, height: 0, label: "" });
let ghostGrab = null;
let ghostMoved = false;

function stopGhostDrag() {
  window.removeEventListener("mousemove", onGhostMove);
  window.removeEventListener("mouseup", onGhostDrop);
  window.removeEventListener("blur", stopGhostDrag);
  ghostGrab = null;
  ghost.value.active = false;
}

function onRootMouseDown(event) {
  if (props.preview) return;
  if (!gestureHeld("canvas.duplicateDrag", event) || event.button !== 0) return;
  // 拦掉 Vue Flow 的拖拽，原节点保持不动
  event.preventDefault();
  event.stopPropagation();

  const rect = event.currentTarget.getBoundingClientRect();
  ghostGrab = {
    dx: event.clientX - rect.left,
    dy: event.clientY - rect.top,
    x: event.clientX,
    y: event.clientY,
  };
  ghostMoved = false;
  ghost.value = {
    active: true,
    x: rect.left,
    y: rect.top,
    width: rect.width,
    height: rect.height,
    label: props.data.workflow || "复制节点",
  };
  window.addEventListener("mousemove", onGhostMove);
  window.addEventListener("mouseup", onGhostDrop);
  window.addEventListener("blur", stopGhostDrag);
}

function onGhostMove(event) {
  if (!ghostGrab) return;
  if (
    Math.abs(event.clientX - ghostGrab.x) > 3 ||
    Math.abs(event.clientY - ghostGrab.y) > 3
  ) {
    ghostMoved = true;
  }
  ghost.value.x = event.clientX - ghostGrab.dx;
  ghost.value.y = event.clientY - ghostGrab.dy;
}

function onGhostDrop() {
  const grab = ghostGrab;
  const moved = ghostMoved;
  const left = ghost.value.x;
  const top = ghost.value.y;
  stopGhostDrag();
  // Alt + 单击（没有拖动）不复制
  if (!grab || !moved) return;
  // 虚拟副本左上角换算成画布坐标，落成真实的兄弟节点
  const point = flow.screenToFlowCoordinate({ x: left, y: top });
  graph.duplicateNode(props.id, { x: point.x, y: point.y });
}

onBeforeUnmount(() => {
  stopGhostDrag();
  clearTimeout(actionTimer);
});

// 上游文本节点：按连线顺序取它们的文本，在面板里显示成只读框，运行时拼进提示词一起提交
const upstreamPrompts = computed(() => {
  const edgeList = graph?.edges?.value || [];
  const nodeMap = new Map((graph?.nodes?.value || []).map((node) => [node.id, node]));
  return edgeList
    .filter((edge) => edge.target === props.id && nodeMap.get(edge.source)?.type === "text")
    .map((edge) => {
      const source = nodeMap.get(edge.source);
      return {
        id: source.id,
        label: source.data?.label || "文本节点",
        text: source.data?.text || "",
      };
    });
});

// ---------------------------------------------------------------- 运行态
const {
  runState,
  previewFrame,
  culled,
  isBusy,
  isUploading,
  isWaiting,
  showProgress,
  queuedTitle,
  ringHasProgress,
  ringStyle,
  progressSub,
} = useNodeRunState({ props, graph });

// ---------------------------------------------------------------- 素材
const {
  ownMedia,
  inputMedia,
  index,
  stripItems,
  select,
  actionsRef,
  openPreviewPanel,
  cardStyle,
  onCardMouseDown,
  onThumbError,
  cardSrc,
  displaySrc,
  videoThumb,
  previewThumb,
  previewCard,
  closePreview,
  openPreview,
  fitPreview,
  isDragging,
  isOver,
  onStripDragStart,
  onStripDragOver,
  onStripDrop,
  onStripDragEnd,
  onStripClick,
  removeMediaAt,
  retryItem,
  fileInput,
  onEmptyMouseDown,
  onEmptyClick,
  onFilesPicked,
} = useNodeMedia({ props, graph });

// ---------------------------------------------------------------- 参数
const {
  fields,
  fetchFields,
  loadFields,
  valueOf,
  setValue,
  resetValue,
  toNumber,
  ratioOf,
  optionsOf,
  mediaNames,
  loraFields,
  bboxFields,
  loraOpenOf,
  setLoraOpen,
  promptField,
  promptDraft,
  promptText,
  writePrompt,
  gridFields,
  isRandom,
  onRandomInput,
  toggleRandom,
  buildMediaRanks,
  bboxValue,
  bboxSizeOf,
  bboxBackground,
  saveBbox,
  resolveValue,
} = useNodeFields({ props, graph, ownMedia, inputMedia, displaySrc });

// ---------------------------------------------------------------- 运行 / 中断
const { runError, onRunClick, rerun } = useNodeRun({
  props,
  flow,
  graph,
  ownMedia,
  inputMedia,
  mediaNames,
  buildMediaRanks,
  resolveValue,
  fields,
  loadFields,
  upstreamPrompts,
  promptField,
  isBusy,
  isWaiting,
  isUploading,
  closePreview,
});

// ---------------------------------------------------------------- 面板交互
// 提示词框与参数网格在子组件里：元素引用由子组件暴露，光标插入和拖拽落点都要用
const promptBoxRef = ref(null);
const promptEl = computed(() => promptBoxRef.value?.getTextarea() || null);
const fieldsGridRef = ref(null);
const fieldsEl = computed(() => fieldsGridRef.value?.getFieldsEl() || null);

const {
  workflowNames,
  workflowListEl,
  panelEl,
  panelHover,
  enterHover,
  leaveHover,
  onPanelFocusOut,
  onPanelPointerDown,
  pickWorkflow,
  promptHeight,
  promptResizing,
  startPromptResize,
  fieldHeightOf,
  fieldResizing,
  startFieldResize,
  dragFieldId,
  dropIndex,
  canDropField,
  onFieldDragStart,
  onFieldGripPointerDown,
  onFieldLabelClick,
  onFieldsDragOver,
  onFieldsDragLeave,
  onFieldDrop,
  onFieldDragEnd,
  onPromptInput,
  onPromptKeyDown,
} = useNodePanel({
  props,
  emit,
  flow,
  graph,
  panelOpen,
  loadFields,
  fetchFields,
  fields,
  gridFields,
  promptField,
  promptDraft,
  promptText,
  writePrompt,
  setValue,
  runError,
  promptEl,
  fieldsEl,
});

// 工作流列表搜索框：前端大小写不敏感的子串匹配过滤
const wfQuery = ref("");
const filteredWorkflows = computed(() => {
  const q = wfQuery.value.trim().toLowerCase();
  if (!q) return workflowNames.value;
  return workflowNames.value.filter((name) => name.toLowerCase().includes(q));
});

// ---------------------------------------------------------------- 其他
// 右键菜单点了「重命名」：打开左上角的名称输入框
const titleRef = ref(null);
watch(
  () => graph?.renameRequest?.value,
  (id) => {
    if (!id || id !== props.id) return;
    graph.renameRequest.value = "";
    titleRef.value?.start();
  }
);

// 外壳公共逻辑：尺寸 / 端口 / 删除 / 缩放，和文本、预处理、时间线节点共用
const {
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
  minW: 400,
  minH: 225,
  defaultW: 454,
  defaultH: 226,
  // 运行中/排队中删除节点，同时中断任务或把它从队列里撤掉
  beforeRemove: () => {
    if (isBusy.value) graph.abortPrompt(props.id);
  },
});

// 拉线时整块节点都是连接热区，其它节点悬停时给个提示；起点节点本身不提示
const connectHot = computed(() => {
  const startNode = flow.connectionStartHandle.value?.nodeId;
  return connecting.value && startNode != null && startNode !== props.id;
});
</script>

<style scoped>
.workflow-node {
  position: relative;
  display: flex;
  flex-direction: column;
  width: 454px;
  height: 226px;
  padding: 10px;
  border: 1px solid var(--c-line);
  border-radius: 20px;
  background: var(--c-panel-2);
  box-shadow: 0 6px 18px var(--c-shadow);
}
/* 选中态由 Vue Flow 挂在外部节点容器上，作用到最后一级 .workflow-node */
.vue-flow__node.selected .workflow-node {
  border-color: var(--c-accent);
}
/* 预览模式（工作流配置右侧）：不挂 Handle，用伪元素补出左右两个半圆端口，
   外观和画布上一致，但不参与连线 */
.workflow-node.is-preview::before,
.workflow-node.is-preview::after {
  content: "";
  position: absolute;
  top: 50%;
  width: 20px;
  height: 20px;
  margin-top: -10px;
  border-radius: 50%;
  background: var(--c-accent);
  pointer-events: none;
}
.workflow-node.is-preview::before {
  left: -10px;
  clip-path: inset(0 50% 0 0);
}
.workflow-node.is-preview::after {
  right: -10px;
  clip-path: inset(0 0 0 50%);
}
/* 预览模式下舞台高度是固定的，参数一多面板就会顶出可视区。
   超过上限时让面板内部滚动：节点本体保持可读大小，参数也不会丢 */
.workflow-node.is-preview .node-panel {
  max-height: var(--preview-panel-max, none);
  overflow-y: auto;
  /* 滚动条细一点，别在缩放后的面板里显得笨重 */
  scrollbar-width: thin;
  scrollbar-color: var(--c-line) transparent;
}
/* 面板是纵向 flex，限高后子项默认会被压扁而不是溢出——
   这样既滚不动、也量不到真实内容高度，所以一律关掉收缩 */
.workflow-node.is-preview .node-panel > * {
  flex-shrink: 0;
}
.workflow-node.is-preview .node-panel::-webkit-scrollbar {
  width: 6px;
}
.workflow-node.is-preview .node-panel::-webkit-scrollbar-thumb {
  border-radius: 3px;
  background: var(--c-line);
}
/* 预处理派发的节点：左上角任务徽标，整体落在节点外框之上，避免遮挡素材 */
.node-title-abs {
  position: absolute;
  top: -24px;
  left: 12px;
  z-index: 5;
  max-width: calc(100% - 24px);
}
/* 拉线时整块节点都是连接热区，悬停给出可连接的视觉反馈 */
.workflow-node.is-connect-hot:hover {
  border-color: var(--c-accent);
  box-shadow: 0 0 0 2px var(--c-accent-weak), 0 6px 18px var(--c-shadow);
}
.node-head {
  flex: 0 0 auto;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--c-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* 空节点占位：整块只是布局容器，虚线框才是上传热区 */
.node-empty {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
}
.node-upload {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 10px 16px;
  border: 1px dashed var(--c-line);
  border-radius: 10px;
  background: transparent;
  color: var(--c-muted);
  font-size: 12px;
  line-height: 1.3;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
/* 鼠标进入节点任意位置就提示这里是上传热区，不用精确移到按钮上 */
.workflow-node:hover .node-upload,
.node-upload:hover {
  border-color: color-mix(in srgb, var(--c-accent) 45%, var(--c-line));
  background: var(--c-accent-weak);
  color: var(--c-text);
}
.node-upload svg {
  flex: 0 0 auto;
  opacity: 0.75;
}
.node-upload-hint {
  font-size: 11px;
  color: var(--c-muted);
}
/* 空节点点击上传用的隐藏 file input */
.node-file-input {
  display: none;
}
/* Alt/Option 拖动时的虚拟副本：跟随光标，不参与任何命中检测 */
.node-ghost {
  position: fixed;
  z-index: 9999;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px dashed var(--c-accent);
  border-radius: 20px;
  background: color-mix(in srgb, var(--c-accent) 8%, transparent);
  box-shadow: 0 18px 40px var(--c-shadow);
  pointer-events: none;
}
.node-ghost-label {
  padding: 0 10px;
  font-size: 12px;
  letter-spacing: 0.04em;
  color: color-mix(in srgb, var(--c-accent) 85%, transparent);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.node-input {
  width: 100%;
  height: 28px;
  padding: 0 8px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: var(--c-input-bg);
  outline: none;
}
.node-input:focus {
  border-color: var(--c-accent);
}
/* 端口 / 删除 / 缩放由 NodePorts、NodeControls 统一渲染 */
/* 节点下方的操作面板：尺寸固定，始终与节点水平居中 */
.node-panel {
  position: absolute;
  left: calc(50% - 350px);
  top: calc(100% + 21px);
  width: 700px;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border: 1px solid var(--c-line);
  border-radius: 20px;
  background: var(--c-panel-2);
  box-shadow: 0 10px 24px var(--c-shadow);
  cursor: default;
  will-change: opacity, transform;
}
/* 面板出现 / 消失：自上而下淡入，向上淡出 */
.panel-fade-enter-active,
.panel-fade-leave-active {
  transition: opacity 0.16s ease, transform 0.16s ease;
}
.panel-fade-enter-from,
.panel-fade-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}
/* 面板左侧悬浮的工作流列表：位移 + 淡出；淡出比位移更快，收起时不会在面板上留下残影 */
.panel-workflows {
  position: absolute;
  top: 0;
  right: calc(100% + 10px);
  /* 高度固定成「搜索框 + 7 个半胶囊」，不跟随参数面板的高度：
     面板一变高变矮，列表能露几条就跟着变，找同一个工作流每次都要重新数。
     组成：上下内边距 8+8、搜索框 26、间距 6、7 个胶囊 7×28、7 个间距 7×6、
     最后半个胶囊 14、上下边框 2 = 308 */
  height: 308px;
  width: 144px;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow-y: auto;
  /* 底色比参数面板深一档 + 描边：它悬在画布上，没有底色时
     背后的节点连线会直接从胶囊之间穿过去，看着像没框住 */
  border: 1px solid var(--c-line);
  border-radius: 14px;
  background: var(--c-inset);
  box-shadow: 0 10px 24px var(--c-shadow);
  opacity: 0;
  transform: translateX(18px);
  pointer-events: none;
  transition: transform 0.22s cubic-bezier(0.2, 0.8, 0.2, 1), opacity 0.1s ease-out;
}
.panel-workflows.is-open {
  opacity: 1;
  transform: translateX(0);
  pointer-events: auto;
  transition: transform 0.22s cubic-bezier(0.2, 0.8, 0.2, 1), opacity 0.16s ease-in;
}
.wf-pill {
  flex: 0 0 auto;
  padding: 6px 8px;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: var(--c-input-bg);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  line-height: 1.3;
  text-align: left;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
  transition: color 0.12s ease, border-color 0.12s ease, background 0.12s ease;
}
.wf-pill:hover {
  color: var(--c-text);
  border-color: var(--c-border-strong);
  background: var(--c-hover);
}
.wf-pill.is-active {
  color: var(--c-text);
  border-color: var(--c-accent);
  background: color-mix(in srgb, var(--c-text) 10%, transparent);
}
/* 搜索区吸顶：负外边距铺满整个列表宽度（含左右和上方的内边距），
   自己再补回同样的内边距，等于给顶部盖了一块和列表同色的挡板。
   底部那 6px 用 padding + 负 margin 抵消 flex 的 gap，不改变胶囊间距 */
.wf-search-wrap {
  position: sticky;
  top: -8px;
  z-index: 1;
  flex: 0 0 auto;
  margin: -8px -8px -6px;
  padding: 8px 8px 6px;
  background: var(--c-inset);
}
/* 搜索框：底色和 pill 同一套变量；玻璃主题下底色半透明，磨砂交给 glass.css */
.wf-search {
  display: block;
  width: 100%;
  box-sizing: border-box;
  padding: 5px 8px;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: var(--c-input-bg);
  color: var(--c-text);
  font-family: inherit;
  font-size: 11px;
  line-height: 1.3;
  outline: none;
  transition: border-color 0.12s ease;
}
.wf-search::placeholder {
  color: var(--c-muted);
}
.wf-search:focus {
  border-color: var(--c-accent);
}
.wf-empty {
  flex: 0 0 auto;
  padding: 8px 0;
  color: var(--c-muted);
  font-size: 11px;
  text-align: center;
}
.panel-lora-remove {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
}
.panel-lora-remove:hover {
  color: var(--c-danger);
}
.panel-hint {
  padding: 6px 0;
  font-size: 11px;
  color: var(--c-muted);
}
</style>
