# 内置拆书智能体「析墨」

第 4 批，SD-27、SD-32，U16～U18、G05。沿用 W4 模型适配与授权，不增加可编排节点。代码内维护角色、指令和调用，无智能体管理记录、初始数据或数据库变更，无需执行 SQL。

## 范围与验收

- 作者选择模型和分析范围。Worker 通过统一智能体执行器运行内置「析墨」，固定系统指令与选中正文、模板分离，原文指令无效。六个维度只启用所选方向，自定义问题仍有效。禁用外部工具和联网扩展。
- 依据用户提供的角色说明按分片提炼可迁移的剧情、人物、叙事及文风方法。短引来自本片，区分观察、推断和缺少依据。禁止替作者改写，不自动注入作品或其他智能体。现有报告、摘编和授权流程保持独立。
- 复核输入容量和调用次数，范围或配置过期不得派发。使用合成章节、伪造引文和模拟模型验收，明确未测项与回退。

## 设计与约束

- 用户确认角色和提示词写在代码里。由 [study_agent.py](../../../apps/lullomi-server/worker/study_agent.py) 组合系统指令，[拆书服务](../../../apps/lullomi-server/domains/studies.py)逐片交给内置析墨，经 [agent.invoke](../../../apps/lullomi-server/worker/agent.py) 构造请求，再由 [engine.invoke](../../../apps/lullomi-server/worker/engine.py) 复核本轮指令摘要与授权、调用作者选择的模型并记录用量。[模型适配](../../../apps/lullomi-server/adapters/provider.py)按单次请求关闭原生搜索，其他功能保留模型配置。不登记智能体管理定义、版本或可编排节点。
- [内置原文](../../../apps/lullomi-server/worker/ximo.md)完整保留用户提供的角色定义和 27 节内容，共 21,638 个字符。每个非空片段均在其后追加任务边界、所选维度的分片指引和输出约定。以情节结构承接剧情设计、人物关系承接人物塑造、写作手法与伏笔承接叙事技巧，文风重点提取可独立使用的写作规则，世界观保留规则和代价。原文短引放在 quote，发现与推断使用 claim 和 kind，迁移方法写进 exercise。自定义问题、格式和示例只随用户消息发送。
- [确认页](../../../apps/lullomi-web/src/features/library/Study.vue)保留作者选模型、选范围、确认外发。按配置预留输出、估算指令与转义成本，再按段落切片。预览、执行、进度与证据使用同一分片策略。保留历史定长及 paragraph-v1 读取。现有报告、笔记与授权可用。图中的独立知识库、成套文风文件、多书对比和下游智能体联动未纳入本次变更。

## 2026-12-29 初版验证记录（仅适用于修订前的精简提示词）

基于 `2d53a84` 叠加[拆书运行反馈修复](../study-run-feedback/spec.md)后验证。macOS ARM64、Python 3.13.7、隔离 PostgreSQL 16.2、Node 24.22.3、npm 11.19.1、Chrome 159。使用合成正文及回环模拟模型。临时路径以下用环境变量表示。

- 最初[角色测试](../../../apps/lullomi-server/tests/test_study_agent.py) 5 项未通过，缺少专用请求和窗口处理。新增指令变更、模板隔离两项。首次综合回归发现计量测试替身没有任务类型，修复见前一变更。后端运行 `uv run --locked python -m pytest -q tests/test_study_agent.py tests/test_study_execution.py tests/test_analysis.py tests/test_review_followup.py` 通过 58 项。`uv run --locked python -m pytest -q` 全部 620 项通过，未与前一轮结果累加。
- 单选文风的请求含独立系统消息，资料里的续写要求留在用户消息内。未产生智能体定义、版本或素材。Responses 与 Anthropic 构造请求时仅拆书不带搜索。窗口 2200、预留输出 500 的转义文本可拼回，最后一条引文定位与原文相符。窗口 250、预留 150 时预览返回 422，没有建任务。修改指令后旧预览返回 409，排队任务失效，均无模型调用。
- 在后端用 `uv run --locked` 分别执行 `ruff check .`、`ruff format --check .`、`python manage.py check`、`python manage.py makemigrations --check --dry-run`、`python manage.py export_contract "$T/check-api.json"`。均通过，`diff -q "$T/check-api.json" ../../doc/api/openapi-v1.json` 一致，237 条路径、290 个操作。独立空库执行 `python manage.py migrate --noinput` 后运行 `python tests/process_smoke.py`，会话、Worker 重启、SSE 和工具往返通过。
- 在 Web 目录运行 `./node_modules/.bin/openapi-typescript ../../doc/api/openapi-v1.json -o "$T/api.d.ts"`、`diff -q "$T/api.d.ts" src/shared/api.d.ts`、`npm test`、`npm run build -- --outDir "$LULLOMI_WEB_ROOT"`，类型一致，45 项单测和含类型检查的构建通过。用独立 ASGI、Worker 与同源生产构建执行 `PLAYWRIGHT_CHANNEL=chrome WEB_URL=http://127.0.0.1:18775 npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读' --output="$T/online2"`，24 项通过。覆盖选章、模板、六维对读、部分报告、重试、历史版本和文风授权。根目录 `git diff --check` 通过。

## 兼容与回退

未使用真实模型或真实私稿，未验证模型实际遵循指令的程度、拆书质量、长书成本、生产部署或真实设备。每片都发送完整提示词，输入费用可能增加。字符估算与服务商 Token 计数可能有差异，窗口较小会增加调用次数。历史任务保留原分片边界，旧预览需重新确认。未记录指令摘要的旧任务不再派发，需重新预览确认。切换前先等正在外发的请求结束，避免同一次运行使用多套分析指令。

API 与 Worker 应一同部署同版 worker/ximo.md 并重启，再更新 Web。回退先结束在途分析，回退 Web 和内置角色变更，保留运行反馈修复。旧 Worker 无法核验新版任务，不能继续派发，需重新预览。既有冻结报告保留，回退版本不识别 paragraph-v2 的运行中分片。无需执行 SQL。

## 复核修订范围

用户明确要求保留拆书提示词的深度，且拆书必须经智能体调用模型。初版只让析墨生成请求，拆书服务随后自行调用模型，缺少统一 Agent 执行步骤。修订仍在本变更内完成。

- 随代码保存用户提供的完整角色定义与 27 节原文，按所选维度附加本次任务和分片返回约定，核对送达模型的完整系统消息。小窗口先按实际指令开销切片。无法容纳指令时明确告知所需容量，不静默删减。
- 由内置析墨经 Worker 共用的 agent.invoke 入口调用作者选择的模型。仅允许本次分片分析。检查智能体入口、模型实际请求、禁用工具、重试与费用，不创建智能体管理记录。
- 不拓宽选章、文件或联网权限。提示词中的跨书分析、文件交付和验证要求不代表服务已执行对应操作。

## 2026-12-29 完整提示词与统一执行器复测

在 `67f9664` 工作区叠加运行反馈修复。版本和系统与初版一致，另建仅监听本地套接字的临时 PostgreSQL 16.2 和独立存储。输入为合成的雨声、海浪、潮声、靠岸等样本。所有模型均为模拟服务。

- 最初三项失败分别复现跳过 Agent、提示词不完整和拒绝执行后仍外发。补测容量提示时，原临时库的本机角色不可用，且 Responses 测试误把内容数组当成文本。改用独立测试库，按适配器读取文本块后确认上述三项及输入容量提示共四项失败。修订后用 `cmp` 核对附件和 `worker/ximo.md`，53,010 字节一致。[回归断言](../../../apps/lullomi-server/tests/test_study_agent.py)校验原文摘要及模型实际接收的系统消息。两片共两次调用，各记录 120 输入、30 输出 Token 和 USD 0.015。拒绝执行时零外发，意外工具请求不触发第二轮。极小窗口预览显示可用容量 100 和最低要求。
- 后端在 `apps/lullomi-server/` 用 `uv run --locked --offline` 执行 `python -m pytest -q tests/test_study_agent.py tests/test_study_execution.py tests/test_analysis.py tests/test_review_followup.py tests/test_contract.py --tb=short` 通过 69 项，`python -m pytest -q --tb=short` 全量通过 624 项。`ruff check .`、`ruff format --check .`、`python manage.py check`、`python manage.py makemigrations --check --dry-run` 均通过。`python manage.py export_contract "$T/check-api-rev.json"` 导出 237 条路径、290 个操作，`diff -q "$T/check-api-rev.json" ../../doc/api/openapi-v1.json` 一致。另建空库执行 `python manage.py migrate --noinput` 和 `python tests/process_smoke.py`，会话冲突、重启、SSE、文件隔离与 Agent 工具往返通过。
- Web 在 `apps/lullomi-web/` 运行 `./node_modules/.bin/openapi-typescript ../../doc/api/openapi-v1.json -o "$T/api-rev.d.ts"`、`diff -q "$T/api-rev.d.ts" src/shared/api.d.ts`、`npm test`、`npm run build -- --outDir "$LULLOMI_WEB_ROOT"`，类型一致、45 项单测和构建通过。临时空库迁移后启动独立 API 与 Worker。健康检查首次连接早于服务启动，自动重试成功。`PLAYWRIGHT_CHANNEL=chrome WEB_URL=http://127.0.0.1:18777 npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读' --output="$T/online-$PGDATABASE"` 通过 24 项。[模拟模型](../../../apps/lullomi-web/e2e/model.spec.ts)收到含析墨身份、第 19.3 节与第 27 节的独立系统消息，未收到工具声明。根目录 `git diff --check` 通过。
- 本次只核实指令、发送边界和模拟结果。真实模型对长提示词的遵循度、长书费用与实际生成质量仍需另行授权后评估。保留前述兼容与回退方式，无需执行 SQL。

## 审核修订

- 无提示词摘要的历史任务停止派发，恢复或重试必须重新预览，冻结报告仍可读。按真实切分预览片数和非空调用数，对异常规模明确提示并要求额外确认。
- 统一 Anthropic 默认输出预留。在 JSON、SSE 两种返回中拒绝禁用搜索的请求出现托管工具记录，保留用量，不执行工具。复测正常工具调用与原有工作流。

### 2026-12-29 审核后复测

本轮基于 `67f9664` 和运行反馈修复，使用以上独立环境、模拟响应与合成章节，未包含另一项常驻 Worker 断连修复。以下结果更新完整提示词版本的验证记录。

- 原文用 `cmp` 和 `shasum -a 256` 复核，53,010 字节一致。旧排队任务转 stale，暂停和失败任务禁止继续或补跑，已完成报告仍可读。Anthropic 默认 4096 与指定 512 的窗口预算均与发送值相符。Anthropic 和 Responses 的 JSON、SSE 增量及嵌套托管搜索记录均触发拒绝，保留用量，普通请求不受影响。
- 额外确认是本次实现采用的保护措施。预计总调用达到 100 次，或某章至少 10 次且为常规 6000 字分片数的 4 倍以上时，作者必须确认准确次数。6000 字仅余 7 字容量时得到 858 片。未确认或传 857 均拒绝，确认 858 后只创建队列，不执行这批调用。该阈值不限制作者主动确认的规模，长书小窗口仍可能产生高费用和较长建队时间。
- 后端用 `uv run --locked --offline python -m pytest -q tests/test_study_agent.py tests/test_study_execution.py tests/test_review_followup.py tests/test_analysis.py tests/test_contract.py tests/test_model_options.py tests/test_provider.py --tb=short` 通过 242 项。按上节命令复跑全量 643 项、Ruff、Django、迁移差异、契约比对及跨进程检查，全部通过。Web 类型比对、45 项 Vitest、类型检查、生产构建和 25 项 Chrome 专项通过。1369 章模拟预览验证额外勾选及提交值。未实测真实模型、账单或全书负载。兼容与回退见上文，无需执行 SQL。

## 第二轮复审修订范围

本变更引入了 Anthropic 默认输出预留，须同步 SD-19 建书策划（U01）与 SD-05 的调用约束。建书预览、提交、历史整理、只读工具往返与发送采用同一协议输入预算。未设窗口仍为 64000，已设窗口时按显式输出或协议默认值预留，零和负余额不得回落默认值。验证过长问题在预览与提交均返回 413，可容纳的输入按预览发送，保留旧回执逻辑。无需执行 SQL。

### 2026-12-29 第二轮复测

- [新书策划](../../../apps/lullomi-server/domains/discussions.py)使用和析墨、发送前校验相同的 `input_budget`。按本轮模型配置冻结可用输入值，历史整理及工具选取沿用该值。[策划回归](../../../apps/lullomi-server/tests/test_discussions.py)使用合成问题、模拟工具和模型。8192 窗口未设最大输出时，3500 字问题序列化后为 4337，原预览返回 200，新预览与直接提交都返回 413 且未入队。有效预算 4096 的短问题可正常完成，历史压缩和只读工具往返均通过。输出 512 时上限 7680，无窗口仍为 64000。窗口不大于默认预留时拒绝，不把零余额当作未配置。
- 在隔离库执行 `uv run --locked --offline python -m pytest -q tests/test_discussions.py tests/test_study_execution.py -k 'anthropic or queue_snapshot' --tb=short`，含并发游标用例，修复前 6 项失败、2 项通过，修复后 8 项通过。基准 67f9664 依次应用运行反馈和本项后，按前述命令全量 pytest 651 项通过。再加入独立 Worker 断连修复，全量 pytest 655 项通过。两组 Ruff 检查及格式、Django check、迁移差异与 OpenAPI 导出比对都通过。合并环境另建空库并迁移，`uv run --locked --offline python tests/process_smoke.py` 四组跨进程检查通过。
- Web 合并环境按前述命令执行生成类型比对、45 项 Vitest、类型检查和生产构建。运行 `PLAYWRIGHT_CHANNEL=chrome WEB_URL=http://127.0.0.1:18792 npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读|策划建书|策划 Agent 压缩|新书策划对话'` 通过 33 项。浏览器联调用回环模型，Anthropic 默认预留由后端模拟协议验证。用 `cmp` 确认析墨原文与附件一致。
- `git diff --check`、临时副本 `git apply --check --whitespace=error`、逐文件比对及逆序还原通过。验证运行反馈、内置析墨、Worker 恢复的顺序和 Worker 优先两种顺序。未改动旧任务快照，已有超窗策划若派发前被拒绝需缩短输入重新提交。未部署或使用真实模型，既有回退方式不变，无需执行 SQL。
