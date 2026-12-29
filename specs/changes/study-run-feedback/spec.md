# 拆书分片执行与反馈

第 4 批，SD-27、SD-23、SD-32，U16、U17、G05。沿用 W4 的授权、队列和计量，不新增工作流能力。独立修复拆书无反馈问题。无需执行 SQL，不改表、初始数据或迁移。

## 范围与验收

- 预览和读进度不外发。确认后按分片显示等待、开始、模型响应、完成或失败。流式输出不逐字写入任务事件。离开、断流和重开只读进度。
- 有正文却只返回空数组时保留可重试缺口，继续处理后面的已选片段。格式错误与空发现有独立提示。可读取已完成部分，手动重试只补缺口。未知结果、撤权、失去租约不得继续外发或接受迟到结果。
- 保留旧报告、章序、选章、模板和原文对读。用合成文本和模拟响应验证。配套测试、验证结论和回退随本变更记录。

## 实现与验证记录

2026-12-29，基于 `2d53a84` 单独验证修复。macOS ARM64、Python 3.13.7、隔离 PostgreSQL 16.2、Node 24.22.3、npm 11.19.1、Chrome 159。未改变现有任务归属、模型配置、手动确认和计量规则。

- [Worker](../../../apps/lullomi-server/worker/engine.py)为拆书使用[专用接收回调](../../../apps/lullomi-server/worker/study_stream.py)。每片开始续租，等待时检查任务状态并定期续租。首个输出立即报数，后续每两秒至多一次。首字等待超过 90 秒或单片超过 300 秒主动中断，底层网络超时也可能更早中断。只要外发结果不明就禁止直接重试。
- [分片和报告](../../../apps/lullomi-server/domains/studies.py)接受 JSON 数组及包裹数组的代码围栏。非空正文返回空数组时不计覆盖，后续有效分片照常入报告。格式异常立即停止。状态、SSE 和[进度页](../../../apps/lullomi-web/src/features/library/StudyRun.vue)按[接口说明](../../../doc/04-API接口规范.md#5-账号级拆书接口)同步，回看和重连不发起分析。
- [执行测试](../../../apps/lullomi-server/tests/test_study_execution.py)首次 6 项失败、1 项通过。加入模拟时钟后复现连续短调用累计超出租期，任务停在 running。每片续租后 11 章各模拟 20 秒，11 次调用全部完成。两章样本的首片空数组、次片成功，手动补跑一次仅发送首片，历史报告不变。回归发现计量测试替身缺少 kind，补上任务类型后原有 10 种计量断言通过。

### 独立复测

在临时目录使用 `git archive HEAD` 取工程和契约，再只叠加本修复。以下均用临时数据库、合成章节、独立存储和回环模拟模型。[后端验证](../../../apps/lullomi-server/README.md#服务验证)与 [Web 联调](../../../apps/lullomi-web/README.md#联调入口)分别从对应工程执行，文件名为临时路径的代称。

- 后端 `uv run --locked --offline python -m pytest -q tests/test_study_execution.py tests/test_analysis.py tests/test_review_followup.py tests/test_contract.py` 通过 58 项。同环境 `uv run --locked --offline python -m pytest -q` 通过 613 项。
- 用 `uv run --locked --offline` 分别执行 `ruff check .`、`ruff format --check .`、`python manage.py check`、`python manage.py makemigrations --check --dry-run`、`python manage.py export_contract "$T/check-api-pr1.json"`。检查通过，237 条路径、290 个操作，`diff -q "$T/check-api-pr1.json" ../../doc/api/openapi-v1.json` 一致。空测试库执行 `python manage.py migrate --noinput` 后运行 `python tests/process_smoke.py`，会话冲突、重启、SSE 续读、文件隔离与 Agent 工具往返通过。
- Web `./node_modules/.bin/openapi-typescript ../../doc/api/openapi-v1.json -o "$T/api.d.ts"` 与 `diff -q "$T/api.d.ts" src/shared/api.d.ts` 一致。`npm test` 通过 45 项，`npm run build -- --outDir "$LULLOMI_WEB_ROOT"` 含类型检查通过。使用该构建、独立 ASGI 与 Worker 运行 `PLAYWRIGHT_CHANNEL=chrome WEB_URL=http://127.0.0.1:18776 npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读' --output="$T/online-first"`，24 项通过。[导航](../../../apps/lullomi-web/e2e/navigation.spec.ts)拦截接口，断线后无新增 POST。[模型联调](../../../apps/lullomi-web/e2e/model.spec.ts)第二章先只返回左括号，显示已收到 1 个字符，返回右括号后显示空结果原因。根目录 `git diff --check` 通过。

### 兼容与回退

未验证实际模型、生产部署和真实设备。非流式服务返回正文前只能显示等待状态。接收量是阶段值，不能当作最终输出长度。若服务持续返回空数组，其余选中片段仍会产生调用，作者可以暂停或取消。先更新 API 与 Worker，再更新 Web。回退时先还原 Web，待任务结束后还原后端和契约，无需执行 SQL。

## 审核修订

- 复现流式返回时暂停。允许同代有效租约内的在途请求收尾和计量，暂停期间不再发布内容、接收量或派发下一片。只有已知结果可手动恢复，超时、取消和失去租约分别验证。页面自动更新继续按钮。
- 接收量按当前代次、章节和片号匹配。排队原因变动发事件，同原因重复轮询不重复发事件。用模拟时钟、数据库和独立浏览器测试验证。

### 2026-12-29 审核后独立验证

在基准 `67f9664` 的隔离副本只应用本修复。沿用上面的工具版本、合成章节和命令，后端均使用 `uv run --locked --offline`。下列结果取代初版数字，不累加。

- 暂停后分别等待 0.6 秒、26 秒和延迟结束帧，已发请求可以收尾并记录用量，暂停期间未写回结果或发送下一片。手动继续只补未完成片。中途超时、取消或失租时不重发。新增短轮询失租测试首次失败，改用同一租约校验后通过。上一片的 99 字符事件不会显示在下一片。队列原因发生变化只发送一次事件。
- `python -m pytest -q tests/test_study_execution.py tests/test_analysis.py tests/test_review_followup.py tests/test_contract.py --tb=short` 通过 65 项。首次全量沿用了浏览器联调的注册限额，导致认证限流断言失败。分离环境并建独立库后运行 `python -m pytest -q --tb=short` 通过 620 项。Ruff 检查及格式、Django check、迁移差异、导出契约与版本库比对均通过。使用空库迁移并运行 `python tests/process_smoke.py`，四组检查通过。
- 同前执行生成类型比对、`npm test` 和含类型检查的生产构建，45 项通过。在 18779 端口运行独立 ASGI 与 Worker，按前述 Chrome 筛选命令通过 25 项。暂停等候时仅读取进度，无重复历史和报告请求。用临时工程执行 `git apply --check --whitespace=error` 并逐文件比较结果。适用前述未测项和回退流程，无需执行 SQL。

## 第二轮复审修订范围

继续覆盖 SD-05、SD-27 和 U07、U16、U17。拆书 GET R 必须在同一次数据库读取中取得任务状态与对应的事件游标，排队原因变化要么已反映在快照中，要么可通过 SSE 续读。用独立连接在读取过程中提交事件验证。暂停后分别延迟历史、部分报告超过两秒，自动刷新仍应展示报告，且同代不重复请求历史和报告。保留切换任务和代次时丢弃迟到数据的行为。无需执行 SQL。

### 2026-12-29 第二轮复测

- 修复前，在隔离 PostgreSQL 上用两个连接运行 [并发用例](../../../apps/lullomi-server/tests/test_study_execution.py)。读取任务与序列化之间让 Worker 提交作者并发限制，实测旧状态错误地携带了序号 2。现在 [GET R](../../../apps/lullomi-server/domains/studies.py) 通过子查询在读取任务时取同一时刻的最大有效事件序号，[任务摘要](../../../apps/lullomi-server/domains/tasks.py)复用该值。旧状态返回序号 1，实际订阅从 1 续读依次收到序号 2 的排队原因变更与序号 3 的取消事件。此保证仅覆盖任务行与游标，分片列表仍单独读取。
- 在 [Chrome 用例](../../../apps/lullomi-web/e2e/navigation.spec.ts)中挂起历史列表或部分报告，直到两秒后可用操作已刷新。修复前两项均看不到报告。[进度页](../../../apps/lullomi-web/src/features/library/StudyRun.vue)单独管理报告请求序号和读取错误。修复后两个场景均取得一次历史列表和一次报告。另验换代后丢弃迟到响应和读取失败后手动重试。
- 基于 67f9664 的临时副本仅应用本项，沿用上节环境和命令。执行 `uv run --locked --offline python -m pytest -q --tb=short` 通过 621 项，Ruff 检查和格式、Django check、迁移差异、导出契约比对通过。Web 生成类型比对、`npm test` 45 项、含类型检查的生产构建通过。独立 ASGI、Worker 和回环模型使用端口 18793 的测试站，沿用前述 Chrome 筛选命令通过 29 项。合并复测见第二项记录。未接入真实站点或模型，回退方式同前，无需执行 SQL。

### 第三轮复审 · 暂停轮询断网恢复

SD-27、SD-23，U16、U17。仅调整拆书进度页和对应 Web 验收。等待已发请求结束时，进度读取断网后仍按暂停状态重试。同代暂停保留在途历史和部分报告，各读一次，不订阅事件流、不提交操作。恢复时若已经换代并运行，则丢弃旧报告并订阅新进度。保持手动重读、离开清理和一般运行态的重连逻辑。无接口、数据库和工作流变更，无需执行 SQL。

#### 2026-12-29 第三轮复测

- [进度页](../../../apps/lullomi-web/src/features/library/StudyRun.vue)在暂停状态检查遇到网络错误时，沿用两秒定时器和请求序号，等待下一次状态读取。只有确认排队或运行后才重新订阅。网络恢复时清除进度错误，报告错误保留独立的手动重读入口。
- [导航测试](../../../apps/lullomi-web/e2e/navigation.spec.ts)使用合成样书，挂起首次报告并拒绝重复请求。第一版测试在首个请求发出后才加拦截，生产构建复测发生误拦截。改为进度返回前注册并按请求次序放行。用最终测试对照第二轮代码，同代场景未显示报告，换代场景发起两次 SSE。修复后用 Chrome 执行 `npm run test:e2e -- e2e/navigation.spec.ts -g '拆书暂停轮询保留慢响应 · .*断网' --repeat-each=3`，6 次均通过。同代历史与报告各一次、零 SSE，换代一次 SSE，均无 POST。
- 基于 `67f9664`，独立反馈补丁及三项合并工作区分别按前述命令比对生成类型、运行 `npm test` 和 `npm run build -- --outDir "$LULLOMI_WEB_ROOT"`，各通过 45 项 Vitest、类型检查及构建。独立 PostgreSQL 16.2、ASGI、Worker 和回环模拟模型下，端口 18796 的独立反馈补丁沿用前述拆书筛选，Chrome 通过 31 项。端口 18795 的合并工作区运行 `npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读|策划建书|策划 Agent 压缩|新书策划对话'`，通过 35 项。两组有重叠，不累计。
- 合并环境沿用前述 `uv run --locked --offline` 命令，Ruff、Django 检查、迁移差异、OpenAPI 比对通过。`python -m pytest -q --tb=short` 通过 655 项，含 PostgreSQL 双连接测试。空库迁移后 `python tests/process_smoke.py` 四组通过。临时日志有 `red2.log`、`repeat.log`、`first2-web.log`、`merged2-web.log`、`backend.log` 和 `smoke.log`。对三份补丁执行 `git apply --check --whitespace=error`、应用和逆序还原，逐文件对照工作区及基准。根目录执行 `git diff --check`。
- 未调用真实模型，未验证生产环境、真实设备断网或整站浏览器套件。仅回退本轮修订时恢复上一版 Web 构建，断网期间可能再次需要手动刷新报告。本轮无需执行 SQL。
