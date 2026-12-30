# 拆书详情页与按章研读

## 目的与范围

SD-27、SD-05、SD-23，第 4 批，W2-07 任务恢复，U07、U16～U18。按作者确认的整页方案，将书籍入口、任务操作和研读分层。沿用同工作区未提交的中断核对改动，保留会话、既有导航布局、预览确认、报告代次和授权。调整 Web 拆书详情、目录、研读和核对，补充按章的只读查询和测试。无表、数据、索引、初始化或兼容规则变更，无需执行 SQL。

## 验收条件

- 桌面同时看到章节与报告，窄屏切换且保留筛选。千章目录虚拟滚动，可按标题或目录序号搜索，手动查看时不抢滚动。中断直接展示原因、待核对片段和操作，等待请求结束时不放行，重发须明确确认。取消须二次确认。
- GET R/report 和 GET R/progress 新增可选 chapter_key，先核对本人、本书、本次、该版选章。阶段结果按完成顺序分页，正式结论按该章证据筛选，保留全部关联证据和报告级覆盖信息。未选章返回 404。不带参数的语义不变。仅阅读不触发模型。
- 六维或自定义报告支持按章查看、缺口和版本回看、原文对读、位置恢复、笔记保护和当前报告导出。历史、新建与正在查看的任务有明确返回路径。无原件时不得重新分析或展示原文。
- 使用隔离库、合成正文和模拟模型，验证 Web 构建、接口契约与桌面/窄屏交互。保留原任务数据，禁止把示例内容写进正式页面。

## 实现与边界

- [书籍详情](../../../apps/lullomi-web/src/features/library/Study.vue)复用现有山水横幅和导航。[任务条和阅读区](../../../apps/lullomi-web/src/features/library/StudyRun.vue)共用当前进度，核对入口可先于报告就绪。复用[原任务的恢复流程](../study-uncertain-recovery/spec.md)，只在作者确认后续跑。当前待核对章由本代清单确定，回看旧报告时目录以该版缺口为准。
- [目录](../../../apps/lullomi-web/src/features/library/StudyCatalog.vue)使用 [StudyWindow](../../../apps/lullomi-web/src/features/library/StudyWindow.vue) 内部滚动定位。820 px 及以下切换页签。手动滚动暂停跟随，点击定位按钮恢复。报告切换维度后收起目录，返回总览保留筛选。沿用系统的侧栏和组合导航。
- [报告](../../../apps/lullomi-web/src/features/library/StudyReport.vue)按章键查询，保留证据与当前报告代次，导出整版。对读默认定位到所选章，按需展开摘编。缺少证据的结论仍可回到全部选章查看。服务端 [studies.py](../../../apps/lullomi-server/domains/studies.py) 增加两个查询参数。已同步 OpenAPI、Web 类型、接口规范、拆书设计、验收用例和 Web 说明。

## 2026-12-30 验证

在原工作区核对工作目录、分支、已有改动和远端，基线 dd7de99。新建本地分支 feat/study-reading-workspace，保留上一阶段的未提交变更。未提交、推送或改远端。

- 后端使用隔离 PostgreSQL 16.2、Python 3.13.7，命令均经 `uv run --offline --locked` 执行。临时库运行 `python manage.py migrate --noinput`。先验证 [test_study_execution.py](../../../apps/lullomi-server/tests/test_study_execution.py) 的同名章与旧报告，补齐按章过滤后 2 项通过。全量 `python -m pytest -q --tb=short --show-capture=no` 首次因继承浏览器联调用的注册、登录限额，703 通过、1 失败。取消 LULLOMI_REGISTER_LIMIT、LULLOMI_LOGIN_LIMIT 和 LULLOMI_WEB_ROOT 后重跑，704 项通过。
- `ruff check .`、`ruff format --check .`、`python manage.py check`、`python manage.py makemigrations --check --dry-run` 均通过。`python manage.py export_contract <临时文件>` 得到 240 条路径、293 个操作。Web 执行 `npm run api`，另用 openapi-typescript 生成临时类型。两份临时文件经 cmp 与仓库内容一致。
- Web 使用 Node 24.22.3、Chrome，`npm test` 通过 48 项，`npm run typecheck`、`npm run build -- --outDir <临时目录> --emptyOutDir` 及所改 Vue 组件的 Prettier 检查通过。用 Vite 运行[导航断言](../../../apps/lullomi-web/e2e/navigation.spec.ts)。新增千章用例在实现前失败，实现后通过。合成输入 LONG-1049 选中 1040 章，384/1049 片完成，原目录序号 387 待核对。验证 320～1680 px 的 11 档宽度，首屏可核对，无整页横向溢出。修正 821 px 下小卡片标题折行，复核移动页签、手动滚动、延迟接收与定位。合成截图保存在临时目录 capture/study-long.png、study-long-mobile.png 和 study-mid.png，未放入仓库。
- 独立隔离库、同源 API、常驻 Worker 和[本地模拟模型](../../../apps/lullomi-web/e2e/model.spec.ts)，运行 `PLAYWRIGHT_CHANNEL=chrome WEB_URL=http://127.0.0.1:18334 npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读'`。首轮 40 项通过、2 项失败，原断言误选同名的目录和报告元素。限定到报告片号与原文区域后，含手动滚动用例的 43 项通过。另测旧版缺口与当前中断章不同时发现任务条错用旧版章名，改为独立读取当前核对清单。复测 44 项通过。

## 本机运行、兼容性与回退

本机按实机体验要求执行 `./lullomi.sh start`，使用原配置从 site-a 切换到 site-b，未带入隔离测试环境。通过 `curl -fsS` 检查 127.0.0.1:8000 的 /api/v1/health/live、/study、拆书 JS 和 CSS。页面和拆书资源与最终测试构建逐字节一致，API 与 Worker 进程存活，studies.py 和 worker/engine.py 与本地代码一致。运行过 `git diff --check`、`git diff --cached --check` 和 `git status --short --branch --untracked-files=all`，已核对新增文件。

已确认整页交互方向。820 px 分界、保留原导航与使用现有山水图是本次实现选择。旧页面仍可不带参数读取。新版页面需与支持按章读取的 API 配套，否则可能显示未筛选的报告。回退本次交互时应一并恢复 Web、按章参数和对应契约，保留上一阶段的核对与续跑改动，再重新构建启动。如需回退核对能力，另按[恢复说明](../study-uncertain-recovery/spec.md)处理。无结构和初始化变更，不需要升级或回退 SQL。

未读取用户原稿、代替作者核对或操作真实任务，未调用真实模型。未做移动实机、其他浏览器、整站回归、远程发布或生产回退。作者可从拆书列表进入原任务核对，服务商是否处理和扣费以其记录为准。

## 审核修订验收

- 目录随所读报告的冻结覆盖和缺口展示。个人资料包恢复后，即使任务与旧报告代次相同，筛选和片段计数仍须与所读版本一致。任务条继续用实时进度。
- 搜索或手动修改筛选时回到首条。状态筛选的结果条数随进度变化时，保留手动滚动位置，只在列表缩短到当前位置之外时按可滚动范围收缩。
- 阶段阅读转正式报告时保留当前选章。「全部选章」仍可清除范围，路由恢复同一阅读范围。
- 暂停状态轮询发现另一页面已继续任务时，保留正在阅读的报告和未保存摘编。通过显式入口切换到最新进度或报告，并复用原有未保存确认。

## 复审补充验收

- 运行中按章先读后手动暂停，部分报告及刷新后均保留所选章节。
- 当前代报告加载前后，目录都能按实时核对清单筛选「待核对」并打开核对窗口。仅叠加核对标记，片段计数仍使用报告的冻结数据。历史报告不叠加实时标记。
- 仅调整 Web 状态及对应回归。无需变更 API、数据库或执行 SQL。

### 2026-12-30 复审补充验证

- [任务页](../../../apps/lullomi-web/src/features/library/StudyRun.vue)手动暂停时将当前章键保留在阅读状态与 URL，清除旧版和维度定位。当前代报告的目录叠加实时核对清单，已完成片数和历史报告仍采用报告冻结数据。SD-27、SD-05、SD-23，Web 第 4 批 W2-07，涉及 U07、U16～U18。
- 改动前，[暂停联调](../../../apps/lullomi-web/e2e/model.spec.ts)用三章合成稿复现灯塔章选中态在打开部分报告后丢失。[导航回归](../../../apps/lullomi-web/e2e/navigation.spec.ts)模拟后台租约过期及延迟报告，复现报告加载后回港章从「待核对」筛选中消失。修复后核对首次部分报告和刷新请求的章键一致，阅读和刷新未增加模型调用。当前代目录显示回港章 1/2 且可核对，旧版目录显示冻结的 0/2，仍可从任务栏核对当前代。
- 新建隔离 PostgreSQL 库，执行已有 migration，独立 API 和 Worker 只允许回环模拟模型。原演示占用默认模型端口，因此联调使用 18647，保留原端口默认值。未改现有站点和库，未调用真实模型、读取真实稿件或操作真实任务。未重跑后端 pytest、全站浏览器回归、真实服务商与移动实机。
- Node 24.22.3 下运行 `npm test`，48 项通过。`npm run build -- --outDir "$OUT_DIR" --emptyOutDir` 含类型检查，构建通过。OUT_DIR 指向本轮隔离输出目录。生产构建通过本机预览代理与隔离 API 同源联调。设置 `PLAYWRIGHT_MODEL_PORT=18647 PLAYWRIGHT_CHANNEL=chrome WEB_URL=http://127.0.0.1:18337`，运行 `npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读|跳过存疑片段'`，49 项通过。较早的 48 项运行漏选了「跳过存疑片段也须确认其他已计量片段的重发费用」，最终回归包含此项。
- 日志保留在本轮本地隔离目录。修复前为 `followup-model-red.log` 和 `followup-red.log`（其中暂停用例初次因端口占用未执行，另用隔离 API 复现）。最终结果为 `followup-final.log`、`followup-unit-final.log`、`followup-build-final.log`。已核对 `git diff --check`、`git diff --cached --check` 和未跟踪文件。
- 回退本轮时撤回上述组件、两条回归与可选测试端口配置，重新构建 Web。后端、接口和数据库保持原样，无需执行 SQL。原有未提交变更保留。

### 2026-12-30 审核修订复测

- 在独立 PostgreSQL 16.2 和本机 Chrome 上，以三章合成稿复测资料包恢复后旧版缺口、读完正式报告后刷新保留选章、两标签续跑与保存摘编。用 400 章合成响应验证已完成筛选后，进度增加时滚动位置保持。双标签首轮 46 项通过、1 项失败，第二标签沿用专注阅读路由而看不到继续入口。为第二标签打开任务视图后，单项和后续完整回归均通过。
- 在 Web 目录运行 `npm test`、`npm run build -- --outDir "$OUT_DIR" --emptyOutDir`，Web 类型快照比对一致，48 项单测、类型检查和生产构建通过。设置 PLAYWRIGHT_CHANNEL=chrome、WEB_URL=http://127.0.0.1:18334，运行 `npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读'`，47 项通过。
- 在后端目录经 uv run --offline --locked 运行 python -m pytest -q，708 项通过。Ruff、Django 检查、迁移差异和契约复导通过。日志保留在本轮本地隔离目录，分别为 review-py-full.log、review-server-check.log、review-web-check.log、review-final-chrome.log。截图为 study-review-workspace.png、study-review-confirmation.png，位于本次会话的可视化目录。已核对 Git 差异和新增文件。
- 本次保留既定布局。跨标签切换由作者主动操作，等待在途响应时每两秒检查，其他暂停或失联状态每六秒检查。为作者另建隔离体验站点的四章合成任务。未切换或重启原站点，未使用真实稿件、模型或账单。未测移动实机、独立设备、其他浏览器、全站浏览器回归和生产回退。撤回审核修订时恢复本次目录、虚拟列表、阅读范围和跨标签处理的差异及对应测试，重建 Web。费用规则按[恢复说明](../study-uncertain-recovery/spec.md)与后端一起回退。无需执行 SQL。
