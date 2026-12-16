import { computed, ref } from "vue";

import { request } from "./api/client.js";

const STORAGE_KEY = "infinite-canvas-theme";
// 顺序就是菜单里选项的顺序（5 列网格自动换行，45 套（菜单里限高滚动显示）），加新主题只在这里加一项
export const THEMES = [
  "dark",
  "light",
  "pixel",
  "blueprint",
  "crt",
  "glass",
  "gameboy",
  "neon",
  "paper",
  "contrast",
  "ink",
  "nord",
  "synth",
  "amber",
  "aurora",
  "porcelain",
  "blackgold",
  "moss",
  "pastel",
  "desert",
  "sakura",
  "lava",
  "deepsea",
  "matcha",
  "dusk",
  "sunsetglass",
  "obsidian",
  "titanium",
  "moonlight",
  "auroraglass",
  "mocha",
  "pine",
  "navy",
  "iosglass",
  "iosglassdark",
  "cinnabar",
  "champagne",
  "celadon",
  "amethyst",
  "royalblue",
  "hardware",
  "clay",
  "morandi",
  "artdeco",
  "bauhaus",
];
export const THEME_LABELS = {
  dark: "暗色",
  light: "亮色",
  pixel: "像素",
  blueprint: "蓝图",
  crt: "终端",
  glass: "玻璃",
  gameboy: "掌机",
  neon: "霓虹",
  paper: "纸张",
  contrast: "高对比",
  ink: "水墨",
  nord: "北欧",
  synth: "日落",
  amber: "琥珀",
  aurora: "极光",
  porcelain: "青花",
  blackgold: "黑金",
  moss: "苔绿",
  pastel: "马卡龙",
  desert: "沙漠",
  sakura: "樱花",
  lava: "熔岩",
  deepsea: "深海",
  matcha: "抹茶",
  dusk: "暮色",
  sunsetglass: "晚霞",
  obsidian: "银曜",
  titanium: "钛灰",
  moonlight: "月光",
  auroraglass: "琉璃",
  mocha: "摩卡",
  pine: "松绿",
  navy: "午夜",
  iosglass: "液态(亮)",
  iosglassdark: "液态(暗)",
  cinnabar: "朱砂",
  champagne: "香槟",
  celadon: "青瓷",
  amethyst: "紫宸",
  royalblue: "霁蓝",
  hardware: "硬件",
  clay: "黏土",
  morandi: "莫兰迪",
  artdeco: "黛金",
  bauhaus: "包豪斯",
};

function readStoredTheme() {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return THEMES.includes(stored) ? stored : "dark";
  } catch {
    return "dark";
  }
}

// 模块级单例：所有组件拿到的都是同一份主题状态
const theme = ref(readStoredTheme());

// 浅色主题：和 tokens.css 里 `color-scheme: light` 的那几套对齐，
// 加浅色主题时两边一起改。判断「这套主题是不是浅底」都用它，
// 不要再写 theme === "light"——那只能覆盖最初的亮色主题
const LIGHT_THEMES = [
  "light",
  "pixel",
  "paper",
  "ink",
  "nord",
  "porcelain",
  "pastel",
  "desert",
  "sakura",
  "matcha",
  "moonlight",
  "iosglass",
  "champagne",
  "celadon",
  "clay",
  "morandi",
  "bauhaus",
];
const isLight = computed(() => LIGHT_THEMES.includes(theme.value));

function applyTheme(value) {
  if (typeof document !== "undefined") {
    // 只改本页 documentElement，iframe 里不会影响父页面
    document.documentElement.dataset.theme = value;
  }
  try {
    localStorage.setItem(STORAGE_KEY, value);
  } catch {
    // 隐私模式等写不了 localStorage 的场景忽略即可
  }
}

// persist：用户手动切换时同步后端（canvas_settings.json 的 theme 键）；
// 启动回填后端值时传 false，避免把刚拉到的值又原样推回去
export function setTheme(value, persist = true) {
  const next = THEMES.includes(value) ? value : "dark";
  theme.value = next;
  applyTheme(next);
  if (persist) {
    request("/settings/prefs", { method: "POST", json: { theme: next } }).catch(() => {});
  }
}

// 初始化时立即应用一次，刷新后不会闪回旧主题
applyTheme(theme.value);

// 画布网格颜色跟随主题（供 Vue Flow Background 使用）：和 tokens.css 里的
// --c-canvas-grid 保持一致，改一处记得改另一处
const GRID_COLORS = {
  dark: "#2a2a33",
  light: "#d9d9e1",
  pixel: "#f0e4c4",
  blueprint: "#17436e",
  crt: "#0f3d22",
  glass: "#1b2233",
  gameboy: "#306230",
  neon: "#1a1030",
  paper: "#e6d9bf",
  contrast: "#3a3a3a",
  ink: "#dcdcdc",
  nord: "#d8dee9",
  synth: "#22334d",
  amber: "#2a201a",
  aurora: "#14282b",
  porcelain: "#d5e1ea",
  blackgold: "#211d12",
  moss: "#1d291b",
  pastel: "#e7ddec",
  desert: "#e2d4ba",
  sakura: "#ecd9e2",
  lava: "#2b1414",
  deepsea: "#12233a",
  matcha: "#dde5cc",
  dusk: "#241d33",
  sunsetglass: "#221420",
  obsidian: "#15141a",
  titanium: "#2e323a",
  moonlight: "#dfe3ea",
  auroraglass: "#0e211c",
  mocha: "#2c2115",
  pine: "#16261f",
  navy: "#131c30",
  iosglass: "#c9d4e6",
  iosglassdark: "#1b2440",
  cinnabar: "#231619",
  champagne: "#e4dcc6",
  celadon: "#d9e5dc",
  amethyst: "#1e1438",
  royalblue: "#131a3a",
  hardware: "#2b2f34",
  clay: "#e3e3e7",
  morandi: "#e0ded9",
  artdeco: "#122019",
  bauhaus: "#e0dbcf",
};
const canvasGridColor = computed(() => GRID_COLORS[theme.value] || GRID_COLORS.dark);

export function useTheme() {
  // THEME_LABELS 必须一起返回：菜单是 `const { THEME_LABELS } = useTheme()` 拿的，
  // 漏在这里就是 undefined，模板里 THEME_LABELS[name] 直接把整个菜单的渲染打挂
  return {
    theme,
    themes: THEMES,
    THEME_LABELS,
    isLight,
    setTheme,
    canvasGridColor,
  };
}
