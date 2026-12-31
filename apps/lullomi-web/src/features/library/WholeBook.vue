<script setup lang="ts">
import {
  computed,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  watch,
} from 'vue'
import { ArrowUpRight, BookOpen } from '@lucide/vue'
import { api, message, taskLabels, useAction, type S } from '../../shared/http'
import Modal from '../../shared/Modal.vue'
import StudyLoading from './StudyLoading.vue'
import StudyWindow from './StudyWindow.vue'

const props = defineProps<{
  path: string
  task: string
  openOnMount: boolean
  sourceGeneration: number | null
  models: { id: string; title: string }[]
  canReview: boolean
  canUseLatest: boolean
  canStartSource: boolean
}>()
const emit = defineEmits<{
  select: [id: string]
  cite: [generation: number, reference: S['WholeBookCitation']]
  reviewSource: []
  latestSource: []
  newSource: []
}>()
const base = props.path + '/whole-book'
const rows = ref<S['WholeBookJob'][]>([])
const next = ref<number | null>(null)
const detail = shallowRef<S['WholeBookDetail']>()
const requested = computed(() =>
  props.task === 'latest' ? rows.value[0]?.task_id : props.task,
)
const current = computed(() =>
  detail.value?.task_id === requested.value ? detail.value : undefined,
)
const readError = ref('')
const loading = ref(true)
const preparing = ref(false)
const model = ref('')
const plan = shallowRef<S['WholeBookPreview']>()
const newVersion = ref(false)
const review = shallowRef<S['WholeBookDetail']>()
const repeat = ref(false)
const { busy, error, run } = useAction()
let disposed = false
let timer: number | undefined
let read = 0
const unfinished = ['queued', 'running', 'paused', 'uncertain']
const phases = {
  preparing: '准备输入',
  segment: '分段归纳',
  synthesis: '全书综合',
  completed: '报告已生成',
}
const gapLabels: Record<string, string> = {
  not_selected: '未选入',
  source_missing: '缺少原文',
  cancelled: '已跳过',
  uncertain: '待核对',
  failed: '失败',
  running: '未确认完成',
  queued: '未完成',
  coverage_unverified: '分片覆盖待核实',
}
const reasons: Record<string, string> = {
  incomplete_coverage: '这份逐章报告还有缺口，补齐后才能生成全书分析。',
  no_citable_evidence: '这份逐章报告没有可引用的章节依据，预计新增 0 次模型调用。',
  legacy_coverage: '这份历史报告没有冻结的分片覆盖记录，请新建逐章分析。',
  source_unavailable: '原书版本已不可用，无法生成全书分析。',
  source_evidence_unverified: '旧资料包可能截短了引文。仍可阅读逐章报告，请新建逐章分析后生成全书分析。',
  analysis_in_progress: '此来源已有未结束的全书分析，请先查看该任务。',
  required_context_too_long: '模型输入窗口过小，请选用上下文窗口更大的模型。',
  authorization_changed: '外发授权或模型配置已变化，请重新预览。',
}
async function listHistory(cursor = 0) {
  const page = await api<S['WholeBookHistory']>(base + '?cursor=' + cursor)
  if (disposed) return
  rows.value = cursor
    ? [
        ...new Map(
          [...rows.value, ...page.items].map((row) => [row.task_id, row]),
        ).values(),
      ]
    : page.items
  next.value = page.next_cursor ?? null
}
async function refresh(history = false) {
  clearTimeout(timer)
  const id = ++read
  readError.value = ''
  try {
    if (history) await listHistory()
    if (disposed || id !== read) return
    const key = requested.value
    if (!key) return
    const result = await api<S['WholeBookDetail']>(base + '/' + key)
    if (disposed || id !== read) return
    detail.value = result
    const index = rows.value.findIndex((row) => row.task_id === key)
    if (index >= 0) rows.value[index] = result
    if (unfinished.includes(result.status))
      timer = window.setTimeout(refresh, 2500)
  } catch (e) {
    if (id === read) {
      detail.value = undefined
      readError.value = message(e)
    }
  } finally {
    if (id === read) loading.value = false
  }
}
watch(
  () => props.task,
  () => void refresh(!rows.value.length),
  { immediate: true },
)
onBeforeUnmount(() => {
  disposed = true
  read++
  clearTimeout(timer)
})
function openPreview() {
  model.value =
    props.models.find((item) => item.id === model.value)?.id ??
    props.models[0]?.id ??
    ''
  plan.value = undefined
  newVersion.value = false
  error.value = ''
  preparing.value = true
}
function resetPlan() {
  plan.value = undefined
  error.value = ''
}
function openReview() {
  review.value = current.value
  repeat.value = false
  error.value = ''
}
onMounted(() => {
  if (props.openOnMount) openPreview()
})
watch(
  () => props.models,
  (items) => {
    if (!model.value) model.value = items[0]?.id ?? ''
  },
)
function preview() {
  const source_generation = props.sourceGeneration
  if (!source_generation) return
  void run(async () => {
    plan.value = await api<S['WholeBookPreview']>(base + '/preview', 'POST', {
      source_generation,
      model_profile_id: model.value,
      new_version: newVersion.value,
    })
    if (plan.value.reason === 'analysis_in_progress') await listHistory()
  })
}
function start() {
  const preview_id = plan.value?.preview_id
  if (!preview_id) return
  void run(async () => {
    const job = await api<S['WholeBookJob']>(base, 'POST', { preview_id })
    if (disposed) return
    preparing.value = false
    if (!rows.value.some((row) => row.task_id === job.task_id))
      rows.value.unshift(job)
    if (requested.value === job.task_id) await refresh()
    else emit('select', job.task_id)
  })
}
function act(action: 'retry' | 'cancel') {
  const job = action === 'retry' ? review.value : current.value
  if (!job) return
  if (
    action === 'cancel' &&
    !confirm('取消本次全书分析？已发出的请求仍可能计费，逐章报告会保留。')
  )
    return
  void run(async () => {
    await api<S['WholeBookJob']>(
      base + '/' + job.task_id + '/actions',
      'POST',
      {
        action,
        expected_generation: job.generation,
        review_id: job.recovery?.review_id,
        confirmed_repeat_cost: repeat.value,
      },
    )
    review.value = undefined
    await refresh()
  })
}
</script>

<template>
  <section class="card stack whole" aria-label="全书分析报告">
    <header class="row between wrap">
      <h2 class="row"><BookOpen />全书分析</h2>
      <button
        v-if="sourceGeneration"
        class="primary"
        :disabled="busy"
        @click="openPreview"
      >
        生成全书分析
      </button>
    </header>
    <div v-if="rows.length || current" class="row wrap">
      <label class="row"
        >全书分析版本
        <select
          :value="requested"
          :disabled="busy"
          @change="emit('select', ($event.target as HTMLSelectElement).value)"
        >
          <option
            v-if="
              current && !rows.some((row) => row.task_id === current?.task_id)
            "
            :value="current.task_id"
          >
            逐章第 {{ current.source_generation }} 版 · 全书第
            {{ current.version }} 版
          </option>
          <option v-for="row in rows" :key="row.task_id" :value="row.task_id">
            逐章第 {{ row.source_generation }} 版 · 全书第 {{ row.version }} 版
            · {{ taskLabels[row.status] || row.status }}
          </option>
        </select>
      </label>
      <button
        v-if="next !== null"
        :disabled="busy"
        @click="run(() => listHistory(next!))"
      >
        加载更早版本
      </button>
    </div>
    <p v-if="readError" class="error" role="alert">
      {{ readError }} <button @click="refresh(true)">重新读取</button>
    </p>
    <p v-if="error && !preparing && !review" class="error" role="alert">
      {{ error }}
    </p>
    <StudyLoading
      v-if="loading || (requested && !current && !readError)"
      role="status"
      >正在读取全书分析…</StudyLoading
    >
    <p v-else-if="!requested && !readError">
      还没有全书分析。生成前可核对逐章报告的实际覆盖范围。
    </p>
    <template v-if="current">
      <p>
        原书第 {{ current.source_version }} 版 · 来源逐章报告第
        {{ current.source_generation }} 版 · {{ current.model_name }}
      </p>
      <p>
        <strong
          >{{ current.coverage.covered_chapters }} /
          {{ current.coverage.total_chapters }}</strong
        >
        章已覆盖 · {{ current.coverage.completed_parts }} 个已完成片段
      </p>
      <template v-if="!current.report">
        <div class="panel stack" role="status">
          <strong
            >{{ taskLabels[current.status] || current.status }} ·
            {{ phases[current.progress.phase] }}</strong
          >
          <progress
            aria-label="已完成分析阶段"
            :value="
              current.progress.segments_completed +
              current.progress.synthesis_completed
            "
            :max="current.progress.planned_calls || 1"
          />
          <p>
            分段 {{ current.progress.segments_completed }} /
            {{ current.progress.segments_total }} · 已完成
            {{ current.progress.synthesis_completed }} 轮综合
          </p>
          <p v-if="current.status === 'uncertain'">
            调用结果待核对，系统不会自动重发。
          </p>
          <p v-else-if="current.status === 'stale'">
            {{
              reasons[current.queue_reason || ''] ||
              '来源或授权已变化，请重新核对。'
            }}
          </p>
          <p v-else-if="current.status === 'failed'">
            任务未完成，恢复时会复用已完成的阶段。
          </p>
          <p v-else-if="current.status === 'queued'">
            正等待后台领取。离开页面后，可以回来查看进度。
          </p>
          <p v-else-if="current.status === 'paused' && current.queue_reason === 'site_restored'">
            站点恢复后，本次任务已暂停。可以取消，再核对模型授权并确认生成新版。
          </p>
        </div>
        <div class="row wrap">
          <button
            v-if="current.allowed_actions.includes('retry')"
            class="primary"
            :disabled="busy"
            @click="openReview"
          >
            核对并恢复
          </button>
          <button
            v-if="current.allowed_actions.includes('cancel')"
            :disabled="busy"
            @click="act('cancel')"
          >
            取消全书分析
          </button>
          <button :disabled="busy" @click="refresh(true)">刷新进度</button>
        </div>
      </template>
      <template v-else>
        <section class="panel stack">
          <h3>全书总览</h3>
          <p class="prose">
            {{ current.report.overview || '现有依据不足以支持全书总览。' }}
          </p>
          <div class="row wrap">
            <button
              v-for="ref in current.report.overview_references"
              :key="ref.evidence_id"
              class="outline"
              @click="emit('cite', current.source_generation, ref)"
            >
              {{ ref.title }} <ArrowUpRight />
            </button>
          </div>
        </section>
        <section
          v-for="dimension in current.dimensions"
          :key="dimension"
          class="dimension stack"
        >
          <h3>{{ dimension }}</h3>
          <article
            v-for="(finding, i) in current.report.findings.filter(
              (item) => item.dimension === dimension,
            )"
            :key="i"
            class="panel stack"
          >
            <p v-if="finding.insufficient">现有章节依据不足。</p>
            <template v-else>
              <p><strong>发生了什么变化</strong><br />{{ finding.change }}</p>
              <p><strong>作者怎么做到</strong><br />{{ finding.method }}</p>
              <div class="row wrap">
                <strong>章节依据</strong>
                <button
                  v-for="ref in finding.references"
                  :key="ref.evidence_id"
                  class="outline"
                  @click="emit('cite', current.source_generation, ref)"
                >
                  {{ ref.title }} <ArrowUpRight />
                </button>
              </div>
            </template>
          </article>
        </section>
        <details v-if="current.report.clues.length">
          <summary>
            逐章报告已记录的伏笔 · {{ current.report.clues.length }} 条
          </summary>
          <article
            v-for="(clue, i) in current.report.clues"
            :key="i"
            class="dimension stack"
          >
            <p>
              <strong>{{
                clue.status === 'paired' ? '可能回收' : '未见回收'
              }}</strong>
              · {{ clue.description }}
            </p>
            <div class="row wrap">
              <button
                v-for="ref in clue.references"
                :key="ref.evidence_id"
                class="outline"
                @click="emit('cite', current.source_generation, ref)"
              >
                {{ ref.title }} <ArrowUpRight />
              </button>
            </div>
          </article>
        </details>
      </template>
    </template>
  </section>
  <Modal
    v-if="preparing"
    title="生成全书分析"
    wide
    @close="!busy && (preparing = false)"
  >
    <div class="stack">
      <p>
        使用同一原书版本的逐章报告第
        {{
          plan?.source_generation ?? sourceGeneration
        }}
        版。只发送已完成的结构化结论和出处标识。
      </p>
      <template v-if="!plan">
        <label v-if="models.length"
          >模型<select v-model="model" :disabled="busy">
            <option v-for="item in models" :key="item.id" :value="item.id">
              {{ item.title }}
            </option>
          </select></label
        >
        <p v-else>
          请先在<RouterLink to="/models">模型管理</RouterLink>配置分析模型。
        </p>
        <label
          v-if="rows.some((row) => row.source_generation === sourceGeneration)"
          class="row"
        >
          <input
            v-model="newVersion"
            type="checkbox"
            :disabled="busy"
          />生成新版并保留已有分析
        </label>
        <button class="primary" :disabled="busy || !model" @click="preview">
          核对覆盖和费用
        </button>
      </template>
      <template v-else>
        <p>
          原书第 {{ plan.source_version }} 版 · 全书分析第 {{ plan.version }} 版
        </p>
        <strong
          >{{ plan.coverage.covered_chapters }} /
          {{ plan.coverage.total_chapters }} 章 ·
          {{ plan.coverage.completed_parts }} 个已完成片段</strong
        >
        <p>{{ plan.dimensions.join('、') }}</p>
        <p>
          {{ plan.model_name
          }}<template v-if="plan.service_host">
            · {{ plan.service_host }}</template
          >
        </p>
        <p v-if="plan.pricing.basis === 'unknown'">
          价格未知。模型服务可能收费，费用按实际用量记录。
        </p>
        <p v-else>
          每百万 Token · 输入 {{ plan.pricing.input_price }} · 输出
          {{ plan.pricing.output_price }}
          {{ plan.pricing.currency }}。费用按实际用量记录。
        </p>
        <template v-if="plan.eligible">
          <p>
            计划归纳 {{ plan.segment_count }} 段，预计新增
            {{ plan.planned_calls }} 次模型调用，手动重试可能增加费用。
          </p>
          <button class="primary" :disabled="busy" @click="start">
            确认并生成
          </button>
        </template>
        <template v-else>
          <p class="error" role="alert">
            {{ reasons[plan.reason || ''] || '当前逐章报告无法生成全书分析。' }}
          </p>
          <StudyWindow
            :rows="plan.coverage.gaps"
            :height="40"
            v-slot="{ row: gap }"
          >
            <p :title="gap.title">
              {{ gap.title
              }}<template v-if="gap.part_no">
                · 第 {{ gap.part_no }} 片</template
              >
              ·
              {{ gapLabels[gap.status] || taskLabels[gap.status] || '待核实' }}
            </p>
          </StudyWindow>
          <div class="row wrap">
            <button
              v-if="canReview && plan.coverage.gaps.length"
              @click="emit('reviewSource')"
            >
              处理逐章任务
            </button>
            <button v-if="canUseLatest" @click="emit('latestSource')">
              查看最新逐章报告
            </button>
            <button v-if="canStartSource" @click="emit('newSource')">
              新建逐章分析
            </button>
          </div>
        </template>
        <button
          :disabled="busy"
          @click="resetPlan"
        >
          返回模型选择
        </button>
      </template>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
    </div>
  </Modal>
  <Modal
    v-if="review?.recovery"
    title="核对全书分析调用"
    @close="!busy && (review = undefined)"
  >
    <div class="stack">
      <p>恢复只处理未完成的阶段。</p>
      <template v-if="review.recovery.call">
        <p>
          请在模型服务方核对该请求。{{ review.recovery.service_host }} ·
          {{ review.recovery.call.model_name }}
        </p>
        <p>
          发起时间
          {{ new Date(review.recovery.call.created_at).toLocaleString() }} ·
          {{
            taskLabels[review.recovery.call.status] ||
            review.recovery.call.status
          }}
        </p>
        <small>调用编号 {{ review.recovery.call.call_id }}</small>
      </template>
      <label v-if="review.recovery.repeat_cost" class="row"
        ><input
          v-model="repeat"
          type="checkbox"
          :disabled="busy"
        />我已核对调用记录，确认重试可能重复计费</label
      >
      <button
        class="primary"
        :disabled="busy || (review.recovery.repeat_cost && !repeat)"
        @click="act('retry')"
      >
        确认恢复
      </button>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
    </div>
  </Modal>
</template>

<style scoped>
.whole {
  padding: clamp(16px, 3vw, 32px);
  overflow-wrap: anywhere;
}
.whole select {
  width: auto;
  max-width: 100%;
}
.whole progress {
  width: 100%;
}
.whole .prose {
  white-space: pre-wrap;
}
.dimension {
  padding-top: 16px;
}
.dimension .row {
  gap: 8px;
}
</style>
