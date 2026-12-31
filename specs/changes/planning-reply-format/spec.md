# 策划对话按本轮意图返回有效 JSON

## 目的与范围

SD-19，第 1、2 批，U02、A10。建书前个人策划对话出现「回复格式不完整，未改动草案」。界面提示对应模型输出校验失败，未取得该轮原始输出。原提示词用文字描述字段，小窗口稿还要求首次给三个方向。补充普通对话和新作讨论的返回示例，明确已选方向如何处理。

修改后端 [策划提示词](../../../apps/lullomi-server/domains/book_discussion_prompt.py)与[对话服务](../../../apps/lullomi-server/domains/discussions.py)的提示内容，补[对话测试](../../../apps/lullomi-server/tests/test_discussions.py)、[页面点选测试](../../../apps/lullomi-web/e2e/model.spec.ts)、工作流说明和验证记录。不改变 W1～W5 编排、HTTP / SSE 格式、权限、校验、选稿与冻结机制。无数据库变化，无需执行 SQL。

## 验收条件

- 完整稿和小窗口稿都要求最终只返回一个 JSON 对象，首项为非空 reply。普通交流只自然回应，changes 为空对象，directions 为空数组，不引导建书、不附策划追问或纪要。已有草案时也按本轮意图区分。
- 新作讨论区分发散、确认和继续探讨。未采纳的方向不写入草案，明确选择后只整理本轮确认且未锁定的字段。示例能通过实际解析与写回校验。无效结构不落草案，不额外请求模型。
- 审核修订要求两稿明确写出 `changes` 中每个变更字段的完整新值，保留同字段仍有效的内容。用合成人物关系验证局部修改后的整字段写回。
- 用页面点选产生的本轮问题验证模型收到所选方向的标题和正文。未选方向的正文不随本轮问题或历史发送。
- 保留 16 节完整稿、两稿各 20 条禁止行为和小窗口原有输入边界。核对预览与实际请求、历史续聊、工具、提示词快照和确认前不建书。

## 验证记录

2026-12-30，macOS ARM64、Python 3.13.7、隔离 PostgreSQL 16.2，基线 `4ffd6a8`。使用合成的「夜航」书名、悬疑题材和停钟问答。测试命令从 `apps/lullomi-server/` 运行。

- 先运行 `uv run --locked python -m pytest -q --tb=short tests/test_discussions.py -k 'reply_examples or malformed_reply'`。两稿缺少区分场景的格式示例，2 项失败。截断 JSON、数值型目标字数和字符串方向均复现 `ValidationError`，原草案保留且仅调用一次，3 项通过。这些是合成失败样例，无法据此断定截图中的具体原因。
- `uv sync --locked`、`uv run --locked ruff check .` 和 `uv run --locked ruff format --check .` 通过。首次格式检查提示转义说明的引号风格，运行 `uv run --locked ruff format domains/discussions.py` 后复测通过。以 `uv run --locked python manage.py` 执行 `check`、`makemigrations --check --dry-run`、`migrate --plan` 和 `export_contract` 到临时文件，检查通过，无新迁移。用 `diff -q` 比对仓库快照一致，240 条路径、293 个操作。
- `uv run --locked python -m pytest -q --tb=short --show-capture=no tests/test_discussions.py tests/test_planning.py` 通过 73 项。去掉末尾两个文件参数后全量通过 713 项。[策划回归](../../../apps/lullomi-server/tests/test_discussions.py)直接用两稿中的示例执行，校验草案、锁定、备选、追问和调用次数。按 `len(encode(prompt)) - 2` 计算，完整稿 14467 字符，小窗口稿 749 字符。旧版 1024 可用输入下的 186 字问题仍可发送。
- 用 `initdb`、`pg_ctl` 和 `createdb` 通过私有 Unix socket 建隔离实例与独立的 `smoke_` 库，仅执行已有迁移 `uv run --locked python manage.py migrate --noinput`。`uv run --locked python tests/process_smoke.py` 的双会话并发、四条写作路径、工具与 SSE 回放通过。另用 `uv run --locked python -` 复用该脚本的 ASGI 和独立 Worker，回环模型从实际收到的提示词取出对应示例，分片返回。完整稿依次模拟问候、选题材、发散、选方向、致谢、截断，小窗口稿模拟问候、选题材和致谢。9 轮共 9 次调用，预览字符数与实际请求一致，成功轮次 SSE 增量仅含回复，跨账号读取被拒。截断时草案不变，再运行一次 Worker 无重发。临时实例已关闭。
- `git diff --check` 通过，核对新增文件和未跟踪文件。个人 Fork 已核实，本地 `origin` 仍指向上游，未修改远端、提交或推送。

## 2026-12-31 审核修订验证

沿用 `fix/planning-reply-format` 和基线 `4ffd6a8`，在 macOS ARM64、Python 3.13.7 和隔离 PostgreSQL 16.2 上重新验证。使用合成的邮差、值夜人、修钟师及停钟三个方向。以下结果独立于上轮记录。

- 在后端目录运行 `uv run --locked python -m pytest -q --tb=short --show-capture=no tests/test_discussions.py -k 'partial_change_writes_complete_draft_field or reply_examples'`。修订前两版提示词均缺少「完整新值」要求，2 项失败，点选格式与示例的 2 项通过。第一次补齐规则后小窗口稿为 753 字符，旧版 1024 字符可用输入下的 186 字问题返回 413，长度断言也失败。压缩措辞后小窗口稿恢复为 749 字符，完整稿为 14481 字符，按 `len(encode(prompt)) - 2` 计算。
- 最终稿运行 `uv run --locked python -m pytest -q --tb=short --show-capture=no tests/test_discussions.py tests/test_planning.py`，75 项通过（7.67 秒）。两稿分别用模拟回复验证只修改一组人物关系时同字段的另一组原样保留。已选方向使用上一轮实际返回的标题和正文拼出问题，核对模型收到的对话数据不含未选正文。运行 `uv run --locked python -m pytest -q --tb=short --show-capture=no`，后端全量 715 项通过（81.08 秒）。
- `uv sync --locked`、`uv run --locked ruff format --check .`、`uv run --locked ruff check .` 均通过。首次格式检查要求折行，格式化相关测试后通过。通过 `uv run --locked python manage.py` 执行 `check`、`makemigrations --check --dry-run`、`migrate --plan`。用 `export_contract` 导出到临时文件，与原快照用 `diff -q` 比对一致，240 条路径、293 个操作。
- 在独立测试库执行已有迁移 `uv run --locked python manage.py migrate --noinput` 后运行 `uv run --locked python tests/process_smoke.py`。双会话并发、四条写作路径、Worker 重启、工具往返和 SSE 回放通过。
- Web 使用 Node 24.22.3 执行 `npm run build -- --outDir <临时目录>/dist`，包含类型检查。以同源静态构建、独立 ASGI 和 Worker、Chrome 和回环流式模型执行 `PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/model.spec.ts --grep '新书策划对话连续追问、锁定、恢复|策划方向可组合' --output <临时目录>/playwright`，2 项通过。实际点选后，模型收到「我选旧信：旧信的故事」，其余两个方向的正文均未发送。组合点选和自行回答路径同时通过。本次未跑全站浏览器回归或移动实机。

## 兼容与回退

本轮按提示词区分意图，由模型决定使用哪种格式。沿用原校验与默认值，未增加分类调用或放宽无效结构的处理。完整稿变长，接近输入上限时可能更早切到小窗口稿。回退可恢复本次提示词和配套测试、文档。已入队任务仍使用各自冻结的提示词，旧预览需重新核对。无数据库变更，无需执行 SQL。

未获真实模型调用授权，未使用私稿。供应商的意图判断、格式遵循、同字段内容保留和截图原始失败原因仍待验证。未发布或验证线上回退。后续可在授权环境用同一组合成问答复测。见[后端交付记录](../../../doc/15-后端实现与验证记录.md)。
