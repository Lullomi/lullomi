<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, shallowRef } from "vue";
import { BookOpen, RefreshCw, ChevronLeft, ChevronRight } from "@lucide/vue";
import { api, taskLabels, useAction, message, type S } from "../../shared/http";
import { useRoute } from "vue-router";
import { follow } from "../../shared/events";
import { chapterProgress, labels, studyEvents, studyRuns } from "./study";
import StudyWindow from "./StudyWindow.vue";
import StudyLoading from "./StudyLoading.vue";
import StudyReport from "./StudyReport.vue";

const props = defineProps<{
  base: string;
  detail: S["StudyDetail"];
  entry: S["StudyRunInfo"];
}>();
const route = useRoute();
const emit = defineEmits<{ updated: [rows: S["StudyRunInfo"][]] }>();
const reader = ref<InstanceType<typeof StudyReport>>();
function allowLeave() {
  return reader.value?.allowLeave() ?? true;
}
defineExpose({ allowLeave });
function reload() {
  if (allowLeave()) run(monitor);
}
const path = props.base + "/runs/" + props.entry.id;
const state = shallowRef<S["StudyProgress"]>(),
  report = shallowRef<S["StudyResults"]>();
const { busy, error, run } = useAction();
const chapters = ref<ReturnType<typeof chapterProgress>>([]);
const parts = ref(0);
const activePart = shallowRef<S["StudyProgress"]["items"][number]>();
const received = ref(0);
const names = computed(
  () => new Map(chapters.value.map((c) => [c.chapter_key, c.title])),
);
let applyEvent: ReturnType<typeof studyEvents> | undefined;
function install(snapshot: S["StudyProgress"]) {
  state.value = snapshot;
  chapters.value = chapterProgress(snapshot.chapters, snapshot.items);
  parts.value = snapshot.items.filter((i) => i.status === "completed").length;
  activePart.value = snapshot.items.find((i) => i.status === "running");
  received.value = snapshot.received_characters;
  const byKey = new Map(snapshot.chapters.map((c, i) => [c.chapter_key, i]));
  const groups = new Map<string, typeof snapshot.items>();
  for (const item of snapshot.items) {
    const group = groups.get(item.chapter_key) ?? [];
    group.push(item);
    groups.set(item.chapter_key, group);
  }
  const active = new Map(
    snapshot.items
      .filter((i) => i.status === "running")
      .map((i) => [i.chapter_key + "/" + i.part_no, i]),
  );
  const apply = studyEvents(snapshot, (key, diff) => {
    const i = byKey.get(key)!;
    chapters.value[i] = chapterProgress(
      [snapshot.chapters[i]],
      groups.get(key)!,
    )[0];
    parts.value += diff;
  });
  applyEvent = (event) => {
    if (!apply(event)) return false;
    if (event.type === "usage") return true;
    const data = event.payload.data;
    const key = String(data.chapter_key) + "/" + String(data.part_no);
    if (event.type === "study_part_started") {
      const part = groups
        .get(String(data.chapter_key))
        ?.find((i) => i.part_no === data.part_no);
      if (!part) return false;
      active.set(key, part);
    } else if (event.type !== "study_part_receiving") active.delete(key);
    activePart.value = active.get(key) ?? active.values().next().value;
    received.value = snapshot.received_characters;
    return true;
  };
}
const running = computed(() =>
  ["running", "queued"].includes(state.value?.status || ""),
);
const ordinals = computed(
  () =>
    new Map(state.value?.chapters.map((ch) => [ch.chapter_key, ch.ordinal])),
);
const activity = computed(() => {
  const snapshot = state.value;
  if (!snapshot) return "";
  if (snapshot.status === "queued") {
    if (snapshot.queue_reason === "worker_limit")
      return "站点任务已满，正在排队。";
    if (snapshot.queue_reason === "author_worker_limit")
      return "你的其他任务正在运行，稍后会自动开始。";
    return "正在等待后台领取任务。若长时间没有进展，请检查 Worker 是否运行。";
  }
  const part = activePart.value;
  if (!part) {
    return parts.value === snapshot.items.length
      ? "正在整理拆书报告…"
      : "正在准备分析片段…";
  }
  const ordinal = ordinals.value.get(part.chapter_key);
  const response = received.value
    ? `已收到 ${received.value} 个字符，正在分析…`
    : "正在等待模型响应…";
  return `第 ${ordinal} 章 · 第 ${part.part_no} 片 · ${response}`;
});
const reasons: Record<string, string> = {
  tool_not_allowed: "模型使用了拆书未授权的工具，本次结果未发布。",
  study_no_findings:
    "模型未返回可用的拆书发现。请核对缺失片段的正文或调整分析维度。",
  invalid_study_response:
    "模型返回的内容不符合拆书格式，请检查模型和自定义模板。",
  invalid_response: "模型响应格式异常，请核对连接协议和模型配置。",
  empty_response: "模型没有返回内容，请检查模型配置。",
  incomplete_response: "模型输出被截断，请检查最大输出长度。",
  model_error: "模型服务拒绝了请求，请检查连接和服务额度。",
  required_context_too_long:
    "原文和分析要求超出模型容量，请换用更大窗口或减少维度。",
  study_snapshot_failed: "报告整理失败，重试时会复用已完成的片段。",
};
const actions: Record<string, string> = {
  pause: "暂停任务",
  resume: "继续拆书",
  retry_node: "重试未完成片段",
  cancel: "取消任务",
};
let pauseTimer: number | undefined;
let close: (() => void) | undefined,
  seq = 0;
let reportSeq = 0;
const reportError = ref("");
const sample = shallowRef<S["ReadingProgress"]>(),
  offset = ref(0),
  reading = ref(false),
  sampleError = ref("");
const size = 4;
let sampleSeq = 0;
function clearSample() {
  sampleSeq++;
  sample.value = undefined;
  sampleError.value = "";
  reading.value = false;
  offset.value = 0;
}
async function readSample(cursor: number) {
  const id = ++sampleSeq;
  reading.value = true;
  sampleError.value = "";
  try {
    const result = await api<S["ReadingProgress"]>(
      path + "/progress?limit=" + size + "&cursor=" + cursor,
    );
    if (id !== sampleSeq) return;
    if (result.generation !== state.value?.generation) {
      clearSample();
      sampleError.value = "任务进度已更新，请刷新。";
      return;
    }
    sample.value = result;
    offset.value = cursor;
  } catch (e) {
    if (id === sampleSeq) sampleError.value = message(e);
  } finally {
    if (id === sampleSeq) reading.value = false;
  }
}
// 同一代暂停轮询只刷新可用操作，不能让在途的历史或报告请求失效。
async function loadReport(generation?: number | null) {
  const id = ++reportSeq;
  reportError.value = "";
  try {
    if (generation == null) {
      const rows = await studyRuns(props.base, props.entry.id);
      if (reportSeq !== id) return;
      emit("updated", rows);
      const latest = rows.find(
        (row) => row.id === props.entry.id,
      )?.report_generation;
      const requested = Number(route.query.generation || 0);
      generation = requested > 0 ? requested : latest;
    }
    if (generation == null) return;
    const result = await api<S["StudyResults"]>(
      path +
        "/report?generation=" +
        generation +
        (props.entry.selected_count > 100 ||
        (state.value?.items.length ?? 0) > 100
          ? "&overview=true"
          : ""),
    );
    if (reportSeq === id) report.value = result;
  } catch (e) {
    if (reportSeq === id) reportError.value = message(e);
  }
}
// 暂停后事件流已结束。即使进度请求断网，也只轮询状态，保留同代报告的读取。
function schedulePauseCheck(id: number) {
  pauseTimer = window.setTimeout(() => {
    if (seq === id) void monitor(true);
  }, 2000);
}
async function refresh(id: number, checkingPause = false) {
  try {
    const snapshot = await api<S["StudyProgress"]>(path);
    if (seq !== id) return false;
    const samePause =
      checkingPause &&
      snapshot.status === "paused" &&
      snapshot.generation === state.value?.generation;
    if (
      snapshot.generation !== state.value?.generation ||
      !["running", "queued"].includes(snapshot.status)
    )
      clearSample();
    if (
      snapshot.generation !== state.value?.generation ||
      ["running", "queued"].includes(snapshot.status)
    ) {
      reportSeq++;
      reportError.value = "";
      report.value = undefined;
    }
    install(snapshot);
    error.value = "";
    if (running.value) return true;
    if (snapshot.status === "paused" && snapshot.awaiting_response)
      schedulePauseCheck(id);
    if (samePause) return false;
    await loadReport();
    return false;
  } catch (e) {
    if (seq !== id) return false;
    error.value = message(e);
    if (!(e instanceof TypeError)) return false;
    if (!checkingPause) return true;
    schedulePauseCheck(id);
    return false;
  }
}
async function monitor(checkingPause = false) {
  clearTimeout(pauseTimer);
  close?.();
  if (!checkingPause) reportSeq++;
  const id = ++seq;
  if ((await refresh(id, checkingPause)) && id === seq)
    close = follow(
      path,
      () => refresh(id),
      undefined,
      () => state.value?.last_seq ?? 0,
      (event) => seq === id && !!applyEvent?.(event),
    );
}
function previous(g: number) {
  run(() => loadReport(g));
}
function act(action: string) {
  if (!allowLeave()) return;
  if (
    action === "cancel" &&
    !confirm("停止本次拆书？已经发出的请求无法撤回，已完成的片段会保留。")
  )
    return;
  run(async () => {
    const id = ++seq;
    reportSeq++;
    close?.();
    clearSample();
    try {
      await api(path + "/actions", "POST", {
        action,
        expected_generation: state.value!.generation,
      });
    } catch (e) {
      if (seq === id) await monitor();
      throw e;
    }
    if (seq === id) {
      report.value = undefined;
      await monitor();
    }
  });
}
onMounted(() => run(monitor));
onBeforeUnmount(() => {
  clearTimeout(pauseTimer);
  seq++;
  reportSeq++;
  close?.();
  clearSample();
});
</script>
<template>
  <p v-if="error || reportError" class="error" role="alert">
    {{ error || reportError }}
    <button :disabled="busy" @click="reload">重新读取</button>
  </p>
  <template v-if="state">
    <section
      v-if="state.status !== 'completed' || !report"
      class="grid two task"
    >
      <div class="card stack">
        <header class="row between wrap">
          <h2>逐章分析</h2>
          <span class="badge"
            >已完成 {{ parts }} / {{ state.items.length }} 个片段</span
          >
        </header>
        <progress
          aria-label="已完成片段"
          :value="parts"
          :max="state.items.length || 1"
        />
        <StudyLoading v-if="running" role="status">{{ activity }}</StudyLoading>
        <StudyWindow :rows="chapters" :height="60" v-slot="{ row: ch }">
          <div class="row rule" :title="ch.title">
            <small>{{ String(ch.ordinal).padStart(2, "0") }}</small><strong>{{
              ch.title
            }}</strong
            ><span class="right">{{ ch.done }} / {{ ch.total }}</span
            ><small
              :class="{ error: ['failed', 'uncertain'].includes(ch.status) }"
              >{{
                ch.status === "running" && !running
                  ? "已中断"
                  : taskLabels[ch.status] || "待核实"
              }}</small
            >
          </div>
        </StudyWindow>
        <div class="row wrap">
          <button
            v-for="action in state.allowed_actions.filter((a) => a in actions)"
            :key="action"
            class="outline"
            :disabled="busy"
            @click="act(action)"
          >
            {{ actions[action] }}</button><button
            :disabled="busy"
            @click="reload"
          >
            <RefreshCw />刷新进度
          </button>
        </div>
      </div>
      <aside class="card stack">
        <header class="row between wrap">
          <h2>本次任务</h2>
          <span class="badge">{{ taskLabels[state.status] }}</span>
        </header>
        <div class="rule">
          原书第 {{ entry.source_version }} 版 ·
          {{ entry.scope === "all" ? "全书" : "手动选章" }}
          {{ entry.selected_count }} 章
        </div>
        <p>{{ Object.keys(entry.dimensions).join("、") }}</p>
        <p v-if="state.status === 'uncertain'">
          请先核对服务方的调用记录，系统不会自动重发。
        </p>
        <p v-else-if="running">
          可以离开页面，稍后从「历次报告」继续查看。已发出的请求无法撤回。
        </p>
        <p v-else-if="state.queue_reason === 'study_preview_required'">
          拆书提示词已更新，请重新预览并确认调用次数。已有报告仍可阅读。
        </p>
        <template v-else-if="state.status === 'failed'">
          <p class="error" role="alert">
            {{
              reasons[state.queue_reason ?? ""] ||
              "拆书未完成，请检查模型连接或稍后重试。"
            }}
          </p>
          <p>已完成的片段会保留，重试时只补未完成的部分。</p>
        </template>
        <p v-else-if="state.status === 'stale'">
          目录、连接或授权已变化，请重新预览拆书范围。
        </p>
        <p v-else-if="state.status === 'paused' && state.awaiting_response">
          已暂停，正在等待已发送的请求结束。确认结果后可继续，当前片段会重新分析。
        </p>
        <p v-else-if="state.status === 'paused'">
          {{
            state.allowed_actions.includes("resume")
              ? "可以先查看已完成的部分。继续时会重新分析中断的片段，可能再次计费。"
              : "已发出的请求尚未确认结果，请先核对服务方的调用记录。"
          }}
        </p>
        <button
          v-if="parts && running && entry.source_available"
          :disabled="reading"
          class="primary"
          @click="readSample(offset)"
        >
          <BookOpen />{{ sample ? "刷新已读片段" : "先读已完成片段" }}
        </button>
        <p v-if="sampleError" class="error" role="alert">{{ sampleError }}</p>
      </aside>
    </section>
    <section v-if="sample && running" class="card stack" aria-label="阶段结果">
      <header class="row between wrap">
        <h2>已完成片段</h2>
        <button @click="clearSample">收起</button>
      </header>
      <p>片段按完成先后显示。报告生成后可按章序查看、对读原文和保存笔记。</p>
      <div
        v-for="item in sample.items"
        :key="item.chapter_key + item.part_no"
        class="stack"
      >
        <h3>{{ names.get(item.chapter_key) }} · 第 {{ item.part_no }} 片</h3>
        <div class="grid">
          <article class="panel" v-for="(f, i) in item.findings" :key="i">
            <strong>{{ f.dimension }} · {{ labels[f.kind] }}</strong>
            <p>{{ f.claim }}</p>
            <p v-if="f.quote" class="prose">{{ f.quote }}</p>
            <small v-if="f.exercise">练习　{{ f.exercise }}</small>
          </article>
        </div>
      </div>
      <div class="row wrap">
        <button
          :disabled="reading || !offset"
          @click="readSample(offset - size)"
        >
          <ChevronLeft />上一页</button
        ><span>第 {{ offset / size + 1 }} 页</span>
        <button
          v-if="
            sample.next_cursor == null && parts > offset + sample.items.length
          "
          :disabled="reading"
          @click="
            readSample(sample.items.length < size ? offset : offset + size)
          "
        >
          查看新片段<ChevronRight />
        </button>
        <button
          v-else
          :disabled="reading || sample.next_cursor == null"
          @click="readSample(sample.next_cursor!)"
        >
          下一页<ChevronRight />
        </button>
      </div>
    </section>
    <StudyReport
      ref="reader"
      v-if="report"
      :key="report.id"
      :path="path"
      :detail="detail"
      :entry="entry"
      :chapters="state.chapters"
      :report="report"
      :busy="busy"
      @previous="previous"
    />
  </template>
  <p v-else-if="!error" class="loading">
    <StudyLoading role="status">正在读取拆书进度…</StudyLoading>
  </p>
</template>
<style scoped>
progress {
  accent-color: var(--primary);
  width: 100%;
  height: 9px;
}
.task .rule strong {
  min-width: 0;
}
.rule .right,
.rule small {
  flex: none;
}
.rule small {
  max-width: 35%;
}
.task .rule {
  padding: 17px 0;
}
.task aside {
  align-self: start;
}
</style>
