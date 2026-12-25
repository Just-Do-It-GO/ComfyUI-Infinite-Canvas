<template>
  <div class="wfe-overlay" @click.self="emit('close')">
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
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { toast } from "../../shared/useToast.js";
import { fetchWorkflowUi, saveWorkflowUi } from "../../shared/api/workflows.js";

const props = defineProps({ name: { type: String, required: true } });
const emit = defineEmits(["close", "saved"]);

const frameEl = ref(null);
const src = ref("");
const workflow = ref(null);
const ready = ref(false);
const saving = ref(false);
const error = ref("");

const statusText = computed(() => {
  if (error.value) return "加载失败";
  if (saving.value) return "正在同步到画布…";
  if (!workflow.value) return "读取工作流…";
  if (!ready.value) return "正在打开编辑器…";
  return "可直接编辑节点与连线";
});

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
    if (workflow.value) {
      postToEditor({
        type: "infinite-canvas:load-workflow",
        name: props.name,
        workflow: workflow.value,
      });
    }
  } else if (data.type === "infinite-canvas:workflow-loaded") {
    ready.value = true;
  } else if (data.type === "infinite-canvas:editor-cancel") {
    emit("close");
  } else if (data.type === "infinite-canvas:editor-error") {
    error.value = data.message || "编辑器出错";
    toast.error(error.value);
  } else if (data.type === "infinite-canvas:workflow-saved") {
    saving.value = true;
    try {
      await saveWorkflowUi(props.name, data.workflow);
      toast(`已保存「${props.name}」，画布已可用`);
      window.dispatchEvent(new CustomEvent("infinite-canvas:workflows-changed"));
      emit("saved", props.name);
      emit("close");
    } catch (err) {
      error.value = err.message || "保存失败";
      toast.error(error.value);
    } finally {
      saving.value = false;
    }
  }
}

onMounted(async () => {
  window.addEventListener("message", onMessage);
  notifyTopTitle(`编辑原生工作流：${props.name} - ComfyUI`);
  try {
    const data = await fetchWorkflowUi(props.name);
    workflow.value = data.workflow;
    src.value = `/?infinite-canvas-editor=1&t=${Date.now()}`;
  } catch (err) {
    error.value = err.message || "加载工作流失败";
    toast.error(error.value);
  }
});

onBeforeUnmount(() => {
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
