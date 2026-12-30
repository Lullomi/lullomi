<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from "vue";
import { api, message, useAction, type S } from "../../shared/http";
import Modal from "../../shared/Modal.vue";
import StudyWindow from "./StudyWindow.vue";
import { splitAt, joinNext } from "../import/boundaries";
const props = defineProps<{ base: string }>(),
  emit = defineEmits<{ close: []; saved: [] }>();
const data = ref<S["StudySource"]>(),
  index = ref(0),
  line = ref(0),
  current = computed(() => data.value?.chapters[index.value]),
  { busy, error, run } = useAction();
const size = 1000;
const first = ref(0),
  page = shallowRef<string[]>(),
  readError = ref(""),
  retry = ref(0);
const offset = computed(() => Math.floor(first.value / size) * size);
const lines = computed(() =>
  page.value?.slice(
    first.value - offset.value,
    (current.value?.end ?? 0) - offset.value,
  ),
);
watch(
  () => current.value?.start,
  (n) => {
    first.value = n ?? 0;
    line.value = 0;
  },
);
watch([offset, retry], async ([start], _, cleanup) => {
  const source = data.value;
  if (!source) return;
  page.value = undefined;
  readError.value = "";
  if (start === 0) {
    page.value = source.lines;
    return;
  }
  const controller = new AbortController();
  cleanup(() => controller.abort());
  try {
    const result = await api<S["StudySource"]>(
      props.base +
        "/manifest?start=" +
        start +
        "&limit=" +
        size +
        "&version_id=" +
        source.version_id,
      "GET",
      undefined,
      undefined,
      undefined,
      controller.signal,
    );
    if (!controller.signal.aborted) page.value = result.lines;
  } catch (e) {
    if (!controller.signal.aborted) readError.value = message(e);
  }
});
onMounted(() =>
  run(async () => {
    data.value = await api<S["StudySource"]>(
      props.base + "/manifest?limit=" + size,
    );
    page.value = data.value.lines;
  }),
);
function split() {
  run(async () => {
    splitAt(data.value!.chapters, index.value, line.value - 1);
    index.value++;
  });
}
function save() {
  run(async () => {
    const d = data.value!;
    await api(
      props.base + "/manifest",
      "PUT",
      { chapters: d.chapters },
      '"' + d.version_id + '"',
    );
    emit("saved");
  });
}
</script>
<template>
  <Modal wide title="重新分章" @close="emit('close')"
    ><div class="stack">
      <p>
        已从上传原件重新识别章节。保存将建立新目录，先前手工划分不会带入，历次报告仍按旧目录回看。
      </p>
      <p class="error" v-if="error">{{ error }}</p>
      <div v-if="current && data" class="grid side">
        <StudyWindow
          :rows="data.chapters"
          :height="48"
          :current-index="index"
          v-slot="{ row, index: i }"
          ><button
            class="item"
            :class="{ chosen: i === index }"
            :title="row.title"
            @click="index = i"
          >
            {{ i + 1 }}　{{ row.title }}
          </button></StudyWindow
        >
        <section class="stack">
          <label>章节名称<input v-model.trim="current.title" /></label>
          <div v-if="lines" class="scroll prose" :key="first">
            <button
              class="item"
              v-for="(text, i) in lines"
              :key="i"
              @click="line = first + i + 1"
            >
              <small>{{ first + i + 1 }}</small>{{ text }}
            </button>
          </div>
          <p v-else-if="readError" role="alert" class="error">
            {{ readError }} <button @click="retry++">重新读取</button>
          </p>
          <p v-else role="status">正在读取原文…</p>
          <nav
            v-if="first > current.start || offset + size < current.end"
            class="row between"
          >
            <button
              :disabled="first === current.start"
              @click="first = Math.max(current.start, offset - size)"
            >
              上一页原文
            </button>
            <button
              :disabled="offset + size >= current.end"
              @click="first = offset + size"
            >
              下一页原文
            </button>
          </nav>
          <label class="row"
            >拆分行号<input
              type="number"
              min="1"
              v-model.number="line"
              style="width: 110px"
            /><small>在该行之前拆开</small></label
          >
          <div class="row between">
            <button @click="split">在此分章</button
            ><button
              :disabled="index === data.chapters.length - 1"
              @click="joinNext(data.chapters, index)"
            >
              合并下一章
            </button>
          </div>
        </section>
      </div>
      <button
        class="primary right"
        :disabled="busy || !data || data.chapters.some((c) => !c.title)"
        @click="save"
      >
        保存新目录
      </button>
    </div></Modal
  >
</template>
