<template>
  <!-- 翻译按钮：只在菜单里打开翻译开关后出现，贴在多行文本框右上角。
       点击 = 翻译当前内容；已处于译文状态时点击 = 恢复原文（可改完再翻） -->
  <button
    v-if="translateState.enabled"
    class="tr-btn"
    :class="{ 'is-on': showing }"
    type="button"
    :disabled="busy"
    :title="title"
    @pointerdown.stop
    @mousedown.prevent.stop
    @click.stop="onClick"
  >
    <!-- 转圈：翻译请求进行中 -->
    <svg v-if="busy" class="tr-spin" viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
      <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-dasharray="42 18" />
    </svg>
    <!-- 文 / A：一边中文一边拉丁文，一眼是翻译 -->
    <svg v-else viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
      <path
        d="M4.5 4.5h8M8.5 4.5v2M6 6.8c0 3.6-1.8 6-4 7.4M5 9.6c1.1 2.3 3 4.2 5.3 5.2"
        fill="none"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
      <path
        d="M12.6 20.5l4.2-9.5 4.2 9.5M14.1 17.2h5.4"
        fill="none"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </svg>
  </button>
</template>

<script setup>
import { computed, ref } from "vue";

import { toast } from "./useToast.js";
import { translateConfigured, translateState, translateText } from "./translate.js";

const props = defineProps({
  // 文本框当前内容；翻译结果通过 update 事件回抛，由调用方写回数据源
  value: { type: String, default: "" },
});

const emit = defineEmits(["update"]);

// 一次翻译的原文 / 译文 / 是否正显示译文。用户改了文字后再点，会按新内容重新翻译
const original = ref("");
const translated = ref("");
const showing = ref(false);
const busy = ref(false);

const title = computed(() => {
  if (busy.value) return "翻译中…";
  if (showing.value) return "恢复原文";
  return "翻译这段文字";
});

async function onClick() {
  if (busy.value) return;
  const current = props.value || "";
  // 正在看译文：一键切回原文，之后可以继续改、再翻
  if (showing.value && current === translated.value) {
    showing.value = false;
    emit("update", original.value);
    return;
  }
  if (!current.trim()) {
    toast("没有要翻译的内容");
    return;
  }
  if (!translateConfigured()) {
    toast("请先在菜单「百度翻译」里配置 API");
    return;
  }
  busy.value = true;
  try {
    const result = await translateText(current);
    if (!result) {
      toast("已是目标语言，无需翻译");
      return;
    }
    if (result === current) {
      toast("翻译结果与原文相同");
      return;
    }
    original.value = current;
    translated.value = result;
    showing.value = true;
    emit("update", result);
  } catch (error) {
    toast((error && error.message) || "翻译失败");
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped>
/* 绝对定位贴在容器右上角；容器需要 position: relative（各接入处已保证） */
.tr-btn {
  position: absolute;
  top: 6px;
  right: 6px;
  z-index: 3;
  display: grid;
  place-items: center;
  width: 24px;
  height: 22px;
  padding: 0;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: var(--c-inset);
  color: var(--c-muted);
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background 0.15s ease;
}

.tr-btn:hover {
  color: var(--c-text);
  border-color: var(--c-line-strong);
}

/* 译文状态：强调色描边，一眼看出「现在框里是译文，再点回原文」 */
.tr-btn.is-on {
  color: var(--c-accent);
  border-color: var(--c-accent);
  background: var(--c-accent-weak);
}

.tr-btn:disabled {
  cursor: default;
  opacity: 0.7;
}

/* 翻译中：图标转圈 */
.tr-spin {
  animation: tr-rotate 0.9s linear infinite;
}

@keyframes tr-rotate {
  to {
    transform: rotate(360deg);
  }
}
</style>