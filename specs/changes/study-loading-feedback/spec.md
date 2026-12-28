# 拆书上传与确认时的加载反馈

## 目的与范围

SD-27，Web 第 4 批，U16、U17，第二版 87、89、90、99。作者上传参考书和确认拆书时只能看到按钮变灰。为拆书页和进度页补充等待提示，沿用现有界面、接口、幂等键和手动确认流程。W4 工作流能力及模型调用范围不变。无数据库变更，无需执行 SQL。

## 验收条件

- 选择或拖放 TXT、Markdown、DOCX、文字版 PDF 后，上传与解析期间立即显示加载图标和文字，防止重复提交。成功后读取章节时仍有提示。失败时显示原因并允许重选同一文件。
- 预览范围和确认提交时，原按钮显示对应的等待状态。确认弹窗在提交期间不能重复提交或误关，失败时保留范围和错误，允许手动重试。
- 创建任务后读取记录、首次获取进度期间持续有反馈。成功后切换到既有进度或报告，读取失败时不自动再次创建任务。尊重减少动态效果偏好。
- 审核修订要求新建和重开任务在首次读取进度期间仅显示「正在读取拆书进度…」，只保留一个状态播报节点。失败时由错误和重试入口取代加载提示，重试成功后移除提示。

## 验证记录

2026-12-28，基于 `2d62512`，macOS ARM64、Node 24.22.3、Chrome 159。涉及 [Study.vue](../../../apps/lullomi-web/src/features/library/Study.vue)、[StudyRun.vue](../../../apps/lullomi-web/src/features/library/StudyRun.vue)、[StudyLoading.vue](../../../apps/lullomi-web/src/features/library/StudyLoading.vue) 和 [navigation.spec.ts](../../../apps/lullomi-web/e2e/navigation.spec.ts)。上传和解析共用一个请求，因此展示文件名和阶段提示。片段完成数仍取自原进度接口。

在 `apps/lullomi-web` 运行以下检查。示例中的 `$TMP` 表示本次独立临时目录。

- `npm run dev -- --host 127.0.0.1 --port 15874 --strictPort` 下，先运行下方专项用例，改用开发端口。原实现有两项失败，等待上传和预览时找不到对应的按钮文案。第一版将 `role="status"` 放进按钮，导致可访问名称丢失。改用 `aria-live` 后通过，补充窄屏和提交后读取失败场景，定向 4 项通过。
- `npm run typecheck`、`npm test`（15 个文件，45 项）、`npm run build -- --outDir "$TMP/dist"` 均通过。用 `npm run preview -- --outDir "$TMP/dist" --host 127.0.0.1 --port 15875 --strictPort` 预览生产构建。
- `PLAYWRIGHT_CHANNEL=chrome WEB_URL=http://127.0.0.1:15875 npm run test:e2e -- e2e/navigation.spec.ts --output="$TMP/results"` 通过 87 项。另用 `--output="$TMP/repeat" -g '拆书上传|拆书预览|拖放拆书|拆书提交' --repeat-each=3` 复跑 4 项专项，12 次均通过。根目录 `git diff --check` 通过，核对新增及未跟踪文件。
- 合成样书 TXT 在 422 后重选同一文件成功，忙时拖入另一份 Markdown 没有新增请求。窄屏拖放 md、markdown、docx、pdf 扩展名样本时显示文件名和提示，减少动态效果时停止旋转。合成 1369 章目录在提交 503 后保留弹窗，重试沿用原键。202 后读取记录和首次读取进度均有提示，读取失败明确任务已提交。另用 Playwright 在 1440 × 960 和 390 × 844 检查长文件名、按钮和长目录弹窗，未见横向溢出。

浏览器用例拦截 API，验证前端状态、请求和交互。未验证真实格式解析、模型调用、任务落库、真实触屏或生产部署。接口及存储不变，长请求无法提供精确上传百分比。后续整站联调可用合成长稿核对实际耗时。回退时还原上述组件、测试及配套记录并重建 Web，移除本次新增的加载组件，无需处理数据。见 [Web 验证记录](../../../doc/17-Web实现与验证记录.md)。

### 2026-12-28 审核修订

延迟合成任务 `nav-run` 的首次进度响应。修订前用上方开发服务和 `-g '拆书预览|重开拆书任务'` 运行两项回归，新建任务在读取列表时缺少状态角色，重开任务同时显示两条提示。通过 Playwright 的 `ariaSnapshot()` 和 Chrome `Accessibility.getFullAXTree` 检查重开任务，确认同时存在两个实时播报节点。

`StudyRun.vue` 将等待提示合并到尚无进度且没有错误的分支。`Study.vue` 和 `StudyRun.vue` 在两个相邻阶段将 `role="status"` 放在加载组件自身，与 `aria-live` 共用一个节点。保留读取失败提示和手动重试。新断言核对旧文案不存在、状态节点唯一及成功后提示消失。开发服务两项复测通过，开发与生产构建的 Chrome 无障碍树均只见一个 `status` 节点。

本轮指定 Node 24.22.3、npm 11.19.1，复用上方类型检查、单测、临时目录构建和预览命令。类型检查、45 项 Vitest、生产构建、88 项 Chrome 导航测试和 `git diff --check` 通过。生产构建下另加 `-g '拆书预览|重开拆书任务' --repeat-each=3`，6 次均通过。未测试真实读屏软件的语音或后端联调，实际播报可用读屏软件另验。回退沿用本次 Web 变更说明，无需执行 SQL。
