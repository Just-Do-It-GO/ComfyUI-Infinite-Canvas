/**
 * 从键盘事件里取「逻辑键」，保留原来的大小写（空格返回 " "）。
 * 需要不区分大小写时调用方自己 toLowerCase()。
 *
 * 为什么不能直接用 event.key：中文输入法会改写它。macOS 拼音 / 搜狗把 [ 直接
 * 换成全角「【」，Windows 上则可能变成 "Process"（keyCode 229）。按字符匹配
 * 就永远对不上——表现就是「输入法切到中文，快捷键失灵」。
 * event.code 是物理键位，输入法改不了，这类情况一律用它换算。
 *
 * 方向键、Delete、Escape、F1 这些不受输入法影响，走正常分支原样返回。
 */
const CODE_KEYS = {
  BracketLeft: "[",
  BracketRight: "]",
  Minus: "-",
  Equal: "=",
  Digit0: "0",
  Space: " ",
};

export function keyOf(event) {
  const key = String(event?.key || "");
  const lower = key.toLowerCase();
  const code = String(event?.code || "");

  // 输入法接管了这一下：要么吃掉（Process / Unidentified / keyCode 229），
  // 要么把字符换成了全角（【】「」、－＝、ｂ 之类，都是非 ASCII）
  const hijacked =
    !key ||
    lower === "process" ||
    lower === "unidentified" ||
    // macOS 的 Alt+字母 会变成 "Dead"（dead key，等下一个字符组合成重音），
    // 比如 Alt+E → "Dead"；不按 code 换算永远对不上快捷键
    lower === "dead" ||
    event.keyCode === 229 ||
    (key.length === 1 && key.charCodeAt(0) > 127);

  if (!hijacked) return key;

  if (CODE_KEYS[code]) return CODE_KEYS[code];
  // KeyA → "a"、KeyS → "s"
  if (code.startsWith("Key")) return code.slice(3).toLowerCase();
  return key;
}
