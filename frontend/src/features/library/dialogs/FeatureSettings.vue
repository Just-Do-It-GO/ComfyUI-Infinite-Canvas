<template>
  <!-- 功能设置：菜单里的「功能设置」入口打开。
       左列是功能区清单，右列是选中功能的配置明细；每个功能各自有保存按钮，互不牵连。
       以后加新功能：往 features 里加一项，再在右列补一个对应的 v-if 区块即可 -->
  <FloatingWindow v-if="visible" title="功能设置" width="92vw" height="86vh" @close="close">
    <div class="fs">
      <!-- 左：功能区 -->
      <div class="fs-side">
        <div class="fs-side-head">功能</div>
        <button
          v-for="f in features"
          :key="f.key"
          class="fs-feature"
          :class="{ 'is-active': active === f.key }"
          type="button"
          @click="active = f.key"
        >
          <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">
            <path
              d="M4.5 4.5h8M8.5 4.5v2M6 6.8c0 3.6-1.8 6-4 7.4M5 9.6c1.1 2.3 3 4.2 5.3 5.2"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
            <path
              d="M12.6 20.5l4.2-9.5 4.2 9.5M14.1 17.2h5.4"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
          <span>{{ f.label }}</span>
        </button>
      </div>

      <!-- 右：明细区 -->
      <div class="fs-main">
        <!-- 百度翻译 -->
        <template v-if="active === 'translate'">
          <div class="fs-sec-title">百度翻译</div>
          <div class="fs-row">
            <span class="fs-label">翻译按钮</span>
            <div class="fs-toggle">
              <button
                class="fs-switch"
                :class="{ 'is-on': translateState.enabled }"
                type="button"
                role="switch"
                :aria-checked="translateState.enabled"
                :title="translateState.enabled ? '关闭节点上的翻译按钮' : '在节点的多行文本框上显示翻译按钮'"
                @click="setTranslateEnabled(!translateState.enabled)"
              >
                <span class="fs-switch-dot" />
              </button>
              <span class="fs-state">{{ translateState.enabled ? "开" : "关" }}</span>
            </div>
          </div>
          <div class="fs-row">
            <span class="fs-label">AppID</span>
            <input
              v-model="appId"
              class="fs-input"
              type="text"
              placeholder="百度翻译的 AppID"
              spellcheck="false"
              autocomplete="off"
            />
          </div>
          <div class="fs-row">
            <span class="fs-label">密钥</span>
            <input
              v-model="secret"
              class="fs-input"
              type="password"
              :placeholder="secretPlaceholder"
              spellcheck="false"
              autocomplete="off"
            />
          </div>
          <p class="fs-tip">密钥只保存在服务端，页面只显示遮码；留空保存 = 不修改密钥。</p>
        </template>

        <div class="fs-foot">
          <button class="fs-btn" type="button" :disabled="saving" @click="save">
            {{ saving ? "保存中" : "保存" }}
          </button>
        </div>
      </div>
    </div>
  </FloatingWindow>
</template>

<script>
export const meta = { key: "settings", title: "功能设置", order: 6 };
</script>

<script setup>
import { computed, ref, watch } from "vue";
import FloatingWindow from "../../../ui/FloatingWindow.vue";
import { closeDialog, isDialogOpen } from "../../../shared/dialogState.js";
import { toast } from "../../../shared/useToast.js";
import { translateState, saveTranslateConfig, setTranslateEnabled } from "../../../shared/translate.js";

const key = "settings";
const visible = computed(() => isDialogOpen(key));

// 左列功能区清单；现在只有翻译，后面加功能往这里塞
const features = [{ key: "translate", label: "百度翻译" }];
const active = ref("translate");

const appId = ref(translateState.appid);
const secret = ref("");
const saving = ref(false);

// 已配置过密钥时框里留空就行，占位文字告诉用户当前存的是哪一把
const secretPlaceholder = computed(() =>
  translateState.secretSet
    ? `已配置（${translateState.secretMask}），留空不改`
    : "密钥 Secret"
);

// 每次打开都把最新配置同步进表单，密钥框永远从空开始
watch(visible, (open) => {
  if (!open) return;
  active.value = "translate";
  appId.value = translateState.appid;
  secret.value = "";
});

function close() {
  closeDialog(key);
}

async function save() {
  saving.value = true;
  try {
    await saveTranslateConfig({
      appid: appId.value.trim(),
      secret: secret.value.trim(),
    });
    secret.value = "";
    toast("百度翻译配置已保存");
  } catch (error) {
    toast((error && error.message) || "保存失败");
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped>
.fs {
  display: flex;
  gap: 14px;
  height: 100%;
}

/* 左列功能区：和模型配置 / 工作流配置的左栏同宽同底色（268px），弹窗之间左右不跳 */
.fs-side {
  flex: 0 0 268px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: var(--c-input-bg);
  overflow-y: auto;
}

.fs-side-head {
  flex: 0 0 auto;
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--c-muted);
  padding: 0 2px;
}

.fs-feature {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 12px;
  text-align: left;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}

.fs-feature:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

.fs-feature.is-active {
  border-color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 14%, transparent);
  color: var(--c-text);
}

/* 右列明细区：和左栏同样框起来（同底色同圆角），和模型配置的卡片一个观感 */
.fs-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: var(--c-input-bg);
  overflow-y: auto;
}

.fs-sec-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--c-text);
}

.fs-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.fs-label {
  flex: 0 0 64px;
  font-size: 12px;
  color: var(--c-muted);
  white-space: nowrap;
}

.fs-input {
  flex: 1;
  min-width: 0;
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--c-line);
  border-radius: 7px;
  /* 右列卡片底色是 input-bg，输入框用更深的 surface-2 才分得出来（同模型配置） */
  background: var(--c-surface-2);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
  transition: border-color 0.15s ease;
}

.fs-input:focus {
  border-color: var(--c-accent);
}

.fs-input::placeholder {
  color: var(--c-muted);
}

.fs-tip {
  margin: 0;
  font-size: 11px;
  line-height: 1.5;
  color: var(--c-muted);
}

.fs-foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  margin-top: auto;
  padding-top: 4px;
}

.fs-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
}

.fs-state {
  font-size: 12px;
  color: var(--c-muted);
}

.fs-switch {
  position: relative;
  flex: 0 0 auto;
  width: 30px;
  height: 17px;
  padding: 0;
  border: 1px solid var(--c-line-strong);
  border-radius: 999px;
  background: color-mix(in srgb, var(--c-text) 12%, transparent);
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.fs-switch-dot {
  position: absolute;
  top: 1px;
  left: 1px;
  width: 13px;
  height: 13px;
  border-radius: 50%;
  background: var(--c-surface);
  box-shadow: 0 1px 2px var(--c-shadow);
  transition: transform 0.15s ease, background 0.15s ease;
}

.fs-switch.is-on {
  border-color: var(--c-accent);
  background: var(--c-accent);
}

.fs-switch.is-on .fs-switch-dot {
  transform: translateX(13px);
  background: var(--c-on-accent);
}

.fs-btn {
  height: 30px;
  padding: 0 18px;
  border: 1px solid var(--accent-yellow);
  border-radius: 999px;
  background: var(--accent-yellow);
  color: var(--c-on-accent);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  cursor: pointer;
  transition: box-shadow 0.18s ease, opacity 0.18s ease;
}

.fs-btn:hover {
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--c-accent) 18%, transparent);
}

.fs-btn:disabled {
  opacity: 0.6;
  cursor: default;
  filter: none;
}
</style>