# 拆书中断后核对与继续

## 目的和范围

SD-27、SD-05、SD-23，第 4 批拆书与 W2-07 任务恢复，U07、U16～U18。现有任务进入 uncertain 或暂停后调用失联时，原接口只允许取消。按本次反馈，在原拆书运行中提供核对入口和由作者明确决定的续跑方式。保留普通 resume、retry 对未决请求的拦截，不影响其他任务。只改拆书服务、相应任务校验、Web 进度与报告、契约及回归。复用现有任务快照、事件和分片状态，不改表、初值和存量数据，无需执行 SQL。

## 验收条件

- 通过 GET R 展示本人当次未决调用的模型、登记时间、站内编号与关联章节片号，明确本站无法确认服务方是否完成或计费。读取、刷新、断线重连均零外发。有效租约内仍有调用时等待收尾。
- 在「本次任务」核对后，POST R/reconcile 显式选择跳过存疑片段或确认重新分析并承担可能的重复计费。校验归属、代次、核对内容、原书版本、授权、排队容量和请求幂等。拒绝旧确认、跨账号、在途与撤权请求。绝不自动重发。
- 新代次保留已完成片段、历史报告与原始用量。跳过的片段留作报告缺口，暂停恢复和普通失败重试均不再补发。旧代次迟到响应不得改写新结果。串行、并发与暂停失联均可核对。

## 实现与边界

已确认的约束是外部结果不明时先核对且不自动重发。旧设计仅允许核对后取消。本次按问题反馈补上继续路径，采用一次处理全部待核对片段的方式。核对只展示本站可证实的调用线索。服务商是否已完成和计费由作者在服务商处核实。站内编号不等于服务商请求号。

- [拆书服务](../../../apps/lullomi-server/domains/studies.py)通过单路最后一次启动事件或并发节点路径定位分片，原代次保留决定事件和计量。任务锁内按核对摘要及分片版本再确认。跳过项用现有 cancelled 表示，后续排除出待处理集合。[任务控制](../../../apps/lullomi-server/domains/tasks.py)与 [Worker](../../../apps/lullomi-server/worker/engine.py)只对已核对拆书的新代次放行，原外发校验仍生效。
- [核对窗口](../../../apps/lullomi-web/src/features/library/StudyRecovery.vue)通过[本次任务](../../../apps/lullomi-web/src/features/library/StudyRun.vue)打开。确认前不默认选择重发。报告保留跳过项。同步[API 规范](../../../doc/04-API接口规范.md#5-账号级拆书接口)、[工作流](../../../doc/05-AI核心与工作流.md)、[拆书设计](../../../doc/12-拆书功能设计.md)、[验收用例](../../../doc/11-测试与验收.md)、响应投影、OpenAPI 与生成类型。

## 2026-12-30 验证记录

本地分支 fix/study-uncertain-recovery，基线 dd7de99。开工检查 `git rev-parse --show-toplevel`、`git status --short --branch --untracked-files=all`、`git diff --stat`、`git diff --cached --stat`、`git branch -vv`、`git remote -v` 与 GitHub 仅读查询。已核对个人 Fork，当前 origin 指向上游。未调整远端、提交或推送。

- 服务目录使用 Python 3.13.7、临时 uv 环境、独立 PostgreSQL 16.2 套接字和合成账号。`uv sync --locked --offline` 后，以下 Python 和 Ruff 命令均经 `uv run --locked --offline` 运行。`python -m pytest -q tests/test_study_recovery.py --tb=short --show-capture=no` 在修复前 6 项失败，只有 cancel 且无核对字段。补测主机名时 2 项缺字段，补齐投影后，`python -m pytest -q tests/test_study_recovery.py tests/test_study_execution.py tests/test_study_performance.py tests/test_contract.py --tb=short --show-capture=no` 通过 73 项。见[恢复断言](../../../apps/lullomi-server/tests/test_study_recovery.py)。
- 全量首次 700 项通过、3 项失败。补齐作者锁序测试替身中的任务类型和输入字段，取消后端 pytest 继承的 LULLOMI_WEB_ROOT。3 项复测通过。`python -m pytest -q --tb=short --show-capture=no` 全量通过 703 项。`ruff check .`、`ruff format --check .`、`python manage.py check`、`python manage.py makemigrations --check --dry-run` 通过。`python manage.py export_contract` 导出临时文件后 cmp 比对一致。新建独立 smoke_ 库，`python manage.py migrate --noinput` 后执行 `python tests/process_smoke.py`，独立 HTTP、Worker 重启、工具往返与 SSE 续读通过。
- 合成样书 LONG-1049 使用 `git archive HEAD apps/lullomi-server` 解出基线服务，在独立迁移库用 Django Client 和模拟 provider.complete 运行。首次脚本误把章节行 id 用于选章，预览返回 422，改传 chapter_key 后重跑。手动选定 1040 章，末 9 章各拆两片。旧版单路第 385 次请求抛出 ModelOutcomeUnknown，已完成 384/1049，只有取消。新进程加载当前源码，登录同一合成账号，读取原运行并确认 retry。新增 665 次调用且片段各不相同，合计 1050 条调用记录。新版报告完成 1049 片，原报告仍为 384 片。未调用真实模型。
- Web 使用 Node 24.22.3。`npm run api` 后独立使用 openapi-typescript 生成临时文件，cmp 与 src/shared/api.d.ts 一致。`npm test` 通过 48 项。`npm run build -- --outDir` 指向临时目录，类型和生产构建通过。在隔离 API 与独立 Worker 下，PLAYWRIGHT_CHANNEL=chrome WEB_URL 指向本机站点，`npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读'` 通过 41 项。见[回环模拟模型](../../../apps/lullomi-web/e2e/model.spec.ts)与[导航断言](../../../apps/lullomi-web/e2e/navigation.spec.ts)。复核宽屏和 390 像素窄屏核对窗口。根目录 `git diff --check` 及新增、未跟踪文件核对通过。

## 兼容与回退

更新 Worker、API 和 Web 后从原运行进入核对。缺提示词摘要、目录或授权已变化的旧任务仍须重新预览。恢复规则绑定授权，以免旧 Worker 将跳过项再次发送。旧 Worker 领取新版恢复任务会判为 stale，需先更新 Worker。回退应先让已恢复的任务结束或由作者停止，再一起回退应用和网页。历史报告照常读取。没有数据库或初始化数据变化，无升级或回退 SQL。

未部署或重启用户站点，未操作真实任务、原稿或模型。未测真实账单、生产回退、浏览器全站或移动实机。后续由作者在更新后核对其服务方记录并选择是否继续。

## 审核修订验收

- 核对内容区分本次存疑片段、此前已登记过外发且续跑会重发的未完成片段，以及其余待处理片段。按章片和调用关联，含先前代次，排除确定未发送的调用。
- 无论选择跳过还是重分析存疑片段，只要仍会重发就必须显式确认可能重复计费。确认与完整核对摘要绑定，服务端拒绝遗漏、过期确认。跳过项、已完成项不得发送。

### 2026-12-30 审核修订复测

- [后端专项](../../../apps/lullomi-server/tests/test_study_recovery.py)以三章合成稿覆盖已计量的空结果、下一代派发前租约过期，以及两路并行时确定未发送的记录。核对清单和确认要求已同步至接口说明。后端目录运行 uv run --offline --locked python -m pytest -q tests/test_study_recovery.py tests/test_analysis.py，31 项通过。全量运行同命令去掉文件参数，708 项通过。Ruff、Django 检查、迁移差异与 OpenAPI 比对通过，日志保留在本轮本地隔离目录，文件为 review-py-focused.log、review-py-full.log、review-server-check.log。
- [Chrome 回归](../../../apps/lullomi-web/e2e/model.spec.ts)验证显示两份清单、确认前禁用按钮、换选项清除确认、确认后保留跳过项缺口。最新拆书专项 47 项通过，Web 生成类型、构建与 48 项单测通过。具体命令和证据见[整页修订记录](../study-reading-workspace/spec.md#2026-12-30-审核修订复测)。
- Web、API 及响应契约应同时更新。回退前让经核对已入队的任务结束或由作者停止，一并恢复核对规则和界面，避免前后端对确认字段的判断不一致。回退会撤去对其余重发片段的额外确认。无需执行 SQL。未核对真实账单或变更原站点，未做线上部署及回退。
