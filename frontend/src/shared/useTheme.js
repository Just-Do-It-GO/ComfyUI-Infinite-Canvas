import { computed, ref } from "vue";

const STORAGE_KEY = "infinite-canvas-theme";
// 顺序就是菜单里选项的顺序（5 列网格自动换行，20 套 = 4 行），加新主题只在这里加一项
const THEMES = [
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
const isLight = computed(() => theme.value === "light");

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

function setTheme(value) {
  const next = THEMES.includes(value) ? value : "dark";
  theme.value = next;
  applyTheme(next);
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
