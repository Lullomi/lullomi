import { expect, test, type Page } from '@playwright/test'
import { button } from './fixture'

const studyUrl = '**/api/v1/studies/nav-study'
const runsUrl = studyUrl + '/runs?*'
const reportSummary = '渡口的灯在结尾再次出现。'
// 分别匹配生产构建与 Vite 开发服务的按需加载模块。
const modelsModule = /\/(?:assets\/Models-[^/]+\.js|src\/features\/ai\/Models\.vue)(?:\?.*)?$/
const notificationModule = /\/(?:assets\/Library-[^/]+\.js|src\/features\/library\/Library\.vue)(?:\?.*)?$/

async function withHistory(page: Page, partial = false) {
  const run = {
    id: 'nav-run', task_id: 'nav-task', dimensions: {}, source_version: 1,
    status: partial ? 'paused' : 'completed', scope: 'all', selected_count: 1, covered_count: 1, source_available: true,
    report_generation: 1, report_generations: [1],
  }
  await page.route(runsUrl, (route) =>
    route.fulfill({ json: { items: [run], next_cursor: null } }),
  )
  await page.route(studyUrl + '/runs/nav-run', (route) =>
    route.fulfill({ json: { status: run.status, generation: 1, chapters: [], items: [], allowed_actions: [] } }),
  )
  let reads = 0
  await page.route(studyUrl + '/runs/nav-run/report?generation=1', (route) => {
    reads++
    return route.fulfill({
      json: {
        id: 'nav-report', generation: 1, summary: reportSummary,
        coverage: [], gaps: [], findings: [], partial,
      },
    })
  })
  return () => reads
}

async function holdResponse(page: Page, url: string | RegExp, reply?: { status?: number; json: unknown }) {
  let release!: () => void
  const pending = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route(url, async (route) => {
    await pending
    if (reply) await route.fulfill(reply)
    else await route.fallback()
  }, { times: 1 })
  const requested = page.waitForRequest(url)
  return {
    requested,
    async finish() {
      const request = await requested
      release()
      const response = await request.response()
      await response?.finished()
      // 等待页面处理响应并完成可能触发的路由更新。
      await page.evaluate(() => new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ))
    },
  }
}

async function holdFailedNotification(page: Page) {
  // 生产构建会预加载模块，预加载失败后的正式请求也要失败。
  await page.route(notificationModule, (route) => route.abort())
  return holdResponse(page, notificationModule)
}

test.beforeEach(async ({ page }) => {
  const study = { id: 'nav-study', title: '导航样书', chapters: [], source_available: true }
  await page.route('**/api/v1/**', (request) => {
    const path = new URL(request.request().url()).pathname
    if (path.endsWith('/me'))
      return request.fulfill({ json: { id: 'nav-reader', display_name: '作者', preferences: {} } })
    if (path.endsWith('/studies/nav-study')) return request.fulfill({ json: study })
    return request.fulfill({
      json: { items: path.endsWith('/studies') ? [study] : [], next_cursor: null },
    })
  })
})

test('创作资源下只有个人素材和拆书，切换布局保留输入和详情归属', async ({ page }) => {
  await page.goto('/library')
  const primary = page.getByRole('navigation', { name: '主导航' })
  const local = page.getByRole('navigation', { name: '创作资源栏目' })
  await expect(local.getByRole('link')).toHaveText(['个人素材', '拆书'])
  await expect(page.locator('.rail')).toContainText('创作资源')
  const search = page.getByLabel('搜索手记与资料')
  await search.fill('渡口')
  await button(page, '账号菜单').click()
  await page.getByLabel('导航布局').selectOption({ label: '顶部 + 左侧栏' })
  await expect(page.locator('.top nav')).toBeVisible()
  await expect(page.locator('.rail')).not.toContainText('作品书架')
  await expect(search).toHaveValue('渡口')
  await local.getByText('拆书').click()
  await page.getByRole('link', { name: /导航样书/ }).click()
  await expect(page.getByRole('heading', { name: '确认分析范围' })).toBeVisible()
  await page.reload()
  await expect(page.locator('.top nav')).toBeVisible()
  await expect(primary.locator('[aria-current]')).toHaveText('创作资源')
  await expect(local.locator('[aria-current]')).toHaveText('拆书')
  await page.goBack()
  await expect(page).toHaveURL(/\/study$/)
  await page.goBack()
  await expect(local.locator('[aria-current]')).toHaveText('个人素材')
  await page.goForward()
  await expect(local.locator('[aria-current]')).toHaveText('拆书')
})

async function dropStudy(page: Page, name: string) {
  const dataTransfer = await page.evaluateHandle((filename) => {
    const data = new DataTransfer()
    data.items.add(new File(['# 第一章'], filename))
    return data
  }, name)
  await page.locator('.drop').dispatchEvent('drop', { dataTransfer })
}

test('拆书上传期间阻止重复拖放，失败后可以重选同一文件并等待章节', async ({ page }) => {
  const uploadUrl = '**/api/v1/studies?encoding=utf-8'
  const file = { name: '样书.txt', mimeType: 'text/plain', buffer: Buffer.from('第一章 渡口\n灯亮了。') }
  let uploads = 0
  page.on('request', (request) => {
    if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/v1/studies') uploads++
  })
  await page.goto('/study')
  const input = page.locator('input[type=file]')
  const failed = await holdResponse(page, uploadUrl, { status: 422, json: { message: '文件解析失败' } })
  await input.setInputFiles(file)
  await failed.requested
  const uploading = button(page, '正在上传并解析…')
  await expect(uploading).toBeDisabled()
  await expect(uploading.locator('svg')).not.toHaveCSS('animation-name', 'none')
  await expect(page.getByLabel('文本编码')).toBeDisabled()
  await dropStudy(page, '另一份.md')
  await expect(page.getByRole('heading', { name: file.name })).toBeVisible()
  await failed.finish()
  await expect(page.getByRole('alert')).toHaveText('文件解析失败')
  await expect(button(page, '选择小说')).toBeEnabled()
  await expect(input).toHaveValue('')
  const detail = await holdResponse(page, studyUrl)
  const retry = await holdResponse(page, uploadUrl, { json: { study_id: 'nav-study' } })
  await input.setInputFiles(file)
  await retry.finish()
  await detail.requested
  await expect(page.getByText('正在读取章节…')).toBeVisible()
  await detail.finish()
  await expect(page.getByRole('heading', { name: '确认分析范围' })).toBeVisible()
  expect(uploads).toBe(2)
})

test('窄屏拖放拆书文档时显示文件名，减少动态效果时保留加载文字', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/study')
  for (const ext of ['md', 'markdown', 'docx', 'pdf']) {
    const name = '样书.' + ext
    const upload = await holdResponse(page, '**/api/v1/studies?encoding=*', {
      status: 422, json: { message: '文件解析失败' },
    })
    await dropStudy(page, name)
    await upload.requested
    await expect(page.getByRole('heading', { name })).toBeVisible()
    const pending = button(page, '正在上传并解析…')
    await expect(pending).toBeInViewport()
    await expect(pending.locator('svg')).toHaveCSS('animation-name', 'none')
    await upload.finish()
    await expect(button(page, '选择小说')).toBeEnabled()
  }
})

async function openStudyPreview(page: Page, count: number) {
  const chapters = Array.from({ length: count }, (_, i) => ({
    id: String(i), chapter_key: String(i), ordinal: i + 1, title: '第' + (i + 1) + '章',
  }))
  const profile = { id: 'model', model_name: '合成模型' }
  await page.route(studyUrl, (r) => r.fulfill({ json: {
    title: '长篇样书', version_id: 'v1', chapters, source_available: true,
  } }))
  await page.route('**/api/v1/connections', (r) => r.fulfill({ json: {
    items: [{ name: '合成连接', endpoint: 'https://example.org/v1', profiles: [profile] }],
  } }))
  await withHistory(page)
  await page.goto('/study/nav-study?view=setup')
  const preview = await holdResponse(page, studyUrl + '/preview', { json: {
    version_id: 'v1', preview_id: 'preview', keys: chapters.map((ch) => ch.chapter_key),
    dims: { 世界观: '背景' }, source_characters: count * 2200, model_name: profile.model_name,
    part_count: count, estimated_calls: count, requires_call_confirmation: count >= 100,
    endpoint: 'https://example.org/v1',
  } })
  await button(page, '预览拆书范围').click()
  await preview.requested
  await expect(button(page, '正在准备预览…')).toBeDisabled()
  await preview.finish()
}

async function expectStudyProgressLoading(page: Page) {
  const main = page.getByRole('main')
  await expect(main.getByText('正在读取分析记录…')).toHaveCount(0)
  await expect(main.locator('[role="status"], [aria-live]')).toHaveCount(1)
  await expect(main.getByRole('status')).toHaveText('正在读取拆书进度…')
  await expect(main.getByRole('status')).toBeVisible()
}

test('拆书预览、确认和首次读取进度连续反馈，提交失败保留弹窗供重试', async ({ page }) => {
  await openStudyPreview(page, 1369)
  await expect(page.getByText(/共 1369 片，预计调用模型 1369 次/)).toBeVisible()
  await expect(button(page, '确认并开始拆书')).toBeDisabled()
  await page.getByLabel(/我已确认预计调用 1369 次/).check()
  const dialog = page.getByRole('dialog', { name: '确认拆书' })
  const startUrl = studyUrl + '/runs'
  const failed = await holdResponse(page, startUrl, { status: 503, json: { message: '暂时无法提交' } })
  await button(page, '确认并开始拆书').click()
  const first = await failed.requested
  expect(first.postDataJSON().confirmed_calls).toBe(1369)
  await page.keyboard.press('Escape')
  const submitting = dialog.getByRole('button', { name: '正在提交拆书任务…' })
  await expect(submitting).toBeDisabled()
  await expect(submitting).toBeInViewport()
  await failed.finish()
  await expect(dialog.getByRole('alert')).toHaveText('暂时无法提交')
  const retry = await holdResponse(page, startUrl, { status: 202, json: { run_id: 'nav-run' } })
  const rows = await holdResponse(page, runsUrl)
  const progress = await holdResponse(page, studyUrl + '/runs/nav-run')
  await button(page, '确认并开始拆书').click()
  expect((await retry.requested).headers()['idempotency-key']).toBe(first.headers()['idempotency-key'])
  await retry.finish()
  await rows.requested
  await expectStudyProgressLoading(page)
  await rows.finish()
  await progress.requested
  await expectStudyProgressLoading(page)
  await progress.finish()
  await expect(page.getByRole('heading', { name: '拆书报告' })).toBeVisible()
  await expect(page.getByText('正在读取拆书进度…')).toHaveCount(0)
})

test('重开拆书任务和读取失败后重试时只显示一条进度提示', async ({ page }) => {
  await withHistory(page)
  const url = studyUrl + '/runs/nav-run'
  const failed = await holdResponse(page, url, { status: 503, json: { message: '暂时无法读取进度' } })
  await page.goto('/study/nav-study?run=nav-run')
  await failed.requested
  await expectStudyProgressLoading(page)
  await failed.finish()
  await expect(page.getByRole('alert')).toContainText('暂时无法读取进度')
  await expect(page.getByText('正在读取拆书进度…')).toHaveCount(0)
  const retry = await holdResponse(page, url)
  await button(page, '重新读取').click()
  await retry.requested
  await expectStudyProgressLoading(page)
  await retry.finish()
  await expect(page.getByRole('heading', { name: '拆书报告' })).toBeVisible()
  await expect(page.getByText('正在读取拆书进度…')).toHaveCount(0)
})

test('拆书提交成功后读取记录失败，提示核对已提交的任务', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await openStudyPreview(page, 12)
  const start = await holdResponse(page, studyUrl + '/runs', { status: 202, json: { run_id: 'nav-run' } })
  const rows = await holdResponse(page, runsUrl, { status: 503, json: { message: '读取失败' } })
  await button(page, '确认并开始拆书').click()
  await start.requested
  await expect(button(page, '正在提交拆书任务…')).toBeInViewport()
  await start.finish()
  await rows.finish()
  await expect(page.getByRole('alert')).toContainText('拆书任务已提交')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByText('正在读取拆书进度…')).toHaveCount(0)
})

test('延迟拆书详情返回后仍停留在通知', async ({ page }) => {
  await withHistory(page)
  const detail = await holdResponse(page, studyUrl)
  await page.goto('/study/nav-study')
  await detail.requested
  await page.getByRole('link', { name: '通知', exact: true }).click()
  await expect(page).toHaveURL('/tasks?notice=1')
  await detail.finish()
  await expect(page).toHaveURL('/tasks?notice=1')
  await expect(page.locator('.top .right a[aria-current]')).toHaveAttribute('aria-label', '通知')
})

for (const first of ['报告列表', '通知页面']) {
  test('历次报告刷新期间切到通知 · ' + first + '先返回', async ({ page }) => {
    await withHistory(page)
    await page.goto('/study/nav-study')
    await button(page, '新建分析').click()
    await expect(page).toHaveURL('/study/nav-study?view=setup')
    const reports = await holdResponse(page, runsUrl)
    await button(page, '历次报告').click()
    await reports.requested
    const notification = await holdResponse(page, notificationModule)
    const link = page.getByRole('link', { name: '通知', exact: true })
    await link.click()
    await notification.requested
    if (first === '报告列表') {
      await reports.finish()
      await notification.finish()
    } else {
      await notification.finish()
      await expect(page).toHaveURL('/tasks?notice=1')
      await reports.finish()
    }
    await expect(page).toHaveURL('/tasks?notice=1')
    await expect(link).toHaveAttribute('aria-current', 'page')
    await expect(page.getByText('暂无通知。')).toBeVisible()
  })
}

test('拆书任务链接解析期间切到通知，旧任务定位不会取消跳转', async ({ page }) => {
  await withHistory(page)
  const detail = await holdResponse(page, studyUrl)
  await page.goto('/study/nav-study?task=nav-task')
  await detail.requested
  const notification = await holdResponse(page, notificationModule)
  await page.getByRole('link', { name: '通知', exact: true }).click()
  await notification.requested
  await detail.finish()
  await notification.finish()
  await expect(page).toHaveURL('/tasks?notice=1')
  await expect(page.getByText('暂无通知。')).toBeVisible()
})

for (const first of ['通知先失败', '详情先返回']) {
  test('通知模块加载失败后继续阅读原拆书报告 · ' + first, async ({ page }) => {
    const reads = await withHistory(page)
    const detail = await holdResponse(page, studyUrl)
    const notification = await holdFailedNotification(page)
    await page.goto('/study/nav-study?run=nav-run')
    await detail.requested
    await page.getByRole('link', { name: '通知', exact: true }).click()
    await notification.requested
    const failure = page.getByText('目标页面加载失败，请重试。')
    if (first === '通知先失败') {
      await notification.finish()
      await expect(failure).toBeVisible()
      await detail.finish()
    } else {
      await detail.finish()
      await expect(page.getByText(reportSummary)).toBeVisible()
      await notification.finish()
    }
    await expect(page).toHaveURL('/study/nav-study?run=nav-run')
    await expect(failure).toBeVisible()
    await expect(page.getByText(reportSummary)).toBeVisible()
    expect(reads()).toBe(1)
  })
}

test('拆书任务定位等候通知加载，失败后打开对应报告', async ({ page }) => {
  const reads = await withHistory(page)
  const detail = await holdResponse(page, studyUrl)
  await page.goto('/study/nav-study?task=nav-task')
  await detail.requested
  const notification = await holdFailedNotification(page)
  await page.getByRole('link', { name: '通知', exact: true }).click()
  await notification.requested
  await detail.finish()
  await expect(page).toHaveURL('/study/nav-study?task=nav-task')
  await notification.finish()
  await expect(page).toHaveURL('/study/nav-study?run=nav-run')
  await expect(page.getByText(reportSummary)).toBeVisible()
  expect(reads()).toBe(1)
})

test('从拆书任务连续点通知和 AI 工具，通知导航取消后仍以最后一次点击为准', async ({ page }) => {
  const reads = await withHistory(page)
  const detail = await holdResponse(page, studyUrl)
  await page.goto('/study/nav-study?task=nav-task')
  await detail.requested
  const notification = await holdResponse(page, notificationModule)
  await page.getByRole('link', { name: '通知', exact: true }).click()
  await notification.requested
  await detail.finish()
  const models = await holdResponse(page, modelsModule)
  await page.getByRole('link', { name: 'AI 工具', exact: true }).click()
  await models.requested
  await notification.finish()
  await expect(page).toHaveURL('/study/nav-study?task=nav-task')
  await models.finish()
  await expect(page).toHaveURL('/models')
  await expect(page.getByRole('heading', { name: '模型管理' })).toBeVisible()
  expect(reads()).toBe(0)
})

async function pendingDeletion(page: Page, status = 200) {
  await page.goto('/study/nav-study')
  await expect(page.getByRole('heading', { name: '历次报告' })).toBeVisible()
  const deletion = await holdResponse(page, studyUrl, {
    status, json: status === 200 ? {} : { message: '删除拆书失败' },
  })
  page.once('dialog', (dialog) => dialog.accept())
  await button(page, '删除拆书').click()
  expect((await deletion.requested).method()).toBe('DELETE')
  return deletion
}

test('删除拆书期间点击历史记录，成功后返回拆书列表', async ({ page }) => {
  const reads = await withHistory(page)
  const deletion = await pendingDeletion(page)
  await page.route('**/api/v1/studies?*', (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }),
  )
  const entry = page.getByRole('button', { name: /报告总览/ })
  await entry.click({ force: true })
  await deletion.finish()
  await expect(page).toHaveURL('/study')
  await expect(page.getByText(/还没有拆书记录/)).toBeVisible()
  expect(reads()).toBe(0)
})

test('删除拆书失败后恢复历史记录入口', async ({ page }) => {
  await withHistory(page)
  const deletion = await pendingDeletion(page, 503)
  const entry = page.getByRole('button', { name: /报告总览/ })
  await expect(entry).toBeDisabled()
  await deletion.finish()
  await expect(page.getByRole('alert')).toHaveText('删除拆书失败')
  await entry.click()
  await expect(page.getByText(reportSummary)).toBeVisible()
})

for (const outcome of ['成功', '失败']) {
  test('删除拆书成功时通知仍在加载 · 通知加载' + outcome, async ({ page }) => {
    await withHistory(page)
    const deletion = await pendingDeletion(page)
    const fails = outcome === '失败'
    const notification = fails
      ? await holdFailedNotification(page)
      : await holdResponse(page, notificationModule)
    await page.getByRole('link', { name: '通知', exact: true }).click()
    await notification.requested
    await deletion.finish()
    await expect(page.getByRole('heading', { name: '历次报告' })).toHaveCount(0)
    await expect(page).toHaveURL('/study/nav-study')
    await notification.finish()
    await expect(page).toHaveURL(fails ? '/study' : '/tasks?notice=1')
  })
}

test('历次报告立即显示，刷新失败时保留已有记录', async ({ page }) => {
  await withHistory(page)
  await page.goto('/study/nav-study?view=setup')
  await expect(button(page, '历次报告')).toBeEnabled()
  const reports = await holdResponse(page, runsUrl, {
    status: 503, json: { message: '报告列表刷新失败' },
  })
  await button(page, '历次报告').click()
  await reports.requested
  await expect(page).toHaveURL('/study/nav-study')
  await expect(page.getByRole('heading', { name: '历次报告' })).toBeVisible()
  await reports.finish()
  await expect(page.getByRole('alert')).toHaveText('报告列表刷新失败')
  await page.getByRole('button', { name: /已完成/ }).click()
  await expect(page).toHaveURL('/study/nav-study?run=nav-run')
  await expect(page.getByRole('heading', { name: '拆书报告' })).toBeVisible()
})

test('刷新历次报告期间可打开已有记录，迟到的空列表不会关闭当前记录', async ({ page }) => {
  await withHistory(page)
  await page.goto('/study/nav-study?view=setup')
  await expect(button(page, '历次报告')).toBeEnabled()
  const reports = await holdResponse(page, runsUrl, { json: { items: [], next_cursor: null } })
  await button(page, '历次报告').click()
  await reports.requested
  await page.getByRole('button', { name: /已完成/ }).click()
  const heading = page.getByRole('heading', { name: '拆书报告' })
  await expect(heading).toBeVisible()
  await reports.finish()
  await expect(page).toHaveURL('/study/nav-study?run=nav-run')
  await expect(heading).toBeVisible()
})

test('延迟历次报告返回后不触发文风离开确认或清空输入', async ({ page }) => {
  await withHistory(page)
  await page.goto('/study/nav-study?view=setup')
  await expect(button(page, '历次报告')).toBeEnabled()
  const history = await holdResponse(page, runsUrl)
  await button(page, '历次报告').click()
  await history.requested
  await page.getByRole('link', { name: 'AI 工具', exact: true }).click()
  await button(page, '文风管理').click()
  await page.getByText('手动添加文风').click()
  await page.getByLabel('写作方法').fill('短句收尾')
  const prompts: string[] = []
  page.on('dialog', (dialog) => {
    prompts.push(dialog.message())
    return dialog.dismiss()
  })
  await history.finish()
  expect(prompts).toEqual([])
  await expect(page).toHaveURL('/models?tab=styles')
  await expect(page.getByLabel('写作方法')).toHaveValue('短句收尾')
})

test('AI 工具按地址还原栏目，拒绝离开保留技能草稿', async ({ page }) => {
  await page.goto('/models')
  await button(page, '工作流').click()
  await expect(page).toHaveURL(/tab=workflows/)
  const home = page.getByRole('link', { name: 'AI 工具', exact: true })
  await home.click()
  await expect(page).toHaveURL(/\/models$/)
  await expect(page.getByRole('heading', { name: '模型管理' })).toBeVisible()
  await page.goBack()
  await expect(button(page, '工作流')).toHaveClass(/chosen/)
  await page.goForward()
  await expect(button(page, '模型管理')).toHaveClass(/chosen/)
  await button(page, '技能中心').click()
  await page.getByLabel('技能正文').fill('合成内容')
  page.once('dialog', (dialog) => dialog.dismiss())
  await home.click()
  await expect(page).toHaveURL(/tab=skills/)
  await expect(page.getByLabel('技能正文')).toHaveValue('合成内容')
})

test('文风草稿在重选 AI 工具和跨页时均可取消离开，保存后直接切换', async ({ page }) => {
  await page.route('**/api/v1/projects?*', (route) =>
    route.fulfill({ json: { items: [{ id: 'nav-book', title: '雾港' }], next_cursor: null } }),
  )
  await page.goto('/models?tab=styles')
  await page.getByText('手动添加文风').click()
  const method = page.getByLabel('写作方法')
  await method.fill('短句收尾')
  const home = page.getByRole('link', { name: 'AI 工具', exact: true })
  const prompts: string[] = []
  page.on('dialog', (dialog) => {
    prompts.push(dialog.message())
    return dialog.dismiss()
  })
  await home.click()
  await expect(page).toHaveURL('/models?tab=styles')
  await expect(method).toHaveValue('短句收尾')
  await method.clear()
  await page.getByLabel('适用场景').fill('收尾')
  await page.getByRole('link', { name: '创作资源' }).click()
  await expect(page).toHaveURL('/models?tab=styles')
  await expect(page.getByLabel('适用场景')).toHaveValue('收尾')
  expect(prompts).toHaveLength(2)
  await method.fill('短句收尾')
  await button(page, '保存待审核文风').click()
  await expect(method).toHaveValue('')
  await home.click()
  await expect(page).toHaveURL('/models')
  expect(prompts).toHaveLength(2)
})

test('模型连接草稿取消后退时保留，确认后退后再前进清空', async ({ page }) => {
  await page.goto('/models?tab=workflows')
  await button(page, '模型管理').click()
  const name = page.getByLabel('显示名称')
  await name.fill('本机验证')
  let confirmations = 0
  page.on('dialog', (dialog) => {
    confirmations++
    return confirmations === 1 ? dialog.dismiss() : dialog.accept()
  })
  await page.goBack()
  await expect(page).toHaveURL('/models?tab=connections')
  await expect(name).toHaveValue('本机验证')
  expect(confirmations).toBe(1)
  await page.goBack()
  await expect(button(page, '工作流')).toHaveClass(/chosen/)
  await page.goForward()
  await expect(name).toHaveValue('')
  expect(confirmations).toBe(2)
})

test('已有连接的模型名称与地址修改也受离开保护，恢复原值后直接切换', async ({ page }) => {
  const connection = { id: 'nav-connection', name: '合成连接', endpoint: 'https://example.org/v1', protocol: 'openai_compatible', profiles: [] }
  await page.route('**/api/v1/connections', (route) =>
    route.fulfill({ json: { items: [connection], next_cursor: null } }),
  )
  await page.goto('/models')
  const model = page.getByLabel('模型名称')
  await model.fill('local')
  page.once('dialog', (dialog) => dialog.dismiss())
  await button(page, '添加连接').click()
  await expect(model).toHaveValue('local')
  await model.clear()
  await button(page, '修改地址或密钥').click()
  const endpoint = page.getByLabel('新服务地址')
  await endpoint.fill('https://example.org/v2')
  page.once('dialog', (dialog) => dialog.dismiss())
  await button(page, '工作流').click()
  await expect(endpoint).toHaveValue('https://example.org/v2')
  await endpoint.fill(connection.endpoint)
  await button(page, '工作流').click()
  await expect(page).toHaveURL('/models?tab=workflows')
})

const summaryUrl = '**/api/v1/me/running-tasks*'
async function signBackIn(page: Page, id = 'nav-reader') {
  await page.route('**/api/v1/auth/login', (r) =>
    r.fulfill({ json: { id, csrf_token: 'fixture' } }), { times: 1 })
  await page.route('**/api/v1/me', (r) =>
    r.fulfill({ json: { id, display_name: '作者', preferences: {} } }), { times: 1 })
  await page.getByLabel('用户名或邮箱').fill(id)
  await page.getByLabel('密码', { exact: true }).fill(crypto.randomUUID())
  await button(page, '登录').click()
  await expect(button(page, '账号菜单')).toBeVisible()
}

test('任务悬浮窗锁定后，登录和资料归属不一致时不恢复草稿', async ({ page }) => {
  await page.route(summaryUrl, (r) => r.fulfill({ status: 401, json: { code: 'session_expired' } }))
  await page.goto('/models?tab=skills')
  const text = page.getByLabel('技能正文')
  await text.fill('原作者的技能')
  await button(page, '任务').click()
  await page.route('**/api/v1/auth/login', (r) =>
    r.fulfill({ json: { id: 'other', csrf_token: 'fixture' } }), { times: 1 })
  await page.getByLabel('用户名或邮箱').fill('other')
  await page.getByLabel('密码', { exact: true }).fill(crypto.randomUUID())
  await button(page, '登录').click()
  await expect(page.getByRole('alert')).toContainText('账号已切换')
  await expect(text).toHaveCount(0)
  await signBackIn(page)
  await expect(text).toHaveValue('原作者的技能')
})

for (const type of ['login', 'logout']) {
  test('任务悬浮窗收到跨标签 ' + type + ' 时锁定，有其他标签未同步正文也停止读取', async ({ page, context }) => {
    await page.clock.install()
    const other = await context.newPage()
    await other.route('**/other', (r) => r.fulfill({ contentType: 'text/html', body: '<p>正文编辑页</p>' }))
    await other.goto('/other')
    await other.evaluate(() => localStorage.setItem('lullomi.pending.nav-reader.draft', String(Date.now())))
    let reads = 0
    await page.route(summaryUrl, (r) => {
      reads++
      return r.fulfill({ json: { items: [{ id: 'one', kind: 'study', source_title: '甲的拆书' }] } })
    })
    await page.goto('/library')
    await button(page, '任务').click()
    await expect(page.getByText('甲的拆书')).toBeVisible()
    const slow = await holdResponse(page, summaryUrl, {
      json: { items: [{ id: 'two', kind: 'study', source_title: '迟到的标题' }] },
    })
    await page.clock.fastForward(5100)
    await slow.requested
    const cancelled = page.waitForEvent('requestfailed', (r) => r.url().includes('/me/running-tasks'))
    await other.evaluate((type) => {
      const channel = new BroadcastChannel('lullomi-session')
      channel.postMessage({ type })
      channel.close()
    }, type)
    await expect(button(page, '登录')).toBeVisible()
    await expect(page.getByText('甲的拆书')).toHaveCount(0)
    await cancelled
    await slow.finish()
    await page.clock.fastForward(11000)
    expect(reads).toBe(1)
    await expect(page.getByText('迟到的标题')).toHaveCount(0)
    expect(await other.evaluate(() => !!localStorage.getItem('lullomi.pending.nav-reader.draft'))).toBe(true)
  })
}

test('任务悬浮窗在广播到达前按页面作者核对 Cookie 会话', async ({ page }) => {
  await page.route(summaryUrl, (r) => r.fulfill({ status: 409, json: { code: 'session_changed' } }))
  await page.goto('/library')
  const requested = page.waitForRequest(summaryUrl)
  await button(page, '任务').click()
  expect(new URL((await requested).url()).searchParams.get('expected_author_id')).toBe('nav-reader')
  await expect(button(page, '登录')).toBeVisible()
})

for (const first of [true, false]) {
  test('任务悬浮窗' + (first ? '首次读取' : '定时刷新') + ' 401 锁定后只恢复原作者的技能草稿', async ({ page }) => {
    await page.clock.install()
    let count = 0
    await page.route(summaryUrl, (r) => {
      count++
      if (!first && count === 1) return r.fulfill({ json: { items: [] } })
      return r.fulfill({ status: 401, json: { code: 'session_expired' } })
    })
    await page.goto('/models?tab=skills')
    const title = page.getByLabel('显示名称')
    const text = page.getByLabel('技能正文')
    await title.fill('灯塔')
    await text.fill('甲的未保存内容')
    await button(page, '任务').click()
    if (!first) {
      await expect(page.getByText('暂无正在执行的任务')).toBeVisible()
      await page.clock.fastForward(5100)
    }
    await expect(page.getByText(/会话已锁定/)).toBeVisible()
    await expect(text).toHaveCount(0)
    await page.clock.fastForward(11000)
    expect(count).toBe(first ? 1 : 2)
    expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain('甲的未保存内容')
    if (!first) {
      await signBackIn(page, 'other')
      await expect(text).toHaveValue('')
      await expect(title).toHaveValue('')
      await text.fill('乙的未保存内容')
      await button(page, '任务').click()
      await expect(page.getByText(/会话已锁定/)).toBeVisible()
    }
    await signBackIn(page)
    await expect(text).toHaveValue('甲的未保存内容')
    await expect(title).toHaveValue('灯塔')
    page.once('dialog', (dialog) => dialog.dismiss())
    await button(page, '文风管理').click()
    await expect(text).toHaveValue('甲的未保存内容')
    await text.clear()
    await title.clear()
    await button(page, '文风管理').click()
    await button(page, '技能中心').click()
    await expect(text).toHaveValue('')
  })
}

for (const [path, field, open] of [
  ['/models?tab=styles', '写作方法', '手动添加文风'],
  ['/models?tab=workflows', '流程名称', '新建工作流'],
  ['/models?tab=agents', '角色提示词'],
  ['/models', '显示名称'],
  ['/new', '书名'],
  ['/new', '本轮问题', 'AI 对话'],
]) {
  test('任务悬浮窗 401 后恢复未保存的' + field, async ({ page }) => {
    await page.route(summaryUrl, (r) => r.fulfill({ status: 401, json: { code: 'session_expired' } }))
    await page.goto(path)
    if (open) await page.getByText(open, { exact: true }).first().click()
    const input = page.getByLabel(field, { exact: true })
    await input.fill('岛上的灯塔')
    if (path === '/models') await page.getByLabel('个人密钥').fill(crypto.randomUUID())
    await button(page, '任务').click()
    await expect(button(page, '登录')).toBeVisible()
    await signBackIn(page)
    await expect(input).toBeVisible()
    await expect(input).toHaveValue('岛上的灯塔')
    if (path === '/models') await expect(page.getByLabel('个人密钥')).toHaveValue('')
  })
}

for (const reason of ['窗口失焦', '文档隐藏']) {
  test('任务悬浮窗在' + reason + '后停止轮询，返回前台保持收起', async ({ page }) => {
    await page.clock.install()
    let reads = 0
    await page.route(summaryUrl, (r) => {
      reads++
      return r.fulfill({ json: { items: [] } })
    })
    await page.goto('/library')
    await button(page, '任务').click()
    await expect(page.getByText('暂无正在执行的任务')).toBeVisible()
    await page.evaluate((reason) => {
      if (reason === '窗口失焦') {
        window.dispatchEvent(new Event('blur'))
        window.dispatchEvent(new Event('focus'))
      } else {
        Object.defineProperty(document, 'hidden', { configurable: true, value: true })
        document.dispatchEvent(new Event('visibilitychange'))
        Reflect.deleteProperty(document, 'hidden')
        document.dispatchEvent(new Event('visibilitychange'))
      }
    }, reason)
    await expect(button(page, '任务')).toHaveAttribute('aria-expanded', 'false')
    await page.clock.fastForward(11000)
    expect(reads).toBe(1)
    await button(page, '任务').click()
    await expect(page.getByText('暂无正在执行的任务')).toBeVisible()
    expect(reads).toBe(2)
  })
}

test('任务悬浮窗保留通知和作品选择，只有更多进入列表', async ({ page }) => {
  await page.goto('/tasks?notice=1&book=nav-book')
  const current = page.locator('.top .right [aria-current]')
  await expect(current).toHaveCount(1)
  await expect(current).toHaveAttribute('aria-label', '通知')
  const trigger = button(page, '任务')
  await trigger.click()
  const panel = page.getByRole('region', { name: '正在执行的任务' })
  await expect(panel).toContainText('暂无正在执行的任务')
  await expect(page).toHaveURL('/tasks?notice=1&book=nav-book')
  await expect(current).toHaveAttribute('aria-label', '通知')
  await panel.getByRole('link', { name: '更多' }).click()
  await expect(panel).toBeHidden()
  await expect(page).toHaveURL('/tasks?book=nav-book')
  await expect(current).toHaveAttribute('aria-label', '任务')
  await expect(page.locator('.tabs [aria-current]')).toHaveText('作品任务')
  await trigger.click()
  await panel.getByRole('link', { name: '更多' }).click()
  await expect(panel).toBeHidden()
})

test('任务悬浮窗不打断输入，展开时刷新，收起后停止读取', async ({ page }) => {
  await page.clock.install()
  let reads = 0
  const items = [
    { id: 'one', kind: 'write', source_title: '渡口', chapter_title: '夜航' },
    { id: 'two', kind: 'study', source_title: '海岸'.repeat(50), chapter_title: null },
  ]
  await page.route(summaryUrl, (route) => {
    reads++
    return route.fulfill({ json: { items: reads === 1 ? items : [] } })
  })
  await page.goto('/library')
  const input = page.getByLabel('搜索手记与资料')
  await input.fill('灯塔')
  const trigger = button(page, '任务')
  const panel = page.getByRole('region', { name: '正在执行的任务' })
  expect(reads).toBe(0)
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await expect(panel.getByRole('listitem')).toHaveCount(2)
  await expect(panel).toContainText('单章写作')
  await expect(panel).toContainText('渡口')
  await expect(panel).toContainText('夜航')
  await expect(panel).toContainText('拆书')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page).toHaveURL('/library')
  for (const width of [1440, 821, 390, 320]) {
    await page.setViewportSize({ width, height: 570 })
    await expect(panel).toBeInViewport({ ratio: 1 })
    await expect(panel.getByRole('link', { name: '更多' })).toBeInViewport({ ratio: 1 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
  }
  await page.clock.fastForward(5100)
  await expect(panel).toContainText('暂无正在执行的任务')
  await panel.getByRole('link', { name: '更多' }).press('Escape')
  await expect(trigger).toBeFocused()
  await expect(panel).toBeHidden()
  await page.clock.fastForward(11000)
  expect(reads).toBe(2)
  await trigger.click()
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await trigger.click()
  await input.click()
  await expect(panel).toBeHidden()
  await expect(input).toHaveValue('灯塔')
})

test('任务悬浮窗区分加载失败和空结果，重试后可用更多', async ({ page }) => {
  const url = summaryUrl
  await page.goto('/library')
  const first = await holdResponse(page, url, { status: 503, json: {} })
  await button(page, '任务').click()
  const panel = page.getByRole('region', { name: '正在执行的任务' })
  await expect(panel).toContainText('正在加载')
  await first.finish()
  await expect(panel.getByRole('alert')).toBeVisible()
  await expect(panel).not.toContainText('暂无')
  await panel.getByRole('button', { name: '重试' }).click()
  await expect(panel).toContainText('暂无正在执行的任务')
  await panel.getByRole('link', { name: '更多' }).click()
  await expect(page).toHaveURL('/tasks')
})

test('收起任务悬浮窗后丢弃旧响应，切换顶栏工具时只保留一个面板', async ({ page }) => {
  await page.goto('/library')
  const old = await holdResponse(page, summaryUrl, {
    json: { items: [{ id: 'old', kind: 'study', source_title: '旧记录', chapter_title: null }] },
  })
  const trigger = button(page, '任务')
  const panel = page.getByRole('region', { name: '正在执行的任务' })
  await trigger.click()
  await old.requested
  await button(page, '账号菜单').click()
  await expect(panel).toBeHidden()
  await trigger.click()
  await expect(page.getByLabel('导航布局')).toBeHidden()
  await expect(panel).toContainText('暂无正在执行的任务')
  await old.finish()
  await expect(panel).toContainText('暂无正在执行的任务')
  await button(page, '搜索').focus()
  await expect(panel).toBeHidden()
})

test('个人设置按账号记忆模式，共享设备只读本次会话选择', async ({ page }) => {
  await page.goto('/preferences')
  await page.getByLabel('导航布局').selectOption({ label: '顶部 + 左侧栏' })
  await expect(page.locator('.top nav')).toBeVisible()
  await page.route('**/api/v1/me', (r) =>
    r.fulfill({ json: { id: 'other', display_name: '乙', preferences: {} } }),
  )
  await page.reload()
  await expect(page.getByLabel('导航布局')).toHaveValue('side')
  await page.unroute('**/api/v1/me')
  await page.evaluate(() => localStorage.setItem('shared', '1'))
  await page.reload()
  await expect(page.getByLabel('导航布局')).toHaveValue('side')
  await page.evaluate(() => localStorage.setItem('shared', '0'))
  await page.reload()
  await expect(page.getByLabel('导航布局')).toHaveValue('mixed')
})

test('账号信息迟于路由返回时也能挂载当前栏目', async ({ page }) => {
  const account = await holdResponse(page, '**/api/v1/me')
  await page.goto('/models?tab=agents')
  await page.waitForFunction(() => history.state?.current === '/models?tab=agents')
  await account.finish()
  await expect(button(page, '智能体')).toHaveClass(/chosen/)
  await expect(page.getByRole('form', { name: '角色配置' })).toBeVisible()
})

test('窄屏直接打开工作流时主导航和当前栏目都在视口内', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await page.goto('/models?tab=workflows')
  const primary = page.getByRole('navigation', { name: '主导航' })
  await expect(primary.getByText('AI 工具')).toBeInViewport({ ratio: 1 })
  await expect(button(page, '工作流')).toBeInViewport({ ratio: 1 })
  await page.setViewportSize({ width: 1280, height: 800 })
  await button(page, '文风管理').click()
  await page.setViewportSize({ width: 390, height: 700 })
  await expect(button(page, '文风管理')).toBeInViewport({ ratio: 1 })
})

for (const width of [320, 390]) {
  for (const layout of ['全左侧栏', '顶部 + 左侧栏']) {
    test('窄屏跨页后退显示当前 AI 栏目 · ' + layout + ' · ' + width, async ({ page }) => {
      await page.setViewportSize({ width, height: 700 })
      await page.goto('/models?tab=styles')
      await button(page, '账号菜单').click()
      if (layout === '全左侧栏') {
        await page.getByRole('link', { name: '写作偏好' }).click()
        await expect(page).toHaveURL('/preferences')
      } else {
        await page.getByLabel('导航布局').selectOption({ label: layout })
        await page.getByRole('link', { name: '创作资源' }).click()
        await expect(page).toHaveURL('/library')
      }
      await page.goBack()
      await expect(button(page, '文风管理')).toBeInViewport({ ratio: 1 })
      await button(page, '工作流').click()
      await page.getByRole('link', { name: '创作资源' }).click()
      await expect(page).toHaveURL('/library')
      await page.goBack()
      await expect(button(page, '工作流')).toBeInViewport({ ratio: 1 })
    })
  }
}

const turnUrl = '**/api/v1/me/book-discussions/turn'

async function planningFixture(page: Page) {
  const connections = ['a', 'b'].map((id) => ({
    id, name: '连接' + id, endpoint: 'https://example.org/' + id, protocol: 'openai_compatible',
    endpoint_version: 2, authorized_version: 2, lock_version: 3,
    profiles: [{ id: 'model-' + id, model_name: '模型' + id, lock_version: 4, settings: { alias: '' } }],
  }))
  const row = {
    id: 'turn', status: 'completed', last_seq: 3, generation: 1, question: '起点',
    model_profile_id: 'model-a', lookup: true, tools: [], usage: [], interrupted: [], questions: [],
    turns: [{ id: 'turn', question: '起点', reply: '归航', directions: [] }],
    draft: { 书名: '渡口', 题材: '悬疑' }, locked: [] as string[], partial: '',
  }
  await page.route('**/api/v1/connections', (r) => r.fulfill({ json: { items: connections } }))
  await page.route('**/api/v1/projects/nav-book', (r) => r.fulfill({ json: {
    id: 'nav-book', main_branch_id: 'home', title: '渡口', language: 'zh-Hans', external_allowed: true,
  } }))
  await page.route(turnUrl, (r) => r.fulfill({ json: row }))
  await page.route('**/api/v1/me/book-discussions/context/preview', (r) =>
    r.fulfill({ json: { context_hash: 'fixture', turns: [], draft: {}, summary: '' } }))
  await page.route(summaryUrl, (r) => r.fulfill({ status: 401, json: { code: 'session_expired' } }))
  return { connections, row }
}

async function lockAndReturn(page: Page) {
  if (await page.getByRole('dialog').isVisible()) {
    // 打开的模态框会阻挡顶栏，模拟同一会话失效事件。
    await page.evaluate(() => window.dispatchEvent(new Event('expired')))
  } else await button(page, '任务').click()
  await expect(button(page, '登录')).toBeVisible()
  await signBackIn(page)
}

const currentChat = '/new?mode=dialogue&discussion=turn'
const bookChat = '/new?mode=dialogue&book=nav-book'

const plansUrl = '**/api/v1/projects/nav-book/branches/home/outline-proposals'

async function wizardFixture(page: Page) {
  await planningFixture(page)
  const book = {
    id: 'nav-book', main_branch_id: 'home', title: '渡口', language: 'zh-Hans',
    genre: '悬疑', synopsis: '旧船', external_allowed: true,
  }
  const guide = {
    step: 0, fields: { 一句话灵感: '渡口的灯', 目标读者: '读者甲', 核心卖点与方向: '寻人' },
    locked: [] as string[],
  }
  const item = {
    id: 'nav-guide', lock_version: 1, mode: 'wizard', status: 'pending',
    proposal: { title: '渡口 · 引导策划', guide },
  }
  await page.route('**/api/v1/projects/nav-book', (r) => r.fulfill({ json: book }))
  await page.route(plansUrl + '?*', (r) =>
    r.fulfill({ json: { items: [item], next_cursor: null } }))
  await page.route(plansUrl, (r) => r.fulfill({ json: item }))
  return { book, guide }
}

test('锁定恢复 · 只改对话设置时显示最新作品资料，保存时沿用最新引导内容', async ({ page }) => {
  const { book, guide } = await wizardFixture(page)
  await page.goto(bookChat)
  const model = page.getByLabel('策划模型')
  await model.selectOption('model-b')
  await button(page, '任务').click()
  await expect(button(page, '登录')).toBeVisible()
  Object.assign(book, { title: '海风', genre: '奇幻', language: 'en', synopsis: '新船' })
  guide.step = 1
  guide.fields.一句话灵感 = '海风中的灯'
  guide.locked = ['一句话灵感']
  await signBackIn(page)
  await expect(model).toHaveValue('model-b')
  await button(page, '自由创作').click()
  await expect(page.getByLabel('书名', { exact: true })).toHaveValue('海风')
  await expect(page.getByLabel('题材', { exact: true })).toHaveValue('奇幻')
  await expect(page.getByLabel('创作语言')).toHaveValue('en')
  await expect(page.getByLabel('作品简介')).toHaveValue('新船')
  await button(page, '引导策划').click()
  await expect(page.getByText('已保存', { exact: true })).toBeVisible()
  await expect(page.getByText('海风中的灯', { exact: true })).toBeVisible()
  await page.getByLabel('目标读者', { exact: true }).fill('读者乙')
  const request = page.waitForRequest(plansUrl)
  await button(page, '保存并退出').click()
  expect((await request).postDataJSON()).toEqual({
    mode: 'wizard', title: '海风 · 引导策划',
    guide: { ...guide, fields: { ...guide.fields, 目标读者: '读者乙' } },
  })
})

test('锁定恢复 · 引导合并本页删除、字段、锁定和步骤，保留远端其他修改', async ({ page }) => {
  const { guide } = await wizardFixture(page)
  await page.goto('/new?book=nav-book')
  await page.getByLabel('一句话灵感', { exact: true }).fill('桥下的灯')
  await button(page, '锁定一句话灵感').click()
  await button(page, '下一步').click()
  const direction = page.getByLabel('核心卖点与方向', { exact: true })
  await direction.clear()
  guide.fields.目标读者 = '读者乙'
  guide.locked = ['目标读者']
  Object.assign(guide.fields, { 主角与目标: '水手' })
  await lockAndReturn(page)
  await expect(direction).toHaveValue('')
  await expect(page.getByText('尚未保存', { exact: true })).toBeVisible()
  const reader = page.getByLabel('目标读者', { exact: true })
  await expect(reader).toHaveValue('读者乙')
  await expect(reader).not.toBeEditable()
  const request = page.waitForRequest(plansUrl)
  await button(page, '保存并退出').click()
  const saved = (await request).postDataJSON().guide
  expect(saved.step).toBe(1)
  expect(saved.fields).toEqual({ 一句话灵感: '桥下的灯', 目标读者: '读者乙', 主角与目标: '水手' })
  expect(saved.locked.sort()).toEqual(['一句话灵感', '目标读者'].sort())
})

for (const local of [false, true]) {
  test('锁定恢复 · 引导只锁定而服务器删除文字时选择' + (local ? '本页' : '服务器') + '版本', async ({ page }) => {
    const { guide } = await wizardFixture(page)
    await page.goto('/new?book=nav-book')
    const field = page.getByLabel('一句话灵感', { exact: true })
    await button(page, '锁定一句话灵感').click()
    await button(page, '任务').click()
    await expect(button(page, '登录')).toBeVisible()
    Reflect.deleteProperty(guide.fields, '一句话灵感')
    guide.fields.目标读者 = '读者乙'
    const prompts: string[] = []
    page.once('dialog', async (dialog) => {
      prompts.push(dialog.message())
      if (local) await dialog.accept()
      else await dialog.dismiss()
    })
    await signBackIn(page)
    await expect(field).toHaveValue(local ? '渡口的灯' : '')
    expect(prompts).toEqual([expect.stringContaining('一句话灵感')])
    await expect(field).toBeEditable({ editable: !local })
    await expect(page.getByText(local ? '尚未保存' : '已保存', { exact: true })).toBeVisible()
    const writes: unknown[] = []
    await page.route(plansUrl, (route) => {
      writes.push(route.request().postDataJSON().guide)
      return route.fallback()
    })
    await button(page, '保存并退出').click()
    await expect(page).toHaveURL('/')
    expect(writes).toEqual(local ? [{
      step: 0, fields: { ...guide.fields, 一句话灵感: '渡口的灯' }, locked: ['一句话灵感'],
    }] : [])
  })

  test('锁定恢复 · 引导同字段冲突时选择' + (local ? '本页' : '服务器') + '版本', async ({ page }) => {
    const { guide } = await wizardFixture(page)
    await page.goto('/new?book=nav-book')
    const field = page.getByLabel('一句话灵感', { exact: true })
    await field.fill('桥下的灯')
    guide.fields.一句话灵感 = '船上的灯'
    const prompts: string[] = []
    page.once('dialog', async (dialog) => {
      prompts.push(dialog.message())
      if (local) await dialog.accept()
      else await dialog.dismiss()
    })
    await lockAndReturn(page)
    await expect(field).toHaveValue(local ? '桥下的灯' : '船上的灯')
    expect(prompts).toEqual([expect.stringContaining('一句话灵感')])
    await expect(page.getByText(local ? '尚未保存' : '已保存', { exact: true })).toBeVisible()
    await field.fill('船上的灯')
    await expect(page.getByText('已保存', { exact: true })).toBeVisible()
  })
}

test('锁定恢复 · 下一轮保留选定模型、关闭检索和压缩选项', async ({ page }) => {
  await planningFixture(page)
  await page.goto(currentChat)
  await setNextTurn(page)
  await page.getByLabel('本轮问题').fill('谁在等船？')
  const loading = await holdResponse(page, '**/api/v1/connections')
  await lockAndReturn(page)
  await loading.finish()
  await expect(page.getByLabel('本轮问题')).toHaveValue('谁在等船？')
  await expect(button(page, '模型与上下文')).toContainText('模型b')
  await expect(button(page, '发送')).toBeEnabled()
  await verifyNextTurn(page, '谁在等船？')
})

for (const change of ['模型换版', '地址换版', '撤权', '删除']) {
  test('锁定恢复 · ' + change + '后必须重新选择模型', async ({ page }) => {
    const { connections } = await planningFixture(page)
    await page.goto(bookChat)
    const model = page.getByLabel('策划模型')
    await model.selectOption('model-b')
    await page.getByLabel('本轮问题').fill('谁来掌舵？')
    if (change === '模型换版') connections[1].profiles[0].lock_version++
    if (change === '地址换版') connections[1].authorized_version = ++connections[1].endpoint_version
    if (change === '撤权') connections[1].authorized_version = 0
    if (change === '删除') connections.pop()
    await lockAndReturn(page)
    await expect(page.getByLabel('本轮问题')).toHaveValue('谁来掌舵？')
    await expect(page.getByText(/请重新选择策划模型/).first()).toBeVisible()
    await expect(button(page, '发送')).toBeDisabled()
    await button(page, '刷新模型').click()
    await expect(model).toHaveValue('')
    await model.selectOption('model-a')
    await expect(button(page, '发送')).toBeEnabled()
  })
}

for (const [action, url, path, field, submit] of [
  ['建书', '/new', 'projects', '书名', '保存并退出'],
  ['引导', '/new?book=nav-book', 'projects/nav-book/branches/home/outline-proposals', '一句话灵感', '保存并退出'],
  ['新书讨论', '/new?mode=dialogue', 'me/book-discussions', '本轮问题', '发送'],
  ['已有作品讨论', bookChat, 'projects/nav-book/branches/home/outline-proposals', '本轮问题', '发送'],
  ['核对建书', currentChat, 'me/book-discussions/turn/confirm', '书名', '确认创建作品'],
]) {
  test('锁定恢复 · ' + action + '丢回执后只在手动重试相同内容时复用键', async ({ page }) => {
    await planningFixture(page)
    const attempts: { key?: string; body: string | null }[] = []
    await page.route('**/api/v1/' + path, (r) => {
      if (r.request().method() !== 'POST') return r.fallback()
      attempts.push({ key: r.request().headers()['idempotency-key'], body: r.request().postData() })
      return r.fulfill({ status: 503, json: { message: '模拟回执丢失' } })
    })
    await page.goto(url)
    if (action === '核对建书') await button(page, '核对作品信息').click()
    const input = page.getByLabel(field, { exact: true })
    await input.fill('归航')
    if (field === '本轮问题' && url === bookChat) await page.getByLabel('策划模型').selectOption('model-b')
    async function attempt(n: number) {
      await button(page, submit).click()
      await expect(page.getByText('模拟回执丢失')).toBeVisible()
      expect(attempts).toHaveLength(n)
    }
    await attempt(1)
    await lockAndReturn(page)
    if (action === '核对建书') await button(page, '核对作品信息').click()
    await expect(input).toHaveValue('归航')
    expect(attempts).toHaveLength(1)
    await attempt(2)
    expect(Boolean(attempts[0].key)).toBe(true)
    expect(attempts[0].body === attempts[1].body).toBe(true)
    expect(attempts[0].key === attempts[1].key).toBe(true)
    await input.fill('另一个港口')
    await attempt(3)
    expect(attempts[0].key === attempts[2].key).toBe(false)
  })
}

test('锁定恢复 · 正在运行时只输入追问，保留服务器刚生成的草案和锁定项', async ({ page }) => {
  const { row } = await planningFixture(page)
  row.status = 'running'
  await page.goto(currentChat)
  await expect(button(page, '停止生成')).toBeVisible()
  await page.getByLabel('本轮问题').fill('下一轮')
  await button(page, '任务').click()
  await expect(button(page, '登录')).toBeVisible()
  row.status = 'completed'
  row.draft.书名 = '海风'
  row.locked = ['书名']
  await signBackIn(page)
  await expect(page.getByLabel('本轮问题')).toHaveValue('下一轮')
  await button(page, '策划草案').click()
  await expect(page.getByLabel('书名', { exact: true })).toHaveValue('海风')
  await expect(button(page, '解锁书名')).toBeVisible()
})

test('锁定恢复 · 草案按字段合并，同一字段冲突时作者可保留新版', async ({ page }) => {
  const { row } = await planningFixture(page)
  await page.goto(currentChat)
  await button(page, '策划草案').click()
  await page.getByLabel('书名', { exact: true }).fill('本地书名')
  await page.getByLabel('题材', { exact: true }).fill('奇幻')
  await button(page, '锁定题材').click()
  await button(page, '关闭').click()
  row.draft.书名 = '新书名'
  let prompted = false
  page.once('dialog', (dialog) => {
    prompted = dialog.message().includes('书名')
    return dialog.dismiss()
  })
  await lockAndReturn(page)
  await button(page, '策划草案').click()
  expect(prompted).toBe(true)
  await expect(page.getByLabel('书名', { exact: true })).toHaveValue('新书名')
  await expect(page.getByLabel('题材', { exact: true })).toHaveValue('奇幻')
  await expect(button(page, '解锁题材')).toBeVisible()
})

for (const state of ['未变化', '模型换版', '连接换版', '撤权']) {
  test('锁定恢复 · 已有模型配置弹窗' + state, async ({ page }) => {
    const { connections } = await planningFixture(page)
    await page.goto('/models')
    await page.getByRole('button', { name: /连接b/ }).click()
    await button(page, '模型配置').click()
    const dialog = page.getByRole('dialog', { name: /模型b/ })
    const alias = dialog.getByLabel('别名', { exact: true })
    await alias.fill('夜航')
    if (state === '连接换版') connections[1].lock_version++
    if (state === '模型换版') connections[1].profiles[0].lock_version++
    if (state === '撤权') connections[1].authorized_version = 0
    await lockAndReturn(page)
    await expect(page.getByRole('heading', { name: '连接b' })).toBeVisible()
    if (state === '未变化') {
      await expect(alias).toHaveValue('夜航')
      page.once('dialog', (d) => d.dismiss())
      await button(page, '取消').click()
      await expect(alias).toHaveValue('夜航')
    } else {
      await expect(dialog).toHaveCount(0)
      await expect(page.getByText(/未恢复.*模型配置/)).toBeVisible()
    }
  })
}

test('锁定恢复 · 重新登录时详情暂不可读，手动刷新后恢复原轮输入和模型', async ({ page }) => {
  await planningFixture(page)
  await page.goto(currentChat)
  await button(page, '模型与上下文').click()
  await page.getByLabel('策划模型').selectOption('model-b')
  await button(page, '关闭').click()
  await page.getByLabel('本轮问题').fill('哪艘船先来？')
  await page.route(turnUrl, (r) =>
    r.fulfill({ status: 503, json: { message: '读取暂时失败' } }), { times: 1 })
  await lockAndReturn(page)
  await expect(page.getByText('读取暂时失败')).toBeVisible()
  const input = page.getByLabel('本轮问题')
  await expect(input).toHaveValue('哪艘船先来？')
  await input.fill('哪艘船最后到？')
  await button(page, '刷新进度').click()
  await expect(button(page, '核对作品信息')).toBeVisible()
  await expect(input).toHaveValue('哪艘船最后到？')
  await expect(button(page, '模型与上下文')).toContainText('模型b')
})

test('锁定恢复 · 逆序锁定多个字段后手动重试仍是同一个请求', async ({ page }) => {
  await planningFixture(page)
  const keys: string[] = []
  await page.route('**/api/v1/me/book-discussions', (r) => {
    keys.push(r.request().headers()['idempotency-key'])
    return r.fulfill({ status: 503, json: { message: '模拟回执丢失' } })
  })
  await page.goto(currentChat)
  await page.getByLabel('本轮问题').fill('海岛')
  await button(page, '策划草案').click()
  await button(page, '锁定题材').click()
  await button(page, '锁定书名').click()
  await button(page, '关闭').click()
  await button(page, '发送').click()
  await expect(page.getByText('模拟回执丢失')).toBeVisible()
  await lockAndReturn(page)
  await button(page, '发送').click()
  await expect(page.getByText('模拟回执丢失')).toBeVisible()
  expect(keys).toHaveLength(2)
  expect(!!keys[0] && keys[0] === keys[1]).toBe(true)
})

test('锁定恢复 · 相同书名的未确认请求按作者隔离', async ({ page }) => {
  await planningFixture(page)
  const keys: string[] = []
  await page.route('**/api/v1/projects', (r) => {
    if (r.request().method() !== 'POST') return r.fallback()
    keys.push(r.request().headers()['idempotency-key'])
    return r.fulfill({ status: 503, json: { message: '模拟回执丢失' } })
  })
  await page.goto('/new')
  const title = page.getByLabel('书名', { exact: true })
  async function submit() {
    await button(page, '保存并退出').click()
    await expect(page.getByText('模拟回执丢失')).toBeVisible()
    await button(page, '任务').click()
    await expect(button(page, '登录')).toBeVisible()
  }
  await title.fill('月色')
  await submit()
  await signBackIn(page, 'other')
  await expect(title).toHaveValue('')
  await title.fill('月色')
  await submit()
  await signBackIn(page)
  await expect(title).toHaveValue('月色')
  await submit()
  expect(keys).toHaveLength(3)
  expect(!!keys[0] && keys[0] !== keys[1] && keys[0] === keys[2]).toBe(true)
})

test('锁定恢复 · 已有作品的参考换版后须重新确认引用', async ({ page }) => {
  await planningFixture(page)
  const item = {
    id: 'nav-plan', lock_version: 1, mode: 'free', status: 'pending',
    proposal: { title: '渡口', body: '旧参考' },
  }
  await page.route('**/api/v1/projects/nav-book/branches/home/outline-proposals?*', (r) =>
    r.fulfill({ json: { items: [item], next_cursor: null } }))
  await page.goto(bookChat)
  const ref = page.getByLabel('本轮参考')
  await ref.selectOption('nav-plan')
  await page.getByLabel('本轮问题').fill('谁是收信人？')
  item.lock_version++
  item.proposal.body = '新参考'
  await lockAndReturn(page)
  await expect(page.getByLabel('本轮问题')).toHaveValue('谁是收信人？')
  await expect(page.getByText(/原参考已变化/)).toBeVisible()
  await expect(button(page, '发送')).toBeDisabled()
  await ref.selectOption('nav-plan')
  await expect(button(page, '发送')).toBeEnabled()
})

async function planningSessions(page: Page, second = false) {
  const fixture = await planningFixture(page)
  const item = { id: 'turn', title: '渡口对话', status: 'completed', question: '起点' }
  const items = [item]
  if (second) {
    items.push({ ...item, id: 'boat', title: '船票对话' })
    await page.route('**/api/v1/me/book-discussions/boat', (r) =>
      r.fulfill({ json: { ...fixture.row, id: 'boat' } }))
  }
  await page.route('**/api/v1/me/book-discussions?*', (r) =>
    r.fulfill({ json: { items, next_cursor: null } }))
  await page.goto(currentChat)
  await expect(button(page, '核对作品信息')).toBeVisible()
  return fixture
}

async function setNextTurn(page: Page) {
  await button(page, '模型与上下文').click()
  await page.getByLabel('策划模型').selectOption('model-b')
  await page.getByLabel('允许检索本段问答和草案').uncheck()
  await button(page, '压缩上下文').click()
  await button(page, '关闭').click()
}

async function verifyNextTurn(page: Page, question: string) {
  await page.route('**/api/v1/me/book-discussions', (r) => r.fulfill({ status: 503, json: {} }))
  const request = page.waitForRequest('**/api/v1/me/book-discussions')
  await button(page, '发送').click()
  const submission = await request
  expect(submission.method()).toBe('POST')
  expect(submission.postDataJSON()).toMatchObject({
    question, previous_id: 'turn', model_profile_id: 'model-b',
    endpoint_version: 2, profile_version: 4, tools: false, compact: true,
  })
}

test('策划切换 · 详情 503 后刷新只初始化一次，发送使用本轮设置', async ({ page }) => {
  await planningSessions(page)
  await setNextTurn(page)
  const input = page.getByLabel('本轮问题')
  await input.fill('谁在等船？')
  await button(page, '另开对话').click()
  await expect(input).toHaveValue('')
  await page.route(turnUrl, (r) =>
    r.fulfill({ status: 503, json: { message: '暂时无法读取' } }), { times: 1 })
  await button(page, '渡口对话').click()
  await expect(page.getByText('暂时无法读取')).toBeVisible()
  await expect(input).toHaveValue('谁在等船？')
  await input.fill('谁在桥下等船？')
  await button(page, '刷新进度').click()
  await verifyNextTurn(page, '谁在桥下等船？')
})

test('策划切换 · 详情请求中锁定，重登后保留两段独立输入并忽略迟到响应', async ({ page }) => {
  await planningSessions(page)
  await setNextTurn(page)
  const input = page.getByLabel('本轮问题')
  await input.fill('谁在等船？')
  await button(page, '另开对话').click()
  await input.fill('新对话的开头')
  const pending = await holdResponse(page, turnUrl)
  await button(page, '渡口对话').click()
  await pending.requested
  await lockAndReturn(page)
  await expect(button(page, '核对作品信息')).toBeVisible()
  await pending.finish()
  await expect(input).toHaveValue('谁在等船？')
  await expect(button(page, '模型与上下文')).toContainText('模型b')
  await button(page, '另开对话').click()
  await expect(input).toHaveValue('新对话的开头')
})

test('策划切换 · 已删除目标返回 404 时保留新对话自己的输入', async ({ page }) => {
  await planningSessions(page)
  const input = page.getByLabel('本轮问题')
  await input.fill('旧对话的追问')
  await button(page, '另开对话').click()
  await input.fill('新对话的开头')
  await page.route(turnUrl, (r) => r.fulfill({ status: 404, json: {} }))
  await button(page, '渡口对话').click()
  await expect(page.getByText(/这段对话已删除或无法访问/)).toBeVisible()
  await expect(input).toHaveValue('新对话的开头')
  await expect(page).toHaveURL('/new?mode=dialogue')
  await lockAndReturn(page)
  await expect(input).toHaveValue('新对话的开头')
  await input.clear()
  const prompts: string[] = []
  page.on('dialog', async (dialog) => {
    prompts.push(dialog.message())
    await dialog.accept()
  })
  await page.getByRole('link', { name: '返回书架' }).click()
  await expect(page).toHaveURL('/')
  expect(prompts).toEqual([])
})

test('策划切换 · 404 只清除已删除目标的暂存，其他对话仍可继续编辑', async ({ page }) => {
  await planningSessions(page, true)
  const input = page.getByLabel('本轮问题')
  await input.fill('旧对话的追问')
  await button(page, '船票对话').click()
  await input.fill('谁买了船票？')
  await button(page, '另开对话').click()
  const deleted = button(page, '渡口对话')
  const other = button(page, '船票对话')
  await expect(deleted).toContainText('有草稿')
  await page.route(turnUrl, (r) => r.fulfill({ status: 404, json: {} }))
  await deleted.click()
  await expect(page.getByText(/这段对话已删除或无法访问/)).toBeVisible()
  await expect(deleted).not.toContainText('有草稿')
  await expect(other).toContainText('有草稿')
  await lockAndReturn(page)
  await other.click()
  await expect(input).toHaveValue('谁买了船票？')
})

test('策划切换 · 只调整本轮设置后任务 401，重登不需要预先输入问题', async ({ page }) => {
  await planningSessions(page)
  await setNextTurn(page)
  await lockAndReturn(page)
  await expect(button(page, '核对作品信息')).toBeVisible()
  await expect(button(page, '发送')).toBeDisabled()
  await page.getByLabel('本轮问题').fill('渡口的灯还亮吗？')
  await verifyNextTurn(page, '渡口的灯还亮吗？')
})

test('策划切换 · 已有作品只调整模型与参考，重登保留选项且空问题不可提交', async ({ page }) => {
  await planningFixture(page)
  const item = {
    id: 'nav-plan', lock_version: 1, mode: 'free', status: 'pending',
    proposal: { title: '渡口', body: '船票' },
  }
  await page.route('**/api/v1/projects/nav-book/branches/home/outline-proposals?*', (r) =>
    r.fulfill({ json: { items: [item], next_cursor: null } }))
  await page.goto(bookChat)
  const model = page.getByLabel('策划模型')
  const reference = page.getByLabel('本轮参考')
  await model.selectOption('model-b')
  await reference.selectOption('nav-plan')
  await lockAndReturn(page)
  await expect(model).toHaveValue('model-b')
  await expect(reference).toHaveValue('nav-plan')
  await expect(button(page, '预览')).toBeDisabled()
  await expect(button(page, '发送')).toBeDisabled()
})

test('策划切换 · 详情 ID 不符时不可发送，重新读取再恢复本轮配置', async ({ page }) => {
  const { row } = await planningSessions(page)
  await setNextTurn(page)
  await button(page, '另开对话').click()
  await page.route(turnUrl, (r) => r.fulfill({ json: { ...row, id: 'other-turn' } }), { times: 1 })
  await button(page, '渡口对话').click()
  await expect(page.getByText(/对话与请求不一致/)).toBeVisible()
  await page.getByLabel('本轮问题').fill('岸边是谁？')
  await expect(button(page, '发送')).toBeDisabled()
  await button(page, '刷新进度').click()
  await verifyNextTurn(page, '岸边是谁？')
})

test('策划切换 · 读取失败期间改问题再锁定，模型已换版须重选且保持检索范围', async ({ page }) => {
  const { connections } = await planningSessions(page)
  await setNextTurn(page)
  const input = page.getByLabel('本轮问题')
  await input.fill('南岸')
  await button(page, '另开对话').click()
  await page.route(turnUrl, (r) =>
    r.fulfill({ status: 503, json: { message: '暂时无法读取' } }), { times: 1 })
  await button(page, '渡口对话').click()
  await expect(page.getByText('暂时无法读取')).toBeVisible()
  await input.fill('北岸')
  connections[1].profiles[0].lock_version++
  await lockAndReturn(page)
  await expect(input).toHaveValue('北岸')
  await expect(page.getByText(/请重新选择策划模型/)).toBeVisible()
  await expect(button(page, '发送')).toBeDisabled()
  await button(page, '模型与上下文').click()
  await expect(page.getByLabel('策划模型')).toHaveValue('')
  await expect(page.getByLabel('允许检索本段问答和草案')).not.toBeChecked()
  await expect(button(page, '取消本次压缩')).toBeVisible()
})

test('策划切换 · 从自由创作切换后仅选模型，锁定后回到 AI 对话', async ({ page }) => {
  await planningFixture(page)
  await page.goto('/new')
  await button(page, 'AI 对话').click()
  await button(page, '模型与上下文').click()
  await page.getByLabel('策划模型').selectOption('model-b')
  await button(page, '关闭').click()
  await lockAndReturn(page)
  await expect(button(page, 'AI 对话')).toHaveAttribute('aria-pressed', 'true')
  await expect(button(page, '模型与上下文')).toContainText('模型b')
  await expect(button(page, '发送')).toBeDisabled()
})

for (const option of ['检索', '压缩']) {
  test('策划切换 · 只改' + option + '后重登保留选项', async ({ page }) => {
    await planningSessions(page)
    await button(page, '模型与上下文').click()
    const lookup = page.getByLabel('允许检索本段问答和草案')
    if (option === '检索') await lookup.uncheck()
    else await button(page, '压缩上下文').click()
    await button(page, '关闭').click()
    await lockAndReturn(page)
    await button(page, '模型与上下文').click()
    await expect(lookup).toBeChecked({ checked: option !== '检索' })
    await expect(button(page, option === '压缩' ? '取消本次压缩' : '压缩上下文')).toBeVisible()
  })
}

test('策划切换 · 仅引用已有作品的回答，锁定后恢复引用，不恢复外发勾选', async ({ page }) => {
  await planningFixture(page)
  await page.route('**/api/v1/projects/nav-book', (r) => r.fulfill({ json: {
    id: 'nav-book', main_branch_id: 'home', title: '渡口', language: 'zh-Hans', external_allowed: false,
  } }))
  const item = {
    id: 'nav-answer', lock_version: 1, mode: 'dialogue', status: 'pending',
    proposal: { title: '海潮', body: '退潮时', direction: 1, question: '几点出发？' },
  }
  await page.route('**/api/v1/projects/nav-book/branches/home/outline-proposals?*', (r) =>
    r.fulfill({ json: { items: [item], next_cursor: null } }))
  await page.goto(bookChat)
  await button(page, '引用海潮').click()
  const consent = page.getByLabel('允许本书使用外部模型')
  await consent.check()
  await lockAndReturn(page)
  await expect(page.getByLabel('本轮参考')).toHaveValue('nav-answer')
  await expect(consent).not.toBeChecked()
  await page.getByLabel('本轮问题').fill('哪天退潮？')
  await expect(button(page, '发送')).toBeDisabled()
})

test('拆书显示模型响应和空发现原因，事件流中断后只重读状态', async ({ page }) => {
  await withHistory(page)
  const url = studyUrl + '/runs/nav-run'
  let reads = 0
  const requests: string[] = []
  await page.route(runsUrl, (r) => r.fulfill({json: {
    items: [{ id: 'nav-run', scope: 'all', dimensions: { 文风: '文风' }, selected_count: 1,
      source_version: 1, report_generation: null }], next_cursor: null,
  }}))
  await page.route(url, (r) => {
    const current = ++reads
    const status = current === 1 ? 'running' : 'failed'
    return r.fulfill({json: {
      status, generation: 1, last_seq: 4, allowed_actions: current === 1 ? [] : ['retry_node'],
      queue_reason: current === 1 ? null : 'study_no_findings', received_characters: current === 1 ? 128 : 0,
      chapters: [{ chapter_key: 'a', title: '潮声', ordinal: 3 }],
      items: [{ chapter_key: 'a', part_no: 2, status }],
    }})
  })
  let disconnect!: () => void
  const connected = new Promise<void>((done) => { disconnect = done })
  await page.route(url + '/events', async (r) => {
    await connected
    await r.abort()
  })
  page.on('request', r => { if (r.method() === 'POST' && r.url().includes('/studies/')) requests.push(r.url()) })
  await page.goto('/study/nav-study?run=nav-run')
  await expect(page.getByText(/第 3 章.*第 2 片.*已收到 128 个字符/)).toBeVisible()
  disconnect()
  await expect(page.getByText(/模型未返回可用的拆书发现/)).toBeVisible()
  await expect(button(page, '重试未完成片段')).toBeEnabled()
  expect(requests).toEqual([])
})

for (const { delay, outages = 0, resumed = false } of [
  { delay: '历史列表' },
  { delay: '部分报告' },
  { delay: '恢复到新一代', resumed: true },
  { delay: '读取失败' },
  { delay: '断网后仍暂停', outages: 1 },
  { delay: '连续断网后恢复到新一代', outages: 2, resumed: true },
]) {
  test('拆书暂停轮询保留慢响应 · ' + delay, async ({ page }) => {
    const reportReads = await withHistory(page, true)
    const url = studyUrl + '/runs/nav-run'
    const reportUrl = url + '/report?generation=1'
    const unexpected: string[] = []
    let streams = 0
    page.on('request', (request) => {
      if (!request.url().includes('/nav-study/runs')) return
      if (request.method() === 'POST') unexpected.push(request.url())
      if (request.url().endsWith('/events')) streams++
    })
    let polls = 0
    let historyReads = 0
    let slow!: Awaited<ReturnType<typeof holdResponse>>
    await page.route(url, async (route) => {
      const awaiting = ++polls === 1
      if (!awaiting && polls <= outages + 1) return route.abort('internetdisconnected')
      if (awaiting) {
        page.on('request', (request) => {
          if (request.url().includes('/nav-study/runs?')) historyReads++
        })
        slow = await holdResponse(
          page,
          delay === '历史列表' ? runsUrl : reportUrl,
          delay === '读取失败' ? { status: 503, json: { message: '报告读取失败' } } : undefined,
        )
        if (outages) {
          // 在进度响应前注册。只挂起首次报告，让任何重复请求立即失败。
          let attempts = 0
          await page.route(reportUrl, (reportRoute) => {
            if (++attempts === 1) return reportRoute.fallback()
            unexpected.push(reportRoute.request().url())
            return reportRoute.fulfill({ status: 503, json: { message: '重复读取报告' } })
          })
        }
      }
      const running = resumed && !awaiting
      await route.fulfill({
        json: {
          status: running ? 'running' : 'paused',
          generation: running ? 2 : 1,
          awaiting_response: awaiting,
          allowed_actions: running ? ['pause'] : awaiting ? ['cancel'] : ['resume', 'cancel'],
          chapters: [{ chapter_key: 'a', ordinal: 1, title: '渡口' }],
          items: [
            { chapter_key: 'a', part_no: 1, status: 'completed' },
            { chapter_key: 'a', part_no: 2, status: 'running' },
          ],
        },
      })
    })
    await page.goto('/study/nav-study?run=nav-run')
    await expect(page.getByText(/正在等待已发送的请求结束/)).toBeVisible()
    await slow.requested
    // 等待进度轮询恢复后再放行首次读取。
    await expect(button(page, resumed ? '暂停任务' : '继续拆书')).toBeVisible({ timeout: 10_000 })
    await slow.finish()
    if (resumed) {
      await expect(button(page, '暂停任务')).toBeEnabled()
      await expect(page.getByText(reportSummary)).toHaveCount(0)
    } else {
      if (delay === '读取失败') {
        await expect(page.getByRole('alert')).toContainText('报告读取失败')
        await button(page, '重新读取').click()
      }
      await expect(page.getByRole('heading', { name: '部分报告' })).toBeVisible()
      await expect(page.getByText(reportSummary)).toBeVisible()
      await expect(button(page, '继续拆书')).toBeEnabled()
    }
    await expect(page.getByRole('alert')).toHaveCount(0)
    expect(unexpected).toEqual([])
    expect(streams).toBe(resumed ? 1 : 0)
    expect(historyReads).toBe(delay === '读取失败' ? 2 : 1)
    expect(reportReads()).toBe(1)
  })
}

test('大文件拆书进入后台，刷新后继续解析并显示长目录和已选章节', async ({ page }) => {
  const chapters = Array.from({ length: 1200 }, (_, i) => ({
    id: String(i),
    ordinal: i + 1,
    chapter_key: String(i),
    title: '灯塔第' + (i + 1) + '章',
  }))
  await page.route('**/api/v1/auth/csrf', (r) => r.fulfill({ json: { csrf_token: 'fixture' } }))
  await page.route('**/api/v1/study-imports?encoding=utf-8', (r) =>
    r.fulfill({ status: 202, json: { study_id: 'nav-study', task_id: 'import' } }),
  )
  let done = false
  await page.route(studyUrl + '/import', (r) =>
    r.fulfill({
      json: { status: done ? 'completed' : 'running', stage: 'chapters', done: 400, total: 1200 },
    }),
  )
  await page.route(studyUrl, (r) =>
    r.fulfill({ json: { id: 'nav-study', title: '灯塔', source_available: true, chapters } }),
  )
  await page.goto('/study')
  await page
    .locator('input[type=file]')
    .setInputFiles({
      name: '灯塔.txt',
      mimeType: 'text/plain',
      buffer: Buffer.alloc(4 * 1024 * 1024, 65),
    })
  await expect(page.getByRole('status')).toContainText('400 / 1200')
  await page.reload()
  await expect(page.getByRole('status')).toContainText('正在保存章节')
  done = true
  await expect(page.getByText('核对分章 · 共 1200 章')).toBeVisible()
  await page.getByText('手动选章').click()
  await page.getByRole('checkbox', { name: /灯塔第1章$/ }).check()
  const directory = page.locator('.chapters')
  expect(await directory.locator('label').count()).toBeLessThan(100)
  await directory.evaluate((e) => (e.scrollTop = e.scrollHeight))
  await expect(page.getByLabel('灯塔第1200章')).toBeVisible()
  await directory.evaluate((e) => (e.scrollTop = 0))
  await expect(page.getByRole('checkbox', { name: /灯塔第1章$/ })).toBeChecked()
})

for (const count of [100, 1200]) {
  test(`拆书 ${count} 章目录末尾拆分和合并后仍能看到当前章节`, async ({ page }) => {
    const chapters = Array.from({ length: count }, (_, i) => ({
      title: '渡口第' + (i + 1) + '章',
      start: i * 3,
      end: (i + 1) * 3,
      heading: true,
    }))
    const lines = chapters.flatMap(({ title }) => [title, '船来了。', '船靠岸了。'])
    await page.route(studyUrl + '/manifest?*', (route) => {
      const start = Number(new URL(route.request().url()).searchParams.get('start'))
      return route.fulfill({
        json: { version_id: 'v1', chapters, lines: lines.slice(start, start + 1000) },
      })
    })
    await page.goto('/study/nav-study')
    await button(page, '重新分章').click()
    const directory = page.getByRole('dialog').locator('.window')
    await directory.evaluate((e) => (e.scrollTop = e.scrollHeight))
    await directory.getByTitle(chapters[count - 2].title, { exact: true }).click()
    await page.getByText('船靠岸了。').click()
    await button(page, '在此分章').click()
    const current = directory.locator('.chosen')
    await expect(page.getByLabel('章节名称')).toHaveValue('新章节')
    await expect(current).toContainText('新章节')
    await expect(current).toBeInViewport({ ratio: 0.99 })
    await button(page, '合并下一章').click()
    await expect(button(page, '合并下一章')).toBeDisabled()
    await expect(current).toContainText('新章节')
    await expect(current).toBeInViewport({ ratio: 0.99 })
  })
}

test('拆书千章目录定位中断、按章研读并在窄屏保留筛选，不发起分析', async ({ page }) => {
  await withHistory(page)
  const root = studyUrl + '/runs/nav-run'
  const chapters = Array.from({ length: 1040 }, (_, i) => ({
    chapter_key: 'k' + i,
    ordinal: i + 3,
    title: '潮声' + (i + 3),
  }))
  const items = chapters.flatMap(({ chapter_key }, i) =>
    Array.from({ length: i < 1031 ? 1 : 2 }, (_, j) => ({
      chapter_key,
      part_no: j + 1,
      status: i < 384 ? 'completed' : i === 384 ? 'uncertain' : 'queued',
    })),
  )
  const dimensions = ['世界观', '文风', '写作手法', '情节结构', '人物关系', '伏笔与回收']
  const entry = {
    id: 'nav-run',
    source_version: 1,
    scope: 'selected',
    selected_count: 1040,
    source_available: true,
    dimensions: Object.fromEntries(dimensions.map((name) => [name, name])),
    report_generation: 1,
    report_generations: [1],
  }
  const writes: string[] = []
  page.on('request', (req) => {
    if (req.method() === 'POST' && req.url().includes('/studies/')) writes.push(req.url())
  })
  await page.route(runsUrl, (r) => r.fulfill({ json: { items: [entry], next_cursor: null } }))
  await page.route(root, (r) =>
    r.fulfill({
      json: {
        status: 'uncertain',
        generation: 1,
        chapters,
        allowed_actions: ['reconcile', 'cancel'],
        recovery: {
          parts: [{ chapter_key: 'k384', part_no: 1, call: null }],
          repeat_parts: [],
          can_skip: true,
          review_id: 'check',
        },
        items,
      },
    }),
  )
  await page.route(root + '/report?*', (r) => {
    const key = new URL(r.request().url()).searchParams.get('chapter_key')
    const claims = [
      '以潮汐划定边界',
      key === 'k97' ? '第一百章的短句' : '全篇的短句',
      '回声带出新的疑问',
      '转折发生在入港前',
      '称谓透露人物远近',
      '离岸前留下的绳结',
    ]
    return r.fulfill({
      json: {
        id: 'r',
        generation: 1,
        partial: true,
        summary: '已分析 384/1049 个分片，完整覆盖 384 章',
        coverage: chapters.slice(0, 384).map((ch) => ch.chapter_key),
        completed_parts: 384,
        gaps: items.slice(384),
        findings: dimensions.map((dimension, i) => ({
          id: String(i),
          dimension,
          kind: 'observation',
          claim: claims[i],
          evidence_ids: ['e' + i],
          evidence_chapters: [key || 'k0'],
        })),
      },
    })
  })
  await page.route(root + '/evidence/*', (r) =>
    r.fulfill({
      json: {
        chapter_key: 'k97',
        part_no: 1,
        quote: '潮声',
        text: '潮声又起。',
        range_start: 0,
        range_end: 2,
      },
    }),
  )
  await page.setViewportSize({ width: 1024, height: 768 })
  await page.goto('/study/nav-study?run=nav-run')
  const directory = page.getByRole('region', { name: '章节目录' })
  await expect(directory.getByText('潮声387', { exact: true })).toBeInViewport()
  await expect(page.getByText('已完成 384 / 1049 个片段')).toBeVisible()
  await expect(page.getByText('全篇的短句')).toBeVisible()
  expect(await directory.locator('.cell').count()).toBeLessThan(40)
  if (process.env.LULLOMI_CAPTURE)
    await page.screenshot({ path: process.env.LULLOMI_CAPTURE + '/study-long.png' })
  for (const width of [320, 360, 390, 768, 820, 821, 900, 1024, 1280, 1440, 1680]) {
    await page.setViewportSize({ width, height: 844 })
    await expect(button(page, '核对并继续')).toBeInViewport()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
    if (width === 821 && process.env.LULLOMI_CAPTURE)
      await page.screenshot({ path: process.env.LULLOMI_CAPTURE + '/study-mid.png' })
  }
  await page.setViewportSize({ width: 1024, height: 768 })
  await button(page, '更多任务操作').click()
  page.once('dialog', (dialog) => dialog.dismiss())
  await button(page, '取消任务').click()
  await page.keyboard.press('Escape')
  await directory.getByText('潮声387', { exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('潮声387')
  await page.keyboard.press('Escape')
  const search = page.getByLabel('搜索章节名或目录序号')
  await page.getByLabel('章节状态').selectOption('uncertain')
  await expect(directory.locator('.cell')).toHaveCount(1)
  await button(page, '定位异常').click()
  await search.fill('潮声100')
  await directory.getByText('潮声100', { exact: true }).click()
  await expect(page.getByText('第一百章的短句')).toBeVisible()
  await button(page, '查看文风').click()
  await expect(directory).toBeHidden()
  await button(page, '报告总览').click()
  await button(page, '全部选章').click()
  await expect(page.getByText('全篇的短句')).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  if (process.env.LULLOMI_CAPTURE)
    await page.screenshot({ path: process.env.LULLOMI_CAPTURE + '/study-long-mobile.png' })
  await button(page, '章节目录').click()
  await expect(search).toHaveValue('潮声100')
  await button(page, '定位异常').click()
  await expect(directory.getByText('潮声387', { exact: true })).toBeInViewport()
  await button(page, '部分报告').click()
  await expect(page.getByText('全篇的短句')).toBeVisible()
  await expect(button(page, '核对并继续')).toBeInViewport()
  await button(page, '章节目录').click()
  await directory.getByText('潮声388', { exact: true }).click()
  await expect(page.getByText(/本章暂无可读片段/)).toBeVisible()
  await button(page, '返回部分报告').click()
  await button(page, '新建分析').click()
  await button(page, '返回本次').click()
  await expect(button(page, '核对并继续')).toBeEnabled()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  expect(writes).toEqual([])
})

test('拆书回看旧版缺口时只核对最新任务，慢报告不阻塞核对', async ({ page }) => {
  await withHistory(page)
  const root = studyUrl + '/runs/nav-run'
  const chapters = ['首航', '回港', '靠岸'].map((title, i) => ({
    chapter_key: String(i),
    ordinal: i + 1,
    title,
  }))
  const items = chapters.map(({ chapter_key }, i) => ({
    chapter_key,
    part_no: 1,
    status: i === 2 ? 'running' : 'completed',
  }))
  await page.route(root, (r) =>
    r.fulfill({
      json: {
        status: 'uncertain',
        generation: 2,
        chapters,
        items,
        allowed_actions: ['reconcile', 'cancel'],
        recovery: {
          parts: [{ chapter_key: '2', part_no: 1, call: null }],
          repeat_parts: [],
          can_skip: true,
          review_id: 'check',
        },
      },
    }),
  )
  const slow = await holdResponse(page, root + '/report?generation=1', {
    json: {
      id: 'version1',
      generation: 1,
      partial: true,
      summary: '第一版仅覆盖首航',
      coverage: ['0'],
      findings: [],
      gaps: items.slice(1).map((part) => ({ ...part, status: 'queued' })),
    },
  })
  await page.goto('/study/nav-study?run=nav-run&generation=1')
  await slow.requested
  const task = page.getByRole('region', { name: '本次任务' })
  await button(page, '核对并继续').click()
  await expect(page.getByRole('dialog')).toContainText('靠岸')
  await page.keyboard.press('Escape')
  await slow.finish()
  await expect(page.getByText('第一版仅覆盖首航')).toBeVisible()
  await expect(task).toContainText('待核对 · 靠岸')
  await expect(
    page.getByRole('region', { name: '章节目录' }).getByRole('button', { name: /回港/ }),
  ).toContainText('未覆盖')
})

test('拆书当前代部分报告保留待核对筛选，历史报告仍显示冻结缺口', async ({ page }) => {
  const root = studyUrl + '/runs/nav-run'
  const chapters = [
    { chapter_key: 'a', ordinal: 1, title: '首航' },
    { chapter_key: 'b', ordinal: 2, title: '回港' },
  ]
  const done = { chapter_key: 'b', part_no: 1, status: 'completed' }
  const gap = { chapter_key: 'b', part_no: 2, status: 'running' }
  await page.route(root, (route) => route.fulfill({
    json: {
      status: 'uncertain',
      queue_reason: 'lease_expired',
      generation: 2,
      chapters,
      items: [{ chapter_key: 'a', part_no: 1, status: 'completed' }, done, gap],
      allowed_actions: ['reconcile', 'cancel'],
      recovery: {
        parts: [{ chapter_key: 'b', part_no: 2, call: null }],
        repeat_parts: [],
        can_skip: true,
        review_id: 'lease-check',
      },
    },
  }))
  await page.route(runsUrl, (route) => route.fulfill({
    json: {
      items: [{
        id: 'nav-run', task_id: 'nav-task', dimensions: {}, source_version: 1,
        status: 'uncertain', scope: 'all', selected_count: 2, covered_count: 1,
        source_available: true, report_generation: 2, report_generations: [2, 1],
      }],
      next_cursor: null,
    },
  }))
  const report = {
    id: 'version2', generation: 2, partial: true, summary: '第二版覆盖首航',
    coverage: ['a'], gaps: [gap], findings: [],
  }
  await page.route(root + '/report?generation=1', (route) => route.fulfill({
    json: {
      ...report, id: 'version1', generation: 1, summary: '第一版覆盖首航',
      gaps: [done, gap].map((part) => ({ ...part, status: 'queued' })),
    },
  }))
  const slow = await holdResponse(page, root + '/report?generation=2', { json: report })
  await page.goto('/study/nav-study?run=nav-run')
  await slow.requested
  const directory = page.getByRole('region', { name: '章节目录' })
  const filter = directory.getByLabel('章节状态')
  const chapter = directory.getByRole('button', { name: /回港/ })
  await filter.selectOption('uncertain')
  await expect(chapter).toContainText('待核对')
  await slow.finish()
  await expect(page.getByText('第二版覆盖首航')).toBeVisible()
  await expect(filter).toHaveValue('uncertain')
  await expect(chapter).toContainText('待核对')
  await expect(chapter).toHaveAttribute('title', '回港 · 已完成 1 / 2 个片段')
  await expect(directory.getByRole('button', { name: /首航/ })).toHaveCount(0)
  await chapter.click()
  await expect(page.getByRole('dialog')).toContainText('回港')
  await page.keyboard.press('Escape')

  await page.getByLabel('报告版本').selectOption('1')
  await expect(page.getByText('第一版覆盖首航')).toBeVisible()
  await expect(filter).toHaveValue('')
  await expect(filter.locator('option[value="uncertain"]')).toHaveCount(0)
  await expect(chapter).toContainText('未覆盖')
  await expect(chapter).toHaveAttribute('title', '回港 · 已完成 0 / 2 个片段')
  await chapter.click()
  await expect(page.getByText(/这版报告未覆盖该章/)).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await button(page, '核对并继续').click()
  await expect(page.getByRole('dialog')).toContainText('回港 · 第 2 片')
})

test('拆书目录在窄屏首次显示时定位当前章，手动滚动后不抢位置', async ({ page }) => {
  await withHistory(page)
  const root = studyUrl + '/runs/nav-run'
  const chapters = Array.from({ length: 400 }, (_, i) => ({
    chapter_key: String(i),
    ordinal: i + 1,
    title: '章节' + (i + 1),
  }))
  let current = 250
  await page.route(root, (r) =>
    r.fulfill({
      json: {
        status: 'running',
        generation: 1,
        allowed_actions: ['pause', 'cancel'],
        chapters,
        items: chapters.map(({ chapter_key }, i) => ({
          chapter_key,
          part_no: 1,
          status: i < current ? 'completed' : i === current ? 'running' : 'queued',
        })),
      },
    }),
  )
  await page.route(root + '/events', (r) => r.fulfill({ status: 204 }))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/study/nav-study?run=nav-run')
  await button(page, '章节目录').click()
  const directory = page.getByRole('region', { name: '章节目录' })
  await expect(directory.getByText('章节251', { exact: true })).toBeInViewport()
  await directory.locator('.window').press('Home')
  await expect(directory.getByText('章节1', { exact: true })).toBeInViewport()
  current = 270
  await button(page, '刷新进度').click()
  await expect(page.getByRole('region', { name: '本次任务' })).toContainText('章节271')
  await expect(directory.getByText('章节1', { exact: true })).toBeInViewport()
  await button(page, '定位当前').click()
  await expect(directory.getByText('章节271', { exact: true })).toBeInViewport()
  await directory.getByLabel('章节状态').selectOption('completed')
  const list = directory.locator('.window')
  await expect(directory.getByText('章节1', { exact: true })).toBeInViewport()
  await list.evaluate((el) => { el.scrollTop = 480 })
  await expect(directory.getByText('章节12', { exact: true })).toBeInViewport()
  const position = await list.evaluate((el) => el.scrollTop)
  current = 285
  await button(page, '刷新进度').click()
  await expect(page.getByRole('region', { name: '本次任务' })).toContainText('章节286')
  expect(await list.evaluate((el) => el.scrollTop)).toBe(position)
  await expect(directory.getByText('章节12', { exact: true })).toBeInViewport()
})

test('拆书长报告按维度翻页，刷新保留结论位置和引文偏移', async ({ page }) => {
  await withHistory(page)
  const root = studyUrl + '/runs/nav-run'
  const entry = {
    id: 'nav-run',
    task_id: 'nav-task',
    dimensions: { 文风: '文风' },
    status: 'completed',
    scope: 'all',
    selected_count: 101,
    source_available: true,
    report_generation: 1,
    report_generations: [1],
  }
  await page.route(runsUrl, (r) => r.fulfill({ json: { items: [entry], next_cursor: null } }))
  await page.route(root + '/report?*', (r) => {
    const query = new URL(r.request().url()).searchParams
    const start = Number(query.get('cursor') || 0)
    const findings = Array.from(
      { length: query.has('overview') ? 1 : Math.min(50, 101 - start) },
      (_, i) => ({
        id: String(start + i),
        dimension: '文风',
        claim: '观察' + (start + i + 1),
        kind: 'observation',
        evidence_ids: ['abc'],
        evidence_chapters: ['a'],
      }),
    )
    return r.fulfill({
      json: {
        id: 'report',
        summary: '文本',
        generation: 1,
        dimension_counts: { 文风: 101 },
        coverage: [],
        gaps: [],
        findings,
      },
    })
  })
  await page.route(root + '/evidence/abc?context=1200', (r) =>
    r.fulfill({
      json: {
        chapter_key: 'a',
        text: '灯🌊海',
        quote: '🌊',
        range_start: 1501,
        range_end: 1502,
        text_offset: 1500,
        truncated: true,
      },
    }),
  )
  await page.goto('/study/nav-study?run=nav-run')
  await expect(page.getByText(/共 101 条/)).toBeVisible()
  await button(page, '查看文风').click()
  await page.getByLabel('结论页码').selectOption('50')
  await expect(page.getByText('观察51', { exact: true })).toBeVisible()
  await button(page, '上一条').click()
  await expect(page.getByText('观察50', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByText('观察50', { exact: true })).toBeVisible()
  await expect(page.locator('mark')).toHaveText('🌊')
  await expect(button(page, '查看整章')).toBeVisible()
})

test("拆书阶段结果在末页补齐新片段后可继续翻页", async ({ page }) => {
  await withHistory(page);
  const path = studyUrl + "/runs/nav-run";
  const order = [2, 3, 4, 1, 5];
  const chapters = Array.from({ length: 6 }, (_, i) => ({
    chapter_key: String(i + 1),
    ordinal: i + 1,
    title: "潮声" + (i + 1),
  }));
  let done = 3;
  await page.route(path, (route) =>
    route.fulfill({
      json: {
        status: "running",
        generation: 1,
        last_seq: done,
        allowed_actions: [],
        chapters,
        items: chapters.map(({ chapter_key, ordinal }) => ({
          chapter_key,
          part_no: 1,
          status: order.slice(0, done).includes(ordinal)
            ? "completed"
            : "running",
        })),
      },
    }),
  );
  await page.route(path + "/events", (route) => route.fulfill({ status: 204 }));
  await page.route(path + "/progress?*", (route) => {
    const cursor = Number(
      new URL(route.request().url()).searchParams.get("cursor"),
    );
    return route.fulfill({
      json: {
        generation: 1,
        items: order.slice(cursor, Math.min(done, cursor + 4)).map((n) => ({
          chapter_key: String(n),
          part_no: 1,
          findings: [],
        })),
        next_cursor: done > cursor + 4 ? cursor + 4 : null,
      },
    });
  });
  await page.goto("/study/nav-study?run=nav-run");
  await button(page, "先读已完成片段").click();
  const heads = page.getByLabel("阶段结果").locator("h3");
  await expect(heads).toHaveCount(3);
  for (const count of [4, 5]) {
    done = count;
    await button(page, "刷新进度").click();
    await button(page, "查看新片段").click();
    if (count === 4) await expect(heads.nth(3)).toContainText("潮声1");
  }
  await expect(heads).toHaveText(["潮声5 · 第 1 片"]);
  await button(page, "上一页").click();
  await expect(heads).toHaveText(
    [2, 3, 4, 1].map((n) => "潮声" + n + " · 第 1 片"),
  );
});

test('拆书连续进度事件只更新当前章，终态重读一次快照', async ({ page }) => {
  await withHistory(page)
  const path = studyUrl + '/runs/nav-run'
  let reads = 0
  const items = [{ chapter_key: 'a', part_no: 1, status: 'queued' }]
  const chapters = [{ chapter_key: 'a', title: '海', ordinal: 1 }]
  await page.route(path, (r) => {
    reads++
    return r.fulfill({
      json: {
        chapters,
        items,
        allowed_actions: [],
        generation: 1,
        status: reads === 1 ? 'running' : 'completed',
        last_seq: reads === 1 ? 1 : 6,
      },
    })
  })
  await page.route(path + '/events', (r) => {
    const events = [
      'study_part_started',
      'study_part_receiving',
      'usage',
      'study_part_completed',
      'completed',
    ]
    const payload = { generation: 1, data: { chapter_key: 'a', part_no: 1, characters: 50 } }
    return r.fulfill({
      contentType: 'text/event-stream',
      body: events
        .map(
          (name, i) =>
            'id: ' + (i + 2) + '\nevent: ' + name + '\ndata: ' + JSON.stringify(payload) + '\n\n',
        )
        .join(''),
    })
  })
  await page.goto('/study/nav-study?run=nav-run')
  await expect(page.getByRole('heading', { name: '拆书报告' })).toBeVisible()
  expect(reads).toBe(2)
})
