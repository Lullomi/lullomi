<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { S } from '../../shared/http'
import Modal from '../../shared/Modal.vue'

const props = defineProps<{
  review: S['StudyRecovery']
  chapters: S['StudyProgress']['chapters']
  remaining: number
  busy: boolean
}>()
type Decision = S['StudyReconcile']['decision']
const emit = defineEmits<{
  close: []
  confirm: [decision: Decision, confirmedRepeatCost: boolean, reviewId: string]
}>()
const choice = ref<Decision>()
const acceptCost = ref(false)
const chapters = computed(() => new Map(props.chapters.map((ch) => [ch.chapter_key, ch])))
function ordered(parts: S['StudyRecovery']['parts']) {
  return parts
    .map((part) => ({ ...part, chapter: chapters.value.get(part.chapter_key) }))
    .sort((a, b) => (a.chapter?.ordinal ?? 0) - (b.chapter?.ordinal ?? 0) || a.part_no - b.part_no)
}
const parts = computed(() => ordered(props.review.parts))
const repeatParts = computed(() => ordered(props.review.repeat_parts))
const requiresConfirmation = computed(
  () => repeatParts.value.length > 0 || (parts.value.length > 0 && choice.value === 'retry'),
)
watch(choice, () => { acceptCost.value = false }, { flush: 'sync' })
const allowed = computed(
  () => (!parts.value.length || !!choice.value) && (!requiresConfirmation.value || acceptCost.value),
)
</script>
<template>
  <Modal title="核对拆书结果" @close="emit('close')">
    <div class="stack review">
      <template v-if="parts.length">
        <p>
          本站没有收到可用的分析结果。请到模型服务商的调用记录中，按模型和本地时间核对是否已处理或计费。
        </p>
        <div class="panel scroll">
          <article v-for="part in parts" :key="part.chapter_key + '/' + part.part_no">
            <strong>{{ part.chapter?.title }} · 第 {{ part.part_no }} 片</strong>
            <div v-if="part.chapter">目录序号 {{ part.chapter.ordinal }}</div>
            <template v-if="part.call">
              <div>
                {{ part.call.model_name
                }}<span v-if="review.service_host"> · {{ review.service_host }}</span>
              </div>
              <div>
                登记时间
                <time :datetime="part.call.created_at">{{
                  new Date(part.call.created_at).toLocaleString('zh-CN', {
                    hour12: false,
                    timeZoneName: 'short',
                  })
                }}</time>
              </div>
              <small>站内调用编号 {{ part.call.call_id }}</small>
            </template>
            <small v-else>此片段已中断，未查到待核对的调用记录。</small>
          </article>
        </div>
        <p>
          已完成的片段会保留。{{
            remaining
              ? '将继续处理清单之外的 ' + remaining + ' 个未完成片段。'
              : '没有其他待分析片段。'
          }}
        </p>
        <label v-if="review.can_skip" class="row">
          <input
            v-model="choice"
            type="radio"
            value="skip"
            name="recovery"
          />
          <span>跳过以上片段<small>本次不再发送这些片段，报告会标出缺口。</small></span>
        </label>
        <label class="row">
          <input v-model="choice" type="radio" value="retry" name="recovery" />
          <span
            >重新分析以上片段<small>会向原模型重新发送这 {{ parts.length }} 个片段。</small></span
          >
        </label>
      </template>
      <p v-else>
        后台任务已中断，当前没有结果待核对。已完成的片段会保留。
      </p>
      <template v-if="repeatParts.length">
        <div>
          <strong>继续时还会重发 {{ repeatParts.length }} 个片段</strong>
          <p>这些片段曾发送给模型，未形成可用结果，重新发送可能再次计费。</p>
        </div>
        <div class="panel scroll" aria-label="继续时会重发的片段">
          <article v-for="part in repeatParts" :key="part.chapter_key + '/' + part.part_no">
            <strong>{{ part.chapter?.title }} · 第 {{ part.part_no }} 片</strong>
            <small v-if="part.call">站内调用编号 {{ part.call.call_id }}</small>
          </article>
        </div>
      </template>
      <label v-if="requiresConfirmation && (!parts.length || choice)" class="row danger">
        <input v-model="acceptCost" type="checkbox" />
        我已核对，确认重新发送并接受可能重复计费的风险
      </label>
      <div class="row wrap between">
        <button @click="emit('close')">暂不处理</button>
        <button
          class="primary"
          :disabled="busy || !allowed"
          @click="emit('confirm', choice ?? 'retry', acceptCost, review.review_id)"
        >
          确认并继续拆书
        </button>
      </div>
    </div>
  </Modal>
</template>
<style scoped>
.review {
  gap: 14px;
}
.review small {
  display: block;
}
.review article + article {
  border-top: 1px solid var(--line);
  margin-top: 12px;
  padding-top: 12px;
}
.review .scroll {
  max-height: 26dvh;
}
.review label {
  cursor: pointer;
}
</style>
