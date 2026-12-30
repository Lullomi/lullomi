<script setup lang="ts" generic="T">
import { computed, ref, onMounted, onBeforeUnmount, watch } from "vue";
const props = defineProps<{
  rows: T[];
  height: number;
  grid?: boolean;
  currentIndex?: number;
  preserveScroll?: boolean;
}>();
const root = ref<HTMLElement>();
const cells = ref<HTMLElement>();
const width = ref(0);
const viewport = ref(0);
const scroll = ref(0);
const virtual = computed(() => props.rows.length > 100);
const columns = computed(() =>
  props.grid ? Math.max(1, Math.floor(width.value / 215)) : 1,
);
const count = computed(() => Math.ceil(props.rows.length / columns.value));
const first = computed(() =>
  virtual.value
    ? Math.min(
        Math.max(count.value - 1, 0),
        Math.max(0, Math.floor(scroll.value / props.height) - 4),
      )
    : 0,
);
const last = computed(() =>
  virtual.value
    ? Math.min(
        count.value,
        Math.ceil((scroll.value + viewport.value) / props.height) + 5,
      )
    : count.value,
);
const visible = computed(() =>
  props.rows.slice(first.value * columns.value, last.value * columns.value),
);
// 只滚动列表本身。窄屏页签隐藏时，等恢复可见再定位。
let pendingIndex: number | undefined;
function reveal(index: number) {
  const el = root.value;
  if (!el?.clientHeight) {
    pendingIndex = index;
    return;
  }
  pendingIndex = undefined;
  const firstRow = Math.max(0, Math.floor(index / columns.value) - 1);
  const row = cells.value?.children[firstRow * columns.value];
  el.scrollTop = virtual.value
    ? firstRow * props.height
    : row
      ? row.getBoundingClientRect().top -
        el.getBoundingClientRect().top +
        el.scrollTop
      : 0;
  scroll.value = el.scrollTop;
}
defineExpose({ reveal });
let observer: ResizeObserver | undefined;
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    width.value = entry.contentRect.width;
    viewport.value = entry.contentRect.height;
    if (pendingIndex != null && viewport.value) reveal(pendingIndex);
  });
  observer.observe(root.value!);
});
onBeforeUnmount(() => observer?.disconnect());
watch(
  () => props.rows.length,
  () => {
    const el = root.value;
    if (!el) return;
    if (props.currentIndex == null) {
      if (!props.preserveScroll) el.scrollTop = 0;
    } else if (virtual.value) {
      const top = Math.floor(props.currentIndex / columns.value) * props.height;
      el.scrollTop = Math.min(
        top,
        Math.max(el.scrollTop, top + props.height - el.clientHeight),
      );
    } else {
      // 合并后可能退出虚拟列表，此时行高由内容决定。
      cells.value?.children[props.currentIndex]?.scrollIntoView({
        block: "nearest",
      });
    }
    scroll.value = el.scrollTop;
  },
  { flush: "post" },
);
</script>
<template>
  <div
    ref="root"
    class="scroll window"
    :class="{ virtual }"
    :tabindex="virtual ? 0 : undefined"
    @scroll="scroll = ($event.target as HTMLElement).scrollTop"
  >
    <div
      ref="cells"
      :style="{
        display: 'grid',
        gridTemplateColumns: 'repeat(' + columns + ',minmax(0,1fr))',
        columnGap: '14px',
        gridAutoRows: virtual ? props.height + 'px' : 'auto',
        paddingTop: first * props.height + 'px',
        paddingBottom: (count - last) * props.height + 'px',
      }"
    >
      <div class="cell" v-for="(row, i) of visible" :key="first * columns + i">
        <slot :row="row" :index="first * columns + i" />
      </div>
    </div>
  </div>
</template>
<style scoped>
.window {
  overflow-y: auto;
  max-height: 38vh;
  overflow-anchor: none;
}
.virtual {
  height: 38vh;
}
.cell {
  min-width: 0;
  display: grid;
  align-items: center;
}
.virtual .cell {
  overflow: hidden;
}
.virtual .cell :deep(.row) {
  min-width: 0;
  flex-wrap: nowrap;
}
.virtual .cell :deep(.row span:not(.right)),
.virtual .cell :deep(.row strong),
.virtual .cell :deep(p),
.virtual .cell :deep(button) {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
</style>
