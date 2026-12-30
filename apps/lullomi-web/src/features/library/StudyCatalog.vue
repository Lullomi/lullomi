<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Check, LocateFixed } from '@lucide/vue'
import { taskLabels } from '../../shared/http'
import type { chapterProgress } from './study'
import StudyWindow from './StudyWindow.vue'

type Chapter = ReturnType<typeof chapterProgress>[number]
const props = defineProps<{
  chapters: Chapter[]
  target?: string
  selected: string
  running: boolean
  historical: boolean
}>()
const emit = defineEmits<{ choose: [chapter: Chapter] }>()
const list = ref<{ reveal: (index: number) => void }>()
const query = ref('')
const status = ref('')
const following = ref(true)
const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q && !status.value) return props.chapters
  return props.chapters.filter((ch) => {
    if (
      status.value === 'missing' ? ch.done === ch.total : status.value && status.value !== ch.status
    )
      return false
    return !q || ch.ordinal === Number(q) || ch.title.toLowerCase().includes(q)
  })
})
const targetIndex = computed(() =>
  props.target ? props.chapters.findIndex((ch) => ch.chapter_key === props.target) : -1,
)
const targetLabel = computed(() => {
  if (props.historical || props.chapters[targetIndex.value]?.status === 'cancelled')
    return '定位缺口'
  return props.running ? '定位当前' : '定位异常'
})
watch(
  () => props.historical,
  (oldReport) => {
    if (oldReport && !['completed', 'missing', 'cancelled'].includes(status.value))
      status.value = ''
  },
)
function locate() {
  query.value = status.value = ''
  nextTick(() => {
    following.value = true
    list.value?.reveal(targetIndex.value)
  })
}
watch(
  [query, status],
  () => {
    following.value = false
    list.value?.reveal(0)
  },
  { flush: 'post' },
)
watch(
  targetIndex,
  (index) => {
    if (following.value && index >= 0) list.value?.reveal(index)
  },
  { flush: 'post' },
)
watch(
  list,
  (el) => {
    if (el && following.value && targetIndex.value >= 0) el.reveal(targetIndex.value)
  },
  { flush: 'post' },
)
function label(ch: Chapter) {
  if (ch.status === 'completed') return '已完成'
  if (props.historical) return ch.status === 'cancelled' ? '已跳过' : '未覆盖'
  if (ch.status === 'uncertain') return '待核对'
  if (ch.status === 'queued') return '等待中'
  if (ch.status === 'running' && !props.running) return '已中断'
  if (ch.status === 'cancelled') return '已跳过'
  return taskLabels[ch.status] || '待核实'
}
</script>
<template>
  <section class="card stack catalog" aria-label="章节目录">
    <header class="row between wrap">
      <h2>章节目录</h2>
      <button v-if="targetIndex >= 0" @click="locate"><LocateFixed />{{ targetLabel }}</button>
      <small v-else>{{ filtered.length }} 章</small>
    </header>
    <div class="row filters">
      <input
        type="search"
        aria-label="搜索章节名或目录序号"
        placeholder="章节名或序号"
        v-model="query"
      />
      <select v-model="status" aria-label="章节状态">
        <option value="">全部状态</option>
        <option value="completed">已完成</option>
        <option value="missing">未覆盖</option>
        <template v-if="!historical">
          <option value="uncertain">待核对</option>
          <option value="failed">执行失败</option>
          <option value="running">{{ running ? '运行中' : '已中断' }}</option>
          <option value="queued">等待中</option>
        </template>
        <option value="cancelled">已跳过</option>
      </select>
    </div>
    <StudyWindow
      ref="list"
      :rows="filtered"
      :height="48"
      preserve-scroll
      v-slot="{ row: ch }"
      @wheel.passive="following = false"
      @touchmove.passive="following = false"
      @pointerdown="following = false"
      @keydown="following = false"
    >
      <button
        class="rule"
        :class="{
          attention: !historical && ['uncertain', 'failed', 'cancelled'].includes(ch.status),
          current: running && ch.status === 'running',
        }"
        :aria-pressed="ch.chapter_key === selected"
        :title="ch.title + ' · 已完成 ' + ch.done + ' / ' + ch.total + ' 个片段'"
        @click="emit('choose', ch)"
      >
        <small>{{ ch.ordinal }}</small><span class="cut">{{ ch.title }}</span>
        <small class="row"
          ><template v-if="ch.total > 1">{{ ch.done }}/{{ ch.total }}</template
          ><Check v-else-if="ch.status === 'completed'" />{{ label(ch) }}</small
        >
      </button>
    </StudyWindow>
    <p v-if="!filtered.length" class="empty">
      没有符合条件的章节。<button @click="locate">清空筛选</button>
    </p>
  </section>
</template>
<style scoped>
.catalog {
  gap: 12px;
  padding: clamp(14px, 1.4vw, 22px);
}
header button,
.filters {
  gap: 6px;
  font-size: 13px;
}
.filters > * {
  padding: 7px 9px;
  min-height: 37px;
  border-radius: 12px;
}
select {
  width: auto;
  flex: none;
}
.catalog .window {
  max-height: clamp(295px, 43dvh, 580px);
  scrollbar-width: thin;
}
.catalog .window.virtual {
  height: clamp(295px, 43dvh, 580px);
}
.rule {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  height: 48px;
  gap: 9px;
  color: inherit;
  padding: 0 7px;
  text-align: left;
  min-width: 0;
}
.rule:focus-visible {
  outline-offset: -2px;
}
.rule small {
  font-size: 12px;
  gap: 3px;
}
.rule svg {
  width: 14px;
  color: var(--primary);
}
.rule.attention {
  color: #994518;
  background: #f5e7d2;
  font-weight: 600;
  border-radius: 12px;
  border-color: transparent;
}
.attention small {
  color: inherit;
}
.rule:hover,
.rule.current,
.rule[aria-pressed='true'] {
  background: var(--soft);
  color: var(--ink);
  border-radius: 12px;
}
.rule[aria-pressed='true'] {
  box-shadow: inset 3px 0 var(--primary);
  font-weight: 600;
}
@media (max-width: 820px) {
  header h2 {
    display: none;
  }
  header {
    align-self: flex-end;
  }
  .catalog .window {
    max-height: 53dvh;
  }
  .catalog .window.virtual {
    height: 53dvh;
  }
}
</style>
