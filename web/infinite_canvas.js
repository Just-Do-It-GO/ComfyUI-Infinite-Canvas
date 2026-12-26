import { app } from "/scripts/app.js";

const BTN_ID = "infinite-canvas-fab";
const MODAL_ID = "infinite-canvas-modal";
const STYLE_ID = "infinite-canvas-style";
const LOG = "[Infinite-Canvas]";
const READY_FLAG = "__INFINITE_CANVAS_READY__";

const LABEL = "Infinite-Canvas";
// ComfyUI 设置面板里的入口开关（默认显示）
const SETTING_ID = "InfiniteCanvas.ShowEntry";
const SETTING_LABEL = "Show Infinite-Canvas Entry";
// 开机自动进画布开关（默认开启）
const AUTO_ENTER_SETTING_ID = "InfiniteCanvas.AutoEnter";
const AUTO_ENTER_SETTING_LABEL = "Open Infinite-Canvas on Startup";
// 本标签页内手动退出过画布的标记：有它就不再自动进
const AUTO_EXIT_KEY = "infinite-canvas-auto-exited";
// 入口位置记忆（拖拽后可移动）
const POS_KEY = "infinite-canvas-fab-pos";
const POS_API = "/infinite_canvas/api/fab-position";
// 内嵌原生工作流编辑器模式：由画布弹出的 iframe 以 ?infinite-canvas-editor=1 打开
const EDITOR_MODE = new URLSearchParams(window.location.search).has("infinite-canvas-editor");
const BTN_SIZE = 44;
const EDGE_GAP = 6;

// 入口图标：四宫格画布
const ICON_PATHS = `
  <rect x="3" y="3" width="18" height="18" rx="4" fill="none"
    stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></rect>
  <path d="M12 3v18M3 12h18" fill="none" stroke="currentColor" stroke-width="2"
    stroke-linecap="round" stroke-linejoin="round"></path>`;

// 弹窗页面地址：Vue 构建产物，由后端静态路由托管
const PAGE_CANDIDATES = ["/infinite_canvas/app/index.html"];

let resolvedPageUrl = null;
let buttonEl = null;

function injectStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
/* 右侧悬浮入口：圆形按钮，可拖拽到任意位置 */
#${BTN_ID} {
  position: fixed;
  z-index: 20000;
  display: flex;
  align-items: center;
  justify-content: center;
  width: ${BTN_SIZE}px;
  height: ${BTN_SIZE}px;
  padding: 0;
  border: 1px solid var(--border-color, rgba(255, 255, 255, 0.14));
  border-radius: 50%;
  background: var(--comfy-menu-bg, #202020);
  color: var(--input-text, #d8d8dc);
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.45);
  cursor: grab;
  touch-action: none;
  user-select: none;
  transition: transform 0.16s ease, background 0.16s ease, color 0.16s ease,
    box-shadow 0.16s ease;
}
#${BTN_ID}:hover {
  transform: translateY(-1px) scale(1.06);
  background: rgba(255, 255, 255, 0.12);
  color: #fff;
  box-shadow: 0 10px 26px rgba(0, 0, 0, 0.55);
}
/* 拖拽中：跟随指针移动，不保留悬停放大 */
#${BTN_ID}.ic-dragging {
  cursor: grabbing;
  transform: none;
  transition: none;
}
#${BTN_ID}:active { transform: scale(0.97); }
#${BTN_ID} svg { pointer-events: none; }

#${MODAL_ID} {
  position: fixed;
  inset: 0;
  z-index: 100000;
  display: none;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.6);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
}
#${MODAL_ID}.ic-open { display: flex; }
#${MODAL_ID} .ic-panel {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: var(--comfy-menu-bg, #202020);
}
#${MODAL_ID} .ic-frame {
  flex: 1 1 auto;
  width: 100%;
  height: 100%;
  border: 0;
  background: #181818;
}
`;
  document.head.appendChild(style);
}

// ---- 弹窗 ----

function openModal() {
  const overlay = document.getElementById(MODAL_ID) || buildModal();
  installTitleLock();
  setLockedTitle("Infinite-Canvas - ComfyUI");
  overlay.classList.add("ic-open");
  const frame = overlay.querySelector(".ic-frame");
  resolvePageUrl().then((url) => {
    // 带时间戳，避免缓存，方便改完 index.html 立即看到效果
    frame.src = `${url}?t=${Date.now()}`;
  });
}

function closeModal() {
  const overlay = document.getElementById(MODAL_ID);
  if (!overlay) return;
  // 用户主动退出画布时记下来：本标签页内刷新也不再自动进画布
  setAutoExitFlag();
  unlockTitle();
  overlay.classList.remove("ic-open");
  const frame = overlay.querySelector(".ic-frame");
  if (frame) frame.src = "about:blank";
}

// 画布内的右下角菜单点「退出画布」时通知这里关闭弹窗
window.addEventListener("message", (event) => {
  if (event.origin !== window.location.origin) return;
  if (!event.data || event.data.type !== "infinite-canvas:close") return;
  closeModal();
});

function buildModal() {
  const overlay = document.createElement("div");
  overlay.id = MODAL_ID;
  overlay.innerHTML = `
<div class="ic-panel">
  <iframe
    class="ic-frame"
    title="Infinite-Canvas"
    src="about:blank"
    allow="clipboard-write; clipboard-read"
  ></iframe>
</div>`;

  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && overlay.classList.contains("ic-open")) closeModal();
  });

  document.body.appendChild(overlay);
  return overlay;
}

async function resolvePageUrl() {
  if (resolvedPageUrl) return resolvedPageUrl;
  for (const url of PAGE_CANDIDATES) {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (res.ok) {
        resolvedPageUrl = url;
        return url;
      }
    } catch (err) {
      // 尝试下一个候选地址
    }
  }
  resolvedPageUrl = PAGE_CANDIDATES[0];
  return resolvedPageUrl;
}

// ---- 入口开关 ----

// 新版前端走 extensionManager，旧版走 app.ui.settings；都取不到时返回 fallback
function readSetting(id, fallback) {
  try {
    const value = app.extensionManager?.setting?.get?.(id);
    if (typeof value === "boolean") return value;
  } catch {
    // 新版接口不可用，继续尝试旧接口
  }
  try {
    const value = app.ui?.settings?.getSettingValue?.(id, fallback);
    if (typeof value === "boolean") return value;
  } catch {
    // 旧接口也不可用时按默认值
  }
  return fallback;
}

function entryEnabled() {
  return readSetting(SETTING_ID, true);
}

// 开机自动进画布，默认开启
function autoEnterEnabled() {
  return readSetting(AUTO_ENTER_SETTING_ID, true);
}

// 悬浮按钮可见性：入口开关打开、或自动进画布打开（夺舍时总得留个手动入口）
function fabVisible() {
  return entryEnabled() || autoEnterEnabled();
}

function registerSetting() {
  // 面板按 id 第二段字母序排分组，AutoEnter 会排在 ShowEntry 前面，
  // 这是 ComfyUI 自己的排序规则，不跟它较劲了
  try {
    app.ui?.settings?.addSetting?.({
      id: SETTING_ID,
      name: SETTING_LABEL,
      type: "boolean",
      defaultValue: true,
      tooltip: "关闭后隐藏页面右侧的画布入口，可在此（设置 → 其他）重新打开；「启动时自动进入画布」开启期间入口始终显示",
      onChange(value) {
        if (value || autoEnterEnabled()) mountButton();
        else unmountButton();
      },
    });
  } catch (err) {
    // 注册失败不影响入口本身，只是设置面板里没有这个开关
    console.warn(LOG, "注册设置项失败", err);
  }
  try {
    app.ui?.settings?.addSetting?.({
      id: AUTO_ENTER_SETTING_ID,
      name: AUTO_ENTER_SETTING_LABEL,
      type: "boolean",
      defaultValue: true,
      tooltip:
        "打开后每次启动 ComfyUI 自动进入无限画布；手动退出后本标签页内不再自动进入，新开标签页仍会进入",
      onChange(value) {
        if (value) {
          // 不立即弹窗，只清掉本标签页的退出标记、保证手动入口在，
          // 下次启动 ComfyUI 时自动进入生效
          clearAutoExitFlag();
          mountButton();
        }
      },
    });
  } catch (err) {
    console.warn(LOG, "注册自动进入设置项失败", err);
  }
}

// ---- 自动进入 ----

function hasAutoExitFlag() {
  try {
    return sessionStorage.getItem(AUTO_EXIT_KEY) === "1";
  } catch {
    // 浏览器禁用存储时按「没退出过」处理
    return false;
  }
}

function setAutoExitFlag() {
  try {
    sessionStorage.setItem(AUTO_EXIT_KEY, "1");
  } catch {
    // 忽略
  }
}

function clearAutoExitFlag() {
  try {
    sessionStorage.removeItem(AUTO_EXIT_KEY);
  } catch {
    // 忽略
  }
}

// 页面加载时：开关打开且本标签页没手动退出过 → 自动进画布
function maybeAutoEnter() {
  if (!autoEnterEnabled()) return;
  if (hasAutoExitFlag()) {
    console.log(LOG, "本标签页已手动退出过，跳过自动进入");
    return;
  }
  console.log(LOG, "自动进入画布");
  openModal();
}

// ---- 悬浮入口 ----

// 默认贴在页面右侧、约 58% 高度，避开顶栏与右下角缩放控件
function defaultPosition() {
  return {
    left: window.innerWidth - BTN_SIZE - 18,
    top: Math.round(window.innerHeight * 0.58),
  };
}

// 位置限制在可视区域内，窗口缩小后也不会跑到屏幕外
function clampPosition(pos) {
  const maxLeft = Math.max(EDGE_GAP, window.innerWidth - BTN_SIZE - EDGE_GAP);
  const maxTop = Math.max(EDGE_GAP, window.innerHeight - BTN_SIZE - EDGE_GAP);
  return {
    left: Math.min(Math.max(pos.left, EDGE_GAP), maxLeft),
    top: Math.min(Math.max(pos.top, EDGE_GAP), maxTop),
  };
}

// 按比例存位置（fx/fy 是按钮左上角占视口的比例），换屏幕尺寸也能落在相近位置
function positionToFraction(pos) {
  return {
    fx: window.innerWidth ? pos.left / window.innerWidth : 0,
    fy: window.innerHeight ? pos.top / window.innerHeight : 0,
    ts: Date.now(),
  };
}

function fractionToPosition(data) {
  return clampPosition({
    left: data.fx * window.innerWidth,
    top: data.fy * window.innerHeight,
  });
}

function readLocalPosition() {
  try {
    const saved = JSON.parse(localStorage.getItem(POS_KEY) || "null");
    if (!saved) return null;
    if (Number.isFinite(saved.fx) && Number.isFinite(saved.fy)) return saved;
    // 兼容旧版本存的像素位置
    if (Number.isFinite(saved.left) && Number.isFinite(saved.top)) {
      return positionToFraction(saved);
    }
  } catch {
    // 位置数据损坏就当作没有存过
  }
  return null;
}

function writeLocalPosition(data) {
  try {
    localStorage.setItem(POS_KEY, JSON.stringify(data));
  } catch {
    // 浏览器禁用存储时忽略，后端仍会记住位置
  }
}

function applyPosition(pos) {
  if (!buttonEl) return null;
  const next = clampPosition(pos);
  buttonEl.style.left = `${next.left}px`;
  buttonEl.style.top = `${next.top}px`;
  return next;
}

function currentPosition() {
  return {
    left: parseFloat(buttonEl?.style.left) || 0,
    top: parseFloat(buttonEl?.style.top) || 0,
  };
}

// 拖拽结束：本地立即记住，同时写回后端，换浏览器/设备也能恢复
function savePosition(pos) {
  const data = positionToFraction(pos);
  writeLocalPosition(data);
  fetch(POS_API, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  }).catch(() => {});
}

// 打开页面时恢复上次位置：本地优先，再用后端较新的记录覆盖
async function restorePosition() {
  const local = readLocalPosition();
  applyPosition(local ? fractionToPosition(local) : defaultPosition());

  try {
    const res = await fetch(POS_API, { cache: "no-store" });
    if (!res.ok) return;
    const remote = (await res.json())?.fab_position;
    if (!remote || !Number.isFinite(remote.fx) || !Number.isFinite(remote.fy)) return;
    // 后端记录比本地新（比如换了设备拖过位置）才覆盖
    if (local && (remote.ts || 0) <= (local.ts || 0)) return;
    const data = { fx: remote.fx, fy: remote.fy, ts: remote.ts || 0 };
    writeLocalPosition(data);
    applyPosition(fractionToPosition(data));
  } catch {
    // 后端不可用时只用本地位置
  }
}

function bindDrag(btn) {
  let drag = null;
  let dragged = false;
  let lastPos = null;

  btn.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const rect = btn.getBoundingClientRect();
    drag = { pointerId: e.pointerId, startX: rect.left, startY: rect.top, x: e.clientX, y: e.clientY };
    dragged = false;
    lastPos = { left: rect.left, top: rect.top };
    btn.setPointerCapture(e.pointerId);
  });

  btn.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.pointerId) return;
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    // 小于 4px 的抖动算点击，不算拖拽
    if (!dragged && Math.hypot(dx, dy) < 4) return;
    if (!dragged) {
      dragged = true;
      btn.classList.add("ic-dragging");
    }
    lastPos = applyPosition({ left: drag.startX + dx, top: drag.startY + dy }) || lastPos;
  });

  const finish = (e) => {
    if (!drag || e.pointerId !== drag.pointerId) return;
    drag = null;
    btn.releasePointerCapture?.(e.pointerId);
    btn.classList.remove("ic-dragging");
    // 拖过位置就记住，没拖动就是一次普通点击
    if (dragged) savePosition(lastPos || currentPosition());
    else openModal();
  };
  btn.addEventListener("pointerup", finish);
  btn.addEventListener("pointercancel", finish);

  // 键盘操作：聚焦后回车/空格也能打开
  btn.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openModal();
    }
  });
}

function mountButton() {
  if (buttonEl?.isConnected) return true;

  const btn = document.createElement("button");
  btn.id = BTN_ID;
  btn.type = "button";
  btn.title = `${LABEL}（可拖动）`;
  btn.setAttribute("aria-label", LABEL);
  btn.innerHTML = `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">${ICON_PATHS}</svg>`;

  document.body.appendChild(btn);
  buttonEl = btn;
  applyPosition(defaultPosition());
  restorePosition();
  bindDrag(btn);

  // 兜底：清掉可能存在的重复实例
  document.querySelectorAll(`[id="${BTN_ID}"]`).forEach((n) => {
    if (n !== btn) n.remove();
  });

  console.log(LOG, "悬浮入口已挂载");
  return true;
}

// 关掉开关时只移除入口，已经打开的画布保持原样
function unmountButton() {
  if (!buttonEl) return;
  buttonEl.remove();
  buttonEl = null;
}

function onKeyDown(e) {
  if (e.key === "Escape") closeModal();
}

// ---- 内嵌原生工作流编辑器模式 ----
// 锁定浏览器标签标题，避免 ComfyUI 0.50.0 每次 loadGraphData 都新建
// 「Unsaved Workflow (N).json」临时工作流并把标签标题改成递增编号。
let titleLockInstalled = false;
let titleOriginalDescriptor = null;
let lockedTitle = "Infinite-Canvas - ComfyUI";
function installTitleLock() {
  if (titleLockInstalled) return;
  titleLockInstalled = true;
  try {
    const desc =
      Object.getOwnPropertyDescriptor(Document.prototype, "title")
      || Object.getOwnPropertyDescriptor(document, "title");
    if (desc && desc.get && desc.set) {
      titleOriginalDescriptor = desc;
      Object.defineProperty(document, "title", {
        configurable: true,
        get() {
          return lockedTitle;
        },
        set() {
          // 由 setLockedTitle 统一维护，忽略 ComfyUI 内部对 Unsaved Workflow (N) 的写入
        },
      });
    }
  } catch (err) {
    console.warn(LOG, "锁定浏览器标签标题失败", err);
  }
  document.title = lockedTitle;
}
function unlockTitle() {
  if (!titleLockInstalled) return;
  titleLockInstalled = false;
  if (titleOriginalDescriptor) {
    try {
      Object.defineProperty(document, "title", titleOriginalDescriptor);
    } catch (_) {}
    titleOriginalDescriptor = null;
  }
}
function setLockedTitle(title) {
  lockedTitle = title || "Infinite-Canvas - ComfyUI";
  document.title = lockedTitle;
}

// 画布侧弹出一个指向 /?infinite-canvas-editor=1 的 iframe，
// 这里把 ComfyUI 原生节点图编辑器桥接给父页面：加载 UI 工作流、保存并回传。
function setupEditorBridge() {
  // 标题栏与「关闭 / 保存并应用到画布」按钮由父页面 WorkflowEditorModal 提供，
  // 这里不再重复注入一层横条，只保留桥接与 Ctrl+S。
  const style = document.createElement("style");
  style.id = "infinite-canvas-editor-style";
  style.textContent = `
    html, body { height: 100%; overflow: hidden; }
    #vue-app { height: 100% !important; }
    /* 编辑器 iframe 首帧隐藏 ComfyUI 启动 logo/loading 页 */
    #splash-loader { display: none !important; }
    /* 编辑器模式隐藏 ComfyUI 的多工作流标签栏，避免堆积 Unsaved Workflow 标签，
       当前编辑的工作流名称由父页面顶栏显示 */
    .workflow-tabs-container { display: none !important; }
  `;
  document.head.appendChild(style);

  let editorName = "";
  let fitTimer = null;
  let loadToken = 0;

  installTitleLock();
  const updateEditorTitle = () => {
    setLockedTitle(
      editorName
        ? `编辑原生工作流：${editorName} - ComfyUI`
        : "编辑原生工作流 - ComfyUI"
    );
  };
  updateEditorTitle();

  // 编辑器模式下屏蔽 ComfyUI 启动时的「自动恢复上次工作流 / 加载空白工作流」，
  // 否则该异步加载会覆盖 postMessage 送进来的目标工作流，导致所有卡片都打开同一个。
  const originalLoadGraphData = typeof app.loadGraphData === "function"
    ? app.loadGraphData.bind(app)
    : null;
  let allowGraphLoad = false;
  if (originalLoadGraphData) {
    app.loadGraphData = async (...args) => {
      if (!allowGraphLoad) return undefined;
      return originalLoadGraphData(...args);
    };
  }

  const post = (data) => {
    try {
      window.parent.postMessage(data, window.location.origin);
    } catch (err) {
      console.warn(LOG, "回传编辑器消息失败", err);
    }
  };

  // 尽量沿用工作流自带的 extra.ds（与原版 ComfyUI 打开时一致的缩放和位置）；
  // 只有当原视图在当前 iframe 里看不到节点（原环境保存的偏移与节点坐标不匹配）时，
  // 才按节点包围盒重新适配，避免出现「空白画布」。
  function fitEditorView(savedDs) {
    try {
      const nodes = app.graph?._nodes || [];
      const ds = app.canvas?.ds;
      const el = app.canvasEl;
      if (!nodes.length || !ds || !el) return;
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (!w || !h) return;

      const visibleCount = (scale, offset) =>
        nodes.filter((node) => {
          const pos = node.pos || [0, 0];
          const size = node.size || [0, 0];
          const cx = (pos[0] + size[0] / 2) * scale + offset[0];
          const cy = (pos[1] + size[1] / 2) * scale + offset[1];
          return cx >= 0 && cx <= w && cy >= 0 && cy <= h;
        }).length;

      if (
        savedDs &&
        Number.isFinite(savedDs.scale) &&
        Array.isArray(savedDs.offset) &&
        savedDs.offset.length >= 2
      ) {
        const scale = Math.min(2, Math.max(0.1, savedDs.scale));
        const offset = [savedDs.offset[0], savedDs.offset[1]];
        if (visibleCount(scale, offset) >= Math.min(3, nodes.length)) {
          ds.scale = scale;
          ds.offset = offset;
          app.canvas.setDirty?.(true, true);
          return;
        }
      }

      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (const node of nodes) {
        const pos = node.pos || [0, 0];
        const size = node.size || [0, 0];
        minX = Math.min(minX, pos[0]);
        minY = Math.min(minY, pos[1]);
        maxX = Math.max(maxX, pos[0] + size[0]);
        maxY = Math.max(maxY, pos[1] + size[1]);
      }
      if (!Number.isFinite(minX)) return;
      const scale = Math.min(
        (w - 32) / Math.max(1, maxX - minX),
        (h - 32) / Math.max(1, maxY - minY),
        1
      );
      ds.scale = Math.max(0.1, scale);
      ds.offset = [16 - minX * ds.scale, 16 - minY * ds.scale];
      app.canvas.setDirty?.(true, true);
    } catch (err) {
      console.warn(LOG, "适配编辑器视图失败", err);
    }
  }

  async function save() {
    try {
      const graph = app.graph?.serialize?.();
      if (!graph || !Array.isArray(graph.nodes)) throw new Error("无法读取当前节点图");
      post({ type: "infinite-canvas:workflow-saved", name: editorName, workflow: graph });
    } catch (err) {
      post({ type: "infinite-canvas:editor-error", message: String(err?.message || err) });
    }
  }

  document.addEventListener(
    "keydown",
    (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        e.stopPropagation();
        save();
      }
    },
    true
  );

  window.addEventListener("message", async (event) => {
    if (event.origin !== window.location.origin || event.source !== window.parent) return;
    const data = event.data;
    if (!data) return;
    if (data.type === "infinite-canvas:request-save") {
      save();
      return;
    }
    if (data.type !== "infinite-canvas:load-workflow") return;
    const token = ++loadToken;
    if (fitTimer) {
      clearTimeout(fitTimer);
      fitTimer = null;
    }
    editorName = data.name || "";
    updateEditorTitle();
    let savedDs = null;
    try {
      if (originalLoadGraphData) {
        allowGraphLoad = true;
        try {
          const payload = { ...data.workflow };
          savedDs = payload.extra?.ds || null;
          if (payload.extra && payload.extra.ds) {
            payload.extra = { ...payload.extra };
            delete payload.extra.ds;
          }
          // restore_view=false：先不恢复视图，由 fitEditorView 判断原视图是否可用
          await originalLoadGraphData(payload, true, false);
          // 等待 ComfyUI 的 graphLoadQueue 彻底排空，避免仍在排队的启动恢复覆盖本图
          if (app.graphLoadQueue) await app.graphLoadQueue;
        } finally {
          allowGraphLoad = false;
        }
      }
      // 等两帧让节点与 canvas 尺寸稳定，再恢复原视图（不可见时才适配全图）
      await new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve))
      );
      if (token !== loadToken) return;
      fitEditorView(savedDs);
      fitTimer = setTimeout(() => {
        fitTimer = null;
        if (token === loadToken) fitEditorView(savedDs);
      }, 300);
      post({ type: "infinite-canvas:workflow-loaded", name: editorName });
    } catch (err) {
      if (token !== loadToken) return;
      post({ type: "infinite-canvas:editor-error", message: String(err?.message || err) });
    }
  });

  // 稍等 ComfyUI 启动恢复流程走完，再通知父页面加载目标工作流（双保险）
  setTimeout(() => {
    post({ type: "infinite-canvas:editor-ready" });
    console.log(LOG, "内嵌工作流编辑器已就绪");
  }, 400);
}

app.registerExtension({
  name: "ComfyUI.InfiniteCanvas",

  setup() {
    if (EDITOR_MODE) {
      setupEditorBridge();
      return;
    }
    // 防止该模块被前端加载两次时注入两个入口
    if (window[READY_FLAG]) {
      console.log(LOG, "已初始化，跳过重复注入");
      return;
    }
    window[READY_FLAG] = true;

    // 顶层标签页固定显示画布名称；打开内嵌编辑器时由画布 iframe 通知切换为当前工作流名
    installTitleLock();
    setLockedTitle("Infinite-Canvas - ComfyUI");
    window.addEventListener("message", (event) => {
      if (event.origin !== window.location.origin) return;
      if (event.data?.type === "infinite-canvas:editor-title") {
        setLockedTitle(event.data.title);
      }
    });

    injectStyles();
    registerSetting();
    if (fabVisible()) mountButton();
    // 开机自动进画布（开关默认开；本标签页手动退出过则跳过）
    maybeAutoEnter();
    document.addEventListener("keydown", onKeyDown);

    // 窗口尺寸变化后把按钮拉回可视范围内（保留用户保存的位置，仅本次夹紧）
    window.addEventListener("resize", () => {
      if (buttonEl?.isConnected) applyPosition(currentPosition());
    });

    // 后端自动同步完原生工作流后，通过 ComfyUI 的 WebSocket 转发给画布 iframe，
    // 这样已打开的画布不用刷新就能刷新工作流库与各节点的列表
    app.api?.addEventListener?.("infinite-canvas:workflows-changed", () => {
      const frame = document.querySelector(`#${MODAL_ID} iframe`);
      frame?.contentWindow?.postMessage(
        { type: "infinite-canvas:workflows-changed" },
        window.location.origin
      );
    });

    // 低频看门狗：前端重渲染把按钮移除时才补回；两个开关都关时不再挂载
    setInterval(() => {
      if (!fabVisible()) {
        if (buttonEl?.isConnected) unmountButton();
        return;
      }
      if (!buttonEl?.isConnected) mountButton();
    }, 5000);

    console.log(LOG, "扩展已启动");
  },
});
