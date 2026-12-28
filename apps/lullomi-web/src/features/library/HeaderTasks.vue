<script setup lang="ts">
import { ref, watch } from 'vue'
import { ArrowRight, ListChecks } from '@lucide/vue'
import { START_LOCATION, useRouter, type RouteLocationRaw } from 'vue-router'
import { api, type S } from '../../shared/http'
import { session } from '../../shared/session'
import { taskKind } from './taskKind'

defineProps<{ to: RouteLocationRaw; current: boolean }>()
const emit = defineEmits<{ open: [] }>()
const user = session()
const owner = user.me!.id
const root = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const open = ref(false)
const items = ref<S['RunningTask'][]>()
const failed = ref(false)
const retries = ref(0)

function retry() {
  trigger.value?.focus()
  retries.value++
}

watch(useRouter().currentRoute, (_, previous) => {
  if (previous !== START_LOCATION) open.value = false
})
function close() {
  open.value = false
}
watch([() => user.me?.id, () => user.locked], close, { flush: 'sync' })
watch(open, (visible, _, cleanup) => {
  if (!visible) return
  emit('open')
  function dismiss(event: Event) {
    if (!root.value?.contains(event.target as Node)) open.value = false
  }
  function escape(event: KeyboardEvent) {
    if (event.key !== 'Escape' || event.isComposing) return
    open.value = false
    trigger.value?.focus()
  }
  const listeners = new AbortController()
  const { signal } = listeners
  document.addEventListener('pointerdown', dismiss, { signal })
  document.addEventListener('focusin', dismiss, { signal })
  document.addEventListener('keydown', escape, { signal })
  window.addEventListener('blur', close, { signal })
  document.addEventListener(
    'visibilitychange',
    () => {
      if (document.hidden) close()
    },
    { signal },
  )
  cleanup(() => listeners.abort())
})

watch(
  [open, retries],
  ([visible], _, cleanup) => {
    items.value = undefined
    failed.value = false
    if (!visible || user.locked || user.me?.id !== owner) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: number | undefined
    async function refresh() {
      try {
        const result = await api<S['RunningTasks']>(
          '/me/running-tasks?expected_author_id=' + encodeURIComponent(owner),
          'GET',
          undefined,
          undefined,
          undefined,
          signal,
        )
        if (signal.aborted) return
        items.value = result.items
        timer = window.setTimeout(refresh, 5000)
      } catch {
        if (!signal.aborted) failed.value = true
      }
    }
    cleanup(() => {
      controller.abort()
      window.clearTimeout(timer)
    })
    void refresh()
  },
  { flush: 'sync' },
)
</script>

<template>
  <div ref="root" class="header-tasks">
    <button
      ref="trigger"
      type="button"
      class="trigger"
      aria-label="任务"
      :disabled="user.locked"
      :aria-expanded="open"
      :aria-controls="open ? 'running-tasks' : undefined"
      :aria-current="current ? 'page' : undefined"
      @click="open = !open"
    >
      <ListChecks /><span>任务</span>
    </button>
    <section v-if="open" id="running-tasks" class="popover" aria-label="正在执行的任务">
      <div class="row">
        <strong>正在执行</strong>
        <!-- 通知和任务共用路径，当前页只标在顶栏入口。 -->
        <RouterLink :to="to" :aria-current="undefined" @click="open = false">
          更多<ArrowRight />
        </RouterLink>
      </div>
      <div v-if="failed" class="row" role="alert">
        <p>任务加载失败</p>
        <button type="button" @click="retry">重试</button>
      </div>
      <p v-else-if="!items" role="status">正在加载…</p>
      <p v-else-if="!items.length" role="status">暂无正在执行的任务</p>
      <ul v-else>
        <li v-for="task in items" :key="task.id">
          <strong>{{ taskKind(task.kind, task.chapter_title) }}</strong>
          <small v-if="task.source_title">
            {{ [task.source_title, task.chapter_title].filter(Boolean).join(' · ') }}
          </small>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.header-tasks {
  position: relative;
  display: flex;
}
.trigger {
  min-height: 40px;
  min-width: 28px;
  color: #445848;
}
.trigger:is(:hover, [aria-current], [aria-expanded='true']) {
  color: var(--primary);
}
.trigger[aria-current] {
  font-weight: 700;
}
.trigger:is([aria-current], [aria-expanded='true']) svg {
  stroke-width: 2.8;
}
.header-tasks .popover {
  top: calc(100% + 4px);
  right: -24px;
  width: min(320px, 100vw - 2 * var(--page-gutter));
  padding: 12px 18px 16px;
}
.popover > .row {
  justify-content: space-between;
}
.popover > .row:first-child {
  color: var(--ink);
  padding-bottom: 8px;
  border-bottom: 1px solid var(--line);
}
.popover a {
  gap: 4px;
  font-size: 13px;
}
.popover a svg {
  width: 15px;
}
.popover > p,
[role='alert'] {
  padding-top: 12px;
  font-size: 13px;
}
ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
li {
  position: relative;
  margin-top: 12px;
  padding-left: 20px;
}
li::before {
  content: '';
  position: absolute;
  top: 7px;
  left: 3px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--primary);
  box-shadow: 0 0 0 3px var(--soft);
}
small {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  margin-top: 2px;
}
@media (max-width: 1080px) {
  .trigger span {
    display: none;
  }
}
@media (max-width: 480px) {
  .header-tasks {
    position: static;
  }
  .header-tasks .popover {
    top: 65px;
    right: var(--page-gutter);
  }
}
</style>
