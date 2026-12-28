import type { S } from '../../shared/http'
export const steps = [
  { name: '灵感', fields: ['一句话灵感'] },
  { name: '题材定位', fields: ['目标读者', '核心卖点与方向'] },
  { name: '世界与人物', fields: ['故事发生在哪里', '主角与目标', '人物关系', '不可改动的设定'] },
  { name: '剧情线', fields: ['主线与支线', '冲突与伏笔'] },
  { name: '章节大纲', fields: ['全书大纲', '分卷大纲', '章节细纲'] },
]
export type Guide = Required<S['Guide']>
export type Plan = S['PlanningInfo']
export function checkpoint(guide: Guide): Guide {
  const fields: Record<string, string> = {}
  for (const label of steps.flatMap((s) => s.fields)) {
    const text = guide.fields[label]?.trim()
    if (text) fields[label] = text
  }
  return { step: guide.step, fields, locked: guide.locked.filter((label) => !!fields[label]) }
}

export function guideEdits(base: Guide, local: Guide) {
  const labels = new Set([...Object.keys(base.fields), ...Object.keys(local.fields)])
  const fields = Array.from(labels).flatMap((label) => {
    const before = base.fields[label]
    const value = local.fields[label]
    const wasLocked = base.locked.includes(label)
    const isLocked = local.locked.includes(label)
    return before === value && wasLocked === isLocked
      ? []
      : [{ label, before, value, wasLocked, isLocked }]
  })
  return {
    fields,
    step: base.step === local.step ? undefined : { before: base.step, value: local.step },
    lockOrder:
      JSON.stringify(base.locked) === JSON.stringify(local.locked)
        ? undefined
        : { before: base.locked, value: local.locked },
  }
}

export function mergeGuide(
  latest: Guide,
  edits: ReturnType<typeof guideEdits>,
  useLocal: (label: string) => boolean,
): Guide {
  const fields = { ...latest.fields }
  const locked = new Set(latest.locked)
  for (const { label, before, value, wasLocked, isLocked } of edits.fields) {
    const changed = fields[label] !== before || locked.has(label) !== wasLocked
    if (changed && fields[label] !== value && !useLocal(label)) continue
    // 只改了锁定时，确认保留本页的锁也要恢复被另一端删除的原文。
    if (value !== before || (isLocked && !wasLocked && !fields[label])) {
      if (value) fields[label] = value
      else delete fields[label]
    }
    if (wasLocked !== isLocked) {
      if (isLocked) locked.add(label)
      else locked.delete(label)
    }
  }
  let step = latest.step
  const move = edits.step
  if (move && step !== move.value && (step === move.before || useLocal('策划步骤')))
    step = move.value
  // 锁定顺序属于提交内容。服务器没有更新锁时才按本页原请求排序。
  const order =
    edits.lockOrder && JSON.stringify(latest.locked) === JSON.stringify(edits.lockOrder.before)
      ? edits.lockOrder.value.filter((label) => locked.has(label))
      : []
  return checkpoint({ step, fields, locked: [...new Set([...order, ...locked])] })
}

export function restore(items: Plan[]): Guide {
  for (const item of items) {
    if (item.mode !== 'wizard' || !['pending', 'accepted'].includes(item.status)) continue
    const data = item.proposal.guide as Partial<Guide> | undefined
    if (
      !data ||
      typeof data.step !== 'number' ||
      !steps[data.step] ||
      !data.fields ||
      !Array.isArray(data.locked) ||
      !Object.entries(data.fields).every(
        ([label, value]) =>
          steps.some((step) => step.fields.includes(label)) && typeof value === 'string',
      )
    )
      continue
    const draft = checkpoint({ step: data.step, fields: data.fields, locked: data.locked })
    return draft
  }
  return { step: 0, fields: {}, locked: [] }
}
