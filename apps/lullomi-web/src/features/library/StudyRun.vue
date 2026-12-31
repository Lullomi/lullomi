<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, shallowRef } from "vue";
import {
  BookOpen,
  RefreshCw,
  ChevronLeft,
  ChevronRight,
  Library,
  Ellipsis,
} from "@lucide/vue";
import {
  api,
  taskLabels,
  useAction,
  message,
  Problem,
  type S,
} from "../../shared/http";
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from "vue-router";
import { follow } from "../../shared/events";
import { chapterProgress, labels, studyEvents, studyRuns } from "./study";
import StudyCatalog from "./StudyCatalog.vue";
import Modal from "../../shared/Modal.vue";
import StudyLoading from "./StudyLoading.vue";
import StudyReport from "./StudyReport.vue";
import StudyRecovery from "./StudyRecovery.vue";
import WholeBook from "./WholeBook.vue";

const props = defineProps<{
  base: string;
  detail: S["StudyDetail"];
  entry: S["StudyRunInfo"];
  models: { id: string; title: string }[];
}>();
const route = useRoute();
const router = useRouter();
const reviewing = ref(false);
const more = ref(false);
const chapter = ref("");
const showCatalog = ref(false);
const unavailable = ref("");
const loadingReport = ref(false);
const emit = defineEmits<{ updated: [rows: S["StudyRunInfo"][]]; newSource: [] }>();
const reader = ref<InstanceType<typeof StudyReport>>();
const whole = computed(() => typeof route.query.whole === "string" ? route.query.whole : "");
const openingWholePreview = ref(false);
const sourceGeneration = computed(() => report.value?.generation ?? (Number(route.query.generation) || props.entry.report_generation || null));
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
const newerProgress = ref(false);
const { busy, error, run } = useAction();
const chapters = ref<ReturnType<typeof chapterProgress>>([]);
const parts = ref(0);
const focused = computed(() => !!reader.value?.dimension);
const historical = computed(
  () => !!report.value && report.value.generation < Math.max(
    state.value?.generation ?? 0,
    props.entry.report_generation ?? 0,
  ),
);
const recovery = computed(() =>
  state.value?.allowed_actions.includes("reconcile")
    ? state.value.recovery
    : undefined,
);
const reviewChapterKeys = computed(
  () => new Set(recovery.value?.parts.map((part) => part.chapter_key)),
);
const canReviewChapter = computed(
  () =>
    !report.value ||
    (!historical.value && report.value.generation === state.value?.generation),
);
function markPendingReview(ch: ReturnType<typeof chapterProgress>[number]) {
  return reviewChapterKeys.value.has(ch.chapter_key)
    ? { ...ch, status: "uncertain" }
    : ch;
}
const directory = computed(() => {
  if (!state.value || !report.value) return chapters.value;
  // 资料包恢复会重建任务。目录覆盖情况始终来自所读报告的冻结数据。
  const covered = new Set(report.value.coverage);
  const gaps = new Map(
    report.value.gaps.map((g) => [g.chapter_key + "/" + g.part_no, g.status]),
  );
  const frozen = chapterProgress(
    state.value.chapters,
    state.value.items.map((part) => ({
      ...part,
      status: covered.has(part.chapter_key)
        ? "completed"
        : gaps.get(part.chapter_key + "/" + part.part_no) ?? "completed",
    })),
  );
  // 当前代报告可能在失联时冻结为 running。只叠加待核对标记，保留冻结片数。
  return canReviewChapter.value && reviewChapterKeys.value.size
    ? frozen.map(markPendingReview)
    : frozen;
});
const selected = computed(() =>
  chapter.value
    ? directory.value.find((ch) => ch.chapter_key === chapter.value)
    : undefined,
);
const pendingChapter = computed(() =>
  unavailable.value
    ? directory.value.find((ch) => ch.chapter_key === unavailable.value)
    : undefined,
);
const activePart = shallowRef<S["StudyProgress"]["items"][number]>();
const received = ref(0);
const names = computed(
  () => new Map(state.value?.chapters.map((c) => [c.chapter_key, c.title])),
);
let applyEvent: ReturnType<typeof studyEvents> | undefined;
function install(snapshot: S["StudyProgress"]) {
  if (!state.value) {
    const key = String(route.query.chapter || "");
    if (snapshot.chapters.some((ch) => ch.chapter_key === key)) chapter.value = key;
  }
  if (!state.value || state.value.generation !== snapshot.generation) {
    if (!report.value) {
      unavailable.value = "";
      showCatalog.value =
        ["queued", "running"].includes(snapshot.status) &&
        !snapshot.items.some((i) => i.status === "completed");
    }
  } else if (
    running.value &&
    !["queued", "running"].includes(snapshot.status)
  ) {
    showCatalog.value = false;
  }
  if (snapshot.status !== state.value?.status) unavailable.value = "";
  if (snapshot.recovery?.review_id !== state.value?.recovery?.review_id)
    reviewing.value = false;
  state.value = snapshot;
  // 旧任务失联时可能仍显示 running。以服务端核对清单标出真正待处理的章。
  chapters.value = chapterProgress(snapshot.chapters, snapshot.items).map(
    markPendingReview,
  );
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
const remaining = computed(
  () =>
    (state.value?.items.filter(
      (i) => !["completed", "cancelled"].includes(i.status),
    ).length ?? 0) - (recovery.value?.parts.length ?? 0),
);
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
  return `目录第 ${ordinal} 章 · 第 ${part.part_no} 片 · ${response}`;
});
const reasons: Record<string, string> = {
  TimeoutError: "等待模型响应超时。",
  ReadTimeout: "等待模型响应超时。",
  ModelOutcomeUnknown: "模型服务没有返回可确认的结果。",
  lease_expired: "后台处理已中断。",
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
};
// 任务条始终核对当前代次，目录则定位到正在阅读的报告版本。
const reviewChapter = computed(() => {
  const keys = reviewChapterKeys.value;
  return keys.size
    ? chapters.value.find((ch) => keys.has(ch.chapter_key))
    : undefined;
});
const target = computed(() => {
  if (historical.value)
    return directory.value.find((ch) => ch.done < ch.total)?.chapter_key;
  if (running.value) return activePart.value?.chapter_key;
  return (
    reviewChapter.value?.chapter_key ??
    chapters.value.find((ch) => ch.status === "uncertain")?.chapter_key ??
    chapters.value.find((ch) => ch.status === "failed")?.chapter_key ??
    activePart.value?.chapter_key ??
    chapters.value.find((ch) => ch.status === "cancelled")?.chapter_key
  );
});
const primary = computed(() =>
  state.value?.allowed_actions.find((a) =>
    ["pause", "resume", "retry_node"].includes(a),
  ),
);
const panelTitle = computed(() =>
  report.value
    ? report.value.partial
      ? "部分报告"
      : "拆书报告"
    : "已完成片段",
);
const percent = computed(() =>
  state.value?.items.length
    ? Math.floor((parts.value * 1000) / state.value.items.length) / 10
    : 0,
);
let pauseTimer: number | undefined;
let close: (() => void) | undefined,
  seq = 0;
let reportSeq = 0;
let navigationSeq = 0;
let disposed = false;
onBeforeRouteLeave(() => { navigationSeq++; });
onBeforeRouteUpdate(() => { navigationSeq++; });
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
async function readSample(cursor: number, key = chapter.value) {
  showCatalog.value = false;
  unavailable.value = "";
  const id = ++sampleSeq;
  chapter.value = key;
  reading.value = true;
  sampleError.value = "";
  try {
    const result = await api<S["ReadingProgress"]>(
      path +
        "/progress?limit=" +
        size +
        "&cursor=" +
        cursor +
        (key ? "&chapter_key=" + encodeURIComponent(key) : ""),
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
async function loadReport(
  generation?: number | null,
  key = String(route.query.chapter || ""),
  latestOnly = false,
  citation?: S["StudyReportLocation"] & { evidence: string },
  citationIsCurrent?: () => boolean,
) {
  const id = ++reportSeq;
  loadingReport.value = true;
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
      generation = !latestOnly && requested > 0 ? requested : latest;
    }
    if (generation == null) return false;
    if (key && !names.value.has(key)) key = "";
    const locating = citation || (
      !latestOnly && route.query.evidence && key === route.query.chapter &&
      (!report.value || report.value.generation === generation)
    );
    const result = await api<S["StudyResults"]>(
      path +
        "/report?generation=" +
        generation +
        (key ? "&chapter_key=" + encodeURIComponent(key) : "") +
        (locating || props.entry.selected_count > 100 ||
        (state.value?.items.length ?? 0) > 100
          ? "&overview=true"
          : ""),
    );
    if (reportSeq !== id || (citationIsCurrent && !citationIsCurrent())) return;
    if (
      citation || latestOnly || key !== (route.query.chapter || "") ||
      (report.value && generation !== report.value.generation)
    ) {
      const target = router.resolve({
        query: {
          ...route.query,
          chapter: key || undefined,
          generation: String(generation),
          whole: citation ? undefined : route.query.whole,
          dimension: citation?.dimension,
          position: citation ? String(citation.position) : undefined,
          evidence: citation?.evidence,
        },
      });
      const failure = await router.replace(target);
      if (citation && (failure || route.fullPath !== target.fullPath)) return;
    }
    if (reportSeq !== id) return;
    chapter.value = key;
    report.value = result;
    return true;
  } catch (e) {
    if (reportSeq === id) reportError.value = message(e);
  } finally {
    if (reportSeq === id) loadingReport.value = false;
  }
}
// 暂停后事件流已结束。即使进度请求断网，也只轮询状态，保留同代报告的读取。
function schedulePauseCheck(id: number, awaiting = true) {
  pauseTimer = window.setTimeout(() => {
    if (seq === id) void monitor(true);
  }, awaiting ? 2000 : 6000);
}
async function refresh(id: number, checkingPause = false) {
  try {
    const snapshot = await api<S["StudyProgress"]>(path);
    if (seq !== id) return false;
    const generationChanged = snapshot.generation !== state.value?.generation;
    const samePause =
      checkingPause &&
      snapshot.status === state.value?.status &&
      !generationChanged;
    if (
      generationChanged ||
      !["running", "queued"].includes(snapshot.status)
    )
      clearSample();
    if (generationChanged || ["running", "queued"].includes(snapshot.status)) {
      reportSeq++;
      loadingReport.value = false;
      reportError.value = "";
      if (generationChanged && report.value) newerProgress.value = true;
    }
    install(snapshot);
    error.value = "";
    if (running.value) {
      if (!report.value && Number(route.query.generation) > 0)
        void loadReport(undefined, chapter.value);
      return true;
    }
    if (["paused", "uncertain"].includes(snapshot.status))
      schedulePauseCheck(id, snapshot.awaiting_response);
    if (samePause || newerProgress.value) return false;
    // 读取报告可能较慢，任务核对和继续操作不需要等待报告。
    void loadReport(undefined, chapter.value);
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
  if (!checkingPause) {
    reportSeq++;
    loadingReport.value = false;
  }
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
  run(() => loadReport(g, chapter.value));
}
function showLatest() {
  if (!allowLeave()) return;
  run(async () => {
    if (running.value) {
      const failure = await router.replace({
        query: { run: props.entry.id, chapter: chapter.value || undefined },
      });
      if (failure) return;
      report.value = undefined;
    } else if (!(await loadReport(undefined, chapter.value, true))) return;
    newerProgress.value = false;
    unavailable.value = "";
    showCatalog.value = false;
  });
}
async function switchReport(key?: string, start = false) {
  if (!whole.value && (busy.value || loadingReport.value || !allowLeave())) return false;
  if ((key ?? "") === whole.value) return true;
  openingWholePreview.value = start;
  const failure = await router.replace({
    query: { ...route.query, whole: key, generation: sourceGeneration.value ?? undefined },
  });
  return !failure;
}
function cite(generation: number, reference: S["WholeBookCitation"]) {
  run(async () => {
    const origin = route.fullPath;
    const navigation = navigationSeq;
    const current = () => !disposed && navigation === navigationSeq && route.fullPath === origin;
    const location = await api<S["StudyReportLocation"]>(
      path + "/report/locations/" + reference.evidence_id + "?generation=" + generation,
    );
    if (!current()) return;
    unavailable.value = "";
    showCatalog.value = false;
    await loadReport(generation, location.chapter_key, false, { ...location, evidence: reference.evidence_id }, current);
  });
}
async function reviewSource() {
  if (!(await switchReport())) return;
  if (recovery.value) reviewing.value = true;
  else showLatest();
}
async function latestSource() {
  if (await switchReport()) showLatest();
}
function choose(ch?: ReturnType<typeof chapterProgress>[number]) {
  if (busy.value) return;
  if (
    ch &&
    canReviewChapter.value &&
    reviewChapterKeys.value.has(ch.chapter_key)
  ) {
    reviewing.value = true;
    return;
  }
  const key = ch?.chapter_key ?? "";
  showCatalog.value = false;
  if (
    ch &&
    (!ch.done ||
      !(report.value || (running.value && props.entry.source_available)))
  ) {
    if (report.value && !allowLeave()) return;
    unavailable.value = key;
    return;
  }
  unavailable.value = "";
  if (report.value) {
    if ((key !== chapter.value || loadingReport.value) && allowLeave())
      void loadReport(report.value.generation, key);
  } else if (running.value) void readSample(0, key);
}
function reconcile(
  decision: S["StudyReconcile"]["decision"],
  confirmed_repeat_cost: boolean,
  review_id: string,
) {
  if (recovery.value?.review_id !== review_id) return;
  act("reconcile", {
    decision, confirmed_repeat_cost, review_id, expected_generation: state.value!.generation,
  });
}
function act(action: string, review?: S["StudyReconcile"]) {
  if (!allowLeave()) return;
  if (
    action === "cancel" &&
    !confirm("停止本次拆书？已经发出的请求无法撤回，已完成的片段会保留。")
  )
    return;
  run(async () => {
    more.value = false;
    unavailable.value = "";
    loadingReport.value = false;
    const pausedChapter = action === "pause" ? chapter.value : "";
    const id = ++seq;
    reportSeq++;
    close?.();
    try {
      const expected_generation = state.value!.generation;
      if (review) {
        reviewing.value = false;
        await api(path + "/reconcile", "POST", review);
      } else {
        await api(path + "/actions", "POST", { action, expected_generation });
      }
      if (
        seq === id &&
        (pausedChapter ||
          route.query.generation ||
          route.query.chapter ||
          route.query.dimension ||
          route.query.position)
      )
        await router.replace({
          query: { run: props.entry.id, chapter: pausedChapter || undefined },
        });
    } catch (e) {
      if (seq === id) await monitor();
      if (
        review &&
        e instanceof Problem &&
        ["authorization_changed", "stale_edition"].includes(e.code)
      )
        throw Error(
          "目录、模型或授权已变化，请重新预览拆书范围。已有报告仍可阅读。",
        );
      throw e;
    }
    if (seq === id) {
      clearSample();
      chapter.value = pausedChapter;
      report.value = undefined;
      newerProgress.value = false;
      await monitor();
    }
  });
}
onMounted(() => run(monitor));
onBeforeUnmount(() => {
  disposed = true;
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
    <nav v-if="sourceGeneration || whole" class="tabs" aria-label="报告类型">
      <button :class="{ active: !whole }" :aria-pressed="!whole" @click="switchReport()">逐章报告</button>
      <button :class="{ active: !!whole }" :aria-pressed="!!whole" @click="switchReport(whole || 'latest')">全书分析</button>
      <button v-if="!whole && sourceGeneration" class="right" :disabled="busy || loadingReport" @click="switchReport('latest', true)">生成全书分析</button>
    </nav>
    <WholeBook
      v-if="whole"
      :path="path"
      :task="whole"
      :open-on-mount="openingWholePreview"
      :source-generation="sourceGeneration"
      :models="models"
      :can-review="!!recovery || !!primary"
      :can-use-latest="historical || newerProgress"
      :can-start-source="detail.source_available"
      @select="switchReport"
      @cite="cite"
      @review-source="reviewSource"
      @latest-source="latestSource"
      @new-source="emit('newSource')"
    />
    <template v-else>
    <section
      v-if="!focused"
      class="card task"
      aria-label="本次任务"
      :class="{
        compact: state.status === 'completed' && report && !report.partial,
        interrupted: ['failed', 'uncertain', 'stale'].includes(state.status),
      }"
    >
      <div class="meter">
        <div class="row between">
          <strong class="badge">{{
            state.status === "uncertain" ? "拆书中断" : taskLabels[state.status]
          }}</strong><strong>{{ percent }}%</strong>
        </div>
        <progress
          aria-label="已完成片段"
          :value="parts"
          :max="state.items.length || 1"
        />
        <small
          ><template v-if="state.status !== 'completed' || report?.partial"
            >已完成 </template
          >{{ parts }} / {{ state.items.length }} 个片段</small
        >
      </div>
      <div class="explanation">
        <template v-if="recovery">
          <strong v-if="recovery.parts.length"
            >{{ recovery.parts.length }} 片待核对 ·
            {{ reviewChapter?.title }}</strong
          >
          <strong v-else>后台任务已中断，核对进度后可继续拆书。</strong>
          <p role="status">
            {{
              reasons[state.queue_reason ?? ""] ||
              (recovery.parts.length ? "未收到可用结果。" : "")
            }}已保留进度，不会自动重发。
          </p>
        </template>
        <template v-else-if="running">
          <strong v-if="activePart">{{
            names.get(activePart.chapter_key)
          }}</strong>
          <StudyLoading role="status">{{ activity }}</StudyLoading>
        </template>
        <p v-else-if="state.queue_reason === 'study_preview_required'">
          拆书提示词已更新，请重新预览并确认调用次数。已有报告仍可阅读。
        </p>
        <p v-else-if="state.awaiting_response" role="status">
          正在等待已发送的请求结束。结果确认后，这里会更新可用操作。
        </p>
        <p v-else-if="state.status === 'uncertain'">
          无法定位未确认的调用。请刷新进度，核对服务商记录后再决定是否取消。
        </p>
        <template v-else-if="state.status === 'failed'">
          <strong role="alert">{{
            reasons[state.queue_reason ?? ""] ||
            "拆书未完成，请检查模型连接或稍后重试。"
          }}</strong>
          <p>已完成的片段会保留，重试时只补未完成的部分。</p>
        </template>
        <p v-else-if="state.status === 'stale'">
          目录、连接或授权已变化，请重新预览拆书范围。
        </p>
        <p v-else-if="state.status === 'paused'">
          {{
            state.allowed_actions.includes("resume")
              ? "可以先查看已完成的部分。继续时会重新分析中断的片段，可能再次计费。"
              : "已发出的请求尚未确认结果，请先核对服务方的调用记录。"
          }}
        </p>
        <p v-else-if="state.status === 'cancelled'">
          任务已取消，已完成的片段会保留。
        </p>
        <strong v-else-if="historical"
          >正在查看第
          {{ report?.generation }} 版报告，进度为本次任务的最新状态。</strong
        >
        <p v-else-if="report">
          {{
            report.partial
              ? "本次分析已结束，部分片段未覆盖。"
              : "本次分析已完成。"
          }}选择章节或分析维度，查看结论与原文。
        </p>
        <p v-else>
          {{ loadingReport ? "正在读取拆书报告…" : "暂时没有可读的拆书报告。" }}
        </p>
      </div>
      <div class="row controls">
        <button
          v-if="recovery"
          class="primary"
          :disabled="busy"
          @click="reviewing = true"
        >
          核对并继续
        </button>
        <button
          v-else-if="primary"
          :class="primary === 'pause' ? 'outline' : 'primary'"
          :disabled="busy"
          @click="act(primary)"
        >
          {{ actions[primary] }}
        </button>
        <button
          class="icon"
          aria-label="刷新进度"
          title="刷新进度"
          :disabled="busy"
          @click="reload"
        >
          <RefreshCw />
        </button>
        <button
          class="icon"
          aria-label="更多任务操作"
          title="更多任务操作"
          @click="more = true"
        >
          <Ellipsis />
        </button>
      </div>
    </section>
    <Modal v-if="more" title="本次任务" @close="more = false">
      <div class="stack">
        <strong
          >{{ taskLabels[state.status] }} · 已完成 {{ parts }} /
          {{ state.items.length }} 个片段</strong
        >
        <p>
          原书第 {{ entry.source_version }} 版 ·
          {{ entry.scope === "all" ? "全书" : "手动选章" }}
          {{ entry.selected_count }} 章
        </p>
        <p>{{ Object.keys(entry.dimensions).join("、") }}</p>
        <p v-if="running">
          可以离开页面，稍后从「历次报告」继续查看。已发出的请求无法撤回。
        </p>
        <button
          v-if="state.allowed_actions.includes('cancel')"
          class="outline danger"
          :disabled="busy"
          @click="act('cancel')"
        >
          取消任务
        </button>
      </div>
    </Modal>
    <StudyRecovery
      v-if="reviewing && recovery"
      :key="recovery.review_id"
      :review="recovery"
      :chapters="state.chapters"
      :remaining="remaining"
      :busy="busy"
      @close="reviewing = false"
      @confirm="reconcile"
    />
    <div v-if="newerProgress" class="panel row between wrap">
      <p role="status">拆书任务已更新，你仍在阅读第 {{ report?.generation }} 版报告。</p>
      <button class="outline" :disabled="busy || loadingReport" @click="showLatest">
        {{ running ? "查看最新进度" : "查看最新报告" }}
      </button>
    </div>
    <nav v-if="!focused" class="tabs mobile" aria-label="拆书内容">
      <button
        :class="{ active: !showCatalog }"
        :aria-pressed="!showCatalog"
        @click="
          showCatalog = false;
          unavailable = '';
        "
      >
        <BookOpen />{{ panelTitle }}
      </button>
      <button
        :class="{ active: showCatalog }"
        :aria-pressed="showCatalog"
        @click="showCatalog = true"
      >
        <Library />章节目录
      </button>
    </nav>
    <div
      class="workspace-grid"
      :class="{ focused, browsing: showCatalog && !focused }"
    >
      <StudyCatalog
        v-show="!focused"
        :chapters="directory"
        :running="running"
        :historical="historical"
        :target="target"
        :selected="unavailable || chapter"
        @choose="choose"
      />
      <div v-if="pendingChapter" class="results card stack" role="status">
        <h2>{{ pendingChapter.title }}</h2>
        <p>
          已完成 {{ pendingChapter.done }} /
          {{ pendingChapter.total }} 个片段。{{
            historical
              ? "这版报告未覆盖该章。"
              : pendingChapter.done
                ? "可以查看已完成的部分。"
                : "本章暂无可读片段。"
          }}
        </p>
        <div class="row wrap">
          <button
            v-if="
              pendingChapter.done &&
              (report || (running && entry.source_available))
            "
            class="primary"
            @click="choose(pendingChapter)"
          >
            查看已完成片段
          </button>
          <button class="outline" @click="unavailable = ''">
            返回{{ panelTitle }}
          </button>
        </div>
      </div>
      <div
        v-else
        class="results stack"
        :class="{ card: !focused }"
        :aria-busy="reading || busy || loadingReport"
      >
        <StudyLoading v-if="loadingReport && report"
          >正在更新报告…</StudyLoading
        >
        <header v-if="selected" class="row between wrap scope">
          <strong>{{ selected.ordinal }} · {{ selected.title }}</strong>
          <button :disabled="busy || reading" @click="choose()">
            <ChevronLeft />全部选章
          </button>
        </header>
        <template v-if="!report && running && entry.source_available">
          <div class="row between wrap">
            <h2>已完成片段</h2>
            <button
              v-if="parts"
              class="outline"
              :disabled="reading"
              @click="readSample(offset)"
            >
              <BookOpen />{{ sample ? "刷新已读片段" : "先读已完成片段" }}
            </button>
          </div>
          <p v-if="sampleError" class="error" role="alert">{{ sampleError }}</p>
          <StudyLoading v-else-if="reading">正在读取片段…</StudyLoading>
          <p v-else-if="!parts">
            首个片段完成后，可在这里先读分析结果。离开页面不会中断拆书。
          </p>
          <p v-else-if="!sample">
            已完成 {{ parts }} 个片段。可从目录选择一章，也可以按完成顺序先读。
          </p>
        </template>
        <section v-if="sample && running" class="stack" aria-label="阶段结果">
          <div class="row between">
            <p>片段按完成先后显示。报告生成后可对读原文和保存笔记。</p>
            <button @click="clearSample">收起</button>
          </div>
          <div
            v-for="item in sample.items"
            :key="item.chapter_key + item.part_no"
            class="stack"
          >
            <h3>
              {{ names.get(item.chapter_key) }} · 第 {{ item.part_no }} 片
            </h3>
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
                sample.next_cursor == null &&
                (selected?.done ?? parts) > offset + sample.items.length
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
          :key="report.id + chapter + (route.query.evidence || '')"
          :chapter="chapter"
          :path="path"
          :detail="detail"
          :entry="entry"
          :chapters="state.chapters"
          :report="report"
          :busy="busy || loadingReport"
          @previous="previous"
        />
        <template v-else-if="!running">
          <StudyLoading v-if="(busy || loadingReport) && !reportError"
            >正在读取报告…</StudyLoading
          >
          <p v-else>
            {{
              reportError
                ? "报告暂时无法读取，请重试。"
                : "本次任务还没有生成报告。"
            }}
          </p>
        </template>
      </div>
    </div>
    </template>
  </template>
  <p v-else-if="!error" class="loading">
    <StudyLoading role="status">正在读取拆书进度…</StudyLoading>
  </p>
</template>
<style scoped>
.task,
.results.card {
  padding: clamp(14px, 1.4vw, 22px);
}
.task {
  display: grid;
  grid-template-columns: minmax(180px, 25%) 1fr auto;
  gap: 18px;
  align-items: center;
}
.meter {
  display: grid;
  gap: 6px;
  color: var(--primary);
}
.task.compact {
  display: flex;
  flex-wrap: wrap;
  padding: 0;
  background: none;
  border: none;
  box-shadow: none;
  gap: 8px;
}
.compact .meter {
  display: flex;
  align-items: center;
}
.compact .meter strong:last-child,
.compact progress,
.compact .explanation {
  display: none;
}
.compact .controls {
  margin-left: auto;
}
progress {
  appearance: none;
  width: 100%;
  height: 5px;
  border: none;
  border-radius: 10px;
  background: var(--line);
  overflow: hidden;
}
progress::-webkit-progress-bar {
  background: var(--line);
}
progress::-webkit-progress-value {
  background: var(--primary);
  border-radius: 10px;
}
progress::-moz-progress-bar {
  background: var(--primary);
}
.explanation {
  min-width: 0;
  padding-left: 18px;
  border-left: 1px solid var(--line);
  display: grid;
  gap: 4px;
  color: var(--ink);
}
.explanation p {
  font-size: 13px;
}
.interrupted .badge {
  color: #994518;
  background: #f5e7d2;
}
.interrupted .explanation {
  color: #994518;
}
.controls {
  gap: 4px;
}
.controls .icon {
  width: 36px;
  height: 38px;
}
.mobile {
  display: none;
}
.workspace-grid {
  display: grid;
  grid-template-columns: minmax(274px, 35%) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.workspace-grid > * {
  min-width: 0;
}
.workspace-grid.focused {
  grid-template-columns: 100%;
}
.results {
  gap: 12px;
}
.scope {
  border-bottom: 1px solid var(--line);
  padding-bottom: 9px;
}
.scope strong {
  color: var(--ink);
}
@media (min-width: 821px) and (max-width: 960px) {
  .task {
    grid-template-columns: 150px minmax(0, 1fr) auto;
    gap: 12px;
  }
  .explanation {
    padding-left: 12px;
  }
  .controls .primary,
  .controls .outline {
    padding-inline: 12px;
  }
}
@media (max-width: 820px) {
  .task {
    grid-template-columns: 1fr;
    gap: 8px;
    padding: 12px;
  }
  .results.card {
    gap: 9px;
    padding: 12px;
  }
  .compact .controls {
    gap: 0;
  }
  .meter {
    grid-template-columns: auto 1fr;
    align-items: center;
  }
  .meter small {
    grid-row: 1;
    grid-column: 2;
    text-align: right;
  }
  .meter .row > strong:last-child {
    display: none;
  }
  progress {
    grid-column: 1/-1;
  }
  .explanation {
    border: 0;
    padding: 0;
  }
  .controls .primary,
  .controls .outline {
    flex: 1;
  }
  .controls {
    justify-content: flex-end;
  }
  .mobile {
    display: flex;
  }
  .mobile button {
    padding: 5px 2px 10px;
  }
  .mobile .active:after {
    left: 0;
    width: 100%;
  }
  .workspace-grid {
    grid-template-columns: 100%;
  }
  .workspace-grid:not(.browsing) > .catalog,
  .browsing .results {
    display: none;
  }
}
</style>
