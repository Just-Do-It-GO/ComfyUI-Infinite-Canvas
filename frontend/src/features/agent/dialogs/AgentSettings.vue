<template>
  <FloatingWindow v-if="visible" :title="title" width="92vw" height="86vh" @close="close">
    <div class="as">
      <div class="as-body">
        <!-- 左：连接列表。一个连接 = 一个服务商（一套 base_url / api_key） -->
        <aside class="as-side">
          <div class="as-side-head">
            <span class="as-card-title">服务商连接</span>
            <button class="as-btn" type="button" @click="addProvider">新建</button>
          </div>
          <div class="as-list">
            <button
              v-for="p in draft.providers"
              :key="p.id"
              class="as-item"
              :class="{ 'is-active': p.id === activeId }"
              type="button"
              @click="selectProvider(p.id)"
            >
              <span class="as-item-name">{{ p.name || "未命名连接" }}</span>
              <span class="as-item-host">{{ hostOf(p.base_url) || "未填地址" }}</span>
              <span v-if="p.id === draft.default.provider" class="as-item-tag">默认</span>
            </button>
            <div v-if="!draft.providers.length" class="as-empty">还没有连接，点右上角新建</div>
          </div>
        </aside>

        <!-- 右：当前连接，按「连接 / 模型 / 参数」分成三块 -->
        <section v-if="active" class="as-main">
          <section class="as-card">
            <!-- 删除挂在「连接」这张卡的标题行：删的就是上面这几行配置，
                 不单独占一条横在空白处的按钮 -->
            <div class="as-card-head">
              <span class="as-card-title">连接</span>
              <button
                class="as-del"
                :class="{ 'is-confirm': deletingId === active.id }"
                type="button"
                @click="requestDelete(active.id)"
              >
                {{ deletingId === active.id ? "再点一次确认删除" : "删除连接" }}
              </button>
            </div>
            <div class="as-field">
              <span class="as-label">名称</span>
              <input
                v-model="active.name"
                class="as-input"
                type="text"
                placeholder="DeepSeek / 通义千问 / 本地 vLLM"
                spellcheck="false"
              />
            </div>
            <div class="as-field">
              <span class="as-label">Base URL</span>
              <input
                v-model="active.base_url"
                class="as-input"
                type="text"
                placeholder="https://api.deepseek.com/v1"
                spellcheck="false"
              />
            </div>
            <div class="as-field">
              <span class="as-label">API Key</span>
              <div class="as-key">
                <!-- 后端只回密文（enc:v1:…），默认圆点遮住；聚焦时整段选中，
                     直接输入就是替换，不会把新 key 拼进密文里 -->
                <input
                  v-model="active.api_key"
                  class="as-input"
                  :type="keyVisible ? 'text' : 'password'"
                  :placeholder="active.has_key ? '已配置，留空则不修改' : 'sk-…'"
                  autocomplete="new-password"
                  spellcheck="false"
                  @focus="selectKeyOnFocus"
                />
                <button
                  class="as-eye"
                  type="button"
                  :title="keyVisible ? '隐藏' : '显示'"
                  @click="keyVisible = !keyVisible"
                >
                  {{ keyVisible ? "隐藏" : "显示" }}
                </button>
              </div>
            </div>
            <div class="as-hint">key 只存在服务端（加密落盘），浏览器拿不到明文</div>
          </section>

          <section class="as-card">
            <div class="as-card-title">模型</div>
            <div class="as-chips">
              <span
                v-for="m in active.models"
                :key="m"
                class="as-chip"
                :class="{ 'is-default': isDefaultModel(active.id, m) }"
              >
                <button
                  class="as-chip-name"
                  type="button"
                  :title="isDefaultModel(active.id, m) ? '当前默认模型' : '设为默认模型'"
                  @click="makeDefault(active.id, m)"
                >
                  {{ m }}
                </button>
                <button
                  class="as-chip-think"
                  :class="{ 'is-on': isThinking(active.id, m) }"
                  type="button"
                  :title="
                    isThinking(active.id, m)
                      ? '已开启：请求会带 enable_thinking'
                      : '开启后对这个模型发 enable_thinking（不开启 = 走上游模型默认）'
                  "
                  @click="toggleThinking(active.id, m)"
                >
                  思考
                </button>
                <button
                  class="as-chip-x"
                  type="button"
                  title="移除这个模型"
                  aria-label="移除这个模型"
                  @click="removeModel(active.id, m)"
                >
                  <svg viewBox="0 0 12 12" width="9" height="9" aria-hidden="true">
                    <path
                      d="M3.2 3.2 8.8 8.8M8.8 3.2 3.2 8.8"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="1.7"
                      stroke-linecap="round"
                    />
                  </svg>
                </button>
              </span>
              <span v-if="!active.models.length" class="as-chips-empty">
                还没有模型：手动输入，或点右侧「拉取模型」
              </span>
            </div>
            <div class="as-model-add">
              <input
                v-model="newModel"
                class="as-input"
                type="text"
                placeholder="手动输入模型名，回车添加"
                spellcheck="false"
                @keydown.enter.prevent="addModel"
                @keydown.stop
              />
              <button class="as-btn" type="button" @click="addModel">添加</button>
              <button class="as-btn is-accent" type="button" :disabled="pulling" @click="pullModels">
                {{ pulling ? "拉取中…" : "拉取模型" }}
              </button>
            </div>
            <div class="as-hint">
              点模型名可设为默认；「思考」按模型开关（不点 = 不传参数，走上游默认）
            </div>
          </section>

          <section class="as-card">
            <div class="as-card-title">对话参数</div>
            <div class="as-field is-inline">
              <span class="as-label">上下文</span>
              <!-- 不再按「最近 N 轮」截断：轮数是拍脑袋的数，10 轮就能把一条长期要求冲掉。
                   现在只按 token 预算装填，装不下时把老历史压成摘要（见后端 _summarize_dropped） -->
              <input
                v-model.number="active.context_tokens"
                class="as-input as-num"
                type="number"
                min="4"
                max="2048"
                step="4"
              />
              <span class="as-note">K tokens</span>
              <!-- 常用档位紧跟单位后面，和「最近 N 轮 / K tokens」在同一行 -->
              <button
                v-for="opt in [
                  { k: 128, label: '128K' },
                  { k: 256, label: '256K' },
                  { k: 512, label: '512K' },
                  { k: 1024, label: '1M' },
                ]"
                :key="opt.k"
                class="as-quick"
                type="button"
                @click="active.context_tokens = opt.k"
              >
                {{ opt.label }}
              </button>
            </div>
            <label class="as-field is-inline">
              <span class="as-label">看图能力</span>
              <input v-model="active.vision" class="as-switch" type="checkbox" />
              <span class="as-note">开启后图片随消息发给当前模型</span>
            </label>
          </section>

          <!-- 高级配置：默认收起，绝大多数连接用不上；填了才发，留空就走服务商默认 -->
          <section class="as-card">
            <button class="as-card-head as-toggle" type="button" @click="advancedOpen = !advancedOpen">
              <span class="as-card-title">高级配置</span>
              <span class="as-toggle-hint">{{ advancedOpen ? "收起" : "展开" }}</span>
              <svg
                class="as-toggle-icon"
                :class="{ 'is-open': advancedOpen }"
                viewBox="0 0 24 24"
                width="12"
                height="12"
                aria-hidden="true"
              >
                <path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>

            <template v-if="advancedOpen">
              <div class="as-sub">输出与轮数</div>
              <div class="as-row">
                <span class="as-label">输出上限</span>
                <div class="as-row-body">
                  <input
                    class="as-input as-num"
                    type="number"
                    min="0"
                    max="200000"
                    step="1024"
                    placeholder="默认"
                    :value="active.max_tokens || ''"
                    @input="active.max_tokens = Math.max(0, Number($event.target.value) || 0)"
                  />
                  <button
                    v-for="n in [4096, 16384, 32768]"
                    :key="n"
                    class="as-quick"
                    type="button"
                    @click="active.max_tokens = n"
                  >
                    {{ n / 1024 }}K
                  </button>
                  <span class="as-note">留空 = 服务商默认</span>
                </div>
              </div>

              <div class="as-row">
                <span class="as-label">工具轮数</span>
                <div class="as-row-body">
                  <input
                    v-model.number="active.tool_rounds"
                    class="as-input as-num"
                    type="number"
                    min="1"
                    max="50"
                  />
                  <span class="as-note">一次提问最多连续调用几轮工具</span>
                </div>
              </div>

              <div class="as-sub">思考模式</div>
              <div class="as-row">
                <span class="as-label">参数名</span>
                <div class="as-row-body">
                  <input
                    v-model="active.thinking_param"
                    class="as-input is-short"
                    type="text"
                    spellcheck="false"
                    placeholder="enable_thinking"
                    @keydown.stop
                  />
                  <span class="as-note">支持点号嵌套，如 reasoning.effort</span>
                </div>
              </div>
              <div class="as-row">
                <span class="as-label">默认档</span>
                <div class="as-row-body">
                  <SelectBox
                    v-model="active.thinking_default"
                    class="as-input as-select as-narrow"
                    :options="thinkingOptions(active)"
                  />
                  <!-- 可选值直接跟在默认档后面：选的和列的是同一批档位，拆两行反而要多看一处 -->
                  <div class="as-chips">
                    <span v-for="v in active.thinking_values" :key="v" class="as-chip">
                      <span class="as-chip-value">{{ v }}</span>
                      <button
                        class="as-chip-x"
                        type="button"
                        title="移除这个可选值"
                        aria-label="移除这个可选值"
                        @click="removeThinkingValue(v)"
                      >
                        <svg viewBox="0 0 12 12" width="9" height="9" aria-hidden="true">
                          <path
                            d="M3.2 3.2 8.8 8.8M8.8 3.2 3.2 8.8"
                            fill="none"
                            stroke="currentColor"
                            stroke-width="1.7"
                            stroke-linecap="round"
                          />
                        </svg>
                      </button>
                    </span>
                    <!-- 添加框就放在 chip 末尾：回车即加，不额外占一行 -->
                    <input
                      v-model="newThinkingValue"
                      class="as-chip-add"
                      type="text"
                      placeholder="加可选值，回车"
                      spellcheck="false"
                      @keydown.enter.prevent="addThinkingValue"
                      @keydown.stop
                    />
                  </div>
                </div>
              </div>

              <div class="as-hint">
                值按字面量发（true/false 转布尔、纯数字转数字），写 default 表示不发。
                哪些模型带这个参数由模型行上的「思考」开关决定；这套档位整个连接共用，切换模型会回到默认档。
              </div>

              <div class="as-sub">采样参数</div>
              <div class="as-grid3">
                <label class="as-mini">
                  <span class="as-mini-label">Temperature</span>
                  <input
                    v-model.number="active.temperature"
                    class="as-input"
                    type="number"
                    min="0"
                    max="2"
                    step="0.1"
                    placeholder="默认"
                  />
                </label>
                <label class="as-mini">
                  <span class="as-mini-label">Top P</span>
                  <input
                    v-model.number="active.top_p"
                    class="as-input"
                    type="number"
                    min="0"
                    max="1"
                    step="0.05"
                    placeholder="默认"
                  />
                </label>
                <label class="as-mini">
                  <span class="as-mini-label">Top K</span>
                  <input
                    class="as-input"
                    type="number"
                    min="0"
                    max="100"
                    placeholder="默认"
                    :value="active.top_k || ''"
                    @input="active.top_k = Math.max(0, Number($event.target.value) || 0)"
                  />
                </label>
              </div>
            </template>
          </section>
        </section>
        <section v-else class="as-main as-main-empty">
          左侧新建一个连接，填入 Base URL 和 API Key 就能用了。
        </section>
      </div>

      <div class="as-foot">
        <span class="as-label">默认模型</span>
        <SelectBox v-model="defaultKey" class="as-input as-select as-default" :options="modelOptions" />
        <!-- 长期指令：用户交代的「以后都这样做」，作为永久上下文注入，不参与历史压缩 -->
        <button
          class="as-btn as-instr"
          type="button"
          :title="'长期指令：写在这里的规则每次对话都生效，不会被历史压缩冲掉'"
          @click="instructionsOpen = !instructionsOpen"
        >
          长期指令
        </button>
        <span class="as-msg" :class="{ 'is-error': error }">{{ message }}</span>
        <button class="as-btn is-accent" type="button" :disabled="saving" @click="save">
          {{ saving ? "保存中…" : "保存" }}
        </button>
      </div>

      <!-- 长期指令编辑面板：内容随「保存」一起落盘。
           外面这层是全窗口遮罩，面板在遮罩里居中 -->
      <div v-if="instructionsOpen" class="as-instr-mask" @click.self="instructionsOpen = false">
        <div class="as-instr-panel">
        <div class="as-instr-head">
          <span>长期指令</span>
          <button class="as-instr-close" type="button" title="收起" @click="instructionsOpen = false">×</button>
        </div>
        <p class="as-instr-tip">
          写在这里的规则每次对话都生效，不会被历史压缩冲掉。一行一条更清楚。
        </p>
        <textarea
          v-model="draft.instructions"
          class="as-instr-text"
          spellcheck="false"
          placeholder="每行一条，例如：&#10;跑四视图时一律使用我提示词库里的「四视图」原文&#10;重新生成时新建节点，不要覆盖画布上已有的产物&#10;出图默认用 3:2，不要每次问我"
        ></textarea>
        <div class="as-instr-foot">
          <span class="as-instr-count">{{ instructionsSummary }}</span>
          <button class="as-btn is-accent" type="button" :disabled="saving" @click="save">
            {{ saving ? "保存中…" : "保存" }}
          </button>
        </div>
        </div>
      </div>
    </div>
  </FloatingWindow>
</template>

<script>
export const meta = { key: "agent-settings", title: "模型配置", order: 4 };
</script>

<script setup>
import { computed, reactive, ref, watch } from "vue";
import FloatingWindow from "../../../ui/FloatingWindow.vue";
import SelectBox from "../../../ui/SelectBox.vue";
import { closeDialog, isDialogOpen } from "../../../shared/dialogState.js";
import { loadAgentConfig } from "../useAgent.js";
import { fetchAgentConfig, fetchAgentModels, saveAgentConfig } from "../api.js";
import { toast } from "../../../shared/useToast.js";

const key = "agent-settings";
const title = "模型配置";
const visible = computed(() => isDialogOpen(key));

// 本地草稿：改完点保存才落盘，避免一边输入一边写磁盘
const draft = reactive({ providers: [], default: { provider: "", model: "" }, instructions: "" });
// 长期指令面板：默认收起，点按钮展开
const instructionsOpen = ref(false);
const instructionsCount = computed(() => String(draft.instructions || "").trim().length);
// 底部那句提示：明确是「几条 + 多少个字」，避免把字符数误读成条数
const instructionsSummary = computed(() => {
  const lines = String(draft.instructions || "")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  if (!lines.length) return "还没有规则，一行写一条";
  return `${lines.length} 条规则 · ${instructionsCount.value} 字`;
});
const activeId = ref("");
const newModel = ref("");
const keyVisible = ref(false);
const pulling = ref(false);
// 高级配置折叠状态：默认收起，一个连接配一次就够了
const advancedOpen = ref(false);
const newThinkingValue = ref("");
const saving = ref(false);
const deletingId = ref("");
const message = ref("");
const error = ref(false);

const active = computed(() => draft.providers.find((p) => p.id === activeId.value) || null);

const defaultOptions = computed(() =>
  draft.providers.flatMap((p) =>
    (p.models || []).map((m) => ({
      value: `${p.id}\u0000${m}`,
      label: `${p.name || p.id} / ${m}`,
    }))
  )
);

// 默认模型 = 连接 + 模型名，用一个下拉表达（value 里用 \u0000 分隔）
const defaultKey = computed({
  get() {
    const pick = draft.default || {};
    return pick.provider && pick.model ? `${pick.provider}\u0000${pick.model}` : "";
  },
  set(value) {
    const [provider, model] = String(value || "").split("\u0000");
    draft.default = { provider: provider || "", model: model || "" };
  },
});

// 一个模型都没配时给个占位项，不然下拉是空的
const modelOptions = computed(() =>
  defaultOptions.value.length ? defaultOptions.value : [{ value: "", label: "（还没有可用模型）" }]
);


function thinkingOptions(provider) {
  return (provider?.thinking_values || []).map((v) => ({
    value: v,
    label: v === "default" ? "默认（不发参数）" : v,
  }));
}

function resetDraft(data) {
  draft.providers = (data.providers || []).map((p) => ({ ...p, models: [...(p.models || [])] }));
  draft.default = { ...(data.default || { provider: "", model: "" }) };
  draft.instructions = String(data.instructions || "");
  activeId.value = draft.default.provider || draft.providers[0]?.id || "";
  deletingId.value = "";
  newModel.value = "";
}

async function load() {
  message.value = "";
  error.value = false;
  try {
    const data = await fetchAgentConfig();
    resetDraft(data || {});
  } catch (err) {
    error.value = true;
    message.value = err.message || "读取失败";
  }
}

// 每次打开都重新读一遍：别的标签页可能刚改过
watch(visible, (on) => {
  if (on) load();
});

function close() {
  closeDialog(key);
}

function hostOf(url) {
  try {
    return new URL(url).host;
  } catch {
    return "";
  }
}

function selectKeyOnFocus(event) {
  const el = event.target;
  if (el && typeof el.value === "string" && el.value.startsWith("enc:v1:")) el.select();
}

function addProvider() {
  const id = `p${Date.now().toString(36)}`;
  draft.providers.push({
    id,
    name: "新连接",
    base_url: "",
    api_key: "",
    models: [],
    thinking_models: [],
    vision: false,
    context_turns: 10,
    context_tokens: 128,
    // 高级参数：0 / null = 不传（服务商默认）
    max_tokens: 0,
    tool_rounds: 12,
    temperature: null,
    top_p: null,
    top_k: 0,
    thinking_param: "enable_thinking",
    thinking_values: ["true", "false"],
    thinking_default: "true",
    has_key: false,
  });
  activeId.value = id;
  keyVisible.value = false;
}

function selectProvider(id) {
  activeId.value = id;
  keyVisible.value = false;
  newModel.value = "";
  deletingId.value = "";
}

// 删除要连点两次：删连接顺带把 key 一起丢掉，误点代价太大
function requestDelete(id) {
  if (deletingId.value !== id) {
    deletingId.value = id;
    return;
  }
  draft.providers = draft.providers.filter((p) => p.id !== id);
  if (draft.default.provider === id) {
    const next = draft.providers[0];
    draft.default = next
      ? { provider: next.id, model: (next.models || [])[0] || "" }
      : { provider: "", model: "" };
  }
  activeId.value = draft.providers[0]?.id || "";
  deletingId.value = "";
}

function addModel() {
  const name = newModel.value.trim();
  if (!active.value || !name) return;
  if (!active.value.models.includes(name)) active.value.models.push(name);
  newModel.value = "";
}

function removeModel(providerId, name) {
  const provider = draft.providers.find((p) => p.id === providerId);
  if (!provider) return;
  provider.models = provider.models.filter((m) => m !== name);
  // 思考开关是挂在模型名上的：模型被删了，标记也一起清掉，别留脏数据
  provider.thinking_models = (provider.thinking_models || []).filter((m) => m !== name);
  // 默认模型被移掉了：退到这个连接的第一个模型，别留悬空默认值
  if (draft.default.provider === providerId && draft.default.model === name) {
    draft.default = { provider: providerId, model: provider.models[0] || "" };
  }
}

function isThinking(providerId, name) {
  const provider = draft.providers.find((p) => p.id === providerId);
  return !!provider && (provider.thinking_models || []).includes(name);
}

// 思考模式是模型级属性：同一个连接下可以只给推理模型打开
function toggleThinking(providerId, name) {
  const provider = draft.providers.find((p) => p.id === providerId);
  if (!provider) return;
  const list = provider.thinking_models || [];
  provider.thinking_models = list.includes(name)
    ? list.filter((m) => m !== name)
    : [...list, name];
}

/** 自定义思考可选值（如 light / high / max）：顺序即展示顺序，第一个是兜底默认 */
function addThinkingValue() {
  const provider = active.value;
  if (!provider) return;
  const value = String(newThinkingValue.value || "").trim();
  if (!value) return;
  if (value.length > 40) return;
  if (!provider.thinking_values.includes(value)) {
    provider.thinking_values = [...provider.thinking_values, value];
  }
  newThinkingValue.value = "";
}

function removeThinkingValue(value) {
  const provider = active.value;
  if (!provider) return;
  // 至少留一个可选值，否则思考开关就没有意义了
  if (provider.thinking_values.length <= 1) return;
  provider.thinking_values = provider.thinking_values.filter((v) => v !== value);
  // 默认值被删掉了：退回第一个，别留悬空选择
  if (!provider.thinking_values.includes(provider.thinking_default)) {
    provider.thinking_default = provider.thinking_values[0];
  }
}

function isDefaultModel(providerId, name) {
  return draft.default.provider === providerId && draft.default.model === name;
}

function makeDefault(providerId, name) {
  draft.default = { provider: providerId, model: name };
}

async function pullModels() {
  if (!active.value || pulling.value) return;
  pulling.value = true;
  message.value = "";
  error.value = false;
  try {
    const data = await fetchAgentModels({
      provider: active.value.id,
      base_url: active.value.base_url,
      api_key: active.value.api_key,
    });
    if (!Array.isArray(data?.models) || !data.models.length) {
      throw new Error("拉取失败");
    }
    const before = active.value.models.length;
    for (const name of data.models) {
      if (!active.value.models.includes(name)) active.value.models.push(name);
    }
    if (!draft.default.model && active.value.models.length) {
      draft.default = { provider: active.value.id, model: active.value.models[0] };
    }
    message.value = `拉取到 ${data.models.length} 个模型，新增 ${active.value.models.length - before} 个`;
  } catch (err) {
    error.value = true;
    message.value = err.message || "拉取失败";
  } finally {
    pulling.value = false;
  }
}

async function save() {
  if (saving.value) return;
  saving.value = true;
  message.value = "";
  error.value = false;
  try {
    const data = await saveAgentConfig({
      instructions: draft.instructions || "",
      providers: draft.providers.map((p) => ({
        id: p.id,
        name: p.name,
        base_url: p.base_url,
        api_key: p.api_key,
        models: p.models,
        thinking_models: p.thinking_models || [],
        vision: !!p.vision,
        context_turns: Number(p.context_turns) || 10,
        context_tokens: Number(p.context_tokens) || 128,
        max_tokens: Number(p.max_tokens) || 0,
        tool_rounds: Number(p.tool_rounds) || 12,
        // 留空要发 null，不能发 ""（后端会当成没填）
        temperature: p.temperature === "" ? null : p.temperature,
        top_p: p.top_p === "" ? null : p.top_p,
        top_k: Number(p.top_k) || 0,
        thinking_param: p.thinking_param || "enable_thinking",
        thinking_values: p.thinking_values || [],
        thinking_default: p.thinking_default || "",
      })),
      default: draft.default,
    });
    // 用后端回写的版本覆盖草稿：里面的 key 已经换回密文，再点保存不会覆盖真 key
    resetDraft(data || {});
    await loadAgentConfig();
    toast.success("模型配置已保存");
  } catch (err) {
    error.value = true;
    message.value = err.message || "保存失败";
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped>
.as {
  display: flex;
  flex-direction: column;
  gap: 14px;
  height: 100%;
  min-height: 0;
  color: var(--c-text);
}

.as-body {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  gap: 14px;
}

/* ---------------- 左：连接列表 ---------------- */
.as-side {
  /* 和工作流配置的左栏同宽（.wf-left 的 268px），两个弹窗开起来不会左右跳 */
  flex: 0 0 268px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
  padding: 10px;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: var(--c-input-bg);
}

.as-side-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

/* 分区标题：和「工作流配置」同一套小字距标签 */
.as-card-title {
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--c-muted);
}

.as-list {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-right: 2px;
  overflow-y: auto;
}

.as-item {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--c-text);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}

.as-item:hover {
  background: var(--c-hover);
}

.as-item.is-active {
  border-color: var(--c-border-strong);
  background: var(--c-surface-3);
}

.as-item-name {
  font-size: 12.5px;
  font-weight: 600;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  padding-right: 40px;
}

.as-item-host {
  font-size: 11px;
  color: var(--c-muted);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  padding-right: 40px;
}

.as-item-tag {
  position: absolute;
  top: 7px;
  right: 8px;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--c-accent-weak);
  color: var(--c-accent);
  font-size: 10px;
}

.as-empty {
  padding: 24px 8px;
  text-align: center;
  font-size: 12px;
  color: var(--c-muted);
}

/* ---------------- 右：分块表单 ---------------- */
.as-main {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-right: 2px;
  overflow-y: auto;
}

.as-main-empty {
  align-items: center;
  justify-content: center;
  color: var(--c-muted);
  font-size: 12px;
}

/* 一张卡 = 一组设置：比平铺的输入框多一层底色和边界，扫一眼就知道哪几行是一伙的 */
.as-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: var(--c-input-bg);
}

.as-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  /* 标题行比下面的字段矮一点，跟左侧「服务商连接 / 新建」那行对齐 */
  margin: -2px 0 0;
}

/* 删除连接：常驻危险色（一眼能看出是删除），悬停加深底色，点一次进入确认态 */
.as-del {
  padding: 3px 8px;
  border: 1px solid var(--c-danger-line);
  border-radius: 6px;
  background: transparent;
  color: var(--c-danger);
  font-family: inherit;
  font-size: 11px;
  line-height: 1.4;
  cursor: pointer;
  transition: color 0.15s, background 0.15s, border-color 0.15s;
}

.as-del:hover {
  border-color: var(--c-danger);
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

.as-del.is-confirm {
  border-color: var(--c-danger);
  background: var(--c-danger);
  color: var(--c-on-accent);
}

/* 高级配置整行当折叠开关用：铺满卡片宽，点哪儿都能展开 */
.as-toggle {
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  cursor: pointer;
}

.as-toggle-hint {
  margin-left: auto;
  color: var(--c-muted);
  font-size: 11px;
}

.as-toggle-icon {
  color: var(--c-muted);
  transition: transform 0.16s;
}

.as-toggle-icon.is-open {
  transform: rotate(180deg);
}

/* 高级配置里的「标签 + 控件」统一走两列网格：标签列固定宽，右边内容自己排，
   不会因为输入框 width:100% 把整行挤断 */
.as-row {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  align-items: center;
  gap: 10px;
}

.as-row-body {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.as-row-body .as-input {
  width: auto;
  flex: 1 1 auto;
  min-width: 0;
}

.as-row-body .as-num {
  flex: 0 0 88px;
}

/* 参数名这类短值：固定宽度，别把一行撑满 */
.as-row-body .as-input.is-short {
  flex: 0 0 190px;
  width: 190px;
}

.as-row-body .as-narrow {
  flex: 0 0 148px;
}

/* chips 槽跟在默认档下拉后面：给它一个最小宽度，chip 多了在里面自己换行，
   不至于把「加可选值」输入框挤到下一行 */
.as-row-body .as-chips {
  flex: 1 1 220px;
  min-height: 32px;
  padding: 3px 6px;
}

.as-row-body .as-note {
  flex: 0 0 auto;
  white-space: nowrap;
}

/* 高级配置的分组小标题：和上面的分区分开一档 */
.as-sub {
  margin-top: 2px;
  padding-top: 9px;
  border-top: 1px solid var(--c-line);
  color: var(--c-muted);
  font-size: 10px;
  letter-spacing: 0.08em;
}

.as-sub:first-child {
  margin-top: 0;
  padding-top: 0;
  border-top: 0;
}

/* 采样参数三列等宽 */
.as-grid3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.as-quick {
  flex: 0 0 auto;
  padding: 4px 8px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
}

.as-quick:hover {
  border-color: var(--c-border-strong);
  color: var(--c-text);
}

/* 采样参数三个小输入并排 */
.as-mini {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.as-mini .as-input {
  width: 100%;
  flex: none;
}

.as-mini-label {
  color: var(--c-muted);
  font-size: 10px;
  letter-spacing: 0.06em;
}

.as-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

/* 开关 / 下拉这种一行放得下的，标签在左、内容在右 */
.as-field.is-inline {
  flex-direction: row;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.as-label {
  flex: 0 0 auto;
  color: var(--c-muted);
  font-size: 11px;
}

.as-field.is-inline .as-label {
  width: 60px;
}

.as-input {
  width: 100%;
  min-width: 0;
  height: 32px;
  padding: 0 10px;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: var(--c-surface-2);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
  transition: border-color 0.15s;
}

.as-input:focus {
  border-color: var(--c-border-strong);
}

.as-input::placeholder {
  color: var(--c-muted-2);
}

.as-select {
  flex: 0 0 104px;
  width: auto;
  padding-right: 4px;
  cursor: pointer;
}

.as-num {
  flex: 0 0 76px;
  width: auto;
  text-align: center;
}

.as-default {
  flex: 0 1 300px;
  width: auto;
}

.as-divider {
  flex: 0 0 auto;
  width: 1px;
  height: 16px;
  background: var(--c-line);
}

.as-note,
.as-hint {
  font-size: 11px;
  color: var(--c-muted);
  line-height: 1.5;
}

.as-hint {
  margin-top: -2px;
}

/* key 输入框：右侧留出「显示 / 隐藏」 */
.as-key {
  position: relative;
  display: flex;
  min-width: 0;
}

.as-key .as-input {
  padding-right: 48px;
}

.as-eye {
  position: absolute;
  right: 4px;
  top: 5px;
  height: 22px;
  padding: 0 6px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
}

.as-eye:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

/* 模型 chip：外框是「槽」，chip 本身带底色，默认模型用主题色 */
.as-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  min-height: 40px;
  padding: 7px 8px;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: color-mix(in srgb, var(--c-text) 3%, transparent);
}

.as-chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: var(--c-surface-3);
  color: var(--c-text);
  font-size: 12px;
  overflow: hidden;
}

.as-chip.is-default {
  border-color: color-mix(in srgb, var(--c-accent) 55%, transparent);
  background: var(--c-accent-weak);
}

.as-chip-name {
  max-width: 220px;
  padding: 3px 4px 3px 9px;
  border: 0;
  background: transparent;
  color: inherit;
  font-family: inherit;
  font-size: 12px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
}

.as-chip.is-default .as-chip-name {
  color: var(--c-accent);
}

/* 思考可选值：纯展示，不可点，所以不用 .as-chip-name 的指针样式 */
.as-chip-value {
  padding: 3px 2px 3px 9px;
  font-size: 12px;
  white-space: nowrap;
}

/* 模型级的「思考」开关：默认灰字，开了才点亮，避免一排 chip 全是亮色 */
.as-chip-think {
  flex: 0 0 auto;
  padding: 2px 6px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted-2);
  font-family: inherit;
  font-size: 10px;
  line-height: 1.4;
  cursor: pointer;
  transition: color 0.15s, background 0.15s;
}

.as-chip-think:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

.as-chip-think.is-on {
  background: color-mix(in srgb, var(--c-accent) 18%, transparent);
  color: var(--c-accent);
}

.as-chip-x {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 22px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
}

.as-chip-x svg {
  display: block;
}

.as-chip-x:hover {
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

/* 「加可选值」输入框：直接长在 chip 槽里，跟 chip 同高、无边框，
   看起来就是这个列表的末尾一格 */
.as-chip-add {
  flex: 1 1 96px;
  min-width: 88px;
  height: 24px;
  padding: 0 4px;
  border: 0;
  background: transparent;
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
}

.as-chip-add::placeholder {
  color: var(--c-muted-2);
}

.as-chips-empty {
  font-size: 11px;
  color: var(--c-muted);
  padding: 5px 0;
}

.as-model-add {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* ---------------- 通用按钮 ---------------- */
.as-btn {
  flex: 0 0 auto;
  padding: 6px 12px;
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--c-surface-3);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 0.15s, background 0.15s, color 0.15s;
}

.as-btn:hover:not(:disabled) {
  border-color: var(--c-accent);
}

.as-btn:disabled {
  opacity: 0.5;
  cursor: default;
}

.as-btn.is-accent {
  border-color: transparent;
  background: var(--c-accent);
  color: var(--c-on-accent);
}

.as-btn.is-accent:hover:not(:disabled) {
  filter: brightness(1.08);
}

/* ---------------- 底栏 ---------------- */
.as-foot {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: var(--c-input-bg);
}

/* 长期指令：按钮上的小圆点显示已写多少字，面板浮在底部之上 */
.as-instr {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

/* 全窗口遮罩：把焦点收在面板上，点空白处收起 */
/* 遮罩盖满整个弹窗：.float-window 上有 transform，fixed 会被它锁成
   内容区的包含块，所以用 absolute + 负边距抵消 .float-body 的 16px padding，
   这样遮罩才铺满整个窗口，面板也才是相对窗口居中 */
.as-instr-mask {
  /* 用 fixed + 视口单位对齐整个弹窗：.float-window 是 fixed 居中、
     宽 92vw / 高 86vh，所以照着同样的尺寸和居中方式铺一层遮罩，
     面板在遮罩里 flex 居中 = 窗口居中。
     （放在 .float-body 里用 absolute 会跟着内容滚动、还会被 padding 收边） */
  position: fixed;
  top: 50%;
  left: 50%;
  width: 92vw;
  height: 86vh;
  transform: translate(-50%, -50%);
  z-index: 19;
  display: flex;
  align-items: center;
  justify-content: center;
  /* 面板贴满遮罩，只留这一圈边距；想更大就调小它 */
  padding: 40px;
  background: rgba(0, 0, 0, 0.35);
  border-radius: 20px;
}

.as-instr-panel {
  /* 不要撑满整窗：900 宽、最高 520 足够写几十条规则，
     再大就只是空着的深色块，反而压住底下的配置让人看不清自己在改什么 */
  width: min(900px, 100%);
  height: min(520px, 100%);
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 18px;
  border-radius: 12px;
  border: 1px solid var(--c-border);
  /* 毛玻璃：和 SelectBox 下拉同一套写法。玻璃主题下 --c-panel 只有 0.55 透明度，
     单靠 blur 糊不住底下的大字，所以先垫一层 --c-bg 压住，
     再叠一层 --c-panel 保留主题色调，合计接近不透明但仍有模糊质感 */
  background: linear-gradient(
      color-mix(in srgb, var(--c-panel) 86%, transparent),
      color-mix(in srgb, var(--c-panel) 86%, transparent)
    ),
    color-mix(in srgb, var(--c-bg) 92%, transparent);
  backdrop-filter: blur(18px) saturate(140%);
  -webkit-backdrop-filter: blur(18px) saturate(140%);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
}

.as-instr-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 600;
  color: var(--c-text);
}

.as-instr-close {
  width: 20px;
  height: 20px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--c-muted);
  font-size: 15px;
  line-height: 1;
  cursor: pointer;
}

.as-instr-close:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

.as-instr-tip {
  margin: 0;
  font-size: 11px;
  line-height: 1.6;
  color: var(--c-muted);
}

.as-instr-text {
  flex: 1 1 auto;
  width: 100%;
  /* 占满面板剩余高度；min-height 兜底，窗口再小也留出能写几行的空间 */
  min-height: 160px;
  padding: 14px 16px;
  /* 输入区做成一整块浅色圆角面板：--c-input 在暗色主题下和面板几乎同色，
     看不出「这里能打字」，所以用文字色的极低透明度提亮一层 */
  border-radius: 12px;
  border: 1px solid var(--c-border);
  background: color-mix(in srgb, var(--c-text) 7%, transparent);
  color: var(--c-text);
  font-size: 12.5px;
  line-height: 1.85;
  font-family: inherit;
  resize: none;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.as-instr-text:hover {
  background: color-mix(in srgb, var(--c-text) 9%, transparent);
}

.as-instr-text:focus {
  outline: none;
  background: color-mix(in srgb, var(--c-text) 10%, transparent);
  border-color: color-mix(in srgb, var(--accent-yellow) 65%, transparent);
}

.as-instr-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.as-instr-count {
  font-size: 11px;
  color: var(--c-muted);
}

.as-msg {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 12px;
  color: var(--c-muted);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.as-msg.is-error {
  color: var(--c-danger);
}

.as-switch {
  flex: 0 0 auto;
  width: 34px;
  height: 18px;
  margin: 0;
  appearance: none;
  -webkit-appearance: none;
  border: 1px solid var(--c-line-strong);
  border-radius: 999px;
  background: var(--c-surface-3);
  position: relative;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}

.as-switch::after {
  content: "";
  position: absolute;
  top: 2px;
  left: 2px;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--c-muted);
  transition: transform 0.15s, background 0.15s;
}

.as-switch:checked {
  border-color: color-mix(in srgb, var(--c-accent) 60%, transparent);
  background: var(--c-accent-weak);
}

.as-switch:checked::after {
  transform: translateX(16px);
  background: var(--c-accent);
}
</style>
