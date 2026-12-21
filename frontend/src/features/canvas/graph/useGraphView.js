// 视图与连线手势：定位 / 全屏适配 / 双击新建、从端口拖出连线时的吸附与落点判断。
import { computed, nextTick, ref, toRaw, watch } from "vue";
import { DEFAULT_VIEWPORT, NODE_WIDTH, NODE_GAP_Y } from "./constants.js";
import { cachedWorkflowFields, loadWorkflowFields } from "../../../shared/useWorkflowFields.js";

export function useGraphView({
  flow,
  nodes,
  addNode,
  addEdge,
  inheritMedia,
  connectSnap,
  connectStart,
  justConnected,
  captureUndo,
}) {
  // ------------------------------------------------------------ 视图操作
  // 纸飞机按钮：恢复默认缩放，并把指定节点（没传就取当前选中的）居中
  function focusNode(nodeId) {
    const zoom = DEFAULT_VIEWPORT.zoom;
    let id = nodeId;
    if (!id) {
      // getSelectedNodes 是 computed，取 .value 而不是当函数调用（否则抛 TypeError）
      const picked = flow.getSelectedNodes?.value || [];
      id = picked.length ? picked[0].id : null;
    }
    const node = id && flow.findNode ? flow.findNode(id) : null;
    if (!node) {
      flow.setViewport({ ...DEFAULT_VIEWPORT });
      return;
    }

    const pos = node.computedPosition || node.position || { x: 0, y: 0 };
    const size = node.dimensions || { width: 0, height: 0 };
    // 视口容器尺寸：Vue Flow 这里可能给的是 ref，也可能直接是 DOM 元素
    const raw = flow.viewportRef;
    const el = raw && raw.value !== undefined ? raw.value : raw;
    const width = (el && el.clientWidth) || window.innerWidth;
    const height = (el && el.clientHeight) || window.innerHeight;
    flow.setViewport({
      x: Math.round(width / 2 - (pos.x + size.width / 2) * zoom),
      y: Math.round(height / 2 - (pos.y + size.height / 2) * zoom),
      zoom,
    });
  }

  // 画布视口那个 DOM 元素：量可用宽度（布局、居中）都要用。
  // Vue Flow 这里可能给 ref、也可能直接给元素，统一解一下
  function viewportEl() {
    const raw = flow.viewportRef;
    return (raw && raw.value !== undefined ? raw.value : raw) || null;
  }

  /**
   * 当前**看得见**的那块画布区域，换算成画布坐标。
   *
   * 返回 { left, top, width, height, zoom }：
   *   left/top   可见区左上角在画布坐标里的位置（agent 面板盖住的部分已经排除）
   *   width/height 可见区的逻辑宽高（已除以缩放）
   *
   * 整理画布要用它当基准：布局如果从固定的 (120,120) 开始铺，
   * 而用户当前视窗在别处，整理完节点就全跑到视窗外了（2026-12-21 实测）。
   */
  function visibleRect() {
    const el = viewportEl();
    const zoom = Math.max(0.1, Number(flow.getViewport?.()?.zoom) || Number(viewport?.value?.zoom) || 1);
    const rect = el?.getBoundingClientRect?.() || null;
    const originLeft = rect?.left ?? 0;
    const originTop = rect?.top ?? 0;
    const width = rect?.width || window.innerWidth || 1440;
    const height = rect?.height || window.innerHeight || 900;

    // agent 面板浮在左边：把被盖住的一条排除，剩下的才是真正看得见的区域
    let left = originLeft;
    let visible = width;
    try {
      const panel = document.querySelector(".agent-panel");
      if (panel) {
        const pr = panel.getBoundingClientRect();
        const covered = pr.right - originLeft;
        if (covered > 0 && covered < width) {
          left = originLeft + covered;
          visible = width - covered;
        }
      }
    } catch {
      /* 取不到面板就按整块算 */
    }

    // 顶部那排胶囊（快捷键 / 提示词 / 资产库 / 日志 / 菜单）浮在画布上方：
    // 胶囊本体 30px + 上边距 12px，再留 24px 呼吸空间。不扣掉它的话，
    // 节点会贴着画布最上沿建，第一行正好藏在标题栏背后
    //（2026-12-21 实测：整块布局被顶部 UI 挡住）
    const TOP_UI = 66;
    const topLeft = flow.screenToFlowCoordinate({ x: left, y: originTop + TOP_UI });
    return {
      left: Math.round(topLeft.x),
      top: Math.round(topLeft.y),
      width: visible / zoom,
      height: (height - TOP_UI) / zoom,
      zoom,
    };
  }

  // 全览：把包含所有节点的区域缩放到视口里
  function fitCanvas() {
    flow.fitView({ padding: 0.18, includeHiddenNodes: false });
  }

  // 搜索框：按节点名称查找，回车依次跳到下一个匹配项并选中
  let lastSearch = "";
  let searchCursor = 0;
  function locateByTitle(keyword) {
    const query = String(keyword || "").trim().toLowerCase();
    if (!query) return false;
    if (query !== lastSearch) {
      lastSearch = query;
      searchCursor = 0;
    }
    const matches = nodes.value.filter((node) =>
      `${node.data?.title || ""} ${node.data?.label || ""}`.toLowerCase().includes(query)
    );
    if (!matches.length) return false;
    const target = matches[searchCursor % matches.length];
    searchCursor = (searchCursor + 1) % matches.length;
    flow.removeSelectedNodes?.();
    const found = flow.findNode(target.id);
    if (found) flow.addSelectedNodes([found]);
    focusNode(target.id);
    return true;
  }

  function onDblClick(event) {
    // 双击节点时不要新建
    if (event.target.closest(".vue-flow__node")) return;
    // 画布内的浮层（资产库面板、底部工具栏、agent 入口、菜单）双击都不该新建节点
    if (
      event.target.closest(
        ".library-dock, .canvas-tabbar, .agent-fab, .canvas-menu, .agent-panel"
      )
    )
      return;
    addNode(flow.screenToFlowCoordinate({ x: event.clientX, y: event.clientY }));
  }

  function onConnect(connection) {
    // 文本节点的入口只用于展示“运行产物来源”，不允许手动接线
    const targetNode = nodes.value.find((node) => node.id === connection.target);
    if (targetNode?.type === "text") return;

    justConnected = true;
    captureUndo(true);
    addEdge(
      connection.source,
      connection.sourceHandle,
      connection.target,
      connection.targetHandle
    );
    // 把上游媒体带进下游节点
    inheritMedia(connection.source, connection.target);
  }

  // 拉线时整块节点都是连接热区：鼠标压在节点身上就把预览线吸到该节点的默认端口。
  // 落点只认光标下的节点，不做端口半径吸附（App.vue 里 connection-radius 设为 0），
  // 否则光标离节点还有几十像素就会被端口吸过去
  function trackConnectPointer(event) {
    const start = flow.connectionStartHandle.value;
    const touch = event.touches?.[0];
    const target = touch
      ? document.elementFromPoint(touch.clientX, touch.clientY)
      : event.target;
    if (!start || !(target instanceof Element) || target.closest(".node-panel")) {
      connectSnap.value = null;
      return;
    }

    const nodeId = target.closest(".vue-flow__node")?.dataset.id;
    const node = nodeId && nodeId !== start.nodeId ? flow.findNode(nodeId) : null;
    const size = node?.dimensions;
    if (!node || !size?.width || !size?.height) {
      connectSnap.value = null;
      return;
    }

    // 文本节点不接受手动连线：拉线经过时既不吸附，也不显示预览线
    if (start.type === "source" && node.type === "text") {
      connectSnap.value = null;
      return;
    }

    // 从输出口往右拉吸附到目标的左侧入口，从输入口往左拉吸附到目标的右侧出口
    const toTarget = start.type === "source";
    connectSnap.value = {
      nodeId: node.id,
      x: toTarget ? node.computedPosition.x : node.computedPosition.x + size.width,
      y: node.computedPosition.y + size.height / 2,
      position: toTarget ? "left" : "right",
    };
  }

  // 拉线派生的下游节点只继承参数设置，不继承提示词：
  // 提示词就是工作流里第一个文本字段，复制后把它从参数里摘掉
  function inheritParamsOnly(params, workflow, apply) {
    const copy = JSON.parse(JSON.stringify(params || {}));
    const strip = (fields) => {
      const field = (fields || []).find(
        (item) => item.type === "textarea" || item.type === "text"
      );
      if (!field) return false;
      const bucket = copy[field.nodeId];
      if (!bucket || !(field.key in bucket)) return false;
      delete bucket[field.key];
      if (!Object.keys(bucket).length) delete copy[field.nodeId];
      return true;
    };
    const cached = cachedWorkflowFields(workflow);
    if (cached) {
      strip(cached);
      return copy;
    }
    // 字段定义还没加载过（节点没展开过）：补一次，拿到后再摘
    if (workflow) {
      loadWorkflowFields(workflow).then((fields) => {
        if (strip(fields)) apply?.();
      });
    }
    return copy;
  }

  function onConnectStart(payload) {
    connectStart = payload
      ? {
          nodeId: payload.nodeId,
          handleId: payload.handleId,
          handleType: payload.handleType,
        }
      : null;
    connectSnap.value = null;
    window.addEventListener("mousemove", trackConnectPointer);
    window.addEventListener("touchmove", trackConnectPointer, { passive: true });
  }

  function onConnectEnd(event) {
    const start = connectStart;
    connectStart = null;
    window.removeEventListener("mousemove", trackConnectPointer);
    window.removeEventListener("touchmove", trackConnectPointer);
    // 松手时可能已经不在节点上（只是被热区吸住了），把吸附到的节点一起带上
    const snappedNodeId = connectSnap.value?.nodeId;

    if (justConnected) {
      justConnected = false;
      return;
    }

    if (!start || !event || !(event.target instanceof Element)) return;

    // 落在节点主体、端口、或热区吸附范围里都视为连接；落在自己的端口上则什么都不做
    const dropNodeId =
      event.target.closest(".vue-flow__node")?.getAttribute("data-id") || snappedNodeId;
    if (dropNodeId === start.nodeId && event.target.closest(".vue-flow__handle")) return;
    if (dropNodeId && dropNodeId !== start.nodeId && flow.findNode(dropNodeId)) {
      // 文本节点只有输出端口：从别处拉线落在它身上时不建连线
      if (start.handleType === "source" && flow.findNode(dropNodeId)?.type === "text") return;
      captureUndo(true);
      if (start.handleType === "source") {
        addEdge(start.nodeId, start.handleId, dropNodeId, null);
        inheritMedia(start.nodeId, dropNodeId);
      } else {
        addEdge(dropNodeId, null, start.nodeId, start.handleId);
        inheritMedia(dropNodeId, start.nodeId);
      }
      return;
    }

    const id = addNode(
      flow.screenToFlowCoordinate({ x: event.clientX, y: event.clientY })
    );

    // 手动拉线新建的下游节点沿用上游选择的工作流和已填参数（提示词除外）
    // 新节点是增量加进 Vue Flow store 的，nodes.value 要等这一轮刷新后才有，这里直接查 store
    const upstream = flow.findNode(start.nodeId);
    const created = flow.findNode(id);
    if (created && upstream?.data.workflow) {
      created.data.workflow = upstream.data.workflow;
      created.data.params = inheritParamsOnly(upstream.data.params, upstream.data.workflow, () => {
        const node = flow.findNode(id);
        if (node) node.data.params = { ...node.data.params };
      });
      created.data.randomFields = JSON.parse(
        JSON.stringify(upstream.data.randomFields || {})
      );
    }

    if (start.handleType === "source") {
      addEdge(start.nodeId, start.handleId, id, null);
      inheritMedia(start.nodeId, id);
    } else {
      addEdge(id, null, start.nodeId, start.handleId);
      inheritMedia(id, start.nodeId);
    }
  }

  const offConnect = flow.onConnect(onConnect);
  const offConnectStart = flow.onConnectStart(onConnectStart);
  const offConnectEnd = flow.onConnectEnd(onConnectEnd);

  return {
    fitCanvas, focusNode, locateByTitle, onDblClick, trackConnectPointer,
    viewportEl, visibleRect,
    offConnect, offConnectStart, offConnectEnd,
  };
}
