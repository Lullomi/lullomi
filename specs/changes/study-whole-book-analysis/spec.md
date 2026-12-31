# 拆书全书分析

## 目的与范围

第 4 批拆书增量，关联 SD-27、SD-05、SD-23，复测 U16～U18、U07、U12 与 A10。复用 W2-07 的任务恢复原则，不新增工作流能力。现有「全书」是逐章分析范围。本次增加独立的全书综合报告，以同一原书版本的一份冻结逐章报告为输入，原阅读、选章、历史、对读、摘编和导出保持原有行为。

## 契约与存储决定

- 在来源运行下预览、提交和查询。按原书版本、冻结覆盖和缺口判断完整性，手动选齐同样可用。读页面、轮询和预览零调用，只有明确确认才入队。
- 以现有 StudyRun、StudyReport、StudyFinding 和 StudyEvidence 锚定输入，独立使用 scope=study、kind=study 任务，通过专用标识路由，复用 NodeRun 输出、队列、事件和 ModelCall 用量。以任务标识及来源报告内版本号区分全书分析。无需执行 SQL，不改迁移、表结构或种子。个人资料迁移包仍仅携带原逐章报告。
- 同一确认重复提交只派发一次。重新预览时可明确选择生成新版，旧版保留。按卷和预算切分并分层综合，只发送冻结的结构化结论和出处标识。复用成功检查点，失联后核对并确认可能重复计费才能重发。跳过会使结果不完整，首版不提供跳过。
- 五个维度逐项验证引用，材料不足时明确标出。保留已知伏笔两端及未闭合线索，支持从全书结论回到同代次的逐章依据。源失效或外发撤权时拒绝发送和读取综合内容。

### 审核修订

- 预览在短事务内锁定作者、连接和模型，再用同一份配置计算展示内容、计划和授权摘要。确认时复核价格与执行授权。完成报告以独立授权快照控制读取，模型运行参数调整后仍可看旧结果。任务执行和重试继续复核运行配置。
- 恢复时批量读取成功检查点，遍历期间每 25 秒复核并续租。整站恢复留下的暂停项可以取消，再从同一冻结来源确认新版。
- 本地保留可对读的伏笔短引。全书模型使用配对 ID、两端角色和证据编号，结论中的已知引文及伏笔短语先在本地剔除。零引用时预览不签发确认凭据。综合输入为空时省去调用及其用量记录。
- 定位与逐章报告两次响应均检查原阅读页是否仍有效。独立全书任务按来源运行校验归属并纳入顶栏运行摘要。

### 第二轮审核修订

- SD-27、SD-05、SD-23。按同一冻结报告收集短引和已校验的伏笔短语，过滤分段及综合输入。新快照在现有 JSON 中私有保存短语，公开报告及个人资料包形状保持不变。旧快照未单存未回收短语，使用对应的已验证引文保守排除可组成该短语的连续片段。保留本地结论、原文对读及外发的线索 ID、角色和出处。用模拟 HTTP 传输断言实际请求正文。
- 整站恢复清空连接授权时推进目标代次。恢复后再授权同一连接也不能打开恢复前的全书报告。使用带完成和排队全书任务的备份验证旧结果拒绝、新版可以生成、逐章报告保持可读以及暂停期间零调用。
- 沿用冻结报告、连接代次和现有存储。无数据库结构或升级数据变更，无需执行 SQL。
- 更新全书输入政策版本，旧确认与旧执行检查点不能继续外发。完成结果仍按原有来源和读取授权规则校验。

### 第三轮审核修订

- SD-27、SD-05、SD-23。全书执行授权绑定完整服务地址和协议。提交时用锁定的配置复核展示主机及执行授权，Worker 发前复核当前授权和实际使用的配置。模拟旧备份恢复后复用连接代次，旧预览返回 409，旧任务不得调用另一地址。已完成报告沿用独立读取授权，模型运行参数调整仍不影响阅读。
- 显式附带拆书原件的个人资料包保留冻结证据原有的引文范围和校验值。未附原件时仍只导出既有短引。新版包在覆盖 JSON 中可标记引文完整，旧包照常恢复。对缺少完整标记且引文可能被旧版截断的恢复报告，阻止全书模型调用，仍可对读现有依据。用尾部包含未回收短语的长引文和自定义维度验证分段及综合请求正文，并保留本地结论、引用及线索关系。
- 在首次插入报告时构造未经短语标记的旧快照，按正式冻结约束运行回归。全书输入政策更新后，旧预览和待执行阶段须重新确认。沿用现有存储及整站备份格式。无需执行 SQL，不改迁移、表结构或存量数据。

## 验收条件

1. 合成短书全覆盖可生成，跨卷结论回到两端逐章出处。部分选章、分片缺口、待核对、跨账号、撤权分别拒绝。补跑或新版失败后旧版仍指向原输入。
2. 千章数据验证各轮输入容量、阶段进度及恢复。成功分段不重发，跨段伏笔两端和未闭合线索保留，无效引用标材料不足。
3. 模拟模型验证读页面零调用、重复确认零额外派发、失联不自动重发、显式重试费用二次确认及实际用量。回归逐章、旧报告、选章和摘编。
4. 两会话交错改模型地址与预览时，拒绝旧预览的确认，外发次数保持为零。更新模型运行参数后已完成旧报告仍可读，撤销外发授权后不可读。
5. 维护恢复留下的全书排队任务可以取消并重新确认同一来源。已完成检查点遍历超过根租期时续租并继续。
6. 全书模型请求排除已知原文短引和逐章伏笔短语。完整覆盖但没有可引用证据时，预览计划为零调用且不签发确认凭据。
7. 出处响应延迟期间切换逐章运行时，旧响应不能改写新 URL 或清掉新页未保存摘编。全书分析任务出现在顶栏任务摘要且只对来源作者可见。
8. 模拟从较早备份恢复及重新授权，在相同连接、模型和代次下更换地址。旧确认返回 409，旧执行项无法外发，新预览展示实际主机。使用同主机不同路径验证完整地址绑定。
9. 含原件资料包往返后，长引文和其尾部的未回收短语均未进入实际模型请求，碰到相同短语的自定义维度名也需过滤。检查旧版截断包仍可对读且预览零调用，新包能保持引用与来源。旧报告夹具须在冻结前构造。

## 验证、限制与回退

### 初版后端与契约

Python 3.13.7，隔离 PostgreSQL 16.16。以下命令在 `apps/lullomi-server` 执行。

| 检查 | 结果和证据 |
| --- | --- |
| `uv run --locked python -m pytest -q tests/test_whole_book.py` | 7 项通过。样本为[「合成潮声.txt」「合成千章.txt」和三章中断稿](../../../apps/lullomi-server/tests/test_whole_book.py)。两卷样本验证跨卷引用、拒绝不完整覆盖及越权访问、撤权、恢复确认、任务去重、用量、新版失败和取消。千章样本核对每次输入不超过 15,000 估算字符，成功分段和综合阶段均只调用一次，保留第 1、1000 章的伏笔两端以及第 501 章的未回收线索。 |
| `uv run --locked python -m pytest -q` | 722 项通过，1 条警告。运行曾停在逐章并行恢复用例附近。发出一次中断信号后继续完成，Django 游标清理记录了 `PytestUnraisableExceptionWarning`。本轮不能作为无警告全量结果。 |
| `uv run --locked python -m pytest -q --tb=short --show-capture=no -o faulthandler_timeout=60 --junitxml="$report/pytest.xml"` | 721 项通过，1 项失败。`test_worker_rotation_and_author_limit` 在第二次领取时没有切换作者。日志及 XML 在本地临时目录 `lullomi-whole-book.gtMPrj9icp`。 |
| `uv run --locked python -m pytest -q --tb=short --show-capture=no -o faulthandler_timeout=30 tests/test_study_performance.py::test_parallel_retry_reuses_successful_parts` | 1 项通过，无警告。 |
| `uv run --locked ruff check .`、`uv run --locked ruff format --check .`、`uv run --locked python manage.py check` | 通过。 |
| `uv run --locked python manage.py makemigrations --check --dry-run`、`uv run --locked python manage.py migrate --plan` | 无模型迁移差异或待执行迁移。无需执行 SQL。 |
| `uv run --locked python manage.py export_contract "$contract_file"` 后与 [OpenAPI 快照](../../../doc/api/openapi-v1.json)逐字节比较 | 一致。与分支基线逐项比较，新增 5 条路径、6 个操作和 18 个模型定义，原有条目保持一致。 |

全覆盖完成后的逐章运行没有公开补跑入口。补跑的版本隔离使用同一运行的合成较新报告快照验证。原书重新分章另用实际接口验证，旧版全书报告和出处仍能读取。

轮转用例同全书专项单独复测时为 7 项通过、轮转 1 项失败。将基线 `c07b1a8` 解包到临时目录并用同一 Python 环境和独立测试库运行该用例，首次通过。以临时 pytest 插件参数化同一用例并在失败时读取时间戳，当前分支 1 次通过、5 次失败，基线 6 次失败。记录显示宿主应用时间比虚拟机数据库快约 20 毫秒，部分用例中作者 B 的应用入队时间因此晚于作者 A 的数据库领取事件时间，既有轮转查询仍先领到 A。本次保留原队列排序。

### 2026-12-31 审核修订验证

使用同版本 Python 和 PostgreSQL。合成输入为两卷「合成潮声.txt」、三章中断稿、「合成千章.txt」和 Chrome 两卷缺角铜钱样本。后端与浏览器证据分别按以下命令产生，日志在本机临时目录 `lullomi-whole-book-review.LABjaTgO`。下表复跑结果与前面的初版记录分别保留。

| 命令或检查 | 本轮实测结果与证据 |
| --- | --- |
| `uv run --locked --offline python -m pytest -q tests/test_whole_book.py tests/test_study_performance.py` | 修订中间版本 49 项通过。千章用例超过 45 秒诊断阈值，输出线程栈后完成。 |
| `uv run --locked --offline python -m pytest -q --tb=short --junitxml="$work/whole-book-final.xml" tests/test_whole_book.py` | 最终专项 10 项通过。独立 PostgreSQL 会话在预览计划计算期间改址并重新授权，旧确认返回 409、零外发。改模型参数后旧报告可读，撤权后不可读。检查零证据不创建任务、空综合无新增用量，以及顶栏归属。千章恢复以模拟时钟跨过初始根租期，成功检查点只调用一次，跨段伏笔两端出处保留。见 `whole-book-final.log` 与 `whole-book-final.xml`。 |
| `uv run --locked --offline python -m pytest -q --tb=short --show-capture=no -o faulthandler_timeout=75 --junitxml="$work/pytest-final.xml"` | 最终全量 725 项通过，无失败或跳过。既有轮转用例本轮通过，队列排序保持不变。见 `pytest-final.log` 与 `pytest-final.xml`。 |
| `PGDATABASE=smoke_lullomi uv run --locked --offline python -m tests.recovery_smoke` | 通过。以临时客户端包装脚本从专用容器调用 PostgreSQL 16.16 的备份和恢复命令。检查转储损坏、实际 pg_restore 失败与重试、恢复后登录和写稿、全书任务暂停期间零外发，以及取消后可重新确认同来源新版。见 `recovery.log`。 |
| Ruff、Django 检查、迁移计划、OpenAPI 重导出和 Web 接口类型重生成 | Ruff 检查、格式、Django 检查通过。无迁移差异和待执行迁移。OpenAPI 和 TypeScript 类型均与快照逐字节一致。 |
| `npm run typecheck`、`npm test`、`npm run build` | 通过，Vitest 48 项。见 `web-final.log`。 |

重启隔离 API 和 Worker 后，在 `apps/lullomi-web` 运行以下命令。Chrome 4 项通过，见 `chrome-final.log`。模拟服务记录到的实际全书提示词未包含逐章复述的「缺角铜钱」或两端短引。分别延迟旧运行的出处定位响应和逐章报告响应，历史切换后的 URL、引文定位及未保存摘编均保留。另核对阅读零调用、双击去重、失联后费用确认和逐章回归。

~~~sh
export WEB_URL=http://127.0.0.1:18503 PLAYWRIGHT_CHANNEL=chrome
npm run test:e2e -- e2e/model.spec.ts --grep '全书分析|拆书只发送选章|跨章伏笔|旧稿预览防换版|拆书跨章情节'
~~~

### 2026-12-31 第二轮审核修订验证

本轮使用 Python 3.13.7 和 Node 24.22.3。合成样本为两卷短书中的「灰蓝陶铃」和石阶引文。以下检查与前一轮隔离 PostgreSQL 和 Chrome 结果分别记录。

| 命令或检查 | 本轮实测结果与证据 |
| --- | --- |
| 在服务目录运行 `.venv/bin/python -m pytest -q tests/test_whole_book.py -k 'mixed_valid or redaction or unpaired_setup or synthesis_redacts or budget_truncation'` | 5 项通过。核对未回收线索入冻结数据、其他结论中的已登记引文过滤、本地结论和短引保留，以及适配器交给模拟 HTTP 传输的综合请求正文。排除无效引用，保留未回收线索标识和出处。见 `lullomi-wb2-backend.LkBQrfRQ/whole-book-offline.log`。 |
| `.venv/bin/python -m pytest -q tests/test_contract.py`、`.venv/bin/python -m pytest -q tests/test_maintenance.py -k 'corrupt_backup or backup_busy'` | 分别 7 项和 8 项通过。维护检查覆盖转储和附件校验、备份占用拒绝。见同目录 `contract.log` 和 `maintenance-offline.log`。 |
| `.venv/bin/ruff check . ../../deploy/native.py`、`.venv/bin/ruff format --check .`、`.venv/bin/python manage.py check` | 通过，Ruff 格式检查覆盖 128 个 Python 文件。Django 使用 `config.test_settings`。 |
| `.venv/bin/python manage.py export_contract "$record/openapi.json"` 后用 `cmp` 比对快照 | 245 条路径、299 个操作，逐字节一致。见同目录 `openapi.json`。 |
| 在 Web 目录运行 `./node_modules/.bin/openapi-typescript ../../doc/api/openapi-v1.json -o "$record/api.d.ts"` 后用 `cmp` 比对，以及 `npm run typecheck`、`npm test` | 接口类型一致，类型检查及 Vitest 48 项通过。见 `lullomi-wb2-web.vwWt8fM7/api.d.ts` 和 `web-offline.log`。 |
| 仓库根目录 `git diff --check`，另查未跟踪文件 | 通过。五个未跟踪文件均为本功能的实现、测试和变更说明。 |

证据目录位于本机临时目录。尝试启动隔离 PostgreSQL 时，沙箱禁止 `initdb` 调用 `shmget`。沙箱外启动的自动审批因代理无法连接上游返回 502，命令没有执行。未连接站点数据库。新旧快照的分段与综合全链路用例、数据库回归和真实备份恢复烟测均待执行。隔离库可用后，在服务目录运行 `.venv/bin/python -m pytest -q tests/test_whole_book.py tests/test_study_performance.py tests/test_analysis.py` 及 `PGDATABASE=smoke_lullomi .venv/bin/python -m tests.recovery_smoke`。烟测核对恢复后旧结果返回 403、重新授权后仍返回 409、逐章报告可读，以及暂停任务可取消并重新确认。未重跑独立 Worker 与浏览器联调，未使用真实模型。前一轮 725 项后端用例和 4 项 Chrome 用例不计入本轮。

本轮无需执行 SQL。升级后，旧全书预览和旧执行任务须从源报告重新确认新版，已完成报告仍适用读取授权规则。旧逐章快照的保守过滤可能一并省略部分与伏笔引文重叠的分析文字。回退沿用下文流程。已恢复环境的连接代次保持递增，不能为回退而还原旧授权。

### 2026-12-31 第三轮审核修订验证

使用 Python 3.13.7、Node 24.22.3 和合成数据。模型目标样本复用连接和授权代次，分别改变主机、同一主机的路径及协议。资料包样本使用第 120 字之后才出现的「灰蓝陶铃」，并将自定义维度设为同一短语。证据在本机临时目录 `lullomi-wb3-test.yA5ecYte/verification`。

| 命令或检查 | 本轮实测结果与证据 |
| --- | --- |
| 服务目录 `.venv/bin/python -m pytest -q tests/test_whole_book.py -k 'mixed_valid or redaction or execution_authorization or complete_source or personal_package_preserves or unpaired_setup or synthesis_redacts or budget_truncation'` | 16 项离线通过。分别核对地址和协议变更、分段与综合模拟 HTTP 正文、默认包与含原件包的打包校验及导入映射、完整包重导和旧截短包的拒绝策略。旧截短报告在构建计划时即被拒绝。见 `backend-final.log`。 |
| `.venv/bin/python -m pytest -q tests/test_contract.py`、`.venv/bin/python -m pytest -q tests/test_maintenance.py -k 'corrupt_backup or backup_busy'` | 契约 7 项和维护离线 8 项通过。见 `backend-final.log`。 |
| `.venv/bin/ruff check . ../../deploy/native.py`、`.venv/bin/ruff format --check .`、`DJANGO_SETTINGS_MODULE=config.test_settings .venv/bin/python manage.py check` | 通过，格式检查覆盖 128 个 Python 文件。 |
| `.venv/bin/python manage.py export_contract "$record/openapi-final.json"`，Web 目录 `./node_modules/.bin/openapi-typescript ../../doc/api/openapi-v1.json -o "$record/api-final.d.ts"` | 用 `cmp` 逐字节比对仓库快照，均一致。OpenAPI 为 245 条路径、299 个操作。 |
| Web 目录 `npm test`、`npm run build -- --outDir "$record/web-dist"` | 48 项单测、类型检查和生产构建通过。Vite 提示不会清空项目外的临时输出目录。见 `web-final.log`。 |
| 服务目录 `.venv/bin/python -m pytest --collect-only -q tests/test_whole_book.py tests/test_study_performance.py tests/test_analysis.py tests/test_handoff.py` | 收集 98 项，包括在首次插入时构造旧快照的用例。收集未执行数据库断言。 |
| 仓库根目录 `git diff --check`，另查未跟踪文件 | 通过。五个未跟踪文件均为本功能的实现、测试和变更说明。 |

隔离 PostgreSQL 的 `initdb` 被沙箱拒绝调用 `shmget`。两次沙箱外启动请求均因自动审批超时未执行。Docker Desktop 无可用套接字，Colima 套接字不可访问。本轮未运行 PostgreSQL 集成、资料包 API 往返、真实整站恢复、独立 Worker 或 Chrome E2E。此前 725 项后端及 4 项 Chrome 结果不计入本轮。隔离库可用后，在服务目录运行 `.venv/bin/python -m pytest -q tests/test_whole_book.py tests/test_study_performance.py tests/test_analysis.py tests/test_handoff.py` 及 `PGDATABASE=smoke_lullomi .venv/bin/python -m tests.recovery_smoke`，再联调 Web。

升级后旧确认和未完成全书任务需要从来源重新预览并确认。已完成全书报告继续按独立读取授权校验。旧服务端可能拒绝带新覆盖字段的含原件资料包，迁移到旧服务端时可用默认包，逐章报告保留既有对读限制。回退时先取消未结束的全书任务，再恢复旧构建。无需执行 SQL。

### 初版 Web 与浏览器

在 `apps/lullomi-web` 使用 Node 24.22.3，`npm run typecheck`、`npm test`（48 项）和 `npm run build` 均通过。Chrome 使用生产 Web 构建、独立 API 和 Worker、隔离 PostgreSQL 与回环模拟模型，实际执行以下 [Playwright 用例](../../../apps/lullomi-web/e2e/model.spec.ts)。

~~~sh
export WEB_URL=http://127.0.0.1:18503 PLAYWRIGHT_CHANNEL=chrome
npm run test:e2e -- e2e/model.spec.ts --grep '全书分析|拆书只发送选章|跨章伏笔|旧稿预览防换版'
npm run test:e2e -- e2e/model.spec.ts --grep '拆书跨章情节'
~~~

两次分别通过 3 项和 1 项。核对进入、刷新、切换和预览时无额外模型调用，双击确认只创建一个任务，失联后费用确认，跨卷出处跳转及摘编。另回归选章、逐章对读、旧版和导出。后端和 Web 结果分别记录于[后端验证记录](../../../doc/15-后端实现与验证记录.md)和 [Web 验证记录](../../../doc/17-Web实现与验证记录.md)。

### 未验证项、兼容性与回退

- 只使用合成稿和模拟模型。真实模型对五个维度的分析质量、真实上下文可用量、供应商账单、其他浏览器、移动实机、全站浏览器回归及生产部署均未验证。
- 旧逐章报告仍可阅读。缺少冻结分片清单的历史格式无法作为全书分析来源。首版不含独立通知入口、全书分析导出或个人资料包迁移。
- 审核前的未发布全书任务没有独立的读取授权快照。旧完成结果无法复核该快照，读取返回 409，可从同一冻结来源重新预览并确认生成新版。未回填这些试验任务的数据。逐章报告不受影响。
- 引文防护验证覆盖已记录短引和识别到的逐章伏笔短语。逐章模型在其他结论中复述未登记的原句时，当前过滤无法识别所有复述。
- 回退前取消未结束的全书分析，再恢复此前的 API、Worker 和 Web 构建。旧应用不显示本次生成的全书结果。逐章报告和数据库版本保持原样，无需执行 SQL。未在生产环境演练回退。
- 交付分支为 `feat/study-whole-book-analysis`。个人 Fork 为 `remixmessi/lullomi-fork`，PR 目标为 `Lullomi/lullomi:main`。
