import { expect, it } from 'vitest'
import {
  checkpoint,
  guideEdits,
  mergeGuide,
  restore,
  type Plan,
} from '../src/features/books/planning'
const guide = {
  step: 2,
  fields: { 主角与目标: '  寻找旧友  ', 一句话灵感: '海风', 人物关系: ' ' },
  locked: ['主角与目标', '人物关系'],
}
const item: Plan = {
  id: 'one',
  mode: 'wizard',
  proposal: { guide },
  status: 'pending',
  locked: false,
  lock_version: 1,
  outline_id: null,
}
it('按引导顺序仅保存非空字段，锁定不丢失', () => {
  const data = checkpoint(guide)
  expect(Object.keys(data.fields)).toEqual(['一句话灵感', '主角与目标'])
  expect(data.locked).toEqual(['主角与目标'])
  expect(data.fields['主角与目标']).toBe('寻找旧友')
})
it('继续引导跳过已撤回、旧格式和无法识别的记录', () => {
  const old = { ...item, proposal: { body: '早期手记' } }
  const other = {
    ...item,
    proposal: { guide: { step: 0, locked: [], fields: { 已废弃字段: '其他' } } },
  }
  expect(restore([{ ...item, status: 'skipped' }, old])).toEqual({
    step: 0,
    fields: {},
    locked: [],
  })
  expect(restore([other, old, item])).toEqual(checkpoint(guide))
})
it('最新引导记录清空全部字段后不会恢复较早内容', () => {
  const cleared = {
    ...item,
    id: 'cleared',
    proposal: { guide: { step: 2, fields: {}, locked: [] } },
  }
  expect(restore([cleared, item])).toEqual({ step: 2, fields: {}, locked: [] })
})

it('暂存经过序列化仍能复原逆序锁定的原请求，保留新稿的保存基准', () => {
  const base = restore([])
  const local = checkpoint({ ...guide, locked: ['主角与目标', '一句话灵感'] })
  const changes = JSON.parse(JSON.stringify(guideEdits(base, local)))
  const unexpected = () => {
    throw Error('不应发生冲突')
  }
  expect(JSON.stringify(mergeGuide(base, changes, unexpected))).toBe(JSON.stringify(local))
  expect(base).toEqual(restore([]))
  expect(mergeGuide(local, changes, unexpected)).toEqual(local)
})

it('本地未动的锁定与步骤沿用最新版本，同字段新锁由作者决定是否合并', () => {
  const base = checkpoint(guide)
  const changes = guideEdits(base, {
    ...base,
    fields: { ...base.fields, 一句话灵感: '灯塔' },
  })
  const latest = { ...base, step: 1, locked: ['一句话灵感'] }
  const conflicts: string[] = []
  expect(
    mergeGuide(latest, changes, (label) => {
      conflicts.push(label)
      return false
    }),
  ).toEqual(latest)
  expect(conflicts).toEqual(['一句话灵感'])
  expect(mergeGuide(latest, changes, () => true)).toEqual({
    ...latest,
    fields: { ...latest.fields, 一句话灵感: '灯塔' },
  })
})

it('服务器已更新锁定顺序时不因恢复而把已保存内容误判为未保存', () => {
  const base = checkpoint(guide)
  const local = { ...base, locked: ['主角与目标', '一句话灵感'] }
  const latest = { ...base, locked: ['一句话灵感', '主角与目标'] }
  expect(mergeGuide(latest, guideEdits(base, local), () => false)).toEqual(latest)
})

for (const local of [true, false]) {
  it('本页只锁定而服务器删除文字时选择' + (local ? '本页' : '服务器') + '版本', () => {
    const base = checkpoint(guide)
    const edits = guideEdits(base, { ...base, locked: [...base.locked, '一句话灵感'] })
    const latest = { step: 1, fields: { 主角与目标: '等待归船' }, locked: ['主角与目标'] }
    const prompts: string[] = []
    const result = mergeGuide(latest, edits, (label) => {
      prompts.push(label)
      return local
    })
    expect(prompts).toEqual(['一句话灵感'])
    expect(result.fields).toEqual(local ? { ...latest.fields, 一句话灵感: '海风' } : latest.fields)
    expect(result.locked).toEqual(local ? ['主角与目标', '一句话灵感'] : ['主角与目标'])
    expect(result.step).toBe(1)
    expect(JSON.stringify(result) !== JSON.stringify(latest)).toBe(local)
  })
}
