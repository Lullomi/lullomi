<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import {
  onBeforeRouteLeave,
  onBeforeRouteUpdate,
  useRoute,
  useRouter,
  type RouteLocationNormalized,
} from 'vue-router'
import { ArrowLeft, Lock, FileUp, ArrowRight, Trash2, Plus, History, BookOpen } from '@lucide/vue'
import {
  api,
  list,
  profiles,
  upload,
  uploadWithProgress,
  Problem,
  useAction,
  message,
  type S,
} from '../../shared/http'
import StudyWindow from './StudyWindow.vue'
import Manifest from './Manifest.vue'
import Templates from './Templates.vue'
import StudyHistory from './StudyHistory.vue'
import StudyLoading from './StudyLoading.vue'
import StudyRun from './StudyRun.vue'
import { hints, studyRuns } from './study'
import Cover from '../../shared/Cover.vue'
import Modal from '../../shared/Modal.vue'

const runView = ref<InstanceType<typeof StudyRun>>()
const dims = Object.keys(hints),
  dimensions = ref([...dims]),
  scope = ref('all'),
  selected = ref<string[]>([])
const model = ref(''),
  models = ref<Awaited<ReturnType<typeof profiles>>>([]),
  route = useRoute(),
  router = useRouter(),
  pagePath = route.path,
  id = route.params.id,
  base = '/studies/' + id
const items = ref<S['StudyInfo'][]>([]),
  detail = ref<S['StudyDetail']>(),
  runs = ref<S['StudyRunInfo'][]>([]),
  preview = ref<S['StudyPreview']>()
const callsConfirmed = ref(false)
const fileInput = ref<HTMLInputElement>(),
  uploadName = ref(''),
  previewing = ref(false),
  openingRun = ref(false),
  q = ref(''),
  info = ref(''),
  { error, busy, run } = useAction()
const encoding = ref('utf-8'),
  templates = ref<S['TemplateWithDimensions'][]>([]),
  template = ref(''),
  editing = ref('')
const view = ref<'setup' | 'history' | 'reading'>('setup'),
  runId = ref('')
const returnRun = ref('')
let historyRequest: Promise<S['StudyRunInfo'][]> | undefined
const lanes = ref(1)
const percent = ref<number>()
const importing = ref<S['StudyImportState']>()
const pending = ref(route.query.import === '1')
const importLabels: Record<string, string> = {
  queued: '已上传，正在等待后台解析。长时间没有进展时请检查 Worker 是否运行。',
  extract: '正在提取原文并识别章节…',
  pages: '正在读取 PDF 页面',
  chapters: '正在保存章节',
}
const importErrors: Record<string, string> = {
  invalid_encoding: '请检查文本编码后重新上传。',
  no_text: '未提取到有效文字。请上传含可复制文字的文件。',
  invalid_archive: '无法读取 DOCX，请检查文件后重新上传。',
  invalid_pdf: '无法读取 PDF，请检查文件是否完整。',
  upload_limit: '提取的文本超过站点上限，请分开上传。',
  site_restored: '站点已恢复，请重新上传未处理完的文件。',
}
const importFailed = computed(
  () => importing.value && !['queued', 'running', 'completed'].includes(importing.value.status),
)
let timer: number | undefined
let checks = 0
let disposed = false
function isCurrentPage() {
  return !disposed && route.path === pagePath
}

// 目标页加载时原页仍有效。只暂缓异步回执发起的跳转，等最后一次导航落定。
let leavingFor: RouteLocationNormalized | undefined
let resume: (() => void) | undefined
function trackLeave(to: RouteLocationNormalized) {
  if (to.path !== pagePath) leavingFor = to
}
onBeforeRouteLeave(trackLeave)
onBeforeRouteUpdate(trackLeave)
function navigationFinished(to: RouteLocationNormalized) {
  if (to !== leavingFor) return
  leavingFor = undefined
  resume?.()
  resume = undefined
}
const stopAfter = router.afterEach(navigationFinished)
const stopError = router.onError((_, to) => {
  if (to === leavingFor) info.value = '目标页面加载失败，请重试。'
  navigationFinished(to)
})
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(timer)
  historyRequest = undefined
  stopAfter()
  stopError()
  resume?.()
})
async function canRedirect() {
  // useAction 串行执行加载、上传、开始分析和删除，同一时刻只有一个回执等待。
  if (leavingFor && !disposed) {
    await new Promise<void>((resolve) => {
      resume = resolve
    })
  }
  return isCurrentPage()
}

const current = computed(() => runs.value.find((r) => r.id === runId.value))
const titles = computed(
  () => new Map(detail.value?.chapters.map((ch) => [ch.chapter_key, ch.title])),
)
const count = computed(() =>
  scope.value === 'all' ? detail.value?.chapters.length : selected.value.length,
)
const connection = computed(() => models.value.find((m) => m.id === model.value))
const prompt = computed(() =>
  !count.value
    ? '请至少选择一章。'
    : !dimensions.value.length && !template.value
      ? '请选择分析维度或模板。'
      : '',
)
function formatRequirement(value: unknown): string {
  if (value == null) return ''
  if (typeof value === 'object')
    return Object.entries(value)
      .map(([key, v]) => (key === 'format' ? '' : key + '　') + formatRequirement(v))
      .join('、')
  return String(value)
}
const requirements = computed(() =>
  Object.entries(preview.value?.templates ?? {}).map(([name, spec]) => {
    const item = spec as { output_schema: unknown; example?: string }
    return { name, format: formatRequirement(item.output_schema), example: item.example }
  }),
)
function useTemplate(id: string) {
  template.value = id
  dimensions.value = id ? [] : [...dims]
}
function templateSaved(id: string) {
  run(async () => {
    templates.value = await list('/study-templates')
    useTemplate(id)
    editing.value = ''
  })
}
function changed() {
  run(async () => {
    selected.value = []
    await load()
    editing.value = ''
    info.value = '新目录已保存，分析前请核对范围。'
  })
}
function navigate(next: typeof view.value, rid = '') {
  historyRequest = undefined
  if (current.value && next !== 'reading') returnRun.value = current.value.id
  view.value = next
  runId.value = rid
  error.value = ''
  info.value = ''
  // 刷新同一报告时保留代次、维度和条目位置。离开报告后清掉旧定位。
  if (next === 'reading') {
    if (route.query.run !== rid) void router.replace({ query: { run: rid } })
  } else if (next === 'setup') {
    void router.replace({ query: { view: 'setup' } })
  } else if (Object.keys(route.query).length) {
    void router.replace({ query: {} })
  }
  window.scrollTo(0, 0)
}
function begin() {
  if (runView.value?.allowLeave() !== false) navigate('setup')
}
async function history() {
  if (runView.value?.allowLeave() === false) return
  navigate('history')
  const request = list<S['StudyRunInfo']>(base + '/runs')
  historyRequest = request
  try {
    const rows = await request
    if (historyRequest === request) runs.value = rows
  } catch (e) {
    if (historyRequest === request) error.value = message(e)
  }
}
function openRun(rid: string) {
  navigate('reading', rid)
}
let key = ''
async function load() {
  const history = studyRuns(base, String(route.query.run || ''), String(route.query.task || ''))
  const chapterData = api<S['StudyDetail']>(base)
  const [data, rows] = await Promise.all([chapterData, history])
  if (!isCurrentPage()) return
  detail.value = data
  runs.value = rows
}
async function choices() {
  try {
    const [connections, available] = await Promise.all([
      profiles(),
      list<S['TemplateWithDimensions']>('/study-templates'),
    ])
    if (!isCurrentPage()) return
    models.value = connections
    templates.value = available
    if (!connection.value) model.value = connections[0]?.id || ''
  } catch (e) {
    if (isCurrentPage()) info.value = message(e)
  }
}
async function pollImport() {
  clearTimeout(timer)
  pending.value = true
  error.value = ''
  try {
    const result = await api<S['StudyImportState']>(base + '/import')
    if (!isCurrentPage() || !pending.value) return
    importing.value = result
    if (result.status === 'completed') {
      const data = await api<S['StudyDetail']>(base)
      if (!isCurrentPage() || !pending.value) return
      detail.value = data
      pending.value = false
      if (route.query.import && (await canRedirect()))
        await router.replace({ query: { view: 'setup' } })
    } else if (!importFailed.value) {
      // 空闲 Worker 很快就能完成分章。队列繁忙时逐渐降低查询频率。
      const delay = Math.min(
        250 * 2 ** Math.min(checks++, 3),
        result.status === 'queued' ? 2000 : 750,
      )
      timer = window.setTimeout(pollImport, delay)
    }
  } catch (e) {
    if (isCurrentPage() && pending.value) error.value = message(e)
  }
}
const initialLoading = ref(true)
onMounted(async () => {
  if (!id) {
    list<S['StudyInfo']>('/studies')
      .then((rows) => (items.value = rows))
      .catch((e) => (error.value = message(e)))
      .finally(() => (initialLoading.value = false))
    return
  }
  void choices()
  if (pending.value) {
    await pollImport()
    initialLoading.value = false
    return
  }
  await run(async () => {
    try {
      await load()
    } catch (e) {
      if (!(e instanceof Problem && e.code === 'study_not_ready')) throw e
      if (isCurrentPage()) await pollImport()
      return
    }
    if (!isCurrentPage()) return
    if (route.query.task) {
      const row = runs.value.find((r) => r.task_id === route.query.task)
      if (!row) throw Error('该拆书记录已不可用。')
      if (await canRedirect()) openRun(row.id)
    } else if (route.query.run) {
      runId.value = String(route.query.run)
      view.value = 'reading'
    } else if (runs.value.length && route.query.view !== 'setup') view.value = 'history'
  })
  initialLoading.value = false
})
async function choose(f?: File) {
  if (!f || busy.value) return
  if (fileInput.value) fileInput.value.value = ''
  uploadName.value = f.name
  await run(async () => {
    const query = '?encoding=' + (/\.(md|markdown|txt)$/i.test(f.name) ? encoding.value : 'utf-8')
    if (f.size >= 4 * 1024 * 1024) {
      percent.value = 0
      const job = await uploadWithProgress<S['StudyImport']>(
        '/study-imports' + query,
        f,
        crypto.randomUUID(),
        (p) => (percent.value = p),
      )
      if (await canRedirect()) await router.push('/study/' + job.study_id + '?import=1')
    } else {
      const study = await upload<S['StudyUpload']>('/studies' + query, f)
      if (await canRedirect()) await router.push('/study/' + study.study_id)
    }
  })
  percent.value = undefined
  uploadName.value = ''
}
async function check() {
  if (busy.value) return
  previewing.value = true
  await run(async () => {
    const result = await api<S['StudyPreview']>(base + '/preview', 'POST', {
      scope: scope.value,
      parallelism: lanes.value,
      chapter_ids: scope.value === 'selected' ? selected.value : [],
      dimensions: dimensions.value,
      template_version_id: template.value || null,
      model_profile_id: model.value,
    })
    if (result.version_id !== detail.value?.version_id)
      throw Error('目录已变化，请刷新后重新选择。')
    callsConfirmed.value = false
    preview.value = result
    key = crypto.randomUUID()
  })
  previewing.value = false
}
function start() {
  run(async () => {
    const result = await api<S['StudyStarted']>(
      base + '/runs',
      'POST',
      {
        preview_id: preview.value!.preview_id,
        confirmed_calls: callsConfirmed.value ? preview.value!.estimated_calls : undefined,
      },
      undefined,
      key,
    )
    if (!isCurrentPage()) return
    preview.value = undefined
    openingRun.value = true
    try {
      runs.value = await studyRuns(base, result.run_id)
      if (await canRedirect()) openRun(result.run_id)
    } catch (e) {
      throw Error('拆书任务已提交，请刷新后查看历次报告。' + message(e))
    } finally {
      openingRun.value = false
    }
  })
}
function remove() {
  if (confirm('删除这本拆书及原文、报告和站内导出副本？任务将停止，独立笔记保留。此操作不可撤销。'))
    run(async () => {
      historyRequest = undefined
      await api(base, 'DELETE')
      clearTimeout(timer)
      pending.value = false
      detail.value = undefined
      runs.value = []
      runId.value = ''
      if (await canRedirect()) await router.replace('/study')
    })
}
</script>
<template>
  <main class="page stack" :class="{ study: detail }">
    <header v-if="detail" class="landscape bookhead row between wrap">
      <div class="book-title">
        <div class="row">
          <RouterLink to="/study" aria-label="返回拆书列表" title="返回拆书列表"
            ><ArrowLeft
          /></RouterLink>
          <h1>{{ detail.title }}</h1>
        </div>
        <p v-if="current">
          原书第 {{ current.source_version }} 版 ·
          {{ current.scope === 'all' ? '全书' : '手动选章' }} {{ current.selected_count }} 章 ·
          {{ Object.keys(current.dimensions).length }} 个维度
        </p>
        <p v-else>当前目录共 {{ detail.chapters.length }} 章</p>
      </div>
      <div class="row wrap book-actions">
        <button
          v-if="!current && returnRun && runs.some((r) => r.id === returnRun)"
          class="outline"
          :disabled="busy"
          @click="openRun(returnRun)"
        >
          <ArrowLeft />返回本次
        </button>
        <button
          v-if="runs.length && view !== 'history'"
          class="outline"
          @click="history"
          :disabled="busy"
        >
          <History />历次报告
        </button>
        <button
          v-if="view !== 'setup' && detail.source_available"
          class="outline"
          @click="begin"
          :disabled="busy"
        >
          <Plus />新建分析
        </button>
      </div>
    </header>
    <header v-else class="row between wrap">
      <RouterLink v-if="id" to="/study">返回拆书列表</RouterLink>
      <small class="row right"><Lock />仅自己可见</small>
    </header>
    <p v-if="error && !preview" class="error" role="alert">{{ error }}</p>
    <p v-if="info" role="status">{{ info }}</p>
    <template v-if="!id"
      ><section class="landscape stack">
        <p>阅读与研究</p>
        <h1>拆书</h1>
        <p>从一段原文，读懂作者怎样写出一个世界。</p>
      </section>
      <div class="grid">
        <section
          class="card stack drop"
          @dragover.prevent
          @drop.prevent="choose($event.dataTransfer?.files[0])"
        >
          <FileUp />
          <h2 :title="uploadName">{{ uploadName || '把小说拖到这里' }}</h2>
          <progress v-if="percent != null" aria-label="文件上传进度" :value="percent" max="100" />
          <p v-else-if="busy">文件较大时，解析章节可能需要一些时间。</p>
          <p v-else>支持 TXT、Markdown、DOCX 和文字版 PDF</p>
          <label class="row"
            >文本编码<select v-model="encoding" :disabled="busy">
              <option v-for="enc in ['utf-8', 'gb18030', 'big5', 'utf-16']" :value="enc" :key="enc">
                {{ enc.toUpperCase() }}
              </option>
            </select></label
          ><input
            type="file"
            hidden
            ref="fileInput"
            accept=".txt,.md,.markdown,.docx,.pdf"
            @change="choose(fileInput?.files?.[0])"
          />
          <button class="primary" @click="fileInput?.click()" :disabled="busy" :aria-busy="busy">
            <StudyLoading v-if="percent != null">{{
              percent === 100 ? '正在确认上传…' : '正在上传 ' + percent + '%'
            }}</StudyLoading>
            <StudyLoading v-else-if="busy">正在上传并解析…</StudyLoading>
            <template v-else>选择小说</template>
          </button>
          <small>请使用有权分析的文本。先核对章节，确认前不调用模型。</small>
        </section>
        <section class="card stack">
          <header class="row between">
            <h2>我的拆书</h2>
            <input type="search" v-model="q" style="width: 48%" placeholder="按书名查找" />
          </header>
          <RouterLink
            class="item"
            v-for="item in items.filter((x) => x.title.includes(q))"
            :key="item.id"
            :to="
              '/study/' +
              item.id +
              (['importing', 'import_failed'].includes(item.status) ? '?import=1' : '')
            "
            ><Cover style="width: 76px" :title="item.title" />
            <div class="stack">
              <h3>{{ item.title }}</h3>
              <span class="row"
                >{{
                  item.status === 'importing'
                    ? '查看解析进度'
                    : item.status === 'import_failed'
                      ? '解析失败'
                      : '查看章节与报告'
                }}<ArrowRight
              /></span></div
          ></RouterLink>
          <p v-if="initialLoading">正在读取拆书记录…</p>
          <p v-else-if="!items.length && !busy">还没有拆书记录。上传的小说与书架作品分开保存。</p>
        </section>
      </div></template
    >
    <section v-else-if="pending" class="card stack">
      <h2>{{ importFailed ? '解析未完成' : '正在解析章节' }}</h2>
      <p v-if="importFailed" role="alert">
        {{ importErrors[importing?.reason || ''] || '请检查文件格式和内容，返回列表重新上传。' }}
      </p>
      <button v-else-if="error" @click="pollImport">重新读取进度</button>
      <template v-else>
        <StudyLoading role="status"
          >{{ importLabels[importing?.stage || 'queued'] }}
          <span v-if="importing?.total">{{ importing.done }} / {{ importing.total }}</span>
        </StudyLoading>
        <progress
          v-if="importing?.total"
          :value="importing.done"
          :max="importing.total"
          aria-label="解析进度"
        />
        <p>可以离开页面，稍后从「我的拆书」查看。确认分析前不会调用模型。</p>
      </template>
      <button class="danger right" :disabled="busy" @click="remove"><Trash2 />删除拆书</button>
    </section>
    <p v-else-if="openingRun" class="loading">
      <StudyLoading role="status">正在读取拆书进度…</StudyLoading>
    </p>
    <template v-else-if="detail">
      <template v-if="view === 'reading' && current"
        ><StudyRun
          ref="runView"
          :key="current.id"
          :entry="current"
          :detail="detail"
          :base="base"
          :models="models"
          @updated="runs = $event"
          @new-source="begin"
      /></template>
      <template v-else>
        <header class="row between wrap">
          <h2>{{ view === 'history' ? '历次报告' : '确认分析范围' }}</h2>
          <button class="danger" @click="remove" :disabled="busy"><Trash2 />删除拆书</button>
        </header>
        <p class="panel" v-if="!detail.source_available">当前副本没有原文，仅可回看已有报告。</p>
        <p v-else-if="view === 'setup' && runs.length">
          新建分析会保留已有任务和报告。预览时不向模型发送正文。
        </p>
        <StudyHistory
          v-if="view === 'history'"
          :runs="runs"
          :templates="templates"
          :disabled="busy"
          @open="openRun"
        />
        <div v-else class="grid two">
          <section class="card stack scope">
            <header class="row between wrap">
              <h2>核对分章 · 共 {{ detail.chapters.length }} 章</h2>
              <button :disabled="busy || !detail.source_available" @click="editing = 'manifest'">
                重新分章
              </button>
            </header>
            <div class="row wrap">
              <label class="row"><input v-model="scope" type="radio" value="all" />全书</label
              ><label class="row"
                ><input v-model="scope" type="radio" value="selected" />手动选章</label
              ><button
                v-if="scope === 'selected'"
                class="right"
                @click="
                  selected =
                    selected.length === detail.chapters.length
                      ? []
                      : detail.chapters.map((c) => c.chapter_key)
                "
              >
                {{ selected.length === detail.chapters.length ? '清空选章' : '全选章节' }}
              </button>
            </div>
            <StudyWindow
              class="chapters"
              :rows="detail.chapters"
              :height="48"
              grid
              v-slot="{ row: ch }"
            >
              <label class="row" :title="ch.title"
                ><input
                  v-if="scope === 'selected'"
                  type="checkbox"
                  v-model="selected"
                  :value="ch.chapter_key"
                /><BookOpen v-else /><small>{{ String(ch.ordinal).padStart(2, '0') }}</small
                ><span>{{ ch.title }}</span></label
              >
            </StudyWindow>
            <header class="row between wrap">
              <h2>分析维度</h2>
              <div class="row">
                <button @click="editing = 'template'">自定义分析模板</button
                ><button @click="dimensions = dimensions.length === dims.length ? [] : [...dims]">
                  {{ dimensions.length === dims.length ? '清空维度' : '全选维度' }}
                </button>
              </div>
            </header>
            <label v-if="templates.length"
              >分析模板<select
                :value="template"
                @change="useTemplate(($event.target as HTMLSelectElement).value)"
              >
                <option value="">六项基础分析</option>
                <option v-for="t in templates" :key="t.id" :value="t.id">
                  {{ t.title }} · 第 {{ t.version }} 版
                </option>
              </select></label
            >
            <small v-if="template">已选自定义模板，可额外勾选基础维度。</small>
            <div class="grid dimensions">
              <label class="row" v-for="d in dims" :key="d"
                ><input type="checkbox" v-model="dimensions" :value="d" /><span
                  ><strong>{{ d }}</strong
                  ><small>{{ hints[d] }}</small></span
                ></label
              >
            </div>
          </section>
          <aside class="card stack send">
            <h2>发送前确认</h2>
            <label v-if="models.length"
              >分析模型<select v-model="model">
                <option v-for="m in models" :key="m.id" :value="m.id">{{ m.title }}</option>
              </select></label
            >
            <RouterLink v-else class="outline" to="/models">配置个人模型</RouterLink
            ><small>{{ connection?.endpoint }}</small>
            <label
              >并发分析<select v-model.number="lanes" :disabled="busy">
                <option v-for="n in [1, 2, 3, 5]" :key="n" :value="n">
                  {{ n }} 路{{ n === 1 ? '（默认）' : '' }}
                </option>
              </select></label
            >
            <small v-if="lanes > 1"
              >多片同时发送，可能触发服务方限流。暂停后已发出的请求仍可能计费。</small
            >
            <div class="row between rule">
              将发送<strong>{{ scope === 'all' ? '全书' : '选章' }} {{ count }} 章</strong>
            </div>
            <p>
              内置拆书智能体「析墨」逐片分析所选章节，使用你选择的模型和模板。费用按实际用量统计。
            </p>
            <small class="row"><Lock />报告仅自己可见</small>
            <p v-if="prompt" role="status">{{ prompt }}</p>
            <button
              class="primary"
              @click="check"
              :aria-busy="previewing"
              :disabled="busy || !detail.source_available || !model || !!prompt"
            >
              <StudyLoading v-if="previewing">正在准备预览…</StudyLoading>
              <template v-else><BookOpen />预览拆书范围</template>
            </button>
          </aside>
        </div></template
      ></template
    >
    <p v-else-if="initialLoading" class="loading"><StudyLoading>正在读取章节…</StudyLoading></p>
    <Manifest
      v-if="editing === 'manifest'"
      :base="base"
      @close="editing = ''"
      @saved="changed"
    /><Templates
      v-if="editing === 'template'"
      :templates="templates"
      :initial="template"
      @close="editing = ''"
      @saved="templateSaved"
    />
    <Modal v-if="preview" title="确认拆书" @close="!busy && (preview = undefined)"
      ><div class="stack">
        <p>{{ preview.keys.length }} 章 · {{ Object.keys(preview.dims).join('、') }}</p>
        <strong>原文 {{ preview.source_characters }} 个字符</strong>
        <p v-if="preview.part_count != null">
          共 {{ preview.part_count }} 片，预计调用模型
          {{ preview.estimated_calls }} 次，不含手动重试。
        </p>
        <p v-if="preview.parallelism">
          本次最多同时分析 {{ preview.parallelism }} 片，受站点和模型服务限制。
        </p>
        <div v-if="preview.requires_call_confirmation" class="panel stack">
          <p>调用次数较多，每片都会重复发送完整提示词。可减少选章或换用更大上下文窗口的模型。</p>
          <label class="row">
            <input v-model="callsConfirmed" type="checkbox" :disabled="busy" />
            我已确认预计调用 {{ preview.estimated_calls }} 次及相应费用
          </label>
        </div>
        <div class="scroll">
          <StudyWindow :rows="preview.keys" :height="36" v-slot="{ row: k }">
            <p :title="titles.get(k)">{{ titles.get(k) }}</p>
          </StudyWindow>
          <div v-for="item in requirements" :key="item.name" class="panel">
            <strong>{{ item.name }}</strong>
            <p>{{ preview.dims[item.name] }}</p>
            <p v-if="item.format">输出格式　{{ item.format }}</p>
            <p v-if="item.example">回答示例　{{ item.example }}</p>
          </div>
        </div>
        <p>
          每片都会将析墨的完整提示词、分析要求和该片原文发送至 {{ preview.endpoint }} 的
          {{ preview.model_name }}。不联网搜索，费用按实际用量统计。
        </p>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button
          class="primary"
          :disabled="busy || (preview.requires_call_confirmation && !callsConfirmed)"
          :aria-busy="busy"
          @click="start"
        >
          <StudyLoading v-if="busy">正在提交拆书任务…</StudyLoading>
          <template v-else>确认并开始拆书</template>
        </button>
      </div></Modal
    >
  </main>
</template>
<style scoped>
.landscape {
  gap: 12px;
}
.landscape h1 {
  font-size: 46px;
}
.landscape p {
  color: var(--ink);
  max-width: 65%;
}
.drop {
  border: 1px dashed #a5b59e;
  min-height: 360px;
  align-items: center;
  justify-content: center;
  background: #e5e9d888;
  text-align: center;
}
.drop > svg {
  width: 38px;
  height: 38px;
  color: var(--primary);
}
.drop h2 {
  font-size: 26px;
  max-width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.drop select {
  width: auto;
}
progress {
  width: min(100%, 320px);
  accent-color: var(--primary);
}
.primary[aria-busy='true'] {
  opacity: 1;
  cursor: progress;
}
</style>
<style scoped>
.study {
  gap: 14px;
}
.bookhead {
  padding: 18px 26px;
  border-radius: 22px;
  background: #e8e5d3;
}
.bookhead::before {
  width: 88%;
  background-position: 50% 57%;
}
.book-title {
  min-width: 0;
  max-width: 100%;
}
.book-title .row {
  gap: 6px;
}
.book-title a {
  width: 30px;
  height: 36px;
  margin-left: -6px;
  flex: none;
}
.book-title a:hover {
  background: #fafaf299;
  border-radius: 50%;
}
.book-title h1 {
  font-size: 30px;
  margin: 4px 0;
}
.book-title p {
  max-width: none;
  font-size: 13px;
}
.book-actions {
  gap: 8px;
}
.book-actions button {
  background: var(--paper);
  border: 0;
}
@media (max-width: 820px) {
  .study {
    gap: 10px;
  }
  .bookhead {
    padding: 10px 14px;
    gap: 8px;
  }
  .bookhead::before {
    opacity: 0.64;
    mask-image: linear-gradient(90deg, transparent, #0002 38%, #000);
  }
  .book-title h1 {
    font-size: 25px;
    margin: 0;
  }
  .book-actions button {
    padding: 6px 12px;
    min-height: 34px;
    font-size: 13px;
  }
}
.scope,
.send {
  padding: clamp(20px, 3vw, 36px);
  gap: 26px;
}
.send {
  align-self: start;
}
.chapters {
  border-bottom: 1px solid var(--line);
  padding-bottom: 26px;
  max-height: 38vh;
}
.chapters label {
  min-height: 44px;
  overflow-wrap: anywhere;
}
.chapters svg {
  color: var(--primary);
}
.dimensions strong,
.dimensions small {
  display: block;
}
.dimensions strong {
  font-size: 16px;
  color: var(--ink);
}
.dimensions {
  gap: 25px;
}
.dimensions label {
  align-items: start;
}
.dimensions input {
  margin-top: 4px;
}
@media (max-width: 820px) {
  .dimensions {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px 10px;
  }
  .chapters label {
    gap: 5px;
  }
  .chapters small {
    display: none;
  }
  .scope,
  .send {
    gap: 18px;
  }
  .dimensions small {
    font-size: 11px;
  }
  .dimensions label {
    gap: 7px;
  }
}
</style>
