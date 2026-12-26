<template>
  <div v-show="visible" class="wfe-overlay" @click.self="emit('close')">
    <section class="wfe-panel">
      <header class="wfe-head">
        <span class="wfe-title">编辑原生工作流 · {{ name }}</span>
        <span class="wfe-status">{{ statusText }}</span>
        <button class="wfe-btn" type="button" @click="emit('close')">关闭</button>
        <button class="wfe-btn is-primary" type="button" :disabled="!ready || saving" @click="requestSave">
          {{ saving ? "保存中…" : "保存并应用到画布" }}
        </button>
      </header>
      <div class="wfe-body">
        <div v-if="error" class="wfe-error">{{ error }}</div>
        <iframe
          v-if="src"
          ref="frameEl"
          class="wfe-frame"
          :src="src"
          title="ComfyUI 原生工作流编辑器"
          allow="clipboard-write; clipboard-read"
        ></iframe>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { toast } from "../../shared/useToast.js";
import { fetchWorkflowUi, saveWorkflowUi } from "../../shared/api/workflows.js";

const props = defineProps({ name: { type: String, default: "" } });
const emit = defineEmits(["close", "saved"]);

const frameEl = ref(null);
// 编辑器 iframe 懒加载：画布页面打开时不后台预加载第二套 ComfyUI 前端，
// 首次点「编辑原生工作流」才创建并常驻复用，之后开关/切换只通过 postMessage 换图。
const src = ref("");
const editorReady = ref(false);
const pendingWorkflow = ref(null);
const loadedName = ref("");
const loadingWorkflow = ref(false);
const saving = ref(false);
const error = ref("");

let readyTimer = null;
function clearReadyTimer() {
  if (readyTimer) {
    clearTimeout(readyTimer);
    readyTimer = null;
  }
}
function startReadyTimer() {
  clearReadyTimer();
  readyTimer = setTimeout(() => {
    if (!editorReady.value && props.name) {
      error.value = "原生编辑器加载超时，请关闭后重试";
      loadingWorkflow.value = false;
      toast.error(error.value);
    }
  }, 15000);
}

const visible = computed(() => !!props.name);
const ready = computed(
  () => !!props.name && editorReady.value && loadedName.value === props.name
);

const statusText = computed(() => {
  if (error.value) return "加载失败";
  if (saving.value) return "正在同步到画布…";
  if (loadingWorkflow.value) return "读取工作流…";
  if (!ready.value) return "正在打开编辑器…";
  return "可直接编辑节点与连线";
});

function sendLoadWorkflow(name, workflow) {
  loadedName.value = "";
  postToEditor({ type: "infinite-canvas:load-workflow", name, workflow });
}

async function openEditor(name) {
  error.value = "";
  loadingWorkflow.value = true;
  notifyTopTitle(`编辑原生工作流：${name} - ComfyUI`);
  if (!src.value) {
    src.value = "/?infinite-canvas-editor=1";
    startReadyTimer();
  }
  try {
    const data = await fetchWorkflowUi(name);
    if (props.name !== name) return;
    pendingWorkflow.value = data.workflow;
    await nextTick();
    // 隐藏期间 canvas 尺寸可能为 0，显示后让编辑器重算尺寸
    try {
      frameEl.value?.contentWindow?.dispatchEvent(new Event("resize"));
    } catch (_) {}
    if (editorReady.value) {
      sendLoadWorkflow(name, data.workflow);
    }
  } catch (err) {
    if (props.name !== name) return;
    error.value = err.message || "加载工作流失败";
    toast.error(error.value);
  } finally {
    if (props.name === name) loadingWorkflow.value = false;
  }
}

watch(
  () => props.name,
  (name) => {
    if (name) {
      openEditor(name);
    } else {
      clearReadyTimer();
      loadedName.value = "";
      pendingWorkflow.value = null;
      error.value = "";
      loadingWorkflow.value = false;
      notifyTopTitle("Infinite-Canvas - ComfyUI");
    }
  },
  { immediate: true }
);

function postToEditor(data) {
  const win = frameEl.value?.contentWindow;
  if (!win) return;
  // workflow.value 被 Vue ref 包装成 Proxy，postMessage 的结构化克隆会报 DataCloneError，
  // 这里先转成纯 JSON 对象再发送。
  win.postMessage(JSON.parse(JSON.stringify(data)), window.location.origin);
}

function notifyTopTitle(title) {
  try {
    window.parent?.postMessage(
      { type: "infinite-canvas:editor-title", title },
      window.location.origin
    );
  } catch (err) {
    console.warn("更新浏览器标签标题失败", err);
  }
}

function requestSave() {
  if (!ready.value || saving.value) return;
  postToEditor({ type: "infinite-canvas:request-save" });
}

async function onMessage(event) {
  if (event.origin !== window.location.origin) return;
  const data = event.data;
  if (!data || typeof data !== "object") return;
  if (event.source !== frameEl.value?.contentWindow) return;

  if (data.type === "infinite-canvas:editor-ready") {
    clearReadyTimer();
    editorReady.value = true;
    if (props.name && pendingWorkflow.value) {
      sendLoadWorkflow(props.name, pendingWorkflow.value);
    }
  } else if (data.type === "infinite-canvas:workflow-loaded") {
    loadedName.value = data.name || props.name;
    loadingWorkflow.value = false;
  } else if (data.type === "infinite-canvas:editor-cancel") {
    emit("close");
  } else if (data.type === "infinite-canvas:editor-error") {
    error.value = data.message || "编辑器出错";
    toast.error(error.value);
  } else if (data.type === "infinite-canvas:workflow-saved") {
    // 编辑器可能仍在保存上一个工作流，回传名字与当前目标不一致时直接忽略
    if (data.name && data.name !== props.name) return;
    const targetName = data.name || props.name;
    saving.value = true;
    try {
      await saveWorkflowUi(targetName, data.workflow);
      toast(`已保存「${targetName}」，画布已可用`);
      window.dispatchEvent(new CustomEvent("infinite-canvas:workflows-changed"));
      emit("saved", targetName);
      emit("close");
    } catch (err) {
      error.value = err.message || "保存失败";
      toast.error(error.value);
    } finally {
      saving.value = false;
    }
  }
}

onMounted(() => {
  window.addEventListener("message", onMessage);
});

onBeforeUnmount(() => {
  clearReadyTimer();
  window.removeEventListener("message", onMessage);
  notifyTopTitle("Infinite-Canvas - ComfyUI");
});
</script>

<style scoped>
.wfe-overlay {
  position: fixed;
  inset: 0;
  z-index: 900;
  display: flex;
  padding: 0;
  background: #1b1b1e;
}
.wfe-panel {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  min-height: 0;
  border: 0;
  border-radius: 0;
  overflow: hidden;
  background: var(--c-surface);
  box-shadow: none;
}
.wfe-head {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 44px;
  padding: 0 12px;
  flex: 0 0 auto;
  border-bottom: 1px solid var(--c-line);
  background: var(--c-surface-2);
}
.wfe-title {
  color: var(--c-text);
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.wfe-status {
  flex: 1;
  min-width: 0;
  color: var(--c-muted);
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.wfe-btn {
  height: 27px;
  padding: 0 11px;
  border: 1px solid var(--c-line-strong);
  border-radius: 7px;
  background: var(--c-surface-3);
  color: var(--c-text);
  font-size: 11.5px;
  white-space: nowrap;
  cursor: pointer;
}
.wfe-btn:hover {
  border-color: var(--c-accent);
}
.wfe-btn.is-primary {
  border-color: var(--c-accent);
  background: var(--c-accent);
  color: var(--c-on-accent);
  font-weight: 600;
}
.wfe-btn:disabled {
  opacity: 0.5;
  cursor: default;
}
.wfe-body {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  background: #1b1b1e;
}
.wfe-frame {
  display: block;
  width: 100%;
  height: 100%;
  border: 0;
}
.wfe-error {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  color: #ff8a8a;
  font-size: 13px;
  text-align: center;
}
</style>
