// 异步执行：提交 /prompt、WebSocket 与轮询双通道跟进进度、实时预览、运行态维护、
// 中断与跨刷新恢复，以及产物落回节点或派生下游节点。
import { computed, nextTick, onScopeDispose, reactive, ref, toRaw, watch } from "vue";
import { matchShortcut } from "../../../shared/keyboard/keymap.js";
import { mediaUrl, mediaThumbUrl, guessKind, newId, mediaKeyOf } from "./mediaUtils.js";
import { NODE_WIDTH, NODE_HEIGHT, PROMPT_WIDTH, PROMPT_HEIGHT } from "./constants.js";
import { defaultWorkflow } from "./workflowCache.js";
import { notifyDone } from "./domNotice.js";
import { fetchWorkflowFields } from "../../../shared/api/workflows.js";
import { abortPrompt as abortPromptRequest, fetchQueueHistory } from "../../../shared/api/queue.js";
import { fetchPromptResult, submitPrompt } from "../api.js";

export function useGraphExecution({
  flow,
  nodes,
  runStates,
  preprocessStates,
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
  addEdge,
  trackConnectPointer,
  offConnect,
  offConnectStart,
  offConnectEnd,
  nextNodeSeq,
  captureUndo,
  onCopyPasteKey,
  onDeleteKey,
}) {
  // ------------------------------------------------------------ 异步执行
  // /prompt 只返回 prompt_id，进度通过 ComfyUI 的 /ws 推送；
  // 另外定时查结果接口兜底，避免 WebSocket 断线时任务一直停在"运行中"
  const promptNodes = new Map();
  // 节点 -> 当前任务，中断时按节点找到要取消的 prompt
  const nodePrompts = new Map();
  const settledPrompts = new Set();
  const pollers = new Map();
  let socket = null;

  // ------------------------------------------------------------ 跨刷新恢复运行态
  // prompt -> 节点的映射只在内存里，刷新页面后就对不上了；把这张表存一份到
  // localStorage，重新进入画布时再向 ComfyUI 的队列核对一次，以队列为准恢复状态
  const PROMPT_MAP_KEY = "infinite-canvas:prompt-nodes";
  const PROMPT_MAP_LIMIT = 50;
  // 恢复时的有效期：超过一天的任务 ComfyUI 的历史里多半已经清掉
  const RESTORE_MAX_AGE = 24 * 60 * 60 * 1000;
  // 当前画布 id：不同画布的节点 id 都从 1 开始，映射必须按画布隔离，否则会串台
  let runScope = "";

  function readPromptMap() {
    try {
      const value = JSON.parse(localStorage.getItem(PROMPT_MAP_KEY) || "{}");
      return value && typeof value === "object" ? value : {};
    } catch {
      return {};
    }
  }

  function writePromptMap(map) {
    try {
      localStorage.setItem(PROMPT_MAP_KEY, JSON.stringify(map));
    } catch {
      /* 隐私模式下忽略 */
    }
  }

  function rememberPrompt(promptId, nodeId, startedAt) {
    const map = readPromptMap();
    map[promptId] = { nodeId, startedAt, scope: runScope };
    const entries = Object.entries(map);
    if (entries.length > PROMPT_MAP_LIMIT) {
      entries.sort((a, b) => (b[1]?.startedAt || 0) - (a[1]?.startedAt || 0));
      writePromptMap(Object.fromEntries(entries.slice(0, PROMPT_MAP_LIMIT)));
      return;
    }
    writePromptMap(map);
  }

  function forgetPrompt(promptId) {
    const map = readPromptMap();
    if (!(promptId in map)) return;
    delete map[promptId];
    writePromptMap(map);
  }

  function setRunScope(id) {
    runScope = String(id || "");
    // 预处理节点的编排状态不跨画布保留
    for (const key of Object.keys(preprocessStates)) delete preprocessStates[key];
  }

  // 连线高亮时的流光效果：纯外观偏好，存在浏览器本地
  const EDGE_FLOW_KEY = "infinite-canvas:edge-flow";
  const edgeFlow = ref(true);
  try {
    edgeFlow.value = localStorage.getItem(EDGE_FLOW_KEY) !== "0";
  } catch {
    // 隐私模式下读不到，按默认开着处理
  }

  function toggleEdgeFlow() {
    edgeFlow.value = !edgeFlow.value;
    try {
      localStorage.setItem(EDGE_FLOW_KEY, edgeFlow.value ? "1" : "0");
    } catch {
      // 写不进去时只在本次会话生效
    }
  }

  function executionClientId() {
    const KEY = "infinite_canvas_client_id";
    let value = localStorage.getItem(KEY);
    if (!value) {
      value = `ic_${newId()}`;
      localStorage.setItem(KEY, value);
    }
    return value;
  }

  // 和提交任务时用的是同一个 clientId，否则 ComfyUI 不会把进度推过来
  const clientId = executionClientId();

  function ensureSocket() {
    if (socket && socket.readyState <= WebSocket.OPEN) return;
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    socket = new WebSocket(
      `${scheme}://${location.host}/ws?clientId=${encodeURIComponent(clientId)}`
    );
    socket.onmessage = onSocketMessage;
    socket.onclose = () => {
      socket = null;
    };
    socket.onerror = () => {
      // 连不上 /ws 时任务仍靠轮询跟进，这里只提示方便排查（如开发服务器没代理 /ws）
      console.warn("[Infinite-Canvas] WebSocket 连接失败，进度改为轮询更新");
      socket = null;
    };
  }

  // 从进度消息里取出"当前正在采样"的那个节点的步数。
  // 不能把所有节点的 max/value 加起来：模型加载之类的节点也会报 max=1/value=1，
  // 采样还没开始就会算出 100%
  function readProgress(data) {
    const nodes = data?.nodes;
    if (nodes && typeof nodes === "object") {
      // max > 1 才是多步采样；max = 1 的节点（加载模型等）不参与进度计算
      const list = Object.values(nodes).filter((item) => Number(item?.max) > 1);
      const active =
        list.find((item) => item?.state === "running") ||
        list.find((item) => {
          const value = Number(item?.value) || 0;
          return value > 0 && value < Number(item?.max);
        });
      if (!active) return null;
      const max = Number(active.max) || 0;
      return { value: Math.min(Number(active.value) || 0, max), max };
    }
    const max = Number(data?.max) || 0;
    // max 只有 1 的多半是"加载模型 / 处理一张图"这类一次性节点，拿它当进度会瞬间 100%
    if (max <= 1) return null;
    return { value: Math.min(Number(data?.value) || 0, max), max };
  }

  // 实时预览帧：KJNodes 的 Model Preview Override 每步推一张 base64 图
  // （preview_frames > 1 时是 mp4 / 动态 webp），挂到发起任务的画布节点上
  function previewOwner(nodeId) {
    const key = String(nodeId);
    let best = "";
    let bestAt = -1;
    for (const canvasId of promptNodes.values()) {
      const state = runStates[canvasId];
      if (!state || !state.previewNodes || !state.previewNodes.includes(key)) continue;
      // 两个任务的工作流里有同一个节点 id 时，优先取最近开始的运行中任务
      if (state.status === "running") {
        const at = Number(state.startedAt) || 0;
        if (at > bestAt) {
          bestAt = at;
          best = canvasId;
        }
      } else if (!best) {
        best = canvasId;
      }
    }
    return best;
  }

  function clearPreview(state) {
    if (!state) return;
    if (state.preview?.url) URL.revokeObjectURL(state.preview.url);
    delete state.preview;
    delete state.previewSize;
  }

  // 实时预览也按画面比例调节点尺寸，出图时节点不会再突然跳一下；
  // 事件里带宽高就直接用，没带就量一帧并缓存到本次任务上，避免每帧都量
  function fitNodeToPreview(canvasId, state) {
    const frame = state?.preview;
    if (!frame) return;
    const known = frame.w && frame.h ? { w: frame.w, h: frame.h } : state.previewSize;
    if (known) {
      applyNodeRatio(canvasId, known.w, known.h);
      return;
    }
    const measure = frame.mime === "video/mp4" ? measureVideo(frame.url) : measureImage(frame.url);
    measure
      .then((size) => {
        if (!size) return;
        state.previewSize = size;
        applyNodeRatio(canvasId, size.w, size.h);
      })
      .catch(() => {});
  }

  function onPreviewFrame(data) {
    if (data.node_id == null || !data.image) return;
    const canvasId = previewOwner(data.node_id);
    const state = canvasId ? runStates[canvasId] : null;
    if (!state) return;
    // 预览事件比 progress 更早说明采样已经开始
    if (state.status === "queued") state.status = "running";

    let url = "";
    try {
      const binary = atob(data.image);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
      url = URL.createObjectURL(new Blob([bytes], { type: data.mime || "image/jpeg" }));
    } catch {
      return;
    }
    const previous = state.preview;
    state.preview = {
      url,
      mime: data.mime || "image/jpeg",
      w: Number(data.w) || 0,
      h: Number(data.h) || 0,
      step: Number(data.step) || 0,
      total: Number(data.total) || 0,
    };
    // 等 DOM 换到新地址再释放旧帧，避免 img/video 在替换瞬间裂图
    if (previous?.url) setTimeout(() => URL.revokeObjectURL(previous.url), 1000);
    fitNodeToPreview(canvasId, state);
  }

  async function hydratePreviewNodes(nodeId, promptId, workflow) {
    if (!workflow) return;
    try {
      const data = await fetchWorkflowFields(workflow);
      const state = runStates[nodeId];
      // 期间任务可能已经结束或换成了新任务
      if (!state || state.promptId !== promptId) return;
      state.previewNodes = (data.previewNodes || []).map(String);
    } catch {
      // 拿不到映射就不显示实时预览
    }
  }

  function onSocketMessage(event) {
    let message = null;
    try {
      message = JSON.parse(event.data);
    } catch {
      return;
    }
    // KJNodes 的实时预览走自定义事件，消息里只有工作流节点 id，没有 prompt_id
    if (message?.type === "kj_preview_override") {
      onPreviewFrame(message.data || {});
      return;
    }
    const data = message?.data || {};
    // 老版本 ComfyUI 的 progress 消息不带 prompt_id：只有一个任务在跑时直接归属它
    const promptId = data.prompt_id || (promptNodes.size === 1 ? promptNodes.keys().next().value : "");
    if (!promptId) return;

    const nodeId = promptNodes.get(promptId);
    const state = nodeId ? runStates[nodeId] : null;
    if (!state) return;

    if (message.type === "execution_start") {
      state.status = "running";
      state.stepValue = 0;
      state.stepMax = 0;
    } else if (message.type === "progress" || message.type === "progress_state") {
      state.status = "running";
      // 只记录当前采样节点的步数：多采样器串联时进度会从头开始，但这就是真实进度
      const step = readProgress(data);
      if (step) {
        state.stepValue = step.value;
        state.stepMax = step.max;
      }
    } else if (message.type === "execution_success") {
      checkPrompt(nodeId, promptId);
    } else if (message.type === "execution_interrupted") {
      failPrompt(nodeId, promptId, "任务已中断");
    } else if (message.type === "execution_error") {
      failPrompt(nodeId, promptId, data.exception_message || "执行失败");
    }
  }

  async function submitExecution(payload) {
    const data = await submitPrompt({ ...payload, clientId });
    if (!data || !data.prompt_id) throw new Error("ComfyUI 未返回任务 id");
    return {
      promptId: data.prompt_id,
      // 工作流里带实时预览的节点 id，用来把 kj_preview_override 事件落到本节点
      previewNodes: (data.preview_nodes || []).map(String),
    };
  }

  function stopPolling(promptId) {
    const timer = pollers.get(promptId);
    if (timer) clearInterval(timer);
    pollers.delete(promptId);
  }

  function failPrompt(nodeId, promptId, message) {
    if (settledPrompts.has(promptId)) return;
    settledPrompts.add(promptId);
    stopPolling(promptId);
    promptNodes.delete(promptId);
    nodePrompts.delete(nodeId);
    forgetPrompt(promptId);
    const state = runStates[nodeId];
    if (state) {
      clearPreview(state);
      state.status = "error";
      state.error = message || "运行失败";
    }
    setTimeout(() => {
      if (runStates[nodeId]?.status === "error") delete runStates[nodeId];
    }, 4000);
  }

  // 文本产物不能内联在工作流节点上：预处理子节点跑出文本时，在它右侧单开一个文本节点，
  // 并连一条来源线；重跑复用 data.textNodeId 指向的那个，不重复堆节点
  function spawnTextResult(node, text) {
    const existing = node.data?.textNodeId
      ? nodes.value.find((item) => item.id === node.data.textNodeId)
      : null;
    if (existing) {
      existing.data.text = text;
      return existing.id;
    }
    const id = newId();
    const width = node.dimensions?.width || 320;
    nodes.value = nodes.value.concat([
      {
        id,
        type: "text",
        position: {
          x: Math.round((node.position?.x || 0) + width + 56),
          y: Math.round(node.position?.y || 0),
        },
        data: {
          ...baseData("文本节点"),
          title: nextTitle("文本"),
          // 文本节点不参与出图，工作流留空
          workflow: "",
          text,
          w: PROMPT_WIDTH,
          h: PROMPT_HEIGHT,
        },
      },
    ]);
    node.data.textNodeId = id;
    addEdge(node.id, null, id, null);
    return id;
  }

  // 文本产物：普通节点直接原地变成文本节点（保留 id、位置和已有连线），
  // 不再额外生成一个新节点；预处理派发的子节点要保持工作流节点，走 spawnTextResult 另开一个
  function convertNodeToText(nodeId, text) {
    const node = nodes.value.find((item) => item.id === nodeId);
    if (!node) return null;

    if (node.data?.fromPreprocess) {
      // 任务子节点跑出纯文本：这个节点自己就变成文本节点，不再留一个空的工作流节点；
      // 任务角标和来源标记保留，画布上还能看出它属于哪个任务，继承链也不会断
      const data = node.data;
      const replacement = {
        ...node,
        type: "text",
        data: {
          ...baseData("文本节点"),
          title: data.title || nextTitle("文本"),
          autoTitle: data.autoTitle !== false,
          workflow: "",
          text,
          w: PROMPT_WIDTH,
          h: PROMPT_HEIGHT,
          fromPreprocess: true,
          preprocessId: data.preprocessId,
          shotId: data.shotId,
          taskLabel: data.taskLabel,
        },
      };
      nodes.value = nodes.value.map((item) => (item.id === node.id ? replacement : item));
      return replacement.id;
    }

    const replacement = {
      id: node.id,
      type: "text",
      position: { ...node.position },
      selected: node.selected,
      data: {
        ...baseData("文本节点"),
        // 保留原节点名称，没有就按「文本n」
        title: node.data?.title || nextTitle("文本"),
        autoTitle: node.data?.autoTitle !== false,
        workflow: "",
        text,
        w: PROMPT_WIDTH,
        h: PROMPT_HEIGHT,
      },
    };
    nodes.value = nodes.value.map((item) => (item.id === node.id ? replacement : item));
    return replacement.id;
  }

  function finishPrompt(nodeId, promptId, images, texts) {
    if (settledPrompts.has(promptId)) return;
    settledPrompts.add(promptId);
    stopPolling(promptId);
    promptNodes.delete(promptId);
    nodePrompts.delete(nodeId);
    forgetPrompt(promptId);

    const state = runStates[nodeId];
    clearPreview(state);
    const items = itemsFromRefs(images);
    const text = (texts || [])
      .filter((value) => typeof value === "string" && value.trim())
      .join("\n\n");
    const target = nodes.value.find((item) => item.id === nodeId);

    // 还没手动改过名的节点：产物落定后用文件名当节点名
    if (target && items.length && target.data.autoTitle !== false) {
      target.data.title = items[0].name || "节点";
    }

    if (text) {
      if (items.length) {
        // 同时有素材和文本：素材照常进节点，文本另外成节点，不再塞进节点里显示
        if (target) {
          if (target.data?.fromPreprocess) {
            delete target.data.textResult;
            spawnTextResult(target, text);
          } else {
            target.data.textResult = text;
          }
        }
      } else {
        // 纯文本产物：节点本身改成文本节点
        convertNodeToText(nodeId, text);
      }
    }

    if (items.length) {
      // 分镜节点是原地重跑：新产物替换上一次的产物，避免节点素材无限累积
      if (target?.data?.fromPreprocess) {
        target.data.media = items;
        target.data.index = 0;
        fitNodeToFirstMedia(nodeId, items);
      } else {
        appendItems(nodeId, items);
      }
    }

    if (items.length || text) {
      if (state) state.status = "done";
      notifyDone();
    } else if (state) {
      state.status = "error";
      state.error = "工作流没有返回素材";
    }
    setTimeout(() => {
      if (runStates[nodeId]?.status !== "error") delete runStates[nodeId];
    }, 1000);
  }

  async function checkPrompt(nodeId, promptId) {
    if (settledPrompts.has(promptId) || !promptNodes.has(promptId)) return;
    let data = null;
    try {
      data = await fetchPromptResult(promptId);
    } catch {
      return;
    }
    if (!data) return;
    if (data.status === "error") {
      failPrompt(nodeId, promptId, data.error);
      return;
    }
    if (data.status !== "done") {
      // 排队中还是执行中由 ComfyUI 队列给出，没开始前不显示假进度
      const state = runStates[nodeId];
      if (state) {
        state.status = data.status === "queued" ? "queued" : "running";
        state.position = Number(data.position) || 0;
      }
      return;
    }
    finishPrompt(nodeId, promptId, data.images || [], data.texts || []);
  }

  // 已经接单、但还没走到提交（拉字段 / 等上传 / 等上游）的节点。
  // 必须单独占位：runShotNode 是异步启动、立刻返回的，而 runStates 要等
  // submitExecution 之后的 trackPrompt 才设。中间这几百毫秒里，
  // 下游的 waitUpstreamsFree 查 nodeBusy 会得到「空闲」，于是下游不等上游产物
  // 就提交给 ComfyUI（AI 连着发多个 run_node 时必然踩到，结果下游拿空输入跑）
  function markScheduling(nodeId) {
    runStates[nodeId] = {
      status: "scheduling",
      error: "",
      position: 0,
      promptId: "",
      startedAt: Date.now(),
    };
  }

  // 只清自己那一种：期间可能已经被 markWaiting / trackPrompt 接管，
  // 无脑 delete 会把真实的排队态也删掉
  function clearScheduling(nodeId) {
    if (runStates[nodeId]?.status === "scheduling") delete runStates[nodeId];
  }

  // 素材还在上传时，下游节点先以 uploading 状态占位；上传落定后由 trackPrompt 接管
  function markUploading(nodeId) {
    runStates[nodeId] = {
      status: "uploading",
      error: "",
      position: 0,
      promptId: "",
      startedAt: Date.now(),
    };
  }

  function clearUploading(nodeId) {
    if (runStates[nodeId]?.status === "uploading") delete runStates[nodeId];
  }

  // 节点是否还在活动：已接单 / 上传素材 / 等上游 / 排队 / 运行 / 刚完成还没同步下游
  const ACTIVE_STATUSES = new Set([
    "scheduling", "uploading", "waiting", "queued", "running", "done",
  ]);

  function nodeBusy(nodeId) {
    const state = runStates[nodeId];
    if (state && ACTIVE_STATUSES.has(state.status)) return true;
    const node = nodes.value.find((item) => item.id === nodeId);
    if (!node) return false;
    // 没有运行状态但素材还在传，也算没准备好
    return [...(node.data.media || []), ...(node.data.inputMedia || [])].some(
      (item) => item && item.pending && uploadInFlight.has(item.id)
    );
  }

  // 上游还在活动时，下游节点先以 waiting 状态占位，上游结束后再提交
  function markWaiting(nodeId) {
    runStates[nodeId] = {
      status: "waiting",
      error: "",
      position: 0,
      promptId: "",
      startedAt: Date.now(),
    };
  }

  function clearWaiting(nodeId) {
    if (runStates[nodeId]?.status === "waiting") delete runStates[nodeId];
  }

  // 提交成功后先按"排队中"接管，第一次查询会立刻纠正成运行中。
  // startedAt 由调用方给出：刷新后恢复任务时沿用原来的提交时刻，计时不会从头开始
  function trackPrompt(nodeId, promptId, startAt = 0, previewNodes = []) {
    const startedAt = Number(startAt) || Date.now();
    promptNodes.set(promptId, nodeId);
    nodePrompts.set(nodeId, promptId);
    rememberPrompt(promptId, nodeId, startedAt);
    runStates[nodeId] = {
      status: "queued",
      error: "",
      position: 0,
      // 当前采样节点的真实步数（ComfyUI 的 value / max），没收到进度事件前都是 0
      stepValue: 0,
      stepMax: 0,
      promptId,
      // 工作流里带实时预览的节点 id（每次提交由后端带回）
      previewNodes: Array.isArray(previewNodes) ? previewNodes.map(String) : [],
      // 从提交开始计时（排队时间也算），界面显示已等/已用时长
      startedAt,
    };
    ensureSocket();

    // 刷新后恢复的任务没经过提交接口，补一次工作流里的预览节点映射。
    // 拿不到就不显示实时预览，不影响任务本身
    if (!runStates[nodeId].previewNodes.length) {
      const target = nodes.value.find((item) => item.id === nodeId);
      hydratePreviewNodes(nodeId, promptId, target?.data?.workflow);
    }

    const timer = setInterval(() => {
      // 不设超时：视频类任务可能跑一两个小时，只有 ComfyUI 明确返回结果才收尾，
      // 真要停就点【取消运行】，避免长任务被误判失败
      checkPrompt(nodeId, promptId);
    }, 2500);
    pollers.set(promptId, timer);

    setTimeout(() => checkPrompt(nodeId, promptId), 800);
  }

  // 重新进入画布后把 ComfyUI 里仍在跑的任务挂回节点：排队/运行中的继续跟进进度，
  // 期间已经跑完的把产物补进节点；ComfyUI 里查不到的（重启过 / 被清理）直接丢弃映射
  async function restoreRunStates() {
    const map = readPromptMap();
    const pending = [];
    let changed = false;
    for (const [promptId, entry] of Object.entries(map)) {
      const startedAt = Number(entry?.startedAt) || 0;
      const valid =
        entry?.scope === runScope &&
        Date.now() - startedAt < RESTORE_MAX_AGE &&
        nodes.value.some((node) => node.id === entry?.nodeId);
      if (!valid) {
        delete map[promptId];
        changed = true;
        continue;
      }
      pending.push([promptId, entry.nodeId, startedAt]);
    }
    if (changed) writePromptMap(map);
    if (!pending.length) return;

    // 先跟 ComfyUI 核对一遍，只恢复它还在跟踪的任务，避免恢复出永远跑不完的假状态
    let known = null;
    try {
      const data = await fetchQueueHistory(200);
      known = new Set(
        [...(data.running || []), ...(data.pending || []), ...(data.items || [])].map(
          (item) => item.promptId
        )
      );
    } catch {
      // ComfyUI 连不上时先按队列里的记录恢复，轮询会继续纠错
      known = null;
    }

    for (const [promptId, nodeId, startedAt] of pending) {
      if (known && !known.has(promptId)) {
        forgetPrompt(promptId);
        continue;
      }
      trackPrompt(nodeId, promptId, startedAt);
    }
  }

  // 先清本地状态（同步执行，删除节点时可以立即生效），返回要取消的任务 id
  function clearRunState(nodeId) {
    const state = runStates[nodeId];
    const promptId = state?.promptId || nodePrompts.get(nodeId) || "";
    if (promptId) {
      settledPrompts.add(promptId);
      stopPolling(promptId);
      promptNodes.delete(promptId);
      forgetPrompt(promptId);
    }
    nodePrompts.delete(nodeId);
    clearPreview(state);
    delete runStates[nodeId];
    return promptId;
  }

  // 运行中的任务中断执行，排队中的任务移出队列
  async function abortPrompt(nodeId) {
    const promptId = clearRunState(nodeId);
    if (!promptId) return "";
    try {
      const data = await abortPromptRequest(promptId);
      return (data && data.action) || "";
    } catch {
      return "";
    }
  }

  // 日志面板里中断运行中 / 移除排队中的任务后，画布上对应节点的状态要一起复位，
  // 两边是不同的组件，用事件把 prompt id 传过来
  function onQueueAbort(event) {
    const promptId = event.detail?.promptId;
    if (!promptId) return;
    const nodeId = promptNodes.get(promptId);
    if (nodeId) clearRunState(nodeId);
  }
  window.addEventListener("infinite-canvas:queue-abort", onQueueAbort);

  onScopeDispose(() => {
    window.removeEventListener("keydown", onCopyPasteKey);
    window.removeEventListener("keydown", onDeleteKey);
    window.removeEventListener("mousemove", trackConnectPointer);
    window.removeEventListener("touchmove", trackConnectPointer);
    window.removeEventListener("infinite-canvas:queue-abort", onQueueAbort);
    offConnect();
    offConnectStart();
    offConnectEnd();
    for (const timer of pollers.values()) clearInterval(timer);
    pollers.clear();
    if (socket) socket.close();
  });

  // 编辑产物（裁切 / 扩图 / 宫格）先上传成 input 素材，再作为节点内容
  async function uploadAsset(blob, name) {
    const filename = name || "edit.png";
    const file = new File([blob], filename, { type: blob.type || "image/png" });
    return uploadFile(file, guessKind(filename));
  }

  // 编辑结果覆盖节点里的某张素材：保留原 id，堆叠位置不变
  function replaceMediaItem(nodeId, i, item) {
    const node = nodes.value.find((entry) => entry.id === nodeId);
    if (!node) return false;
    const list = node.data.media || [];
    if (!list[i]) return false;
    node.data.media = list.map((old, k) => (k === i ? { ...item, id: old.id } : old));
    return true;
  }

  // 在源节点旁边建一个不连线的新节点（宫格切分 / 拼接的产物）
  function spawnDetachedNode(sourceId, items = []) {
    const source = nodes.value.find((item) => item.id === sourceId);
    if (!source) return null;

    captureUndo(true);
    const x = Math.round(source.position.x + NODE_WIDTH + 80);
    let y = Math.round(source.position.y);
    // 与已有节点重叠时继续向下排开
    while (
      nodes.value.some(
        (node) => Math.abs(node.position.x - x) < 40 && Math.abs(node.position.y - y) < NODE_HEIGHT
      )
    ) {
      y += NODE_HEIGHT + 40;
    }

    const id = String(nextNodeSeq());
    nodes.value = [
      ...nodes.value,
      {
        id,
        type: "workflow",
        position: { x, y },
        data: {
          ...baseData(`${id}`),
          title: items[0]?.name || "节点",
          autoTitle: false,
          media: items,
          index: 0,
        },
      },
    ];
    if (items.length) fitNodeToFirstMedia(id, items);
    return id;
  }

  // 把节点里的一张素材拖到画布空白处：用这张素材新建一个不连线的节点
  function spawnMediaNodeAt(sourceId, i, clientX, clientY) {
    const source = flow.findNode(sourceId);
    const item = source?.data?.media?.[i];
    if (!source || !item) return null;

    captureUndo(true);
    const point = flow.screenToFlowCoordinate({ x: clientX, y: clientY });
    const id = String(nextNodeSeq());
    // 同样走增量添加，避免 Vue Flow 因整体替换数组而重建全部图节点
    flow.addNodes([
      {
        id,
        type: "workflow",
        position: {
          x: Math.round(point.x - NODE_WIDTH / 2),
          y: Math.round(point.y - NODE_HEIGHT / 2),
        },
        data: {
          ...baseData(`${id}`),
          title: item.name || "节点",
          autoTitle: false,
          workflow: source.data.workflow || defaultWorkflow(),
          // 素材是复制出来的，id 重新生成，避免和源节点在同一上游上被去重；
          // 还在上传的素材保留原 id，等它上传完再按 id 同步引用
          media: [{ ...item, id: item.pending || !item.ref ? item.id : newId() }],
          index: 0,
        },
      },
    ]);
    fitNodeToFirstMedia(id, [item]);
    return id;
  }

  // 从资产库拖进画布：在落点新建一个只带这批素材的节点
  function spawnItemsNodeAt(items, clientX, clientY) {
    if (!items || !items.length) return null;

    captureUndo(true);
    const point = flow.screenToFlowCoordinate({ x: clientX, y: clientY });
    const id = String(nextNodeSeq());
    // 同样走增量添加，避免 Vue Flow 因整体替换数组而重建全部图节点
    flow.addNodes([
      {
        id,
        type: "workflow",
        position: {
          x: Math.round(point.x - NODE_WIDTH / 2),
          y: Math.round(point.y - NODE_HEIGHT / 2),
        },
        data: {
          ...baseData(`${id}`),
          title: items[0]?.name || "节点",
          autoTitle: false,
          media: items,
          index: 0,
        },
      },
    ]);
    // 资产拖进画布：按第一张素材的比例撑开节点
    fitNodeToFirstMedia(id, items);
    return id;
  }

  // 划线切断连线：一次断多条算一步撤销
  function cutEdges(ids) {
    if (!ids || !ids.length) return 0;
    captureUndo(true);
    flow.removeEdges(ids);
    return ids.length;
  }

  return {
    runStates, preprocessStates, edgeFlow, toggleEdgeFlow, setRunScope,
    submitExecution, trackPrompt, restoreRunStates, abortPrompt,
    markUploading, clearUploading, markWaiting, clearWaiting, nodeBusy,
    markScheduling, clearScheduling,
    uploadAsset, replaceMediaItem,
    spawnDetachedNode, spawnMediaNodeAt, spawnItemsNodeAt,
    // 划线切线：App.vue 的手势收尾要调它。漏在这里 return 会让 useGraph() 的
    // ...exec 拿不到，调用时报「cutEdges is not a function」
    cutEdges,
  };
}
