<script setup lang="ts">
import { useLockedDraft } from '../../shared/session'
import { computed, ref, shallowRef, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowUpRight,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Download,
  Lock,
  NotebookPen,
} from '@lucide/vue'
import { api, download, taskLabels, message, useAction, type S } from '../../shared/http'
import StudyWindow from './StudyWindow.vue'
import Cover from '../../shared/Cover.vue'
import { labels, noteTags, quoteParts, orderedDimensions, storySequence } from './study'
const props = defineProps<{
  path: string
  detail: S['StudyDetail']
  entry: S['StudyRunInfo']
  chapters: S['StudyProgress']['chapters']
  report: S['StudyResults']
  busy: boolean
}>()
const route = useRoute(),
  router = useRouter()
const emit = defineEmits<{ previous: [generation: number] }>()
const { run, error, busy: saving } = useAction()
const dimension = ref(''),
  positions = ref(new Map<string, number>())
watch(
  () => props.entry.id,
  () => {
    dimension.value = ''
    positions.value = new Map()
    offsets.value = new Map()
    related.value = undefined
    quote.value = undefined
    reading.value = false
    readError.value = ''
    method.value = ''
    thought.value = ''
    tags.value = ''
    title.value = ''
    saved.value = ''
    proposed.value = false
    const name = String(route.query.dimension || '')
    if (name && groups.value.has(name)) {
      dimension.value = name
      positions.value.set(name, Math.max(0, Number(route.query.position || 0)))
    }
  },
  { flush: 'post' },
)
const groups = computed(() => {
  const map = new Map<string, S['StudyObservation'][]>(
    orderedDimensions(props.entry.dimensions).map((name) => [name, []]),
  )
  for (const f of props.report.findings) map.get(f.dimension)?.push(f)
  const clues = map.get('伏笔与回收')
  clues?.sort((a, b) => b.evidence_ids.length - a.evidence_ids.length)
  return map
})
const sections = computed(() => Array.from(groups.value, ([name, items]) => ({ name, items })))
const pageSize = 50
const page = shallowRef<{ key: string; rows: S['StudyObservation'][] }>()
const pageError = ref('')
const retry = ref(0)
const paged = computed(() => !!props.report.dimension_counts)
const total = computed(
  () =>
    props.report.dimension_counts?.[dimension.value] ??
    groups.value.get(dimension.value)?.length ??
    0,
)
const index = computed(() => {
  const n = positions.value.get(dimension.value) ?? 0
  return Number.isSafeInteger(n) && n >= 0 && n < total.value ? n : 0
})
const start = computed(() => (paged.value ? Math.floor(index.value / pageSize) * pageSize : 0))
const pageKey = computed(() =>
  paged.value && dimension.value && total.value > 1
    ? new URLSearchParams({
        generation: String(props.report.generation),
        dimension: dimension.value,
        cursor: String(start.value),
        limit: String(pageSize),
      }).toString()
    : '',
)
watch([pageKey, retry], async ([key], _, cleanup) => {
  pageError.value = ''
  if (!key || page.value?.key === key) return
  const controller = new AbortController()
  cleanup(() => controller.abort())
  try {
    const response = await api<S['StudyResults']>(
      props.path + '/report?' + key,
      'GET',
      undefined,
      undefined,
      undefined,
      controller.signal,
    )
    if (controller.signal.aborted) return
    if (response.id !== props.report.id || !response.findings.length)
      throw Error('报告已变化，请刷新页面。')
    page.value = { key, rows: response.findings }
  } catch (e) {
    if (!controller.signal.aborted) pageError.value = message(e)
  }
})
const rows = computed(() =>
  pageKey.value
    ? page.value?.key === pageKey.value
      ? page.value.rows
      : []
    : (groups.value.get(dimension.value) ?? []),
)
const current = computed(() => rows.value[index.value - start.value])
const sequence = computed(() => {
  if (dimension.value !== '情节结构' || props.chapters.length < 2) return []
  const chapters = props.report.story_chapters
  if (!chapters) return storySequence(props.chapters, rows.value)
  return storySequence(
    props.chapters,
    chapters.map((key, i) => ({
      evidence_chapters: key ? [key] : [],
      claim: rows.value[i - start.value]?.claim ?? '第 ' + (i + 1) + ' 条结论',
    })),
  )
})
const ordinals = computed(() => new Map(props.chapters.map((ch) => [ch.chapter_key, ch.ordinal])))
const paired = computed(
  () =>
    dimension.value === '伏笔与回收' &&
    current.value?.kind === 'inference' &&
    current.value?.evidence_ids.length === 2,
)
const offsets = ref(new Map<string, number>())
const evidence = computed({
  get: () => offsets.value.get(current.value?.id) ?? 0,
  set: (n: number) => offsets.value.set(current.value.id, n),
})
const related = shallowRef<S['StudyQuote']>()
function citeLabel(i: number) {
  const ordinal = ordinals.value.get(current.value.evidence_chapters[i])
  return paired.value && ordinal
    ? (i === 0 ? '埋设' : '回收') + ' · 第 ' + ordinal + ' 章'
    : '原文对读 ' + (i + 1)
}
const quote = shallowRef<S['StudyQuote']>(),
  reading = ref(false),
  readError = ref('')
const passage = computed(() => quote.value && quoteParts(quote.value))
const marker = ref<HTMLElement>(),
  tabs = ref<HTMLElement>()
const names = computed(
  () => new Map(props.chapters.map((ch) => [ch.chapter_key, ch.ordinal + ' · ' + ch.title])),
)
const covered = computed(() => new Set(props.report.coverage))
const selected = computed(() =>
  props.chapters.map((ch) => ({
    key: ch.chapter_key,
    name: names.value.get(ch.chapter_key),
    done: covered.value.has(ch.chapter_key),
  })),
)
const scopeLabel = computed(() => {
  const numbers = props.chapters.map((c) => c.ordinal)
  return numbers.length > 8
    ? '仅分析选中的 ' + numbers.length + ' 章'
    : '仅分析第 ' + numbers.join('、') + ' 章'
})
const title = ref(''),
  method = ref(''),
  thought = ref(''),
  tags = ref(''),
  saved = ref(''),
  proposed = ref(false)
const tagList = computed(() => noteTags(tags.value))
const question = computed(() => String(props.entry.dimensions[dimension.value] ?? ''))
const evidenceId = computed(() => current.value?.evidence_ids[evidence.value])
const full = ref(false)
watch(
  evidenceId,
  () => {
    full.value = false
  },
  { flush: 'sync' },
)
watch([evidenceId, full], async ([id, whole], _, cleanup) => {
  quote.value = undefined
  readError.value = ''
  reading.value = false
  if (!id || !props.entry.source_available) return
  const controller = new AbortController()
  cleanup(() => controller.abort())
  reading.value = true
  try {
    const result = await api<S['StudyQuote']>(
      props.path + '/evidence/' + id + (whole ? '' : '?context=1200'),
      'GET',
      undefined,
      undefined,
      undefined,
      controller.signal,
    )
    if (controller.signal.aborted) return
    quote.value = result
    if (!passage.value) {
      readError.value = '引文位置与原文不一致，请重新核对来源。'
      return
    }
    reading.value = false
    await nextTick()
    const mark = marker.value,
      article = mark?.parentElement
    if (mark && article) article.scrollTop = mark.offsetTop - article.clientHeight / 3
  } catch (e) {
    if (!controller.signal.aborted) readError.value = message(e)
  } finally {
    if (!controller.signal.aborted) reading.value = false
  }
})
const otherId = computed(() =>
  paired.value ? current.value.evidence_ids[1 - evidence.value] : undefined,
)
watch(otherId, async (id, _, cleanup) => {
  related.value = undefined
  if (!id || !props.entry.source_available) return
  const controller = new AbortController()
  cleanup(() => controller.abort())
  try {
    const q = await api<S['StudyQuote']>(
      props.path + '/evidence/' + id + '?context=1200',
      'GET',
      undefined,
      undefined,
      undefined,
      controller.signal,
    )
    if (!controller.signal.aborted && quoteParts(q)) related.value = q
  } catch {
    // 主引文仍可阅读，作者可切到对应章查看具体错误。
  }
})
const dirty = computed(
  () =>
    !!(
      method.value ||
      thought.value ||
      tags.value ||
      (title.value && title.value !== dimension.value)
    ),
)
const restoreDraft = useLockedDraft(
  () => ['excerpt', props.entry.id, props.report.generation, current.value?.id].join(':'),
  () => dirty.value,
  { title, method, thought, tags },
)
watch(current, (item) => {
  if (item) restoreDraft()
})
function allowLeave() {
  return !saving.value && (!dirty.value || confirm('切换后将清空未保存的摘编，继续吗？'))
}
function beforeUnload(e: BeforeUnloadEvent) {
  if (dirty.value) {
    e.preventDefault()
    e.returnValue = true
  }
}
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onMounted(() => {
  const name = String(route.query.dimension || '')
  if (name && groups.value.has(name)) {
    dimension.value = name
    positions.value.set(name, Math.max(0, Number(route.query.position || 0)))
  }
  restoreDraft()
})
onBeforeUnmount(() => window.removeEventListener('beforeunload', beforeUnload))
onBeforeRouteLeave(allowLeave)
onBeforeRouteUpdate((to, from) => {
  const internalReportState =
    to.path === from.path && to.query.run === from.query.run && to.query.task === from.query.task
  return internalReportState || allowLeave()
})
defineExpose({ allowLeave })
function changeVersion(event: Event) {
  const el = event.target as HTMLSelectElement
  const value = Number(el.value)
  el.value = String(props.report.generation)
  if (allowLeave()) emit('previous', value)
  else return
  void router.replace({ query: { ...route.query, generation: String(value) } })
}
function select(name: string, position?: number) {
  if (saving.value || props.busy) return
  if (dimension.value === name && (position === undefined || position === index.value)) return
  if (!allowLeave()) return
  dimension.value = name
  if (position !== undefined) positions.value.set(name, position)
  void router.replace({
    query: {
      ...route.query,
      dimension: name,
      position: String(position ?? positions.value.get(name) ?? 0),
    },
  })
  error.value = ''
  method.value = ''
  thought.value = ''
  tags.value = ''
  title.value = name
  saved.value = ''
  proposed.value = false
  nextTick(() => {
    const active = tabs.value?.querySelector<HTMLElement>('.active')
    if (active && tabs.value) {
      tabs.value.scrollLeft = active.offsetLeft - tabs.value.offsetLeft - 32
      active.focus({ preventScroll: true })
    }
    if (tabs.value && tabs.value.getBoundingClientRect().top < 0)
      tabs.value.scrollIntoView({ block: 'start' })
  })
}
function exportReport() {
  run(async () => {
    const result = await api<S['ReportExport']>(
      props.path + '/exports?generation=' + props.report.generation,
      'POST',
    )
    download(result.file_id, '拆书报告.md')
  })
}
function save() {
  run(async () => {
    const payload: S['Note'] = {
      finding_id: current.value.id,
      title: title.value,
      body: method.value + (thought.value ? '\n\n我的想法\n' + thought.value : ''),
      tags: tagList.value,
    }
    const note = await api<S['StudyNote']>(props.path + '/notes', 'POST', payload)
    title.value = dimension.value
    saved.value = note.asset_id
    method.value = thought.value = tags.value = ''
    proposed.value = false
  })
}
function propose() {
  run(async () => {
    await api(props.path + '/style-proposals', 'POST', { method_text: method.value })
    proposed.value = true
    saved.value = ''
    method.value = ''
  })
}
</script>
<template>
  <header class="row between wrap">
    <h2>{{ report.partial ? '部分报告' : '拆书报告' }}</h2>
    <div class="row wrap">
      <select
        v-if="entry.report_generations.length > 1"
        aria-label="报告版本"
        :value="report.generation"
        :disabled="busy || saving"
        @change="changeVersion"
      >
        <option v-for="g in entry.report_generations" :key="g" :value="g">
          第 {{ g }} 版报告
        </option></select
      ><button class="outline" :disabled="busy || saving" @click="exportReport">
        <Download />导出报告
      </button>
    </div>
  </header>
  <section v-if="!dimension" class="landscape row reportTitle">
    <Cover :title="detail.title" />
    <div class="stack">
      <small
        >{{ entry.scope === 'all' ? '全书分析' : '选章分析' }} · 原书第
        {{ entry.source_version }} 版 · 报告第 {{ report.generation }} 版</small
      >
      <h1>{{ detail.title }}</h1>
      <p>{{ report.summary }}</p>
    </div>
  </section>
  <p class="panel" v-if="entry.scope === 'selected'">
    {{ scopeLabel }}，未选章节没有发送。结论仅适用于本次范围。
  </p>
  <p v-if="entry.version_id !== detail.version_id" class="panel">
    本报告来自旧目录，章节与引文沿用分析时的版本。
  </p>
  <p v-if="!entry.source_available" class="panel">此副本没有原件，仅可查看报告。</p>
  <details v-if="report.gaps.length" class="panel" open>
    <summary>未覆盖 {{ report.gaps.length }} 个片段</summary>
    <StudyWindow :rows="report.gaps" :height="40" v-slot="{ row: gap }"
      ><p>
        {{ names.get(gap.chapter_key) }} · 第 {{ gap.part_no }} 片 ·
        {{ taskLabels[gap.status] || '待核实' }}
      </p></StudyWindow
    >
  </details>
  <div class="tabs" ref="tabs" aria-label="分析维度">
    <button :class="{ active: !dimension }" @click="select('')">报告总览</button
    ><button
      v-for="section in sections"
      :key="section.name"
      :class="{ active: dimension === section.name }"
      :aria-pressed="dimension === section.name"
      @click="select(section.name)"
    >
      {{ section.name }}
    </button>
  </div>
  <template v-if="!dimension">
    <div class="grid reports">
      <article v-for="(section, i) in sections" :key="section.name" class="card stack">
        <button
          class="row between"
          :aria-label="'查看' + section.name"
          @click="select(section.name)"
        >
          <span
            ><i>{{ String(i + 1).padStart(2, '0') }}</i
            >{{ section.name }}</span
          ><ArrowUpRight />
        </button>
        <template v-if="section.items[0]"
          ><h3>{{ section.items[0].claim }}</h3>
          <p v-if="section.items[0].exercise">{{ section.items[0].exercise }}</p>
          <div class="row between wrap">
            <small
              >{{ labels[section.items[0].kind] }} · 共
              {{ report.dimension_counts?.[section.name] ?? section.items.length }} 条</small
            ><button
              v-if="section.items[0].evidence_ids.length && entry.source_available"
              @click="select(section.name, 0)"
            >
              原文对读 1
            </button>
          </div></template
        >
        <p v-else>所选范围内暂无发现。</p>
      </article>
    </div>
  </template>
  <p v-else-if="pageError" class="error" role="alert">
    {{ pageError }} <button @click="retry++">重新读取</button>
  </p>
  <p v-else-if="pageKey && !current" role="status">正在读取结论…</p>
  <template v-else-if="current">
    <div class="grid reading">
      <section class="card stack">
        <header class="row between">
          <span class="badge">{{ labels[current.kind] }}</span><small
            >{{ index + 1 }} / {{ total }}</small
          >
        </header>
        <p v-if="question && question !== dimension">{{ question }}</p>
        <h2>{{ current.claim }}</h2>
        <div v-if="current.exercise" class="stack exercise">
          <strong>写作练习</strong>
          <p class="prose">{{ current.exercise }}</p>
        </div>
        <nav v-if="sequence.length" class="sequence scroll" aria-label="情节章序">
          <strong>按章阅读</strong>
          <StudyWindow :rows="sequence" :height="40" v-slot="{ row: item }">
            <small v-if="item.position === undefined">{{ item.label }}</small>
            <button
              v-else
              :aria-pressed="item.position === index"
              :title="item.label"
              @click="select(dimension, item.position)"
            >
              {{ item.label }}
            </button>
          </StudyWindow>
        </nav>
        <label v-if="total > pageSize && paged"
          >跳至第
          <select
            aria-label="结论页码"
            :value="start"
            @change="select(dimension, Number(($event.target as HTMLSelectElement).value))"
          >
            <option v-for="n in Math.ceil(total / pageSize)" :key="n" :value="(n - 1) * pageSize">
              {{ n }} 页
            </option>
          </select>
        </label>
        <nav class="row between" aria-label="切换结论">
          <button :disabled="index === 0 || saving" @click="select(dimension, index - 1)">
            <ChevronLeft />上一条</button
          ><button :disabled="index + 1 >= total || saving" @click="select(dimension, index + 1)">
            下一条<ChevronRight />
          </button>
        </nav>
      </section>
      <section class="card stack source">
        <header class="row between wrap">
          <strong class="row"><BookOpen />原文对读</strong
          ><small v-if="quote"
            >{{ names.get(quote.chapter_key) || quote.title }} · 第 {{ quote.part_no }} 片</small
          >
        </header>
        <div v-if="current.evidence_ids.length > 1 && entry.source_available" class="row wrap">
          <button
            v-for="(id, i) in current.evidence_ids"
            :key="id"
            class="outline tiny"
            :class="{ chosen: evidence === i }"
            :aria-pressed="evidence === i"
            @click="evidence = i"
          >
            {{ citeLabel(i) }}
          </button>
        </div>
        <p v-if="reading" role="status">正在读取原文…</p>
        <p v-else-if="readError" class="error" role="alert">{{ readError }}</p>
        <article v-else-if="passage" class="prose scroll" tabindex="0">
          {{ passage[0] }}<mark ref="marker">{{ passage[1] }}</mark
          >{{ passage[2] }}
        </article>
        <p v-else>
          {{ entry.source_available ? '缺少可核实的原文依据。' : '缺少原件，无法对读。' }}
        </p>
        <button v-if="quote?.truncated || full" :disabled="reading" @click="full = !full">
          {{ full ? '回到引文附近' : '查看整章' }}
        </button>
        <aside v-if="related && passage" class="exercise related stack" aria-label="关联段落">
          <strong>关联段落</strong>
          <button @click="evidence = 1 - evidence" class="row between">
            <span>{{ names.get(related.chapter_key) || related.title }}</span><ArrowUpRight />
          </button>
          <p class="prose">{{ related.quote }}</p>
        </aside>
      </section>
    </div>
    <section
      class="card stack notes"
      v-if="current.evidence_ids.length && entry.source_available && passage"
    >
      <header class="row between wrap">
        <h2 class="row"><NotebookPen />摘成笔记</h2>
        <small class="row"><Lock />仅自己可见，未授权任何作品</small>
      </header>
      <fieldset class="grid" :disabled="saving || busy">
        <label>笔记标题<input v-model.trim="title" maxlength="200" /></label
        ><label>标签<input v-model.trim="tags" placeholder="用顿号或逗号分隔" /></label>
        <label
          >摘编写法<textarea
            rows="3"
            v-model.trim="method"
            placeholder="用自己的话写下可以复用的方法"
          />
        </label>
        <label
          >我的想法<textarea
            rows="3"
            v-model.trim="thought"
            placeholder="记录适用场景或练习计划（可选）"
          />
        </label>
      </fieldset>
      <small v-if="tagList.length > 50" class="error">最多添加 50 个标签。</small>
      <div class="row wrap">
        <small>笔记不附原文。文风候选只提交「摘编写法」，审核授权后才可引用。</small
        ><button class="outline right" :disabled="saving || !method" @click="propose">
          摘编为文风候选</button
        ><button
          class="primary"
          :disabled="saving || !method || !title || tagList.length > 50"
          @click="save"
        >
          保存笔记
        </button>
      </div>
      <div v-if="saved" role="status" class="row">
        <strong>已保存为私有笔记</strong
        ><RouterLink :to="'/library?asset=' + saved">查看笔记</RouterLink>
      </div>
      <div v-if="proposed" role="status" class="row">
        <strong>已保存为待审核的文风候选</strong
        ><RouterLink to="/models?tab=styles">审核文风</RouterLink>
      </div>
    </section>
  </template>
  <p v-else>所选范围内暂无发现。</p>
  <p v-if="error" role="alert" class="error">{{ error }}</p>
  <footer class="row between wrap">
    <details>
      <summary>
        分析范围 · {{ entry.scope === 'all' ? '全书' : '选章' }} {{ selected.length }} 章
      </summary>
      <StudyWindow :rows="selected" :height="40" v-slot="{ row: ch }">
        <p :title="ch.name">{{ ch.name }} · {{ ch.done ? '已覆盖' : '有缺口' }}</p>
      </StudyWindow>
    </details>
    <div v-if="report.statistics" class="row wrap">
      <small>已分析 {{ report.statistics.characters }} 字</small
      ><small>{{ report.statistics.paragraphs }} 段</small
      ><small>{{ report.statistics.sentences }} 句</small
      ><small>平均句长 {{ report.statistics.mean_sentence_length.toFixed(1) }} 字</small>
    </div>
  </footer>
</template>
<style scoped>
fieldset {
  border: 0;
  margin: 0;
  min-width: 0;
  padding: 0;
}
select {
  width: auto;
}
.reportTitle {
  padding: 26px 42px;
  gap: 28px;
}
.reportTitle .cover {
  width: 104px;
  flex: none;
}
.reportTitle .stack {
  gap: 8px;
  max-width: 54%;
}
.reportTitle p,
.reportTitle small {
  color: var(--ink);
}
.reports {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.reports article {
  min-height: 190px;
  border: none;
  background: #f8f7ee;
}
.reports article:nth-child(4n + 1) {
  background: #dfe6d5;
}
.reports article:nth-child(4n + 3) {
  background: #ebdfc8;
}
.reports article > div {
  margin-top: auto;
}
.reports article button:first-child {
  font-weight: 600;
  overflow-wrap: anywhere;
}
.reports i {
  color: #ac5736;
  font: italic 18px var(--serif);
  margin-right: 14px;
}
.reports h3,
.reports p {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.reading > .card {
  padding: 32px;
  min-height: 310px;
  gap: 24px;
}
.reading h2 {
  font-size: 25px;
  white-space: pre-wrap;
}
.reading nav {
  margin-top: auto;
}
.source {
  background: #e3e7d8;
}
.sequence {
  display: grid;
  gap: 7px;
  padding: 14px 0 0;
  max-height: 246px;
  border-top: 1px solid var(--line);
}
.sequence .window {
  max-height: 180px;
}
.sequence button,
.sequence small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: left;
  padding: 7px 12px;
  border-left: 2px solid var(--line);
  border-radius: 0;
}
.sequence button[aria-pressed='true'] {
  background: var(--soft);
  border-color: var(--primary);
  font-weight: 600;
}
.related {
  gap: 6px;
}
.related button {
  padding: 0;
  text-align: left;
}
.related p {
  overflow-wrap: anywhere;
  max-height: 8em;
  overflow: auto;
}
.source article {
  position: relative;
  max-height: 47vh;
  line-height: 2.2;
}
.source mark {
  background: #ebd19c;
  color: #24372d;
  border-radius: 4px;
  padding: 2px 0;
}
.exercise {
  border-top: 1px solid var(--line);
  padding-top: 20px;
}
.notes .grid {
  gap: 14px;
}
summary {
  cursor: pointer;
  color: var(--ink);
}
.tabs {
  scroll-margin-top: 8px;
}
footer {
  align-items: start;
}
footer details {
  max-width: 100%;
}
@media (max-width: 950px) {
  .reports {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 660px) {
  .reports {
    grid-template-columns: minmax(0, 1fr);
  }
  .reports article {
    min-height: 0;
    gap: 10px;
  }
  .reportTitle {
    padding: 20px;
    gap: 16px;
  }
  .reportTitle .cover {
    width: 64px;
  }
  .reportTitle .stack {
    max-width: 72%;
  }
  .reportTitle:before {
    opacity: 0.35;
  }
  .reading > .card {
    padding: 20px;
    min-height: auto;
    gap: 14px;
  }
  .reading h2 {
    font-size: 22px;
  }
  .notes .right {
    margin-left: 0;
  }
}
</style>
