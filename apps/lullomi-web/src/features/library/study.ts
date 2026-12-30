import { api, type S } from '../../shared/http'

// 打开具体一次分析时只读到包含目标记录的那一页。历次报告仍读取全部以支持筛选。
export async function studyRuns(base: string, run?: string, task?: string) {
  const rows: S['StudyRunInfo'][] = []
  let cursor: number | null = 0
  do {
    const page: S['StudyRunInfoPage'] = await api(base + '/runs?cursor=' + cursor)
    rows.push(...page.items)
    if (page.items.some((item) => (run && item.id === run) || (task && item.task_id === task)))
      break
    cursor = page.next_cursor
  } while (cursor != null)
  return rows
}

type State = S['StudyProgress']
export const labels: Record<string, string> = {
  observation: '原文观察',
  inference: '推断',
  unsupported: '依据不足',
}

export function chapterProgress(chapters: State['chapters'], items: State['items']) {
  const groups = new Map<string, State['items']>()
  for (const part of items) {
    const parts = groups.get(part.chapter_key) ?? []
    parts.push(part)
    groups.set(part.chapter_key, parts)
  }
  return chapters.map((ch) => {
    const group = groups.get(ch.chapter_key) ?? []
    const done = group.filter((part) => part.status === 'completed').length
    const pending = ['uncertain', 'failed', 'running', 'queued', 'cancelled'].find((status) =>
      group.some((part) => part.status === status),
    )
    return {
      ...ch,
      total: group.length,
      done,
      status: done && done === group.length ? 'completed' : (pending ?? 'unknown'),
    }
  })
}

export function quoteParts(
  row: Pick<S['StudyQuote'], 'text' | 'range_start' | 'range_end' | 'quote' | 'text_offset'>,
) {
  const { quote, text_offset = 0 } = row
  const start = row.range_start - text_offset,
    end = row.range_end - text_offset
  if (!Number.isSafeInteger(text_offset) || text_offset < 0) return
  const points = Array.from(row.text)
  if (
    start < 0 ||
    end <= start ||
    end > points.length ||
    points.slice(start, end).join('') !== quote
  )
    return
  return [points.slice(0, start).join(''), quote, points.slice(end).join('')]
}
export const noteTags = (raw: string) => [
  ...new Set(
    raw
      .split(/[、,，]/)
      .map((item) => item.trim())
      .filter(Boolean),
  ),
]

export const hints: Record<string, string> = {
  世界观: '规则、地理与代价',
  文风: '句读、用词与视角',
  写作手法: '铺垫、反转与留白',
  情节结构: '主线、节奏与转折',
  人物关系: '动机、冲突与变化',
  伏笔与回收: '埋设、误导与兑现',
}
export function orderedDimensions(values: Record<string, unknown>) {
  return [
    ...Object.keys(hints).filter((name) => Object.hasOwn(values, name)),
    ...Object.keys(values).filter((name) => !Object.hasOwn(hints, name)),
  ]
}

export function storySequence(
  chapters: State['chapters'],
  findings: Pick<S['StudyObservation'], 'evidence_chapters' | 'claim'>[],
) {
  type Step = { label: string; position?: number }
  const byChapter = new Map<string, number[]>()
  findings.forEach((row, position) => {
    const key = row.evidence_chapters[0]
    if (!key) return
    const indices = byChapter.get(key) ?? []
    indices.push(position)
    byChapter.set(key, indices)
  })
  const steps: Step[] = []
  let previous = 0
  for (const { chapter_key, ordinal } of chapters) {
    if (previous && ordinal > previous + 1) {
      const range =
        ordinal === previous + 2 ? String(previous + 1) : previous + 1 + '～' + (ordinal - 1)
      steps.push({ label: '第 ' + range + ' 章未选' })
    }
    previous = ordinal
    const positions = byChapter.get(chapter_key)
    const label = '第 ' + ordinal + ' 章'
    if (!positions) steps.push({ label: label + '暂无可定位的结论' })
    else
      for (const position of positions) {
        steps.push({ position, label: label + ' · ' + findings[position].claim })
      }
  }
  return steps
}

// 仅处理已知且连续的同代事件。分片号按章计数，重连时使用最后已应用的序号。
export function studyEvents(state: State, update?: (key: string, diff: number) => void) {
  const parts = new Map(state.items.map((row) => [row.chapter_key + '/' + row.part_no, row]))
  return (frame: import('../../shared/events').Frame) => {
    const { id, type, payload } = frame
    if (
      id !== state.last_seq + 1 ||
      payload.generation !== state.generation ||
      state.status !== 'running'
    )
      return false
    if (type === 'usage') {
      state.last_seq = id
      return true
    }
    const { chapter_key, part_no, characters } = payload.data
    const part = parts.get(String(chapter_key) + '/' + String(part_no))
    if (!part) return false
    if (type === 'study_part_receiving') {
      if (
        part.status !== 'running' ||
        typeof characters !== 'number' ||
        !Number.isSafeInteger(characters) ||
        characters < 0
      )
        return false
      state.received_characters = characters
    } else {
      const status = new Map([
        ['study_part_started', 'running'],
        ['study_part_completed', 'completed'],
        ['study_part_failed', 'failed'],
      ]).get(type)
      if (
        !status ||
        part.status === 'completed' ||
        (status !== 'running' && part.status !== 'running')
      )
        return false
      part.status = status
      state.received_characters = 0
      update?.(part.chapter_key, status === 'completed' ? 1 : 0)
    }
    state.last_seq = id
    return true
  }
}
