/**
 * 产物全屏预览的状态：点开哪一张、切到第几张。
 *
 * 放模块级是因为点开在消息卡片里、关闭在面板的 Esc 里，两处拿同一份；
 * 面板收起再打开时预览本来就该没了，所以不需要持久化。
 */
import { ref } from "vue";

export const preview = ref(null); // { media: [...], index: n }

// 能进预览的类型：文本 / 未知类型点开只有一片空白，不如不弹
const MEDIA_KINDS = ["image", "video", "audio"];

export function openPreview(res, index) {
  const items = res?.items || [];
  const item = items[index];
  if (!item || !MEDIA_KINDS.includes(item.kind)) return;
  preview.value = { media: items, index };
}

/** 直接用一组媒体项开预览：用户消息里的附件不是「产物卡」，没有 items 包一层 */
export function openPreviewItems(items, index) {
  const list = (items || []).filter((item) => item && MEDIA_KINDS.includes(item.kind));
  if (!list.length) return;
  const at = Math.max(0, Math.min(Number(index) || 0, list.length - 1));
  preview.value = { media: list, index: at };
}

export function closePreview() {
  preview.value = null;
}
