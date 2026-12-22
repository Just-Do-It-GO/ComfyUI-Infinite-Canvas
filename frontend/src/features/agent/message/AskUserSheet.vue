<template>
  <!-- 提问面板：从对话区底部升起，盖住输入框那一块。
       为什么不是模态：用户经常要一边看画布一边决定（用哪个工作流、哪个角色），
       盖住整个页面等于让人凭记忆回答。 -->
  <div v-if="op" class="ap-sheet">
    <!-- 小标题：几个字说清这次在确认什么（选工作流 / 角色风格 / 删除确认）。
         没有它，一串问题连续弹出来时用户分不清在答哪一步 -->
    <div class="ap-sheet-kicker">{{ title }}</div>
    <div class="ap-sheet-head">
      <span class="ap-sheet-title">{{ question }}</span>
      <span v-if="multiple" class="ap-sheet-hint">可多选</span>
      <span v-else-if="binary" class="ap-sheet-hint">选中下面这项才会执行</span>
    </div>

    <!-- 删除确认的附加信息：节点多时逐个列名字没人读得完，
         量级才是有效信息（「137 个」和「13 个」一眼能分出对错）。
         想看全部再展开 -->
    <div v-if="summary" class="ap-sheet-summary">
      <p class="ap-sheet-stats">{{ summary }}</p>
      <button
        v-if="list.length"
        type="button"
        class="ap-sheet-toggle"
        @click="showList = !showList"
      >
        {{ showList ? "收起" : "展开看全部" }}
      </button>
      <ul v-if="showList" class="ap-sheet-names">
        <li v-for="(name, i) in list" :key="i">{{ name }}</li>
      </ul>
    </div>

    <div class="ap-sheet-options">
      <button
        v-for="(opt, i) in options"
        :key="i"
        type="button"
        class="ap-sheet-opt"
        :class="{ 'is-on': isOn(i) }"
        @click="toggle(i)"
      >
        <!-- 单选画圆点、多选画方框：形状本身就在说明「能选几个」 -->
        <span class="ap-sheet-box" :class="{ 'is-radio': !multiple }" aria-hidden="true">
          <span v-if="isOn(i)" class="ap-sheet-dot" />
        </span>
        <span class="ap-sheet-body">
          <span class="ap-sheet-label">
            {{ opt.label }}
            <span v-if="opt.recommended" class="ap-sheet-rec">推荐</span>
          </span>
          <span v-if="opt.description" class="ap-sheet-desc">{{ opt.description }}</span>
        </span>
      </button>

      <!-- 自定义输入：默认开着。选项再全也可能没盖住用户想要的那个，
           关掉就等于把人锁死在模型列的选项里 -->
      <label v-if="allowCustom" class="ap-sheet-opt ap-sheet-custom" :class="{ 'is-on': custom.trim() }">
        <span class="ap-sheet-box" :class="{ 'is-radio': !multiple }" aria-hidden="true">
          <span v-if="custom.trim()" class="ap-sheet-dot" />
        </span>
        <input
          v-model="custom"
          class="ap-sheet-input"
          type="text"
          placeholder="输入你的答案"
          @keydown.enter.prevent="submit"
        />
      </label>
    </div>

    <div class="ap-sheet-actions">
      <!-- 删除确认这类只有「做 / 不做」的题，按钮叫「取消」比「跳过」清楚：
           跳过听起来像「这题先放着」，而这里的意思就是不删 -->
      <button type="button" class="ap-sheet-btn" @click="skip">
        {{ binary ? "取消" : "跳过" }}
      </button>
      <button
        type="button"
        class="ap-sheet-btn is-primary"
        :disabled="!picked.length && !custom.trim()"
        @click="submit"
      >
        {{ multiple ? "提交" : "确定" }}
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";

// 一条 ask_user 调用：{ state, args: { question, options, multiple, allow_custom } }
const props = defineProps({
  op: { type: Object, default: null },
});
const emit = defineEmits(["answer", "skip"]);

const picked = ref([]);   // 选中的下标（多选）
const custom = ref("");   // 自定义输入
const showList = ref(false);

// 删除确认的统计行与完整名单。少量节点（<= 10）直接列出来，
// 多了就只给统计——上百个名字铺满屏幕，用户只会盲点「删除」
const list = computed(() => {
  const names = Array.isArray(args.value?.titles) ? args.value.titles : [];
  if (names.length && names.length <= 10) return names;
  return showList.value ? names : [];
});
const summary = computed(() => {
  const names = Array.isArray(args.value?.titles) ? args.value.titles : [];
  if (!names.length) return "";
  const parts = [`共 ${names.length} 个节点`];
  const media = Number(args.value?.media || 0);
  const links = Number(args.value?.links || 0);
  if (media) parts.push(`${media} 个有产物`);
  if (links) parts.push(`${links} 个有连线`);
  // 重名要说出来：用户以为「删『节点1』」是删一个，实际会连同名的 11 个一起删
  const dups = Array.isArray(args.value?.duplicated) ? args.value.duplicated : [];
  if (dups.length) {
    const head = dups.slice(0, 3).map((d) => `「${d.title}」${d.count} 个`).join("、");
    const more = dups.length > 3 ? ` 等 ${dups.length} 个名字` : "";
    parts.push(`含重名：${head}${more}，会一起删掉`);
  }
  return parts.join(" · ");
});

// 默认 true：只有明确传 false 才关掉自定义输入。
// 模型常把布尔写成字符串（"false"），直接 !== false 会让它恒为真、关不掉——
// 这里按字符串内容判断，和工具层的 asBool 同一套规则
const asBool = (value, fallback = false) => {
  if (value === undefined || value === null) return fallback;
  if (typeof value === "boolean") return value;
  const text = String(value).trim().toLowerCase();
  if (!text) return fallback;
  return !["false", "0", "no", "off", "null", "undefined"].includes(text);
};

// 弹窗数据在 op.ask 上，不是 op.args——args 是工具的真实参数（比如删除的 nodeTitle），
// 答完还要拿它去执行工具，不能被弹窗字段覆盖
const args = computed(() => props.op?.ask || props.op?.args || {});
// options 在 schema 里是必填，但模型实测会漏（2026-12-22 出现过只给 question 的调用）。
// 漏了的时候面板就只剩一个输入框，用户看不懂在问什么——至少给「就这样 / 算了」两个兜底，
// 保证任何情况下都能作答
const options = computed(() => {
  const raw = Array.isArray(args.value.options) ? args.value.options.filter(Boolean) : [];
  if (raw.length) return raw;
  if (!args.value.question) return raw;
  return [
    { label: "就这样", value: "yes", description: "按你的判断继续" },
    { label: "算了", value: "no", description: "先不做" },
  ];
});
const multiple = computed(() => asBool(args.value.multiple));
const allowCustom = computed(() => asBool(args.value.allow_custom, true));
// 只有「做 / 不做」两种结局的题（删除确认）：底部按钮叫「取消」更直白
const binary = computed(() => options.value.length === 1 && !allowCustom.value);
const title = computed(() => String(args.value?.title || args.value?.kicker || "请确认"));
// 问题正文：以前模板里误写成 op.question（那份在 op.args 上，重构成 op.ask 之后取不到）
const question = computed(() => String(args.value?.question || ""));

// 换了一道题就重置：不然上一题的选中态会带过来
watch(
  () => props.op?.commandId,
  () => {
    picked.value = [];
    custom.value = "";
    showList.value = false;
  }
);

const isOn = (i) => picked.value.includes(i);

function toggle(i) {
  if (multiple.value) {
    picked.value = isOn(i)
      ? picked.value.filter((v) => v !== i)
      : [...picked.value, i];
    return;
  }
  // 单选：点已选中的那颗不取消（和原生 radio 一致），重选就是换一个
  picked.value = [i];
}

function submit() {
  const text = custom.value.trim();
  // 自己填了内容就用它；没填就看选了哪些选项
  const values = picked.value
    .map((i) => options.value[i])
    .filter(Boolean)
    .map((opt) => String(opt.value ?? opt.label ?? ""));
  emit("answer", {
    picked: values,
    custom: text,
    // 单选且没勾任何选项时，只可能是写了自定义答案
    skipped: false,
  });
}

function skip() {
  picked.value = [];
  custom.value = "";
  // 必须带上 skipped：上层靠这个字段区分「跳过」和「回答了但没选」
  // （以前 emit("skip") 不带参，answer 是 undefined，后端收到的只是「没有选择」）
  emit("skip", { skipped: true });
}
</script>

<style scoped>
/* 从面板底部升起、盖住输入区。
 *
 * 定位在 .ap-panel 上（那个是 position: relative）：
 *   left/right/bottom 都贴 0 → 横向铺满，纵向从底边长上来
 * 玻璃质感：半透明 + backdrop-blur，底下的输入框和消息会透出来一点，
 * 既说明「这里是盖上去的」，又不会像不透明黑板一样突兀。
 * 注意别用接近不透明的底色——第一版写 .98 完全不透明，看着像一块黑板。
 */
.ap-sheet {
  position: absolute;
  left: 8px;
  right: 8px;
  bottom: 8px;
  z-index: 20;
  max-height: 70%;
  display: flex;
  flex-direction: column;
  padding: 14px 14px 12px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--c-surface) 72%, transparent);
  border: 1px solid var(--c-line);
  box-shadow: 0 12px 40px var(--c-shadow);
  backdrop-filter: blur(18px) saturate(1.15);
  -webkit-backdrop-filter: blur(18px) saturate(1.15);
  animation: ap-sheet-in 0.18s ease-out;
}

@keyframes ap-sheet-in {
  from { transform: translateY(8px); opacity: 0; }
  to { transform: translateY(0); opacity: 1; }
}

.ap-sheet-kicker {
  margin-bottom: 6px;
  font-size: 11px;
  line-height: 1.4;
  color: var(--c-muted);
  letter-spacing: 0.02em;
}

.ap-sheet-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 10px;
}

.ap-sheet-title {
  flex: 1;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
}

.ap-sheet-hint {
  flex: none;
  font-size: 11px;
  color: var(--c-muted);
}

.ap-sheet-summary {
  margin-bottom: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--c-surface-3) 45%, transparent);
}

.ap-sheet-stats {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--c-text);
}

.ap-sheet-toggle {
  margin-top: 4px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--c-accent);
  font: inherit;
  font-size: 11.5px;
  cursor: pointer;
  text-decoration: underline;
  text-underline-offset: 2px;
}

.ap-sheet-names {
  margin: 6px 0 0;
  padding: 0 0 0 14px;
  max-height: 22vh;
  overflow-y: auto;
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--c-muted);
}

.ap-sheet-options {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow-y: auto;
}

.ap-sheet-opt {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  width: 100%;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: color-mix(in srgb, var(--c-surface-3) 60%, transparent);
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 0.12s, border-color 0.12s;
}

.ap-sheet-opt:hover {
  background: var(--c-hover);
}

.ap-sheet-opt.is-on {
  border-color: var(--c-accent);
  background: var(--c-accent-weak);
}

/* 单选框画圆、多选框画方：形状说明「能选几个」，比文字提示更快 */
.ap-sheet-box {
  flex: none;
  width: 14px;
  height: 14px;
  margin-top: 2px;
  border-radius: 3px;
  border: 1.5px solid var(--c-muted);
  display: flex;
  align-items: center;
  justify-content: center;
}

.ap-sheet-box.is-radio {
  border-radius: 50%;
}

.ap-sheet-opt.is-on .ap-sheet-box {
  border-color: var(--c-accent);
}

.ap-sheet-dot {
  width: 7px;
  height: 7px;
  border-radius: 2px;
  background: var(--c-accent);
}

.ap-sheet-box.is-radio .ap-sheet-dot {
  border-radius: 50%;
}

.ap-sheet-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.ap-sheet-label {
  font-size: 12.5px;
  line-height: 1.45;
  word-break: break-word;
}

.ap-sheet-rec {
  margin-left: 6px;
  padding: 0 5px;
  border-radius: 3px;
  font-size: 10.5px;
  color: var(--c-accent);
  background: var(--c-accent-weak);
}

.ap-sheet-desc {
  font-size: 11.5px;
  line-height: 1.45;
  color: var(--c-muted);
  word-break: break-word;
}

.ap-sheet-custom {
  align-items: center;
}

.ap-sheet-input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 12.5px;
}

.ap-sheet-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 10px;
}

.ap-sheet-btn {
  padding: 5px 14px;
  border-radius: 7px;
  border: 1px solid var(--c-border-strong);
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.ap-sheet-btn:hover {
  background: var(--c-hover);
}

.ap-sheet-btn.is-primary {
  border-color: transparent;
  background: var(--c-accent);
  color: #fff;
}

.ap-sheet-btn.is-primary:disabled {
  opacity: 0.45;
  cursor: default;
}
</style>