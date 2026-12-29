# 参与 Lullomi 开发

[仓库协作规则](AGENTS.md) · [开发规范与检查](doc/09-项目目录与开发规范.md#5-每次变更与验证) · [后端运行说明](apps/lullomi-server/README.md) · [交接条件](doc/14-后端交付与验收清单.md#4-后端交接条件)

## 开始改动

1. 从仓库根目录核对文件和已有改动。若有 Git，运行下方命令，确认顶层路径是本项目。若仅有文件副本，先记录目标文件的原文或摘要，交付前逐项比对。不要为做检查而初始化 Git、改远端或清理工作区。
2. 准备贡献时，先按 [Fork 与 PR](#fork-与-pr) 核对个人 Fork 和远端，在本地创建并切换到功能分支。评审修订切回原功能分支。不要在 `main` 上开发后再复制到其他工作区提交。
3. 在该分支先写[变更说明](#变更说明)，再做最小必要修改。每次只解决一个问题，保留必要的测试、契约和迁移。无关重构、格式化和依赖升级另行处理。
4. 先复现失败或写出验收断言，再改实现。按[变更类型](doc/09-项目目录与开发规范.md#5-每次变更与验证)选检查和同步文件。只改文档时做静态核对，不启动应用或数据库。

~~~sh
git rev-parse --show-toplevel
git remote -v
git status --short --branch --untracked-files=all
git diff --stat
git diff --cached --stat
~~~

## Fork 与 PR

**先创建或复用个人 Fork，再在本地功能分支开发和提交。[只向个人 Fork 推送](#只向个人-fork-推送)，然后[从个人 Fork 的功能分支向上游 `Lullomi/lullomi` 的 `main` 发起 PR](#从个人-fork-向上游发起-pr)。**

仓库所有者、管理员、协作者和助手均适用。禁止在上游创建功能分支（包括通过网页创建）、直接向上游推送、从上游同仓分支提 PR 或绕过 PR 合并。

### 准备个人 Fork

在 GitHub 核对登录账号、仓库可见范围和 Fork 的上游归属。以下示例约定 `origin` 指向个人 Fork，`upstream` 指向上游 `Lullomi/lullomi`。请以实际仓库地址为准，远端名称本身不能证明仓库归属。

**新克隆**　从个人 Fork 页面复制克隆地址，替换示例中的 `YOUR-ACCOUNT/YOUR-FORK`。Fork 仓库名可以与上游不同。

~~~sh
git clone https://github.com/YOUR-ACCOUNT/YOUR-FORK.git lullomi
cd lullomi
git remote add upstream https://github.com/Lullomi/lullomi.git
~~~

**已有克隆**　用 `git remote -v` 和 `git branch -vv` 核对地址与跟踪关系，保留已有分支和工作区改动。若 `origin` 指向上游，禁止向它推送。获准调整且 `upstream` 未占用时，可将原 `origin` 重命名为 `upstream`，再将个人 Fork 添加为 `origin`。确认远端与上述约定一致后再使用下方命令。

### 在本地功能分支开发和提交

`git fetch upstream` 更新本地记录的上游基线。`git switch` 以 `upstream/main` 为起点，只在本地创建并切换到 `docs/clarify-fork-workflow`。`--no-track` 避免新分支自动跟踪上游的 `main`。这两步都不会在 GitHub 创建分支。其他任务请替换分支名。

~~~sh
git fetch upstream
git switch --no-track -c docs/clarify-fork-workflow upstream/main
git status --short --branch --untracked-files=all
~~~

核对当前分支后，在同一工作区写 `spec.md`、修改、验证并完成[提交前检查](#提交前检查)。

## 变更说明

每项独立变更必须先创建 `specs/changes/<变更名>/spec.md`，代码、配置、测试和纯文档修改都适用。同一变更的评审修订更新原文件，新变更另建目录，不覆盖历史记录。参见[本次规范变更示例](specs/changes/clarify-fork-workflow/spec.md)。

- **目的与范围**　写明问题、最小改动范围及保持不变的行为。功能和修复关联 SD、批次和用例，工作流另列 W 批次与能力编号。纯规范变更写适用范围。
- **验收条件**　列出可核对的预期结果，涉及行为变化时包含成功与拒绝路径。
- **验证记录**　交付前补齐实际检查、结果、未测原因和风险。已有详细证据可直接链接。

## 提交前检查

- **范围**　逐项复核修改、删除和新增文件。已有改动与本次工作交叠时只处理相关片段，保留他人的暂存状态。避免无关格式化、依赖升级和生成文件变动。
- **数据**　使用合成稿和样本代号。外部材料只读，记录版本、来源和允许的用途，允许本地验证不等于允许提交或外发。不要提交真实稿件、拆书原件、模型请求与响应、会话、密钥、恢复码、个人绝对路径或未经脱敏的截图和日志。
- **产物**　检查 [.gitignore](.gitignore) 之外的新增文件，排除本地配置、虚拟环境、缓存、附件卷、数据库转储和备份。保留经核对的依赖锁、迁移和版本化接口快照。涉及镜像时同时核对 [.dockerignore](.dockerignore) 的构建范围。
- **证据**　按本次退出状态、断言及新生成的结果判定。保留失败原因与复测结果。旧日志、旧快照、跳过的测试不能证明本次通过。

先按[提交要求](#fork-与-pr)核实 Fork 和功能分支，运行 `git diff --check`，另查未跟踪文件。获准提交后精确暂存，核对差异与本次 `spec.md` 一致。下例只列出本次规范变更的文件，其他任务按实际路径替换。若有其他改动已暂存，先分清归属，避免混入提交。

~~~sh
git add -- specs/changes/clarify-fork-workflow/spec.md AGENTS.md CLAUDE.md CONTRIBUTING.md README.md doc/09-项目目录与开发规范.md
git diff --cached --check
git diff --cached --stat
git diff --cached
git status --short --untracked-files=all
~~~

确认暂存区只含本次变更说明及配套改动后，在当前本地功能分支提交。提交后再次检查工作区，区分原有改动和本次遗漏，保留无关文件。

~~~sh
git commit -m "docs 说明个人 Fork 的推送目标和 PR 方向"
git status --short --branch --untracked-files=all
~~~

## 只向个人 Fork 推送

检查新增提交的完整历史，防止已删除的私稿或凭据随历史外发。核对当前分支，确认所有推送地址最终都指向自己的 Fork。任一地址指向或重定向到上游，或无法确认归属时，停止推送。

~~~sh
git branch --show-current
git remote get-url --push --all origin
git log -p upstream/main..HEAD
~~~

确认无误并获准推送后，首次推送在个人 Fork 创建同名功能分支。`--set-upstream` 设置本地分支的跟踪关系，命令中的 `origin` 指定推送目标。

~~~sh
git push --set-upstream origin docs/clarify-fork-workflow
~~~

## 从个人 Fork 向上游发起 PR

在 GitHub 创建跨仓库 PR，逐项核对以下选择。

| 方向 | 仓库 | 分支 |
| --- | --- | --- |
| 来源（head repository / compare） | `YOUR-ACCOUNT/YOUR-FORK` | `docs/clarify-fork-workflow` |
| 目标（base repository / base） | `Lullomi/lullomi` | `main` |

按 [PR 要求](#pr-要求)填写正文并链接本次 `spec.md`。评审修订继续在原本地功能分支提交，推送到个人 Fork 的原分支，已有 PR 会自动更新。缺少变更说明或来源不符合要求的 PR 不得合并。

没有 Git 元数据、无法 Fork 或缺少上游信息时，保留本地改动并说明阻塞，不能绕过流程提交。助手仅在用户授权范围内执行远端操作、提交、合并或发布。

分支可用 `feat/`、`fix/`、`docs/`。提交标题用中文说明影响，例如 `fix(manuscript) 避免离线重放重复建章 SD-03`。

### 一个 commit 只做一件事

- 每个 commit 只解决一个问题，或完成一个不可分割的小功能。实现、必要的测试、迁移和文档可以一并提交。
- 不要混入无关的格式化、重构、依赖升级、文案修改或其他修复。互不相关的问题分开提交。

### 一个 PR 尽量只有一个 commit

- 每个 PR 只解决一个明确的问题，最多包含 3 个 commit，且都必须服务于同一问题。多个独立问题拆成多个 PR。
- 超过 3 个 commit 时，先在本地压缩提交或拆分改动，再提交 PR。
- 更新功能分支时优先使用 `rebase`，避免把上游的 merge commit 带入 PR。

## PR 要求

PR 正文至少包含以下五项。命令和证据使用仓库相对路径。

| 项目 | 写清什么 |
| --- | --- |
| 解决的问题 | 原问题、预期行为和相关需求编号 |
| 实现方式 | 如何解决问题，影响哪些模块和文件 |
| 测试命令和结果 | 日期、版本、环境、输入代号、实际执行的测试命令或手工步骤、预期与实际结果（含副作用）、证据位置 |
| 已知风险或未验证内容 | 失败与复测结果、未测原因、兼容性、回退方式及下一步 |
| 相关 Issue | 编号或链接，没有则注明“无” |

合并前逐项确认以下条件。

- [ ] PR 来源为贡献者个人 Fork 的功能分支，目标为 `Lullomi/lullomi` 的 `main`。
- [ ] PR 不超过 3 个 commit，且都针对同一问题。
- [ ] 每个 commit 职责单一。
- [ ] 不含无关文件、个人数据或未授权素材。
- [ ] 最新提交的 CI、构建和必要的回归测试均已通过。

## Agent 贡献要求

AI Agent 与人类贡献者遵守相同标准，并遵循以下要求。

- 只修改当前任务必需的文件和段落，不覆盖或回退用户及其他作者的无关改动。
- 开工时核对用户当前工作区、分支和远端。若使用独立工作区，交付时说明提交所在分支和原工作区的剩余改动，不擅自清理。
- 在 PR 中列出实际执行的命令、结果和未验证部分。不得伪造测试、构建、真机验证或评审结果。
- 不提交 Agent 临时文件、缓存、调试脚本或工具生成的个人数据。
- 使用 `cherry-pick` 或重放他人提交时保留原作者信息。修改作者邮箱前必须获得明确确认。
- 任务要求拆分时，主动缩小提交范围，按独立问题分别提 PR，不得合并成一个大型 PR。

## 持续集成

[CI 工作流](.github/workflows/ci.yml)在 PR 目标为 `main` 或 `main` 收到推送时自动运行。工作流进入默认分支后，也可在 Actions 页面手动触发。`Backend` 使用临时 PostgreSQL 运行 Ruff、Django、迁移差异、OpenAPI 快照和 pytest 检查。`Web` 检查 OpenAPI 生成类型，运行 Vitest 和包含类型检查的生产构建。复现失败可用[后端服务验证](apps/lullomi-server/README.md#服务验证)和 [Web 联调入口](apps/lullomi-web/README.md#联调入口)的命令。

[部署产物工作流](.github/workflows/release-artifacts.yml)在面向 `main` 的 PR、`main` 推送、手动触发和 Release 发布时，按事件提交 SHA 在 Linux 上生成一份原生源码包。归档完整性、必需文件、私有路径排除、启动帮助和离线测试全部通过后，才上传到 Actions。Linux 运行器下载同一份包复检。macOS 用户直接使用这份包，工作流不调度 macOS 运行器。Docker 验证覆盖 `runtime` 和 `site` 的 Linux AMD64/ARM64 镜像。

只有发布 Release 且所有验证通过时才附加[五个部署文件](deploy/README.md#github-releases-部署产物)。重跑上传任务会先核对同名资产的状态和内容，遇到未完成的上传或内容冲突即停止补传。目标设备部署和恢复另行验收。

核对最新提交的实际检查结果和评审意见。排队、跳过或仅存在工作流文件都不能记作通过。外部提交的检查使用隔离环境和合成数据，不提供站点密钥、私有卷或生产连接。

## 交付说明与记录去向

本地交付说明可按需复用 [PR 描述表](#pr-要求)，命令和证据使用仓库相对路径。

后端实测按[交接记录模板](doc/14-后端交付与验收清单.md#5-交接记录模板)写入[验证记录](doc/15-后端实现与验证记录.md)。只有证据改变交接结论时才更新清单。纯文档检查写在交付说明中，影响验收口径的修订另在相关记录注明，保留历史实测结果。
