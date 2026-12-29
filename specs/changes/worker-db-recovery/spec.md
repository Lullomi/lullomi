# 数据库短时不可用时保持 Worker 轮询

SD-05、SD-27，后端第 0 批任务基础与第 4 批拆书，U07、U16、U17。沿用既有 W2、W4 任务和模型权限，不扩展工作流能力。无数据库结构、初始数据、API 或部署配置变化，无需执行 SQL。

## 目的与验收

本机 API 仍可接收拆书请求，原生 Worker 已退出。最后的异常来自领取队列时 PostgreSQL 连接超时。修复常驻 Worker 的主循环和任务线程数据库断连处理。只重新轮询数据库，不重放节点、模型调用或未确认的事务。保留租约超时后的 uncertain 处理。单次命令和非数据库异常仍按原规则报错。

- 注入数据库连接异常，验证退避有上限、成功后重置、收到停止信号及时退出。日志不包含连接参数。测试已领取节点遇到数据库异常时不重放、不终止其他任务。
- 在独立 PostgreSQL 实例中断连接并恢复，核对同一 Worker 可以领取排队项，调用次数与授权一致。使用合成章节和本机模拟模型。禁止改动用户站点和真实任务。

## 验证记录

2026-12-29，基准 `67f9664`，macOS ARM64、Python 3.13.7、隔离 PostgreSQL 16.2。仅核对本机原生服务的进程状态和异常类别。API 仍运行，Worker 进程已退出，最后一条栈从 `serve` 进入 `claim` 时连接超时。未访问站点数据库、原文或模型，未重启用户服务。可解释后台无人领取任务，无法据此判断特定一次拆书的全部经过。

- [回归测试](../../../apps/lullomi-server/tests/test_worker_recovery.py)首次 3 项失败、1 项通过。[常驻 Worker](../../../apps/lullomi-server/domains/management/commands/worker.py)仅在数据库 OperationalError 或 InterfaceError 时处理断连。领取失败后按 1、2、4、8、16、30 秒等待，此后上限 30 秒，成功后重置。任务线程异常不重放节点。首次全量发现测试替身忽略空槽条件，改为遵守 can_start 后用 `uv run --locked --offline python -m pytest -q tests/test_worker_recovery.py tests/test_review_followup.py --tb=short` 通过 27 项。
- 在临时目录从 `git archive HEAD` 还原后端，仅应用本修复，另在叠加两项拆书变更的完整工作区复测。分别用 `uv run --locked --offline` 运行 `python -m pytest -q --tb=short`，独立 607 项，合并 647 项。两次 `ruff check .`、`ruff format --check .`、`python manage.py check`、`python manage.py makemigrations --check --dry-run`、`python manage.py export_contract` 指向临时文件并用 `diff -q` 对照各版 OpenAPI 均通过。独立空库 `python manage.py migrate --noinput` 后执行 `python tests/process_smoke.py`，各四组通过。
- 合并环境用 `initdb` 和 `pg_ctl` 在独立套接字构建临时库，迁移后启动 ASGI，排队一个合成的「潮声」片段。停库后启动 `python manage.py worker`，两次轮询失败且零外发。恢复数据库，原进程完成报告，回环模型收到完整析墨身份和一片正文，记录一次调用、一次用量。再停库后重新从一秒退避，SIGTERM 可正常退出。未在用户库模拟故障。
- 并发脚本按文件启动时无法解析 tests 包，按模块运行 `uv run --locked --offline python -m tests.concurrent_smoke` 通过。3、15、30 个合成账号对应峰值 1、3、8 个任务，共 960 次保存。该检查使用通用写作任务。在叠加两项拆书变更的环境中运行 `PLAYWRIGHT_CHANNEL=chrome npm run test:e2e -- e2e/navigation.spec.ts e2e/model.spec.ts -g '拆书|重新分章|逐章先读'`，25 项通过。检查 `git diff --check` 和三份补丁的独立、顺序应用及逆序还原。

## 部署与回退

更新常驻 Worker 后生效。已退出的进程需由运维重新启动。启动可能执行现有授权队列，切换前应核对排队和结果不明的任务。连接配置持续错误仍需人工修正。未在生产服务、真实模型或跨主机数据库故障下测试。回退时停止 Worker，恢复原命令并重启，连接失败可能再次导致退出。无需执行 SQL。
