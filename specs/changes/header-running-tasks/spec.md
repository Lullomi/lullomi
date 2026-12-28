# 顶栏任务悬浮窗

## 目的与范围

SD-05，Web 第 2 批，U07、P01，第二版 44、47。按本次作者要求，把顶栏直达任务中心的链接改为就地展开的按钮。「更多」承接原有任务列表地址及已选作品参数。通知继续直达通知页。沿用 W2 的任务状态，不改变工作流执行、任务控制、已读状态或路由离开保护。

现有作品列表按单一分支读取，不能覆盖其他作品、拆书和未建书的策划。增加只读的 `GET /me/running-tasks` 供悬浮窗一次读取当前作者的运行摘要。只展示 running，区别于任务中心「进行中」同时包含 queued 的筛选。同步接口契约、生成类型、交互文档、回归与交付记录。不改数据库结构或初始数据，无需执行升级 SQL。

## 验收条件

- 点击「任务」不改地址、正文输入和选中页，无蒙层。打开时加载并定期更新，再点按钮、点外部、失焦、按 Esc 或换页可收起。收起后停止读取，过期响应不影响再次打开。
- 摘要按会话归属和有效父级过滤，仅显示运行中的任务与可见标题。未登录拒绝，跨账号、已回收来源、排队、暂停和终态均不展示。读取不启动任务或模型调用。
- 读取中、空结果和失败可分辨，失败可重试。宽窄屏均可点「更多」打开原任务列表，通知和任务保持唯一选中。保留搜索与账号菜单行为。

## 验证记录

2026-12-28，基线 ccf2f6c。macOS ARM64，Python 3.13.7、Node 24.22.3、Chrome。只用合成数据。后端命令在 apps/lullomi-server 下运行，Web 命令在 apps/lullomi-web 下运行。T 为仓库外本次临时目录，WEB_URL 指向本机隔离站点。

### 后端与契约

- 从本机缓存解包 PostgreSQL 16.14，恢复包内动态库软链接，使用 `initdb`、`pg_ctl` 和 `createdb` 建立仅用私有 Unix socket 的临时实例。空库执行 `uv run --locked python manage.py migrate --plan` 和 `migrate --noinput`，仅应用已有迁移。未访问正式库。
- [任务查询](../../../apps/lullomi-server/domains/tasks.py)与[投影](../../../apps/lullomi-server/common/projections.py)只返回任务标识、类型和可见标题。[专项用例](../../../apps/lullomi-server/tests/test_acceptance.py)用「灯下」「航线」与未建书对话。首次 `uv run --locked python -m pytest -q tests/test_acceptance.py -k running_tasks -x` 因接口不存在返回 404。实现后去掉 -x，5 项通过。全量 `uv run --locked python -m pytest -q --tb=short` 601 项通过。
- `uv run --locked ruff format --check .`、`uv run --locked ruff check .`、`uv run --locked python manage.py check`、`uv run --locked python manage.py makemigrations --check --dry-run` 均通过。用 `uv run --locked python manage.py export_contract "$T/check.json"` 与 [OpenAPI](../../../doc/api/openapi-v1.json) 比对。237 条路径、290 个操作、387 个模型，运行时 JSON 一致，未登录 GET 返回 401。Web 两次 `npm run api` 的生成类型一致。

### 浏览器与构建

- [App.vue](../../../apps/lullomi-web/src/app/App.vue) 挂载 [HeaderTasks.vue](../../../apps/lullomi-web/src/features/library/HeaderTasks.vue)，与 TaskCenter.vue 共用 taskKind.ts。合成样本「渡口」「海岸」验证长标题与刷新。Vite 改前用例找不到按钮，改后复测发现通知页「更多」也标为当前页，移除链接的自动选中标记后通过。格式化后多行重试表达式导致首次生产构建失败，改为独立处理函数后通过。
- `npm test` 40 项通过。`npm run typecheck` 和 `npm run build -- --outDir "$T/dist" --emptyOutDir` 通过。以该构建启动同源 `python -m uvicorn config.asgi:application` 与独立 `python manage.py worker`。模型仅使用本机回环服务。
- `PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/model.spec.ts e2e/navigation.spec.ts e2e/search.spec.ts e2e/viewport.spec.ts --grep '问这本书只查截止章内定稿|生成中可读片段|navigation.spec.ts|顶栏展开|书架和任务页'` 通过 35 项。[模型用例](../../../apps/lullomi-web/e2e/model.spec.ts)验证「雾港」两项运行与第三项排队，另测问答任务详情与通知已读。导航与顶栏搜索模拟 API。
- `PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts --grep '任务悬浮窗' --repeat-each=3` 通过 12 次。[断言](../../../apps/lullomi-web/e2e/navigation.spec.ts)覆盖输入保留、通知选书、5 秒刷新、关闭停读、迟到结果、空列表、503 重试、Esc 回焦和菜单互斥。用 Playwright 在 320、390、481、768、821、1024、1081、1440 px 查看「归航」和「长夜来信」合成摘要，悬浮窗及「更多」在视口内，无整页横向溢出。
- `git diff --check`、`git diff --cached --check` 及未跟踪文件检查通过。临时服务、Worker 和数据库均已停止。交付记录见[后端](../../../doc/15-后端实现与验证记录.md)与 [Web](../../../doc/17-Web实现与验证记录.md)。

### 兼容性与回退

先更新 API 再部署 Web。旧 API 缺少摘要时会显示加载失败，「更多」仍可用。悬浮窗按账号展示，原任务列表仍按作品查看。列表内容按轮询刷新，可能略晚于实际执行状态。回退时先恢复旧 Web 构建，再恢复后端和快照，无需执行 SQL。未做全站浏览器回归、实机触控、真实模型或生产部署，后续按 P01 复核触屏交互。

## 审核修订范围与验收条件

关联 SD-05、SD-22、SD-03，U07、U15、P01。沿用 Web 第 2 批和 W2。无数据库或初始化数据变化，无需执行 SQL。

- P1 只让当前标签尚未同步的正文阻止该编辑页卸载，主动退出仍检查所有标签。其他标签收到登录、退出广播时立即锁定并撤销摘要读取，原作者重新认证后才恢复。为覆盖 Cookie 先于广播变化的情况，GET /me/running-tasks 增加预期作者校验，最终归属始终由会话决定。错配不返回任何任务信息。同步契约、生成类型和服务端回归。
- P2 首次读取和定时刷新收到 401 都应锁定并卸载编辑页。仅在当前标签内存中暂存未保存的表单，按已认证作者和编辑位置隔离，恢复后仍有离开保护。验证其他作者看不到输入、原作者重登可继续编辑、未写入浏览器持久存储、不自动提交。排除口令和模型密钥，沿用正文专用保护。
- P3 窗口失焦、文档隐藏均收起悬浮窗，清理定时器和在途请求。回到前台须主动打开。验证失效响应不影响新会话。

三标签联调补充验收。浏览器已有乙的会话时，甲从锁定页重新登录需要一次成功。登录时 Django 会清空其他账号的会话，设备登记必须使用新会话标识。核对同一客户端换回甲后 GET /me 及运行摘要的归属。沿用登录协议与原有设备表，不改变数据库结构，无需执行 SQL。

### 2026-12-28 审核修订验证

环境与基线同上。隔离 PostgreSQL 16.14 使用新建的临时实例和空库，运行已有迁移。只用合成作者、样书「雾港」和回环模型。使用 Node 24.22.3。初轮记录保留，本节记录修订后的结果。

- [会话](../../../apps/lullomi-web/src/shared/session.ts)区分本页正文与其他标签的待同步标记。实际持有正文的标签同步或下载后补锁。其他页立即锁定。[悬浮窗](../../../apps/lullomi-web/src/features/library/HeaderTasks.vue)同步清空任务、取消请求和计时器。[HTTP](../../../apps/lullomi-web/src/shared/http.ts)在错误响应处理前核对取消状态。作者不匹配时按会话失效处理。窗口失焦、页面隐藏复用收起清理逻辑。
- 同一标签的表单恢复只保留显式列出的字段。按作者和地址区分，关联内容按资源标识或版本核对。恢复一次后移除，主动退出清除该作者的暂存。覆盖 AI 工具下的技能、文风、智能体、工作流、模型连接，建书与策划对话、作品设置、章节交接和拆书摘编。相关组件在 [ai](../../../apps/lullomi-web/src/features/ai/)、[books](../../../apps/lullomi-web/src/features/books/)、[story](../../../apps/lullomi-web/src/features/story/) 和 [StudyReport.vue](../../../apps/lullomi-web/src/features/library/StudyReport.vue)。不缓存编辑页实例、不重发写请求、不保留登录密码和模型密钥。刷新、关闭标签或跨设备无法恢复这类表单。正文仍走原有副本机制。
- [后端](../../../apps/lullomi-server/domains/tasks.py)先比对必填的 expected_author_id 与当前会话，缺失 422、会话过期 401、作者不符 409 session_changed。换账号时 [登录](../../../apps/lullomi-server/domains/accounts.py)先创建新会话，再登记设备。[后端专项](../../../apps/lullomi-server/tests/test_acceptance.py)修订前分别复现错配返回 200 和换回原作者登录后 GET /me 返回 401。修订后 `uv run --locked python -m pytest -q tests/test_acceptance.py -k running_tasks --tb=short` 7 项通过。
- 初次全量 pytest 误带浏览器专用注册限额，注册限流用例失败。移除联调环境覆盖后重跑，新增登录回归后的最终 `uv run --locked python -m pytest -q --tb=short` 603 项通过。Ruff 格式、静态检查、Django check、makemigrations --check --dry-run 均通过。按上文命令再次导出契约、比对运行时 JSON 和重复生成的类型，结果一致，仍为 237 条路径、290 个操作和 387 个模型。
- [导航用例](../../../apps/lullomi-web/e2e/navigation.spec.ts)修改前复现跨标签登录和退出后仍读、未传作者、两种 401 后输入丢失、两种失焦后仍展开，另复现六类表单丢失以及登录、资料归属不符。修正组件语法后 `npm run typecheck`、`npm test`（40 项）、`npm run build -- --outDir "$T/dist" --emptyOutDir` 通过。以构建产物启动同源 ASGI 和独立 Worker。运行时用 Chrome，WEB_URL 指向隔离服务，Playwright 的 --output 均在临时目录。失焦与隐藏用例由浏览器内派发事件。跨标签使用同一浏览器上下文的真实 BroadcastChannel。
- [三标签联调](../../../apps/lullomi-web/e2e/author.spec.ts)阻断一个标签的正文 PUT，另一个编辑技能，第三个登录新作者。首次换回原作者时设备会话未匹配，重启加载修订后的 API 并以 --repeat-each=2 复测两次通过。正文可下载后锁定，技能由原作者找回。清除合成会话后另测首次 401 恢复书名、交接摘要，以及定时 401 恢复技能正文、参考文本并手动保存第 2 版。

生产构建的定向回归分两组通过 71 项和 6 项，第二组新增轮询恢复参考资料用例。悬浮窗专项 18 项各重复 3 次，54 次通过。以下保留当次筛选，后加的参考资料用例现也匹配第一组文件名。

~~~sh
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/author.spec.ts e2e/model.spec.ts e2e/navigation.spec.ts e2e/search.spec.ts e2e/viewport.spec.ts e2e/offline.spec.ts e2e/serial.spec.ts e2e/planning.spec.ts e2e/model-settings.spec.ts e2e/recovery.spec.ts --grep '问这本书只查截止章内定稿|生成中可读片段|navigation.spec.ts|顶栏展开|书架和任务页|author.spec.ts|离线新章原卷|断网组词|交接只复用|planning.spec.ts|model-settings.spec.ts|recovery.spec.ts' --output "$T/suite"
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/author.spec.ts e2e/exchange.spec.ts e2e/agentManagement.spec.ts e2e/model.spec.ts --grep '任务悬浮窗轮询失效|技能 ZIP|工作流导出|智能体只显示一次|拆书只发送选章|重新分章后选自定义模板' --output "$T/extra"
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts --grep '任务悬浮窗' --repeat-each=3 --output "$T/repeat"
~~~

本次涉及的摘要接口仍处于同一未发布变更。联调时先部署带作者核验的后端，再部署同版 Web。旧版草案请求缺少参数时会收到 422。回退时恢复基线 Web、API、生成类型和快照，不清理正文缓存，不执行 SQL。未做全站、真实触屏、系统级切换应用、真实模型或生产发布验证。未逐项模拟全部表单的锁定及服务器换版冲突。后续可在目标设备补测失焦、触摸和输入法。临时 ASGI、Vite、Worker、数据库均已停止，测试目录已移除。已检查未跟踪文件、`git diff --check` 与 `git diff --cached --check`。

## 二次复审修订范围与验收条件

沿用顶栏任务的 Web 第 2 批变更，补测 SD-01、SD-05、SD-19、SD-22、SD-23 的建书、策划对话及模型管理。仅调整本标签会话锁定后的恢复和手动重试，不改变 API、任务执行、数据库或初始化数据，无需执行 SQL。

- 新书与已有作品的对话恢复后重新核对作者、模型、连接、地址版本、模型版本和授权。保留本轮检索、压缩及参考选择。失效时阻止发送并提示重新选择，不隐式切换模型。
- 未收回执的建书、引导保存和对话提交按作者、操作目标和请求内容保留幂等键，明确成功后释放。相同请求由作者手动重试才复用，内容变化使用新键。恢复本身不提交。
- 问题与策划草案分别恢复，按作者修改的字段及锁定项合并。锁定期间服务器生成的内容保留，同字段冲突交由作者确认。
- 已有模型配置弹窗按连接和模型标识、版本与授权核对后恢复输入。换版或撤权时不得覆盖新配置。保留离开确认且不保存密钥。
- 先以合成数据在浏览器复现，再复测上述路径及悬浮窗打开、关闭和跳转。记录运行命令、范围、结果与限制。

### 2026-12-28 二次复审验证

基线仍为 ccf2f6c。保留此前悬浮窗、摘要 API、作者校验和退出锁定的改动。本轮调整 Web 恢复与手动重试，不改变模型调用协议或工作流。使用合成作者、样书「归航」「渡口」、模拟参考与本机回环模型。没有数据库变更，无需执行 SQL。

- [策划模型](../../../apps/lullomi-web/src/features/books/usePlanningModels.ts)区分初次进入与已恢复的选择。核对当前作者、连接 ID、地址版本、模型 ID、模型版本、账号外发和地址授权。失效时清空选择，刷新后仍需作者选定。[已有作品对话](../../../apps/lullomi-web/src/features/books/Discussion.vue)另核对参考 ID 与版本，不暂存作品授权勾选。
- [新书讨论](../../../apps/lullomi-web/src/features/books/NewDiscussion.vue)分开恢复问题、本轮选项、纪要与草案差异。只合并作者动过的字段和锁定状态。同一字段发生冲突时提示选择。对话详情首次读取失败时暂存继续保留，手动刷新成功后再恢复。
- [建书](../../../apps/lullomi-web/src/features/books/CreateBook.vue)与两个对话入口共用[未确认请求记录](../../../apps/lullomi-web/src/features/books/usePlanningRequests.ts)。按作者、页面、操作路径和请求内容保留请求键，回执成功后移除。锁定项使用固定顺序。组件卸载时取消等待中的请求，不自动重发。记录与普通表单相互独立，作用范围仍为同一标签内存，浏览器刷新、关闭或主动退出均不保证恢复。没有新增长期存储。
- [连接详情](../../../apps/lullomi-web/src/features/ai/ConnectionDetail.vue)与[模型管理](../../../apps/lullomi-web/src/features/ai/Models.vue)纳入已有模型的弹窗编辑。用重新读取的连接和模型匹配标识、版本及授权，匹配失败时显示提示并保留线上配置。不暂存服务密钥。

检查命令沿用本说明顶部的工作目录与临时目录约定。Python 3.13、Node 24.22.3、Chrome。重新使用本地缓存的 PostgreSQL 16.14 在私有 socket 上初始化空库，只运行已有迁移。API、Worker 及浏览器均连接本次隔离环境。

- 运行 `uv run --locked python manage.py migrate --plan`、`migrate --noinput`、Django check、makemigrations --check --dry-run、Ruff 静态和格式检查，均通过。运行 `uv run --locked python -m pytest -q tests/test_acceptance.py -k running_tasks --tb=short` 通过 7 项，全量 `uv run --locked python -m pytest -q --tb=short` 通过 603 项。重新 export_contract 与 JSON 比对一致，237 条路径、290 个操作。使用本地 openapi-typescript 将类型生成到临时目录，cmp 与仓库声明一致。
- [浏览器模拟](../../../apps/lullomi-web/e2e/navigation.spec.ts)使用 Vite 和模拟 API。最初的 16 项在修改前全部复现异常，修正后通过。随后加入详情暂不可读、逆序锁定和同名建书跨账号用例，前两项失败，修正后 19 项各重复两轮均通过。再加入参考换版，修正前失败、修正后通过。已有模型配置弹窗阻挡顶栏，使用浏览器内的会话失效事件验证卸载与重登。
- `npm run typecheck`、`npm test`（15 个文件、40 项）、`npm run build -- --outDir "$T/final" --emptyOutDir` 通过。以同源生产构建、ASGI、独立 Worker 和回环模型执行 [回执联调](../../../apps/lullomi-web/e2e/model.spec.ts)。服务端完成 POST 后拦截回执，清除合成会话并点「任务」，401 后登录原作者，确认手动重试复用原键，只创建一本书且策划只调用一次。首轮生产构建对此场景重复 2 次均通过，定向回归 109 项通过。第二次构建另测 1440 和 390 px 的合成运行摘要，悬浮窗与「更多」完整可见。

~~~sh
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts --grep '锁定恢复' --repeat-each=2 --output "$T/edge2"
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/model.spec.ts --grep '任务悬浮窗 401 后手动核对' --repeat-each=2 --output "$T/real"
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts e2e/planning.spec.ts e2e/model-settings.spec.ts e2e/author.spec.ts e2e/model.spec.ts e2e/search.spec.ts e2e/viewport.spec.ts --grep '锁定恢复|任务悬浮窗|策划|手写直发|流式回复切换|删除原对话|生成中可读片段|问这本书只查截止章内定稿|navigation.spec.ts|planning.spec.ts|model-settings.spec.ts|author.spec.ts|顶栏展开|书架和任务页' --output "$T/final-chrome"
~~~

增加参考换版和读取失败重试场景后，第二次构建的回归为 111 项通过、2 项失败。首次读取进度失败时无法继续输入，登录后详情不可读时也无法立即看到原问题。原实现为防止迟到的恢复覆盖输入，在详情缺失时禁用了问题框。修订后问题独立恢复，可在读取失败时继续编辑。刷新成功只恢复本轮模型、选项和草案修改，不回写旧问题。补测刷新前更改问题、刷新后保留新输入。下列命令在 Web 目录执行，WEB_URL 指向使用 verified 目录的同源 ASGI，模型相关用例使用回环端口 18646。

~~~sh
npm run build -- --outDir "$T/verified" --emptyOutDir
npm test
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts e2e/planning.spec.ts e2e/model-settings.spec.ts e2e/author.spec.ts e2e/search.spec.ts e2e/viewport.spec.ts --grep '锁定恢复|任务悬浮窗|策划|手写直发|流式回复切换|删除原对话|生成中可读片段|问这本书只查截止章内定稿|navigation.spec.ts|planning.spec.ts|model-settings.spec.ts|author.spec.ts|顶栏展开|书架和任务页' --output "$T/verified-ui"
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/model.spec.ts --grep '任务悬浮窗|策划|手写直发|流式回复切换|删除原对话|生成中可读片段|问这本书只查截止章内定稿' --output "$T/verified-model"
~~~

最终生产构建的两组 Chrome 定向回归分别通过 83 项和 30 项，共 113 项。其中 20 项专测锁定恢复。此前两项失败均在本轮通过。类型检查、构建和 40 项前端单测通过。核对 Git 未跟踪文件、文件尾空白、`git diff --check` 与 `git diff --cached --check`。本机 Vite、ASGI、Worker、回环模型和临时数据库均已停止。

本轮只覆盖相关页面和指定异常，未做全站、真实模型、触屏设备或生产部署验证。窗口失焦和页面隐藏由浏览器内事件模拟。后续可在目标设备验证系统失焦与触屏操作。单独回退本轮时恢复此前 Web 表单、策划提交及配套测试，重新构建 Web。整个功能回退顺序沿用前述记录，无需 SQL。

### 复审跟进 · 切换策划对话时保留本轮输入

目的与范围为顶栏任务读取引起锁定时保护新书与已有作品的策划输入。沿用本变更的需求和批次，限 Web 策划对话、必要的父级恢复判断、浏览器回归和说明。无数据库或接口变化，无需执行 SQL。

- 切回原对话遇到 503，刷新成功后实际提交仍使用作者指定的模型、检索与压缩设置。读取失败期间可编辑问题。
- 加载中发生会话锁定，原作者重新登录后各对话问题仍独立。只有有效请求读到匹配的详情后才消费目标暂存。404 回到新对话时保留新对话自己的输入。
- 仅调整模型、检索、压缩或参考时也能恢复，重新核对模型和参考版本及授权。未填写问题时不能预览或发送，不自动外发。

### 2026-12-28 第三次复审验证

SD-05、SD-19、SD-22、SD-23，Web 第 1、2、4 批，U02、U07、U15、P01。沿用任务运行摘要和模型外发规则，不改工作流、服务端接口或数据库。本轮没有新增 SQL，已安装的站点无需执行 SQL。

- [新书对话](../../../apps/lullomi-web/src/features/books/NewDiscussion.vue)按对话分开暂存问题、待发索引和发送设置，新对话与另聊分支使用独立位置。读取失败时问题仍可编辑。详情返回后先核对当前请求和对话 ID，再恢复设置、应用草案差异，不覆盖继续编辑的问题。目标不存在时只回到新对话。会话锁定时保留其他对话的输入，即使当前详情尚未返回。
- [已有作品](../../../apps/lullomi-web/src/features/books/Discussion.vue)和[创作入口](../../../apps/lullomi-web/src/features/books/CreateBook.vue)区分需要暂存的设置和离开时需确认的文字修改。仅选择模型、关闭检索、选择压缩或引用方案也能在原作者重登后恢复。保留原有版本和授权校验。空问题不可预览或发送，临时外发勾选不恢复。
- [Chrome 回归](../../../apps/lullomi-web/e2e/navigation.spec.ts)使用合成对话「渡口对话」、模型 a 和 b。在 Vite 上，首次新增 5 项全部复现。503 后刷新实际提交为模型 a 和开启检索，读取中锁定后问题为空，404 后旧问题覆盖新对话，另两项丢失纯设置修改。实现时已有作品下拉框一度重复绑定 change，Vite 解析失败。合并事件处理并保留切换模型时清除勾选，重新执行 25 项均通过。扩展至 11 项切换用例后全数通过，覆盖不匹配的详情、503 后再锁定并换版、从自由创作切入和单项设置。模型、版本、检索和压缩按手动发送时的 POST 请求体核对。
- Node 24.22.3、Chrome、Python 3.13。复用本机离线缓存，使用 PostgreSQL 16.14 新建隔离测试库，私有 Unix socket，仅执行现有迁移。后端目录运行 Django check、migrate --plan、migrate --noinput、makemigrations --check --dry-run、Ruff 检查与格式检查。运行 `uv run --locked python -m pytest -q --tb=short` 通过 603 项。export_contract 与仓库 JSON 一致，237 条路径、290 个操作。用 openapi-typescript 在临时目录生成类型，与 src/shared/api.d.ts 比对一致。
- Web 目录执行以下命令。前两条使用本机 Vite 和合成响应。生产构建在临时目录，WEB_URL 切到同源 ASGI，独立 Worker 使用回环模型。浏览器联调只提高隔离站点的登录与注册限额。

~~~sh
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts -g '策划切换|锁定恢复' --output "$T/fixed"
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts -g '策划切换' --output "$T/edges"
npm run typecheck
npm run build -- --outDir "$T/verified" --emptyOutDir
npm test
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts e2e/planning.spec.ts e2e/model-settings.spec.ts e2e/author.spec.ts e2e/search.spec.ts e2e/viewport.spec.ts --grep '锁定恢复|任务悬浮窗|策划|手写直发|流式回复切换|删除原对话|生成中可读片段|问这本书只查截止章内定稿|navigation.spec.ts|planning.spec.ts|model-settings.spec.ts|author.spec.ts|顶栏展开|书架和任务页' --output "$T/ui"
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/model.spec.ts --grep '任务悬浮窗|策划|手写直发|流式回复切换|删除原对话|生成中可读片段|问这本书只查截止章内定稿' --output "$T/model"
~~~

生产构建的类型检查、构建和 40 项前端单测通过。两组 Chrome 定向回归分别通过 94 和 30 项，共 124 项，包含 11 项本次新增用例、20 项锁定恢复用例。跨账号和未同步正文见[作者联调](../../../apps/lullomi-web/e2e/author.spec.ts)，流式切换、分支、删除、回执中断见[模型联调](../../../apps/lullomi-web/e2e/model.spec.ts)。[导航回归](../../../apps/lullomi-web/e2e/navigation.spec.ts)中的 401、404、503、详情错配和版本变化使用模拟响应。核对未跟踪文件、行尾空白、git diff --check 和 git diff --cached --check。临时服务、Worker 和隔离数据库均已停止。

未执行全站浏览器套件、真实触屏、实际模型外发或生产发布。输入仍只保存在同一标签页内存中，整页刷新或关闭标签后无法恢复。建议上线前在目标移动设备上检查触屏收起操作。单独回退本轮时恢复三个策划组件及配套用例并重新构建 Web。整个功能仍按前述顺序回退，无需执行 SQL。

### 复审跟进 · 锁定恢复时保留最新作品资料，清理已删除对话的暂存

沿用 SD-05、SD-19、SD-22、SD-23 和 Web 第 1、2、4 批。限创作入口、引导策划恢复、新书对话和配套测试与记录。无数据库或接口变化，无需执行 SQL。

- 只改对话设置后重新登录，恢复入口和选项，已有作品的基本信息、引导策划与保存基准使用刚读取的版本。修改其他字段后检查实际保存请求。
- 引导策划只合并作者本地改动，保留服务端其他字段、锁定和步骤。同一字段冲突由作者确认。新书输入和未确认请求的幂等重试仍然有效。
- 当前目标明确返回 404 时仅移除其暂存。新对话及其他对话输入独立，清空最后的有效输入可直接离开。503、详情 ID 不匹配和过期响应不得清除暂存。

### 2026-12-28 第四次复审验证

SD-05、SD-19、SD-22、SD-23，Web 第 1、2、4 批，U02、U07、U15、P01。顶栏「任务」就地显示运行摘要，点「更多」进入任务列表。此次只改会话锁定后的策划恢复和已删除目标的清理，工作流、接口和数据库结构均未变化，无需执行 SQL。

- [创作入口](../../../apps/lullomi-web/src/features/books/CreateBook.vue)分别暂存入口状态、新书的可编辑资料和引导修改。已有作品资料与已保存基准取自本次读取。[引导合并](../../../apps/lullomi-web/src/features/books/planning.ts)按字段、锁定和步骤合并，冲突时由作者确认。无服务器锁定变化时保留原请求顺序。[新书对话](../../../apps/lullomi-web/src/features/books/NewDiscussion.vue)在确认当前目标不可用时清除对应暂存，其他输入不受影响。
- [导航回归](../../../apps/lullomi-web/e2e/navigation.spec.ts)用合成书「渡口」与「海风」、模型 a 与 b，在本机 Vite 上先跑 5 项，全部复现。旧书名和旧目标读者盖住新值，同字段更新没有提示，404 后重登并清空新对话仍有离开提醒。修改后这 5 项与另 5 项详情、重试测试通过，另测 404 时其他对话仍有草稿。核对引导保存的 POST 请求体及两种冲突选择。[引导单测](../../../apps/lullomi-web/tests/planning.test.ts)首次新增测试发现服务器已变更锁定顺序时仍会重排，改为保留新版顺序后通过。
- [双会话联调](../../../apps/lullomi-web/e2e/author.spec.ts)用 Chrome 的两个独立会话和同一合成作者。甲只选参考，清除甲的 Cookie，点「任务」使摘要实际返回 401。乙在甲锁定期间把「旧渡口」改名为「新渡口」，把灵感改为「新灯塔」并锁定。甲重新登录后仍保留原参考、最新资料与锁定，填写目标读者并保存，再打开作品核对。首次和重复两次均通过。此用例在首组 99 项浏览器测试启动后加入，单独统计。
- Node 24.22.3、Python 3.13、PostgreSQL 16.14。使用离线缓存启动临时空库，只有私有 Unix socket，密钥和文件在临时目录。后端执行下列检查，Django 无待生成迁移，Ruff 及格式通过，pytest 603 项通过，契约快照 237 条路径、290 个操作和生成类型比对一致。

~~~sh
uv run --locked python manage.py check
uv run --locked python manage.py migrate --plan
uv run --locked python manage.py migrate --noinput
uv run --locked python manage.py makemigrations --check --dry-run
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python manage.py export_contract "$T/api.json"
cmp ../../doc/api/openapi-v1.json "$T/api.json"
../lullomi-web/node_modules/.bin/openapi-typescript "$T/api.json" -o "$T/api.d.ts"
cmp ../lullomi-web/src/shared/api.d.ts "$T/api.d.ts"
uv run --locked python -m pytest -q --tb=short
~~~

在 Web 目录设置 PLAYWRIGHT_CHANNEL=chrome。以下前三组使用本机 Vite，生产构建后 WEB_URL 使用本机同源 ASGI。独立 Worker 仅配置回环模拟模型，注册和登录限额仅在隔离站点调高。临时目录 T 在仓库外。

~~~sh
npm run test:e2e -- e2e/navigation.spec.ts --grep '只改对话设置|引导合并|引导同字段|已删除目标' --output "$T/red" --timeout=15000
npm run test:e2e -- e2e/navigation.spec.ts --grep '只改对话设置|引导合并|引导同字段|已删除目标|引导丢回执|建书丢回执|详情 ID 不符|详情 503' --output "$T/green" --timeout=20000
npm run test:e2e -- e2e/navigation.spec.ts --grep '404 只清除' --output "$T/other"
npm run typecheck
npm test
npm run build -- --outDir "$T/verified" --emptyOutDir
node_modules/.bin/prettier --check --no-semi --single-quote --print-width 100 src/features/books/planning.ts tests/planning.test.ts
npm run test:e2e -- e2e/navigation.spec.ts e2e/planning.spec.ts e2e/model-settings.spec.ts e2e/author.spec.ts e2e/search.spec.ts e2e/viewport.spec.ts --grep '锁定恢复|任务悬浮窗|策划|手写直发|流式回复切换|删除原对话|生成中可读片段|问这本书只查截止章内定稿|navigation.spec.ts|planning.spec.ts|model-settings.spec.ts|author.spec.ts|顶栏展开|书架和任务页' --output "$T/ui"
npm run test:e2e -- e2e/model.spec.ts --grep '任务悬浮窗|策划|手写直发|流式回复切换|删除原对话|生成中可读片段|问这本书只查截止章内定稿' --output "$T/model"
npm run test:e2e -- e2e/author.spec.ts --grep '锁定前只选参考' --output "$T/wizard" --timeout=18000
npm run test:e2e -- e2e/author.spec.ts --grep '锁定前只选参考' --output "$T/wizard" --timeout=18000 --repeat-each=2
~~~

本轮类型检查、生产构建、两份 TypeScript 文件格式、15 个文件的 43 项 Vitest 均通过。Chrome 生产构建共 130 项定向用例通过，含首组 99 项、模型组 30 项、单独的双会话 1 项，重复执行不另计。导航模拟中 24 项锁定恢复、12 项策划切换通过。三标签同源联调确认两项运行、一项排队时只列两项，点击「更多」后可管理排队任务。已核对 git diff --check、git diff --cached --check、git status --short --branch --untracked-files=all 与新增文件行尾空白。临时 Vite、ASGI、Worker 和隔离数据库已停止。

仍仅支持同标签内存恢复，关闭或整页刷新会丢失临时输入。未跑全站浏览器套件、真实触屏、真实模型或生产部署。上线前可按 P01 在目标设备核对收起与触屏操作。仅回退本轮时恢复 CreateBook.vue、NewDiscussion.vue、planning.ts 及配套用例和说明，重建 Web。整体回退沿用前述顺序，不涉及 SQL。

### 复审跟进 · 本页锁定与服务器删除同一引导字段

沿用 SD-05、SD-19、SD-22、SD-23，Web 第 1、2、4 批和 U02、U07、U15。范围仅限 mergeGuide 合并逻辑及回归验证。无接口、工作流或数据库变更，无需执行 SQL。

已保存的「一句话灵感」在本页只新增锁定，锁定会话期间由另一端删除。原作者重新登录后，选择本页应恢复原文和锁定并显示尚未保存，选择服务器应继续保持删除且无需保存。其他字段的最新内容和锁定不受影响。核对实际提交及未修改的保存基准。

### 2026-12-28 第五次复审验证

[引导合并](../../../apps/lullomi-web/src/features/books/planning.ts)在作者确认保留本页新增锁定且服务端已删除同一字段时恢复原文，再应用锁定。[单测](../../../apps/lullomi-web/tests/planning.test.ts)核对两种选择的内容、锁定、步骤和保存基准。[导航回归](../../../apps/lullomi-web/e2e/navigation.spec.ts)使用合成「渡口的灯」和任务摘要 401 触发锁定。选择本页后核对保存请求中的灵感、锁定和服务端更新的目标读者。选择服务器后核对删除、已保存标记及点击保存并退出时无新增保存请求。

在 Web 目录使用 Node 24.22.3。浏览器使用本机 Chrome，临时目录 T 位于仓库外。修复前在 Vite 开发服务运行前两条命令，均仅在选择本页的场景复现字段为空。修复后定向单测 8 项、定向浏览器 2 项及下列全量单测与导航回归通过。

~~~sh
node_modules/.bin/vitest run tests/planning.test.ts
npm run test:e2e -- e2e/navigation.spec.ts --grep '只锁定而服务器删除文字' --output "$T/red"
npm test
node_modules/.bin/prettier --check --no-semi --single-quote --print-width 100 src/features/books/planning.ts tests/planning.test.ts
npm run build -- --outDir "$T/verified" --emptyOutDir
npm run preview -- --host 127.0.0.1 --port 19271 --strictPort --outDir "$T/verified"
WEB_URL=http://127.0.0.1:19271 PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts --output "$T/navigation"
~~~

15 个文件的 45 项 Vitest、类型检查、生产构建及完整导航文件的 83 项 Chrome 用例通过。生产构建由本机预览服务提供。核对 Git 工作区、暂存区和未跟踪文件的行尾空白。本轮未重跑 pytest、后端集成、真实多标签联调或全站浏览器套件。回退本轮时撤回 `mergeGuide` 的条件修改及配套测试和记录，重新构建 Web。无需执行 SQL。
