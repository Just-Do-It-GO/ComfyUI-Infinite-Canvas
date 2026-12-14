<template>
  <!-- 安装技能：上传后先把包解析出来给用户看，确认名字才落盘 -->
  <FloatingWindow v-if="visible" title="安装技能" width="400px" height="auto" tone="chat" @close="close">
    <div class="an">
      <template v-if="!done">
        <div class="an-row">
          <span class="an-label">名字</span>
          <input
            v-model="skillName"
            class="an-input"
            type="text"
            maxlength="40"
            spellcheck="false"
            placeholder="技能显示名"
          />
        </div>
        <div class="an-row">
          <span class="an-label">ID</span>
          <input
            v-model="skillId"
            class="an-input"
            type="text"
            maxlength="40"
            spellcheck="false"
            placeholder="目录名，同名会提示覆盖"
          />
        </div>
        <div class="an-row">
          <span class="an-label">说明</span>
          <p class="an-desc">{{ stage && stage.skill ? stage.skill.description || "（技能包里没写说明）" : "" }}</p>
        </div>
        <div v-if="stage && stage.files && stage.files.length" class="an-row">
          <span class="an-label">文件</span>
          <p class="an-desc">{{ stage.files.join("、") }}</p>
        </div>
        <div v-if="error" class="an-error">{{ error }}</div>
        <div class="an-actions">
          <template v-if="conflict">
            <button class="an-btn" type="button" @click="close">取消</button>
            <button class="an-btn" type="button" @click="commit({ rename: true })">改名并存</button>
            <button class="an-btn is-danger" type="button" @click="commit({ force: true })">覆盖</button>
          </template>
          <template v-else>
            <button class="an-btn" type="button" @click="close">取消</button>
            <button class="an-btn is-primary" type="button" :disabled="busy" @click="commit({})">
              {{ busy ? "安装中…" : "安装" }}
            </button>
          </template>
        </div>
      </template>
      <template v-else>
        <p class="an-desc">已安装「{{ done.name }}」。</p>
        <div class="an-actions">
          <button class="an-btn" type="button" @click="close">稍后</button>
          <button class="an-btn is-primary" type="button" @click="useInstalled">立即展开</button>
        </div>
      </template>
    </div>
  </FloatingWindow>

  <!-- 上传入口跟着组件走：父级只调 open()，不用管 input 藏在哪 -->
  <input ref="fileEl" type="file" accept=".zip,.md,application/zip,text/markdown" hidden @change="onPack" />
</template>

<script setup>
import { ref } from "vue";
import FloatingWindow from "../../ui/FloatingWindow.vue";
import { loadSkills } from "./useAgent.js";
import { toast } from "../../shared/useToast.js";
import { commitSkill, installSkill } from "./api.js";
import "./styles/dialog.css";

// 装完之后「立即展开」交给父级：那边知道该往勾选列表里塞什么
const emit = defineEmits(["installed"]);

const fileEl = ref(null);
const visible = ref(false);
const busy = ref(false);
const stage = ref(null); // { token, skill, files }
const skillName = ref("");
const skillId = ref("");
const error = ref("");
const conflict = ref(false);
const done = ref(null);

/** 输入区「技能包」菜单调这里挑文件；解析成功后弹确认窗 */
function open() {
  fileEl.value?.click();
}

async function onPack(event) {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";
  if (!file) return;
  if (!/\.(zip|md|markdown)$/i.test(file.name)) {
    toast.error("只支持 .zip 或 .md 技能包");
    return;
  }
  if (file.size > 5 * 1024 * 1024) {
    toast.error("技能包太大了（上限 5MB）");
    return;
  }
  const form = new FormData();
  form.append("file", file, file.name);
  stage.value = null;
  done.value = null;
  error.value = "";
  conflict.value = false;
  busy.value = true;
  try {
    const res = await installSkill(form);
    const data = await res.json();
    if (!res.ok || !data.token) {
      toast.error(data.error || "技能包解析失败");
      return;
    }
    stage.value = data;
    skillName.value = data.skill.name || "";
    skillId.value = data.skill.id || "";
    visible.value = true;
  } catch {
    toast.error("上传失败，请重试");
  } finally {
    busy.value = false;
  }
}

async function commit({ force = false, rename = false } = {}) {
  if (!stage.value || busy.value) return;
  busy.value = true;
  error.value = "";
  // 改名并存：只在原 id 后面加后缀，用户还能再手改一次
  const id = rename ? `${skillId.value || stage.value.skill.id}-2` : skillId.value;
  try {
    const res = await commitSkill({
        token: stage.value.token,
        id,
        name: skillName.value,
        force,
      });
    const data = await res.json();
    if (res.status === 409) {
      conflict.value = true;
      error.value = `已有同名技能「${data.name || id}」：可以改名并存，或直接覆盖`;
      return;
    }
    if (!res.ok || !data.skill) {
      error.value = data.error || "安装失败";
      return;
    }
    conflict.value = false;
    done.value = data.skill;
    await loadSkills();
    toast(`已安装「${data.skill.name}」`);
  } catch {
    error.value = "安装失败，请重试";
  } finally {
    busy.value = false;
  }
}

function close() {
  visible.value = false;
  stage.value = null;
  done.value = null;
  error.value = "";
  conflict.value = false;
}

function useInstalled() {
  const item = done.value;
  close();
  if (item) emit("installed", item.id);
}

defineExpose({ open });
</script>
