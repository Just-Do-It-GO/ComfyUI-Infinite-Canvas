// 节点面板交互：面板悬停、左侧工作流列表、提示词框（插入 / 收藏 / 高度拖拽）、
// 其他文本字段的高度拖拽、预览模式下拖动参数调整顺序。
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { matchShortcut } from "../../../../shared/keyboard/keymap.js";
import { toast } from "../../../../shared/useToast.js";
import { useLibrary } from "../../../library/useLibrary.js";
import { fetchWorkflows } from "../../../../shared/api/workflows.js";

// 提示词输入框高度：默认 3 行文字（含底部 44px 的浮动底栏），拖动底边横条调整
const PROMPT_MIN_H = 106;
const PROMPT_MAX_H = 640;

// 提示词以外的多行文本字段：各自占一整行，高度由右下角抓手单独拖。
// 高度只存组件内（按字段 id），和提示词框一样不写进节点数据，重开面板回到默认
const FIELD_TEXT_MIN_H = 60;
const FIELD_TEXT_MAX_H = 480;

export function useNodePanel({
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
  // 提示词框 / 参数网格的元素引用：两个块现在在子组件里，由父级传进来
  promptEl,
  fieldsEl,
}) {
  // 面板左侧悬浮的工作流列表（数据来自工作流配置）
  const workflowNames = ref([]);
  const workflowListEl = ref(null);
  const panelEl = ref(null);
  // 鼠标是否停在面板或列表上（留一点缓冲，便于在面板与列表之间移动）
  const panelHover = ref(false);
  let leaveTimer = null;
  // 全局记录指针位置：面板因聚焦/重排而挪动时会误报 mouseleave，用真实坐标复核
  let pointer = { x: -1, y: -1 };

  function trackPointer(event) {
    pointer.x = event.clientX;
    pointer.y = event.clientY;
  }

  function onPointerMove(event) {
    if (panelHover.value) trackPointer(event);
  }

  onMounted(() => window.addEventListener("mousemove", onPointerMove, { passive: true }));

  // 只按指针真实位置判断：面板重排/聚焦时可能误报 mouseleave，用坐标复核后再收起
  function keepPanelOpen() {
    if (pointer.x < 0) return true;
    const under = document.elementFromPoint(pointer.x, pointer.y);
    return !!under && !!under.closest(".node-panel");
  }

  function enterHover(event) {
    if (event) trackPointer(event);
    clearTimeout(leaveTimer);
    panelHover.value = true;
  }

  function leaveHover() {
    clearTimeout(leaveTimer);
    leaveTimer = setTimeout(() => {
      if (keepPanelOpen()) return;
      panelHover.value = false;
    }, 180);
  }

  // 焦点离开面板后再按指针位置判断一次，避免列表一直挂着
  function onPanelFocusOut(event) {
    if (event.relatedTarget && panelEl.value?.contains(event.relatedTarget)) return;
    leaveHover();
  }

  // 文本框可以拖右下角改大小：松手落在画布上时，浏览器会把 click 派给共同祖先，
  // 触发 Vue Flow 的空白处点击取消选中，参数面板就会收回。这里拦掉随后的一次 click。
  function suppressPanelClick(event) {
    window.removeEventListener("click", suppressPanelClick, true);
    event.stopPropagation();
    event.preventDefault();
  }

  function onPanelPointerDown(event) {
    if (!(event.target instanceof HTMLTextAreaElement)) return;
    window.addEventListener("click", suppressPanelClick, true);
    window.addEventListener(
      "pointerup",
      (upEvent) => {
        // 松手还在面板里就是普通点击，撤销拦截
        if (panelEl.value?.contains(upEvent.target)) {
          window.removeEventListener("click", suppressPanelClick, true);
          return;
        }
        setTimeout(() => window.removeEventListener("click", suppressPanelClick, true), 0);
      },
      { once: true, capture: true }
    );
  }

  // 展开时才定位到上次选中的工作流
  watch(panelHover, (on) => {
    if (on) nextTick(() => revealActiveWorkflow());
  });

  onBeforeUnmount(() => {
    clearTimeout(leaveTimer);
    window.removeEventListener("mousemove", onPointerMove);
    window.removeEventListener("click", suppressPanelClick, true);
  });

  // 列表加载完把上次选中的工作流滚到可见位置
  function revealActiveWorkflow() {
    const container = workflowListEl.value;
    if (!container || !props.data.workflow) return;
    const active = container.querySelector(".wf-pill.is-active");
    if (!active) return;
    container.scrollTop = Math.max(0, active.offsetTop - (container.clientHeight - active.offsetHeight) / 2);
  }

  async function loadWorkflowNames() {
    try {
      const data = await fetchWorkflows();
      workflowNames.value = (data.workflows || [])
        .filter((item) => item.enabled !== false)
        .map((item) => item.name);
    } catch {
      workflowNames.value = [];
    }
    await nextTick();
    revealActiveWorkflow();
  }

  async function pickWorkflow(name) {
    if (name === props.data.workflow) {
      runError.value = "";
      loadFields();
      return;
    }
    // 换工作流后旧参数可能对不上新字段，清空参数，但提示词要带过去。
    // 字段先拉回来再一次性切换，避免中途出现"清空 → 赋值"的闪动
    graph?.captureUndo?.(true);
    const kept = promptText();
    const nextFields = await fetchFields(name);
    fields.value = nextFields;
    props.data.params = {};
    props.data.workflow = name;
    runError.value = "";
    promptDraft.value = kept;
    const prompt = nextFields.find(
      (field) => field.type === "textarea" || field.type === "text"
    );
    if (kept && prompt) setValue(prompt, kept);
  }

  // 打开面板 / 切换工作流时，重新拉一次列表和字段（接口不可用时静默为空）
  watch(
    () => [props.selected, props.data.workflow],
    ([on]) => {
      if (!on) return;
      loadWorkflowNames();
      loadFields();
    },
    { immediate: true }
  );

  // 工作流配置在别处改过（保存字段 / 增删 / 改名 / 排序）：
  // 面板开着就立刻重拉，关着的节点下次展开时上面的 watch 会重新加载
  function onWorkflowsChanged() {
    if (!panelOpen.value) return;
    loadWorkflowNames();
    loadFields();
  }
  window.addEventListener("infinite-canvas:workflows-changed", onWorkflowsChanged);
  onBeforeUnmount(() => {
    window.removeEventListener("infinite-canvas:workflows-changed", onWorkflowsChanged);
  });

  // ---------------------------------------------------------------- 提示词
  const promptHeight = ref(PROMPT_MIN_H);
  const promptResizing = ref(false);
  let promptResize = null;

  function startPromptResize(event) {
    if (promptResizing.value) return;
    promptResizing.value = true;
    promptResize = {
      y: event.clientY,
      h: promptHeight.value,
      // 面板整体跟着画布缩放，屏幕位移要换算回画布坐标，否则拖起来跟不上鼠标
      zoom: flow.viewport.value.zoom || 1,
    };
    document.body.style.cursor = "row-resize";
    document.body.style.userSelect = "none";
    // 松手落在画布空白处时，浏览器把 click 派给共同祖先，会取消选中导致面板收回
    window.addEventListener("click", suppressPanelClick, true);
    window.addEventListener("pointermove", onPromptResize);
    window.addEventListener("pointerup", endPromptResize);
  }

  function onPromptResize(event) {
    if (!promptResize) return;
    const zoom = promptResize.zoom || 1;
    const next = promptResize.h + (event.clientY - promptResize.y) / zoom;
    promptHeight.value = Math.min(PROMPT_MAX_H, Math.max(PROMPT_MIN_H, next));
  }

  function endPromptResize() {
    promptResize = null;
    promptResizing.value = false;
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
    window.removeEventListener("pointermove", onPromptResize);
    window.removeEventListener("pointerup", endPromptResize);
    // click 在 pointerup 之后才派发，等这轮事件走完再撤销拦截
    setTimeout(() => window.removeEventListener("click", suppressPanelClick, true), 0);
  }

  onBeforeUnmount(endPromptResize);

  // ---------------------------------------------------------------- 其他文本字段高度
  const fieldHeights = ref({});
  const fieldResizing = ref("");
  let fieldResize = null;

  function fieldHeightOf(field) {
    return fieldHeights.value[field.id] ?? FIELD_TEXT_MIN_H;
  }

  function startFieldResize(field, event) {
    if (fieldResize) return;
    fieldResizing.value = field.id;
    fieldResize = {
      id: field.id,
      y: event.clientY,
      h: fieldHeightOf(field),
      // 面板跟着画布缩放，屏幕位移要换算回画布坐标
      zoom: flow.viewport.value.zoom || 1,
    };
    document.body.style.cursor = "row-resize";
    document.body.style.userSelect = "none";
    // 松手落在画布空白处会触发取消选中把面板收回，拦掉随后的一次 click
    window.addEventListener("click", suppressPanelClick, true);
    window.addEventListener("pointermove", onFieldResize);
    window.addEventListener("pointerup", endFieldResize);
  }

  function onFieldResize(event) {
    if (!fieldResize) return;
    const zoom = fieldResize.zoom || 1;
    const next = fieldResize.h + (event.clientY - fieldResize.y) / zoom;
    fieldHeights.value = {
      ...fieldHeights.value,
      [fieldResize.id]: Math.min(FIELD_TEXT_MAX_H, Math.max(FIELD_TEXT_MIN_H, next)),
    };
  }

  function endFieldResize() {
    if (!fieldResize) return;
    fieldResize = null;
    fieldResizing.value = "";
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
    window.removeEventListener("pointermove", onFieldResize);
    window.removeEventListener("pointerup", endFieldResize);
    setTimeout(() => window.removeEventListener("click", suppressPanelClick, true), 0);
  }

  onBeforeUnmount(endFieldResize);

  // 提示词框的插入目标：面板展开的节点都能接收，多选时一次写给所有节点
  const {
    open: openLibrary,
    registerTarget,
    unregisterTarget,
    registerReplace,
    unregisterReplace,
    savePrompt,
  } = useLibrary();

  const promptTarget = {
    // 输入框有焦点时按光标插入，全选后点条目就是整体替换
    isActive: () => document.activeElement === promptEl.value,
    insert: insertIntoPrompt,
  };

  // 只给面板展开的节点登记，框选出来的节点没有面板，也不接收提示词；
  // 取消选中或卸载时注销
  watch(
    panelOpen,
    (value) => {
      if (value) registerTarget(props.id, promptTarget);
      else unregisterTarget(props.id);
    },
    { immediate: true }
  );

  onBeforeUnmount(() => unregisterTarget(props.id));

  // 从提示词面板拖到节点上：整体替换提示词。
  // 字段解析复用节点自己的逻辑，没暴露文本字段时落到草稿里
  function replacePrompt(text) {
    graph?.captureUndo?.(true);
    if (promptField.value) setValue(promptField.value, text, false);
    else promptDraft.value = text;
  }

  onMounted(() => registerReplace(props.id, replacePrompt));
  onBeforeUnmount(() => unregisterReplace(props.id));

  function insertIntoPrompt(text, useCaret = false) {
    const el = promptEl.value;
    const value = promptText();
    if (!useCaret) {
      // 没聚焦时追加到末尾；原有内容不以空白结尾就补一个空格，避免两段粘在一起
      writePrompt(value && !/\s$/.test(value) ? `${value} ${text}` : `${value}${text}`);
      return;
    }
    const start = el?.selectionStart ?? value.length;
    const end = el?.selectionEnd ?? start;
    writePrompt(value.slice(0, start) + text + value.slice(end));
    nextTick(() => {
      if (!el) return;
      const caret = start + text.length;
      el.focus();
      el.setSelectionRange(caret, caret);
    });
  }

  function onPromptInput(event) {
    // 没有对应字段时提示词写在 promptDraft，这里补一次记录（有字段时 setValue 已记录过）
    graph?.captureUndo?.();
    const value = event.target.value;
    // 输入 @ / 直接打开资产库 / 提示词面板，触发字符本身留在框里的意义不大，直接去掉
    const trigger = event.data || "";
    if (trigger === "@" || trigger === "/") {
      const caret = event.target.selectionStart ?? value.length;
      const text = value.slice(0, caret - trigger.length) + value.slice(caret);
      writePrompt(text);
      nextTick(() => {
        const el = promptEl.value;
        if (!el) return;
        el.value = text;
        const pos = caret - trigger.length;
        el.setSelectionRange(pos, pos);
      });
      openLibrary(trigger === "@" ? "asset" : "prompt");
      return;
    }

    writePrompt(value);
  }

  // 提示词框里按 Ctrl/⌘+Enter：把当前内容收藏进提示词库。
  // 输入框自己 stop 了冒泡，画布级快捷键收不到，所以在这里就地处理
  async function onPromptKeyDown(event) {
    if (matchShortcut(event, "prompt") !== "prompt.save") return;
    event.preventDefault();
    const text = promptText();
    if (!String(text || "").trim()) {
      toast.error("提示词还是空的");
      return;
    }
    const ok = await savePrompt(text);
    if (ok) toast("已收藏到提示词库");
    else toast.error("收藏失败，请稍后再试");
  }

  // ---------------- 预览模式下拖动参数调整顺序 ----------------
  // 只在工作流配置右侧那块预览节点上启用：画布上的节点，拖动是移动节点本身
  const dragFieldId = ref("");
  // 插入位（0..字段数），不是「第几个格子」：等于字段数就表示放到最后
  const dropIndex = ref(-1);

  // 抓手同时承担「拖动排序」和「点击定位节点」两件事：
  // 拖完浏览器一般不会再派发 click，个别情况下会，用这个标记挡掉
  let justDragged = false;

  function onFieldDragStart(field, event) {
    dragFieldId.value = field.id;
    dropIndex.value = -1;
    justDragged = true;
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = "move";
      // 不写 data 的话 Firefox 不认这次拖拽
      event.dataTransfer.setData("text/plain", field.id);
    }
  }

  // 每次按下都重置，下一次点击才是干净的
  function onFieldGripPointerDown() {
    justDragged = false;
  }

  // 点参数名：让中间的图形预览把这个节点挪到视野中央并高亮。
  // 不打开字段弹窗——点名字的意图是「这个参数是哪来的」，不是改配置
  function onFieldLabelClick(field) {
    // preview 是 props，脚本里必须走 props.preview（模板里才有自动解包）
    if (!props.preview || justDragged) return;
    emit("focus-node", String(field.nodeId));
  }

  // 指针落在哪个插入位上。按坐标算，而不是「拖到哪个格子上」：
  // 字段之间的空隙、最后一行右边的空白都不属于任何格子，
  // 只给格子挂 drop 的话，拖到最后面会直接丢空、看起来像没反应
  function dropIndexOf(event) {
    const el = fieldsEl.value;
    if (!el) return -1;
    const cells = [...el.querySelectorAll(".panel-field")];
    if (!cells.length) return 0;
    const x = event.clientX;
    const y = event.clientY;
    for (let index = 0; index < cells.length; index += 1) {
      // 舞台整体被 transform: scale 缩放过，但指针坐标也是视口坐标，可以直接比
      const rect = cells[index].getBoundingClientRect();
      // 指针在这一行上方：插到这一行的第一个字段前面
      if (y < rect.top) return index;
      // 同一行：过中线才算插到它后面，否则插在它前面
      if (y <= rect.bottom && x < rect.left + rect.width / 2) return index;
    }
    // 落到最后一行右边的空白、或整块下方：放到最后
    return cells.length;
  }

  function onFieldsDragOver(event) {
    // 没有正在拖的字段就不接管，避免外部拖进来的东西误触发落点
    if (!dragFieldId.value) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
    dropIndex.value = dropIndexOf(event);
  }

  function onFieldsDragLeave(event) {
    // 在格子之间移动也会触发 dragleave，靠 relatedTarget 判断是不是真的离开了参数区，
    // 否则落点线会一直闪。真离开就撤掉提示，不留一条「放不下」的线在那
    const to = event.relatedTarget;
    if (to && fieldsEl.value && fieldsEl.value.contains(to)) return;
    dropIndex.value = -1;
  }

  // 插入位换算成真实下标：插入位是「去掉自己之后」的坐标，排在原位之前就要往回退一位
  const dropAt = computed(() => {
    if (!dragFieldId.value || dropIndex.value < 0) return -1;
    const from = gridFields.value.findIndex((field) => field.id === dragFieldId.value);
    if (from < 0) return dropIndex.value;
    return dropIndex.value > from ? dropIndex.value - 1 : dropIndex.value;
  });

  // 落点就是原位时不画提示线，免得出现「有线、松手却没变化」
  const canDropField = computed(() => {
    const from = gridFields.value.findIndex((field) => field.id === dragFieldId.value);
    return from >= 0 && dropAt.value >= 0 && dropAt.value !== from;
  });

  function onFieldDrop(event) {
    if (!dragFieldId.value) return;
    event.preventDefault();
    // 先把落点取出来，onFieldDragEnd 会把拖拽状态清掉
    const target = dropAt.value;
    const from = gridFields.value.findIndex((field) => field.id === dragFieldId.value);
    onFieldDragEnd();
    if (from < 0 || target < 0 || target === from) return;
    const next = [...gridFields.value];
    const [moved] = next.splice(from, 1);
    next.splice(target, 0, moved);
    // 回传 nodeId.key 而不是 id：id 是前端拼出来的，父组件那份字段未必带
    emit("reorder-fields", next.map((field) => `${field.nodeId}.${field.key}`));
  }

  function onFieldDragEnd() {
    dragFieldId.value = "";
    dropIndex.value = -1;
  }

  return {
    workflowNames,
    workflowListEl,
    panelEl,
    panelHover,
    enterHover,
    leaveHover,
    onPanelFocusOut,
    onPanelPointerDown,
    revealActiveWorkflow,
    loadWorkflowNames,
    pickWorkflow,
    promptHeight,
    promptResizing,
    startPromptResize,
    fieldHeights,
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
  };
}
