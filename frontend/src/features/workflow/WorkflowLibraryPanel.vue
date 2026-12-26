<template>
  <header class="lib-head">
    <div class="lib-head-main">
      <button
        class="lib-pin"
        :class="{ 'is-on': pinned }"
        type="button"
        :title="pinned ? '取消常驻' : '常驻面板'"
        @click.stop="$emit('toggle-pin')"
      >
        <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">
          <path d="M12 17v5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
          <path
            d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
      </button>
      <span class="lib-title">工作流库</span>
    </div>
    <span class="lib-count">{{ workflows.length }} 个 · {{ enabledCount }} 已开启</span>
    <button class="wfl-all-btn" type="button" :disabled="busy" @click="toggleAll">
      {{ enabledCount ? "全部关闭" : "全部开启" }}
    </button>
    <button class="wfl-close" type="button" title="关闭" @click="$emit('close')">×</button>
  </header>

  <div class="wfl-tools">
    <label class="wfl-search">
      <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">
        <circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="currentColor" stroke-width="2" />
        <path d="M15.5 15.5 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
      </svg>
      <input v-model="keyword" type="text" placeholder="搜索工作流…" />
    </label>
    <div class="wfl-cats-row">
      <div class="wfl-cats">
        <button
          v-for="cat in categories"
          :key="cat.key"
          class="wfl-cat"
          :class="{ 'is-active': category === cat.key }"
          type="button"
          @click="category = cat.key"
        >
          {{ cat.label }}
          <span v-if="cat.count" class="wfl-cat-num">{{ cat.count }}</span>
        </button>
      </div>
      <button
        class="wfl-refresh"
        :class="{ 'is-spinning': syncing }"
        type="button"
        title="立即同步原生工作流目录并刷新列表"
        :disabled="syncing"
        @click="refreshWorkflows"
      >
        <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">
          <path
            d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
      </button>
    </div>
  </div>

  <div class="lib-list wfl-list">
    <article v-for="item in filtered" :key="item.name" class="wfl-card" :class="{ 'is-off': !item.enabled }">
      <div class="wfl-card-top">
        <div class="wfl-card-title" :title="item.name">
          <svg class="wfl-card-icon" viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true">
            <circle cx="4" cy="3.5" r="1.8" stroke="currentColor" stroke-width="1.3" />
            <circle cx="4" cy="12.5" r="1.8" stroke="currentColor" stroke-width="1.3" />
            <circle cx="12" cy="8" r="1.8" stroke="currentColor" stroke-width="1.3" />
            <path d="M4 5.3v5.4M5.8 3.5h2.4a1.8 1.8 0 0 1 1.8 1.8v1M5.8 12.5h2.4a1.8 1.8 0 0 0 1.8-1.8v-1" stroke="currentColor" stroke-width="1.3" />
          </svg>
          <span>{{ item.name }}</span>
        </div>
        <span class="wfl-tag">{{ classify(item.name) }}</span>
      </div>
      <div class="wfl-card-meta">
        <span>{{ item.nodes }} 个节点</span>
        <span class="wfl-dot">·</span>
        <span>{{ item.fields || 0 }} 个输入</span>
      </div>
      <div class="wfl-card-actions">
        <div class="wfl-card-left">
          <button class="wfl-edit" type="button" title="在画布内打开 ComfyUI 原生节点编辑器" @click="editNodes(item.name)">
            <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
              <path d="M4 20h4L20 8l-4-4L4 16v4Z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
            </svg>
            编辑原生工作流
          </button>
          <button class="wfl-fields" type="button" title="配置暴露给画布节点的参数" @click="editWorkflow(item.name)">字段</button>
        </div>
        <button
          class="wfl-switch"
          :class="{ 'is-on': item.enabled }"
          type="button"
          role="switch"
          :aria-checked="!!item.enabled"
          :title="item.enabled ? '关闭后不出现在画布节点的工作流列表' : '开启后可在画布节点里选用'"
          @click="toggleEnabled(item)"
        >
          <span class="wfl-switch-dot" />
          <span>{{ item.enabled ? "开启" : "关闭" }}</span>
        </button>
      </div>
    </article>
    <div v-if="!loading && !filtered.length" class="wfl-empty">
      {{ workflows.length ? "没有匹配的工作流" : "还没有工作流，请把原生工作流放入源目录" }}
    </div>
  </div>

  <footer class="wfl-footer">
    <button class="wfl-foot-btn is-primary" type="button" :disabled="busy" @click="openFolder">
      打开工作流文件夹
    </button>
  </footer>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import "../library/styles/dock-shared.css";
import { toast } from "../../shared/useToast.js";
import {
  fetchWorkflows,
  openWorkflowsFolder,
  runNativeSync,
  setAllWorkflowsEnabled,
  setWorkflowEnabled,
} from "../../shared/api/workflows.js";

defineProps({ pinned: Boolean });
defineEmits(["toggle-pin", "close"]);

const workflows = ref([]);
const keyword = ref("");
const category = ref("all");
const loading = ref(false);
const busy = ref(false);
const syncing = ref(false);

const CATEGORY_KEYS = ["all", "image", "video", "audio", "text"];
const CATEGORY_LABELS = { all: "全部", image: "图像", video: "视频", audio: "音频", text: "文本" };

const VIDEO_WORDS = ["视频", "video", "h3", "minimax", "animate", "动作迁移", "姿态", "图生视频", "wm", "wan", "kling", "ltx"];
const AUDIO_WORDS = ["音频", "语音", "音色", "audio", "voice", "tts", "asr", "声音", "配音"];
const TEXT_WORDS = ["反推", "提示词", "文本", "caption", "prompt", "标签"];

function classify(name) {
  const text = String(name || "").toLowerCase();
  if (AUDIO_WORDS.some((word) => text.includes(word))) return "音频";
  if (VIDEO_WORDS.some((word) => text.includes(word))) return "视频";
  if (TEXT_WORDS.some((word) => text.includes(word))) return "文本";
  return "图像";
}

const categorized = computed(() => {
  const map = { all: workflows.value, image: [], video: [], audio: [], text: [] };
  for (const item of workflows.value) {
    const key = CATEGORY_KEYS.find((k) => k !== "all" && CATEGORY_LABELS[k] === classify(item.name));
    if (key) map[key].push(item);
  }
  return map;
});

const categories = computed(() =>
  CATEGORY_KEYS.map((key) => ({
    key,
    label: CATEGORY_LABELS[key],
    count: categorized.value[key].length,
  }))
);

const filtered = computed(() => {
  const q = keyword.value.trim().toLowerCase();
  const pool = categorized.value[category.value] || [];
  return q ? pool.filter((item) => item.name.toLowerCase().includes(q)) : pool;
});

const enabledCount = computed(() => workflows.value.filter((item) => item.enabled === true).length);

let listSeq = 0;
let changedTimer = null;

async function loadWorkflows() {
  const seq = ++listSeq;
  loading.value = true;
  try {
    const data = await fetchWorkflows();
    if (seq !== listSeq) return;
    workflows.value = data.workflows || [];
  } catch (err) {
    if (seq !== listSeq) return;
    toast.error(err.message || "加载工作流失败");
  } finally {
    if (seq === listSeq) loading.value = false;
  }
}

async function refreshWorkflows() {
  if (syncing.value) return;
  syncing.value = true;
  try {
    const { report } = await runNativeSync();
    await loadWorkflows();
    window.dispatchEvent(new CustomEvent("infinite-canvas:workflows-changed"));
    const added = (report?.synced || []).length;
    const removed = (report?.deleted || []).length;
    const failed = (report?.failed || []).length;
    if (failed) {
      toast.error(`同步完成，但有 ${failed} 个工作流转换失败`);
    } else if (added || removed) {
      toast(`已刷新工作流：新增/更新 ${added} 个，移除 ${removed} 个`);
    } else {
      toast("工作流已是最新");
    }
  } catch (err) {
    toast.error(err.message || "刷新工作流失败");
  } finally {
    syncing.value = false;
  }
}

function editNodes(name) {
  window.dispatchEvent(new CustomEvent("infinite-canvas:edit-workflow-nodes", { detail: { name } }));
}

function editWorkflow(name) {
  window.dispatchEvent(new CustomEvent("infinite-canvas:edit-workflow", { detail: { name } }));
}

async function toggleEnabled(item) {
  const next = item.enabled === false;
  const before = item.enabled;
  item.enabled = next;
  try {
    await setWorkflowEnabled(item.name, next);
    toast(next ? `已开启「${item.name}」` : `已关闭「${item.name}」`);
    window.dispatchEvent(new CustomEvent("infinite-canvas:workflows-changed"));
  } catch (err) {
    item.enabled = before;
    toast.error(err.message || "保存开关失败");
  }
}

async function toggleAll() {
  const closeAll = enabledCount.value > 0;
  busy.value = true;
  try {
    await setAllWorkflowsEnabled(!closeAll);
    toast(closeAll ? "已关闭全部工作流" : "已开启全部工作流");
    await loadWorkflows();
    window.dispatchEvent(new CustomEvent("infinite-canvas:workflows-changed"));
  } catch (err) {
    toast.error(err.message || "批量设置失败");
  } finally {
    busy.value = false;
  }
}

async function openFolder() {
  try {
    const data = await openWorkflowsFolder();
    toast(`已打开原生工作流文件夹：${data.path}`);
  } catch (err) {
    toast.error(err.message || "打开文件夹失败");
  }
}

function onWorkflowsChanged() {
  // 后台同步通知与本地操作可能连续触发，防抖并丢弃过期响应
  if (changedTimer) clearTimeout(changedTimer);
  changedTimer = setTimeout(() => {
    changedTimer = null;
    loadWorkflows();
  }, 150);
}

onMounted(() => {
  loadWorkflows();
  window.addEventListener("infinite-canvas:workflows-changed", onWorkflowsChanged);
});

onBeforeUnmount(() => {
  if (changedTimer) clearTimeout(changedTimer);
  window.removeEventListener("infinite-canvas:workflows-changed", onWorkflowsChanged);
});
</script>

<style scoped>
.wfl-all-btn {
  flex: 0 0 auto;
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--c-line-strong);
  border-radius: 6px;
  background: var(--c-surface-3);
  color: var(--c-muted);
  font-size: 10.5px;
  white-space: nowrap;
  cursor: pointer;
}
.wfl-all-btn:hover {
  border-color: var(--c-accent);
  color: var(--c-accent);
}
.wfl-all-btn:disabled {
  opacity: 0.55;
  cursor: default;
}

.wfl-close {
  flex: 0 0 auto;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
}
.wfl-close:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

.wfl-tools {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 0 12px 10px;
  flex: 0 0 auto;
}

.wfl-search {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: var(--c-inset);
  color: var(--c-muted);
}
.wfl-search:focus-within {
  border-color: var(--c-accent);
}
.wfl-search input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--c-text);
  font: inherit;
  font-size: 12px;
}
.wfl-search input::placeholder {
  color: var(--c-muted);
}

.wfl-cats-row {
  display: flex;
  align-items: center;
  gap: 6px;
}
.wfl-cats {
  display: flex;
  flex: 1 1 auto;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}
.wfl-refresh {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 1px solid var(--c-line);
  border-radius: 7px;
  background: var(--c-surface-3);
  color: var(--c-muted);
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s;
}
.wfl-refresh:hover:not(:disabled) {
  border-color: var(--c-accent);
  color: var(--c-accent);
}
.wfl-refresh:disabled {
  opacity: 0.6;
  cursor: default;
}
.wfl-refresh.is-spinning svg {
  animation: wfl-spin 0.7s linear infinite;
}
@keyframes wfl-spin {
  to {
    transform: rotate(360deg);
  }
}
.wfl-cat {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  padding: 0 9px;
  border: 1px solid var(--c-line);
  border-radius: 7px;
  background: var(--c-surface-3);
  color: var(--c-muted);
  font-size: 11px;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.wfl-cat:hover {
  color: var(--c-text);
}
.wfl-cat.is-active {
  border-color: var(--c-accent);
  background: var(--c-accent-weak);
  color: var(--c-accent);
}
.wfl-cat-num {
  opacity: 0.7;
  font-variant-numeric: tabular-nums;
}

.wfl-list {
  gap: 8px;
}

.wfl-card {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 10px 11px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-surface-3);
  transition: border-color 0.15s, opacity 0.15s;
}
.wfl-card:hover {
  border-color: var(--c-border-strong);
}
.wfl-card.is-off {
  opacity: 0.62;
}

.wfl-card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 6px;
}
.wfl-card-title {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  color: var(--c-text);
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.35;
  word-break: break-word;
}
.wfl-card-icon {
  flex: 0 0 auto;
  color: var(--c-accent);
}
.wfl-tag {
  flex: 0 0 auto;
  padding: 2px 6px;
  border: 1px solid var(--c-line);
  border-radius: 5px;
  color: var(--c-muted);
  font-size: 10px;
}

.wfl-card-meta {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--c-muted);
  font-size: 11px;
}
.wfl-dot {
  opacity: 0.6;
}

.wfl-card-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 1px;
}
.wfl-card-left {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}
.wfl-fields {
  height: 25px;
  padding: 0 7px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  font-size: 10.5px;
  cursor: pointer;
}
.wfl-fields:hover {
  border-color: var(--c-accent);
  color: var(--c-accent);
}
.wfl-edit {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 25px;
  padding: 0 9px;
  border: 1px solid var(--c-line-strong);
  border-radius: 6px;
  background: var(--c-surface);
  color: var(--c-text);
  font-size: 11px;
  cursor: pointer;
}
.wfl-edit:hover {
  border-color: var(--c-accent);
  color: var(--c-accent);
}

.wfl-switch {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 22px;
  padding: 2px 7px 2px 2px;
  border: 1px solid var(--c-line-strong);
  border-radius: 999px;
  background: color-mix(in srgb, var(--c-text) 10%, transparent);
  color: var(--c-muted);
  font-size: 10.5px;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}
.wfl-switch-dot {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: var(--c-surface);
  box-shadow: 0 1px 2px var(--c-shadow);
  transition: transform 0.15s;
}
.wfl-switch.is-on {
  border-color: var(--c-accent);
  background: var(--c-accent);
  color: var(--c-on-accent);
}
.wfl-switch.is-on .wfl-switch-dot {
  background: var(--c-on-accent);
}

.wfl-empty {
  padding: 24px 8px;
  text-align: center;
  color: var(--c-muted);
  font-size: 12px;
}

.wfl-footer {
  display: flex;
  gap: 6px;
  padding: 10px 12px 12px;
  border-top: 1px solid var(--c-line);
  flex: 0 0 auto;
}
.wfl-foot-btn {
  flex: 1 1 0;
  min-width: 0;
  height: 30px;
  padding: 0 8px;
  border: 1px solid var(--c-line-strong);
  border-radius: 8px;
  background: var(--c-surface-3);
  color: var(--c-text);
  font-size: 11px;
  white-space: nowrap;
  cursor: pointer;
}
.wfl-foot-btn:hover {
  border-color: var(--c-accent);
}
.wfl-foot-btn.is-primary {
  flex: 1.4 1 0;
  border-color: var(--c-accent);
  background: var(--c-accent-weak);
  color: var(--c-accent);
}
.wfl-foot-btn:disabled {
  opacity: 0.55;
  cursor: default;
}
</style>
