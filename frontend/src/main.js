import { createApp } from "vue";
import "@vue-flow/core/dist/style.css";
import "@vue-flow/core/dist/theme-default.css";
import "./shared/styles/tokens.css";
import "./shared/styles/base.css";
// 各主题的形状 / 质感 / 字体覆盖层，颜色都在 tokens.css。
// 只在各自的 data-theme 下生效，互不影响；顺序上也必须在 base.css 之后，
// 因为里面用 background-image 叠底纹、改 border-radius
import "./shared/styles/pixel.css";
import "./shared/styles/blueprint.css";
import "./shared/styles/crt.css";
import "./shared/styles/glass.css";
import "./shared/styles/gameboy.css";
import "./shared/styles/neon.css";
import "./shared/styles/paper.css";
import "./shared/styles/contrast.css";
import "./shared/styles/synth.css";
import App from "./App.vue";
import { useTheme } from "./shared/useTheme.js";
import { useCustomBg } from "./shared/useCustomBg.js";
import { hydrateKeymap } from "./shared/keyboard/keymap.js";
import { loadPrefs } from "./shared/usePrefs.js";
import { loadTranslate } from "./shared/translate.js";
import { installAutofillGuard } from "./shared/utils/autofill.js";

// 挂载前先应用主题，避免刷新时闪一下默认暗色
useTheme();
// 恢复自定义背景（后端有图就铺到 body 上），拿不到就安静地跳过
useCustomBg();
// 关掉浏览器自动填充：不然点 API Key 会弹「已保存的账号密码」，
// 底部搜索框还会被填进手机号
installAutofillGuard();

createApp(App).mount("#app");

// 键位配置存在后端（canvas_settings.json），启动时对齐一次：
// 后端更新就用后端的，否则把本地这份推上去。拿不到后端就安静地用本地
hydrateKeymap();
// 全局开关偏好（常驻显存胶囊 / 连线流光）也存在后端，启动时拉一次
loadPrefs();
// 翻译配置 / 开关同样存后端，启动时拉一次
loadTranslate();

// ComfyUI 宿主页面转发来的后端原生工作流同步事件：
// 转成画布内部的 CustomEvent，让工作流库 / 节点面板 / 字段缓存一起刷新
window.addEventListener("message", (event) => {
  if (event.origin !== window.location.origin) return;
  if (event.data?.type === "infinite-canvas:workflows-changed") {
    window.dispatchEvent(new CustomEvent("infinite-canvas:workflows-changed"));
  }
});
