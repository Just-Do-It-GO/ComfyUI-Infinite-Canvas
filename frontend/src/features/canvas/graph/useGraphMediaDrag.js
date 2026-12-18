// 画布上的素材拖放：把节点里的素材拖出去（落到画布生成新节点、落到资产库收藏、落到 agent 面板），
// 以及拖动期间的修饰键跟踪与节点拖拽开关。
import { onScopeDispose, ref } from "vue";
import { gestureHeld } from "../../../shared/keyboard/keymap.js";

export function useGraphMediaDrag({
  flow,
  nodes,
  layoutRevision,
  appendItems,
  appendItemsToShot,
  captureUndo,
  isTypingTarget,
}) {
  const mediaDropTarget = ref("");
  // 指针当前落在节点内部的哪个热区：{ kind: "pool" | "shot" | "timeline", nodeId, shotId? }
  // 节点据此点亮对应区域，和原生拖放的 dragover 高亮保持一致
  const mediaDragZone = ref(null);
  const mediaDrag = ref(null);
  // 修饰键拖素材时指针是否落在对话面板上：面板据此高亮，松手时接走这批素材
  const mediaDragOverAgent = ref(false);
  const MEDIA_DROP_TYPES = new Set(["timeline", "preprocess"]);
  let mediaDragSession = null;

  function mediaItemsOf(node) {
    const data = node?.data || {};
    const items = [];
    const push = (list) => {
      for (const item of list || []) {
        // 还没上传完的素材没有 ref，拷过去也用不了
        if (!item?.ref?.filename) continue;
        items.push(JSON.parse(JSON.stringify(item)));
      }
    };
    push(data.media);
    push(data.pool);
    for (const shot of data.shots || []) push(shot.media);
    return items;
  }

  // 指针落在哪个时间轴 / 预处理节点上
  function mediaDropNodeAt(clientX, clientY) {
    if (!Number.isFinite(clientX) || !Number.isFinite(clientY)) return "";
    for (const el of document.querySelectorAll(".vue-flow__node")) {
      const type = /vue-flow__node-(\w+)/.exec(el.className || "")?.[1] || "";
      if (!MEDIA_DROP_TYPES.has(type)) continue;
      const id = el.getAttribute("data-id") || "";
      if (!id) continue;
      const rect = el.getBoundingClientRect();
      if (
        clientX >= rect.left &&
        clientX <= rect.right &&
        clientY >= rect.top &&
        clientY <= rect.bottom
      ) {
        return id;
      }
    }
    return "";
  }

  // 节点内部的热区：预处理的分镜素材区 / 暂存池、时间线的素材暂存区。
  // 落点判断和原生拖放完全一致，直接按元素归属算，不再只认整个节点
  function mediaDropZoneAt(clientX, clientY) {
    const hit = document.elementFromPoint(clientX, clientY);
    if (!hit?.closest) return null;
    const nodeEl = hit.closest(".vue-flow__node");
    const nodeId = nodeEl?.getAttribute("data-id") || "";
    if (!nodeId) return null;
    const shotEl = hit.closest(".pp-shot-media");
    if (shotEl) return { kind: "shot", nodeId, shotId: shotEl.dataset.shotId || "" };
    if (hit.closest(".pp-pool")) return { kind: "pool", nodeId };
    if (hit.closest(".tl-bin")) return { kind: "timeline", nodeId };
    return null;
  }

  // 按坐标反查节点：多选后 Vue Flow 会在选中区域上盖一层 .vue-flow__nodesselection，
  // 指针落在它上面时拿不到节点元素，只能按节点矩形命中
  function nodeIdAtPoint(clientX, clientY) {
    let hit = "";
    for (const el of document.querySelectorAll(".vue-flow__node")) {
      const id = el.getAttribute("data-id") || "";
      if (!id) continue;
      const rect = el.getBoundingClientRect();
      if (
        clientX >= rect.left &&
        clientX <= rect.right &&
        clientY >= rect.top &&
        clientY <= rect.bottom
      ) {
        hit = id;
      }
    }
    return hit;
  }

  // 命中检测比较重（elementFromPoint + 遍历节点矩形），影子跟手只改坐标，
  // 热区 / 落点每帧最多算一次，避免拖着走的时候掉帧、影子落后于指针
  let hitFrame = 0;
  let hitPoint = null;
  // 指针手势没有原生拖放自带的系统光标，拖动期间给根节点挂一个类，
  // 由全局样式把光标切成「复制」（箭头带 + 号）
  function setGhostCursor(on) {
    document.documentElement.classList.toggle("ic-media-dragging", !!on);
  }

  function flushHitTest() {
    hitFrame = 0;
    const point = hitPoint;
    if (!point || !mediaDragSession) return;
    const { x, y } = point;
    // 落在对话面板 / 资产库收藏区上时不算节点落点：它们盖住的节点不该被高亮，
    // 松手也交给各自的面板接走（见 onMediaDragEnd）
    const hit = document.elementFromPoint(x, y);
    const overAgent = !!hit?.closest?.(".agent-panel");
    // 高亮只认输入框：拖到面板其他区域不点亮输入区，松手也不添加
    const overInput = !!hit?.closest?.(".ap-input");
    const overCollect = !!hit?.closest?.(".manage-tree, .manage-grid");
    if (mediaDragOverAgent.value !== overInput) mediaDragOverAgent.value = overInput;
    // 收藏区高亮：HTML5 拖放靠 dragover 自己点亮，指针手势没有这个事件，
    // 这里按落点算出目标分类（和资产库的 GRID_DROP 同一套标记）再通知面板
    const rowEl = hit?.closest?.(".tree-row");
    const collectKey = rowEl
      ? rowEl.dataset.rowPath || ""
      : hit?.closest?.(".manage-grid")
        ? "__grid__"
        : "";
    const session = mediaDragSession;
    if (session.collectKey !== collectKey) {
      session.collectKey = collectKey;
      window.dispatchEvent(
        new CustomEvent("infinite-canvas:library-collect-hover", { detail: { key: collectKey } })
      );
    }
    const id = overAgent || overCollect
      ? ""
      : mediaDropNodeAt(x, y) || nodeIdAtPoint(x, y);
    if (mediaDropTarget.value !== id) mediaDropTarget.value = id;
    // 节点内部热区只在切换时写一次，避免每帧都触发节点重渲染
    const zone = overAgent || overCollect ? null : mediaDropZoneAt(x, y);
    const zoneKey = zone ? `${zone.kind}:${zone.nodeId}:${zone.shotId || ""}` : "";
    if (session.zoneKey !== zoneKey) {
      session.zoneKey = zoneKey;
      mediaDragZone.value = zone;
    }
  }

  function onMediaDragMove(event) {
    const session = mediaDragSession;
    if (!session) return;
    if (!session.moved) {
      if (Math.hypot(event.clientX - session.x, event.clientY - session.y) < 4) return;
      session.moved = true;
      mediaDrag.value = { x: event.clientX, y: event.clientY, ...session.ghost };
      setGhostCursor(true);
    }
    mediaDrag.value.x = event.clientX;
    mediaDrag.value.y = event.clientY;
    hitPoint = { x: event.clientX, y: event.clientY };
    if (!hitFrame) hitFrame = requestAnimationFrame(flushHitTest);
  }

  function onMediaDragEnd(event) {
    const session = mediaDragSession;
    mediaDragSession = null;
    window.removeEventListener("pointermove", onMediaDragMove, true);
    window.removeEventListener("pointerup", onMediaDragEnd, true);
    if (hitFrame) {
      cancelAnimationFrame(hitFrame);
      hitFrame = 0;
    }
    hitPoint = null;
    setGhostCursor(false);
    let dropId = mediaDropTarget.value;
    let zone = mediaDragZone.value;
    let overAgent = mediaDragOverAgent.value;
    let overInput = mediaDragOverAgent.value;
    let collectKey = session?.collectKey || "";
    let pos = mediaDrag.value ? { x: mediaDrag.value.x, y: mediaDrag.value.y } : null;
    // 以松手位置为准重新判定落点：最后一次 pointermove 可能还在区域外，
    // 原生拖放的 drop 也是按松手位置算的
    if (Number.isFinite(event?.clientX) && Number.isFinite(event?.clientY)) {
      pos = { x: event.clientX, y: event.clientY };
      const hit = document.elementFromPoint(event.clientX, event.clientY);
      overAgent = !!hit?.closest?.(".agent-panel");
      overInput = !!hit?.closest?.(".ap-input");
      const overCollect = !!hit?.closest?.(".manage-tree, .manage-grid");
      dropId = overAgent || overCollect
        ? ""
        : mediaDropNodeAt(event.clientX, event.clientY) ||
          nodeIdAtPoint(event.clientX, event.clientY);
      zone = overAgent || overCollect ? null : mediaDropZoneAt(event.clientX, event.clientY);
      const rowEl = hit?.closest?.(".tree-row");
      collectKey = rowEl
        ? rowEl.dataset.rowPath || ""
        : hit?.closest?.(".manage-grid")
          ? "__grid__"
          : "";
    }
    // 手势结束：把分类高亮撤掉
    if (collectKey) {
      window.dispatchEvent(
        new CustomEvent("infinite-canvas:library-collect-hover", { detail: { key: "" } })
      );
    }
    mediaDropTarget.value = "";
    mediaDragZone.value = null;
    mediaDragOverAgent.value = false;
    mediaDrag.value = null;
    if (!session?.moved || !pos) return;
    // 拖到对话面板：只有落在输入框上才把这批素材交给面板当附件；
    // 面板其他区域不添加也不建节点，直接忽略。画布上始终不新建节点
    if (overAgent) {
      if (overInput) {
        window.dispatchEvent(
          new CustomEvent("infinite-canvas:agent-attach", { detail: { items: session.items } })
        );
      }
      return;
    }
    // 拖到资产库的「收藏资产」上：交给收藏面板，按落点判断落到哪个分类
    const hit = document.elementFromPoint(pos.x, pos.y);
    if (hit?.closest?.(".manage-tree, .manage-grid")) {
      window.dispatchEvent(
        new CustomEvent("infinite-canvas:library-collect", {
          detail: { items: session.items, x: pos.x, y: pos.y },
        })
      );
      return;
    }
    if (!dropId) return;
    // 落在预处理分镜素材区：直接进这个分镜，和从资产库 / 系统文件拖进分镜一致
    if (zone?.kind === "shot" && zone.shotId) {
      captureUndo(true);
      appendItemsToShot(zone.nodeId, zone.shotId, session.items);
      return;
    }
    const targetNode = nodes.value.find((node) => node.id === dropId);
    if (!targetNode) return;
    const existing = new Set(
      [...(targetNode.data.media || []), ...(targetNode.data.pool || [])].map((item) => item.id)
    );
    const items = session.items.filter((item) => {
      if (existing.has(item.id)) return false;
      existing.add(item.id);
      return true;
    });
    if (!items.length) return;
    captureUndo(true);
    appendItems(dropId, items);
  }

  // 选框 / 素材影子这两个手势按住修饰键期间禁止拖动节点：
  // 否则节点会跟着鼠标跑，和选框、影子抢画面。
  // 用 loose 比较（只要求"包含"），按住 Shift 再补按 Alt 不会把状态抖掉
  function setNodesDraggable(on) {
    if (!flow.nodesDraggable) return;
    if (flow.nodesDraggable.value !== on) flow.nodesDraggable.value = on;
  }

  const MODIFIER_KEYS = new Set(["Shift", "Control", "Alt", "Meta", "OS", "AltGraph"]);
  const dragLockHeld = (event) =>
    gestureHeld("canvas.selectBox", event, true) || gestureHeld("canvas.mediaGhost", event, true);

  function onModifierKeyDown(event) {
    if (!MODIFIER_KEYS.has(event.key)) return;
    if (dragLockHeld(event)) setNodesDraggable(false);
  }

  function onModifierKeyUp(event) {
    if (!MODIFIER_KEYS.has(event.key)) return;
    // 松开时 event 上的修饰键状态已经是新的了，直接按当前状态重算
    if (!dragLockHeld(event)) setNodesDraggable(true);
  }

  function onModifierBlur() {
    setNodesDraggable(true);
  }

  window.addEventListener("keydown", onModifierKeyDown, true);
  window.addEventListener("keyup", onModifierKeyUp, true);
  window.addEventListener("blur", onModifierBlur);

  // 在节点上按下修饰键开始拖：只有超过 4px 才算拖动，纯粹点选不受影响
  function onMediaDragPointerDown(event) {
    if (!gestureHeld("canvas.mediaGhost", event) || event.button !== 0 || mediaDragSession) return;
    if (isTypingTarget(event.target)) return;
    const el = event.target instanceof Element ? event.target.closest(".vue-flow__node") : null;
    // 多选后盖在选区上的 .vue-flow__nodesselection 会接走 pointerdown，这里按坐标兜底
    if (!el && !(event.target instanceof Element && event.target.closest(".vue-flow"))) return;
    // 节点里的按钮、输入框、时间轴/暂存区内部拖拽保持原有行为
    if (
      event.target.closest?.(
        "button, input, textarea, select, .nodrag, .vue-flow__handle, .tl-bin, .pp-pool"
      )
    ) {
      return;
    }
    const id = el?.getAttribute("data-id") || nodeIdAtPoint(event.clientX, event.clientY);
    const clicked = nodes.value.find((node) => node.id === id);
    if (!clicked) return;
    const selected = flow.getSelectedNodes.value || [];
    const group =
      selected.length > 1 && selected.some((node) => node.id === id)
        ? selected
            .map((node) => nodes.value.find((item) => item.id === node.id))
            .filter(Boolean)
        : [clicked];
    const items = [];
    const seen = new Set();
    for (const node of group) {
      for (const item of mediaItemsOf(node)) {
        if (seen.has(item.id)) continue;
        seen.add(item.id);
        items.push(item);
      }
    }
    if (!items.length) return;
    // 影子最多取前三张缩略图，和资产库多图拖拽保持同一套观感
    const thumbs = items.slice(0, 3).map((item) =>
      item.thumbUrl || (item.kind === "video" ? "" : item.url || "")
    );
    mediaDragSession = {
      x: event.clientX,
      y: event.clientY,
      items,
      moved: false,
      ghost: {
        count: items.length,
        thumbs,
      },
    };
    window.addEventListener("pointermove", onMediaDragMove, true);
    window.addEventListener("pointerup", onMediaDragEnd, true);
  }

  window.addEventListener("pointerdown", onMediaDragPointerDown, true);

  // 拖动开始前存一份位置，拖动结束写回坐标，撤销才能退回原位
  const offNodeDragStart = flow.onNodeDragStart(() => captureUndo(true));

  // 拖动结束后把坐标写回节点数据：Vue Flow 只在内部状态里更新位置，
  // 不写回来导出的画布就还是创建时的坐标
  const offNodeDragStop = flow.onNodeDragStop((payload) => {
    const dragged = payload?.nodes?.length
      ? payload.nodes
      : payload?.node
        ? [payload.node]
        : [];
    for (const item of dragged) {
      const target = nodes.value.find((node) => node.id === item.id);
      if (target && item.position) {
        target.position = { x: item.position.x, y: item.position.y };
      }
    }
    // 坐标不在保存签名里逐帧比较（1000 个节点时拖拽每帧都要序列化一次），
    // 拖动结束后用一个版本号通知自动保存
    layoutRevision.value += 1;
  });

  // 端口是否已连线：在这里一次汇总成 Set，
  // 否则每个节点都要自己 some() 扫一遍全部连线（N 个节点 × E 条连线）

  // 拖拽回调整体随作用域释放：别处（运行态模块）的清理不再负责这两个
  onScopeDispose(() => {
    offNodeDragStart();
    offNodeDragStop();
    if (hitFrame) cancelAnimationFrame(hitFrame);
    setGhostCursor(false);
  });

  return { mediaDropTarget, mediaDragZone, mediaDrag, mediaDragOverAgent, setNodesDraggable };
}
