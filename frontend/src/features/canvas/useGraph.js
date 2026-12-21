import { computed, nextTick, onScopeDispose, reactive, ref, toRaw, watch } from "vue";
import { useVueFlow } from "@vue-flow/core";
import { matchShortcut, gestureHeld, gestureKeyCode, flowKeyCodes } from "../../shared/keyboard/keymap.js";
import { createTimeline } from "./utils/timeline.js";
import { cachedWorkflowFields, loadWorkflowFields } from "../../shared/useWorkflowFields.js";
import {
  NODE_WIDTH, NODE_HEIGHT, NODE_GAP_Y, NODE_PADDING, MAX_NODE_H,
  FIT_TOLERANCE_RATIO, FIT_TOLERANCE_MIN, CARD_WIDTH_RATIO, DEFAULT_VIEWPORT,
  PREPROCESS_WIDTH, PREPROCESS_HEIGHT, PROMPT_WIDTH, PROMPT_HEIGHT,
} from "./graph/constants.js";
import {
  mediaUrl, guessKind, newId, mediaThumbUrl,
  stripMediaItem, hydrateMediaItem, mediaKeyOf,
} from "./graph/mediaUtils.js";
import { notifyDone } from "./graph/domNotice.js";
import { defaultWorkflow, ensureWorkflows } from "./graph/workflowCache.js";
import { useGraphHistory } from "./graph/useGraphHistory.js";
import { useGraphClipboard } from "./graph/useGraphClipboard.js";
import { useGraphMediaDrag } from "./graph/useGraphMediaDrag.js";
import { useGraphSnap } from "./graph/useGraphSnap.js";
import { useGraphExecution } from "./graph/useGraphExecution.js";
import { useGraphPreprocess } from "./graph/useGraphPreprocess.js";
import { useGraphNodes } from "./graph/useGraphNodes.js";
import { useGraphMedia } from "./graph/useGraphMedia.js";
import { useGraphView } from "./graph/useGraphView.js";

export function useGraph() {
  const flow = useVueFlow("canvas");

  const nodes = ref([]);
  const edges = ref([]);
  // 画布的平移/缩放，与节点坐标一起保存，刷新后回到上次看到的位置
  const viewport = ref({ ...DEFAULT_VIEWPORT });
  // 坐标变更版本号：只在拖动结束/撤销重做时自增，供自动保存判断是否需要落盘
  const layoutRevision = ref(0);
  // Shift 拖拽框选出来的节点只高亮，不展开参数面板（否则一次框选会刷出一排面板）
  const boxSelectedIds = reactive(new Set());

  // 任务运行态：按节点 id 记录排队 / 运行 / 完成，不写进画布数据
  const runStates = reactive({});
  // 预处理节点自身的运行状态：{ status, total, sent, message }
  // 它不提交工作流，只负责按分镜派发下游节点
  const preprocessStates = reactive({});

  let nodeSeq = 0;
  let edgeSeq = 0;
  // 节点 / 连线的自增序号：拆分出去的模块只能通过这两个函数推进，避免各持一份
  const nextNodeSeq = () => {
    nodeSeq += 1;
    return nodeSeq;
  };
  const nextEdgeSeq = () => {
    edgeSeq += 1;
    return edgeSeq;
  };
  // 上传中的原始文件（不进 Vue 响应式数据，避免 File 被代理后 FileReader 报错）
  const pendingFiles = new Map();
  // 正在进行的上传 id 集合 + 空闲时的回调，运行工作流前用它等待素材就绪
  const uploadInFlight = new Set();
  let uploadWaiters = [];
  let connectStart = null;
  // 拉线预览的吸附点：整块节点都是连接热区，预览线要吸到节点的默认端口
  // （从输出口拉线吸目标的左侧入口，从输入口拉线吸目标的右侧出口）
  const connectSnap = ref(null);
  // 加载画布时整体替换 nodes/edges，需要让同步/回收的监听跳过这一轮
  let loading = false;

  // 拆分出去的模块只能通过这些访问器读写 core 里的可变状态
  const getLoading = () => loading;
  const setLoading = (value) => {
    loading = value;
  };
  const getSeq = () => ({ node: nodeSeq, edge: edgeSeq });
  const setSeq = ({ node, edge }) => {
    nodeSeq = node;
    edgeSeq = edge;
  };
  // Vue Flow 允许落在端口附近就吸附连接，此时 mouseup 的 target 可能是画布，
  // 用 connect 事件先行标记，避免把有效连接误判成"在空白处松手"
  let justConnected = false;

  function baseData(label) {
    return {
      label,
      // 节点名称：左上角展示、可单击改名；autoTitle 为 true 时允许被产物文件名覆盖
      title: "",
      autoTitle: true,
      // 没指定工作流的新节点默认用列表第一条
      workflow: defaultWorkflow(),
      // 工作流暴露字段的值：{ 节点id: { 输入名: 值 } }
      params: {},
      // 哪些随机数字段处于"每次运行刷新"模式：{ 字段id: true }
      randomFields: {},
      // 多 LoRA 加载器是否展开：{ 字段id: true }，只影响显示，随画布保存
      loraOpen: {},
      inputMedia: [],
    };
  }

  // ------------------------------------------------------------ 撤销 / 存取
  const history = useGraphHistory({
    flow,
    nodes,
    edges,
    viewport,
    layoutRevision,
    boxSelectedIds,
    baseData,
    snapshotMediaKeys: (...args) => snapshotMediaKeys(...args),
    abortPrompt: (...args) => abortPrompt(...args),
    getLoading,
    setLoading,
    getSeq,
    setSeq,
  });
  const {
    captureUndo, undo, isRestoring,
  } = history;

  // ------------------------------------------------------------ 节点创建 / 上传
  const nodesApi = useGraphNodes({
    flow,
    nodes,
    baseData,
    pendingFiles,
    uploadInFlight,
    uploadWaiters,
    nextNodeSeq,
    captureUndo,
    fetchWorkflowFields: (...args) => fetchWorkflowFields(...args),
  });
  const {
    addNode, filesToPlaceholders, findNode, itemsFromRefs, nextTitle,
    renameNode, runUpload, spawnPromptNodeAt, uploadFile, waitForUploads,
    writeParams,
  } = nodesApi;

  // ------------------------------------------------------------ 素材挂载与节点尺寸
  const mediaApi = useGraphMedia({
    flow,
    nodes,
    edges,
    addNode,
    baseData,
    nextTitle,
    renameNode,
    runUpload,
    writeParams,
    filesToPlaceholders,
    nextNodeSeq,
    nextEdgeSeq,
    getLoading,
    isRestoring,
    captureUndo,
  });
  const {
    addEdge, appendItems, appendItemsToShot, applyNodeRatio, fitNodeToFirstMedia, importMedia,
    inheritMedia, syncMediaToDownstream, measureImage, measureVideo, placeClearBelow, snapshotMediaKeys,
  } = mediaApi;

  // ------------------------------------------------------------ 视图与连线手势
  const viewApi = useGraphView({
    flow,
    nodes,
    addNode,
    addEdge,
    inheritMedia,
    connectSnap,
    connectStart,
    justConnected,
    captureUndo,
  });
  const {
    focusNode, trackConnectPointer, offConnect, offConnectStart, offConnectEnd,
  } = viewApi;

  // ------------------------------------------------------------ 复制 / 粘贴 / 打包
  const clip = useGraphClipboard({
    flow,
    nodes,
    edges,
    boxSelectedIds,
    baseData,
    spawnPromptNodeAt,
    placeClearBelow,
    importMedia,
    addEdge,
    inheritMedia,
    captureUndo,
    undo,
    nextNodeSeq,
    abortPrompt: (...args) => abortPrompt(...args),
    runStates,
  });
  const {
    isTypingTarget, onCopyPasteKey, onDeleteKey,
  } = clip;

  // ------------------------------------------------------------ 媒体拖放
  const drag = useGraphMediaDrag({
    flow,
    nodes,
    layoutRevision,
    appendItems,
    appendItemsToShot,
    captureUndo,
    isTypingTarget,
  });
  const { mediaDropTarget, mediaDrag, mediaDragOverAgent, mediaDragZone } = drag;

  // ------------------------------------------------------------ 拖拽吸附 / 框选对齐
  const snap = useGraphSnap({
    flow,
    nodes,
    viewport,
    layoutRevision,
    boxSelectedIds,
    captureUndo,
  });

  const connectedSources = computed(() => new Set(edges.value.map((edge) => edge.source)));
  const connectedTargets = computed(() => new Set(edges.value.map((edge) => edge.target)));

  // boxSelectedIds 始终跟真实选择「全量同步」（增 + 删），框选拖动过程中也同步。
  //
  // 之前框选拖动期间（onSelectionStart~End 之间）只加不删，目的是让框选出来的节点
  // 一直留在集合里、不展开参数面板。但这带来一个 bug：Vue Flow 在拖动中会实时取消
  //  「离开选框」节点的选中态，选框一缩小，这些节点本该从 boxSelectedIds 移除，
  //  只加不删的分支却把它们留着 → selectionBounds 的包围盒不缩小 → 顶部对齐条
  //  跟着选框变大而居中、变小却不动（用户实测）。而且拖动结束后选择集已无新变化，
  //  watch 不再触发，结束后那套全量同步也没机会清理，脏数据一直挂着。
  //
  // 改成全程全量同步后，对齐条放大缩小都实时跟随。框选节点不展开参数面板的逻辑
  //  不受影响：离开选框的节点同时被 Vue Flow 取消 selected，面板照样收起；
  //  「点一下把节点从框选集合移除、展开面板」由 App.vue 的 rememberNode 单独处理。
  watch(
    () => flow.getSelectedNodes.value.map((node) => node.id).join(","),
    () => {
      const selected = new Set(flow.getSelectedNodes.value.map((node) => node.id));
      for (const id of boxSelectedIds) if (!selected.has(id)) boxSelectedIds.delete(id);
      for (const id of selected) boxSelectedIds.add(id);
    }
  );

  // 视口裁剪：当前视口内（外扩一圈缓冲）的节点 id。
  // 只决定节点内容挂不挂载，素材引用、连线和上下游传递都在 nodes/edges 上，不受影响
  const VISIBLE_BUFFER = 320;
  const viewSize = ref({ width: window.innerWidth, height: window.innerHeight });
  const onViewResize = () => {
    viewSize.value = { width: window.innerWidth, height: window.innerHeight };
  };
  window.addEventListener("resize", onViewResize);
  onScopeDispose(() => window.removeEventListener("resize", onViewResize));

  const visibleNodeIds = computed(() => {
    const panned = viewport.value || { x: 0, y: 0, zoom: 1 };
    const zoom = Number(panned.zoom) || 1;
    // 视口坐标反推画布坐标
    const minX = (-panned.x - VISIBLE_BUFFER) / zoom;
    const maxX = (-panned.x + viewSize.value.width + VISIBLE_BUFFER) / zoom;
    const minY = (-panned.y - VISIBLE_BUFFER) / zoom;
    const maxY = (-panned.y + viewSize.value.height + VISIBLE_BUFFER) / zoom;
    const ids = new Set();
    for (const item of nodes.value) {
      // 拖动节点时 position 每帧都在变：直接读代理会让这个 computed 每帧失效，
      // 2474 个节点整表重算一次约 5ms，是拖拽掉帧的主要来源。
      // 用 toRaw 只保留"节点增删 + 视口变化"两个依赖；被拖动/选中的节点本来就不会被裁剪
      const node = toRaw(item);
      const w = Number(node.data?.w) || NODE_WIDTH;
      const h = Number(node.data?.h) || NODE_HEIGHT;
      const x = Number(node.position?.x) || 0;
      const y = Number(node.position?.y) || 0;
      if (x + w >= minX && x <= maxX && y + h >= minY && y <= maxY) ids.add(node.id);
    }
    return ids;
  });

  // 平移/缩放变化同步到本地；只比较三个数值，避免 deep 遍历整个视口对象
  watch(
    () => {
      const value = flow.viewport.value;
      return value ? `${value.x}|${value.y}|${value.zoom}` : "";
    },
    () => {
      if (loading) return;
      const value = flow.viewport.value;
      if (!value) return;
      viewport.value = { x: value.x, y: value.y, zoom: value.zoom };
    }
  );

  // ------------------------------------------------------------ 异步执行
  const exec = useGraphExecution({
    flow,
    nodes,
    uploadInFlight,
    baseData,
    nextTitle,
    uploadFile,
    itemsFromRefs,
    measureImage,
    measureVideo,
    applyNodeRatio,
    fitNodeToFirstMedia,
    appendItems,
    syncMediaToDownstream,
    addEdge,
    trackConnectPointer,
    offConnect,
    offConnectStart,
    offConnectEnd,
    nextNodeSeq,
    captureUndo,
    onCopyPasteKey,
    onDeleteKey,
    runStates,
    preprocessStates,
  });
  const {
    submitExecution, trackPrompt, abortPrompt, markUploading, clearUploading,
    markWaiting, clearWaiting, nodeBusy, markScheduling, clearScheduling,
  } = exec;

  // ------------------------------------------------------------ 预处理
  const pre = useGraphPreprocess({
    flow,
    nodes,
    edges,
    layoutRevision,
    baseData,
    nextTitle,
    waitForUploads,
    placeClearBelow,
    addEdge,
    inheritMedia,
    nextNodeSeq,
    nextEdgeSeq,
    submitExecution,
    markUploading,
    clearUploading,
    nodeBusy,
    markWaiting,
    clearWaiting,
    markScheduling,
    clearScheduling,
    trackPrompt,
    abortPrompt: (...args) => abortPrompt(...args),
    runStates,
    preprocessStates,
  });
  const {
    fetchWorkflowFields,
  } = pre;

  function canvasPoint(clientX, clientY) {
    return flow.screenToFlowCoordinate({ x: clientX, y: clientY });
  }

  // 框选手势的修饰键：Vue Flow 靠 selectionKeyCode 决定「按住哪个键拖出选框」。
  // 用户在快捷键面板里改了「Shift + 拖拽」的修饰键，这里要跟着变
  const selectionKeyCode = computed(() => gestureKeyCode("canvas.selectBox") || "Shift");

  // 删除节点是 Vue Flow 自己执行的（我们只抢在前面存一份撤销快照），
  // 所以「删除选中节点」的键位也得同步给它，不然改键只改了一半
  const deleteKeyCode = computed(() => flowKeyCodes("canvas.delete"));

  return {
    ...nodesApi,
    ...mediaApi,
    ...viewApi,
    ...exec,
    ...pre,
    ...history,
    ...clip,
    ...drag,
    ...snap,
    nodes,
    edges,
    selectionKeyCode,
    deleteKeyCode,
    connectSnap,
    connectedSources,
    connectedTargets,
    boxSelectedIds,
    visibleNodeIds,
    viewport,
    layoutRevision,
    canvasPoint,
    ensureWorkflows,
  };
}
