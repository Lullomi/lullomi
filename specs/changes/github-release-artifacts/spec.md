# GitHub Actions 原生部署包与 Docker 镜像

## 目的与范围

关联 SD-21、第 5 批、U15 和 P04。为 Linux 与 macOS 原生部署包及 Docker 镜像归档增加 GitHub Actions 构建验证。发布 GitHub Release 时自动生成并附加产物。

原生包是包含项目源码、启动脚本、部署文档及 SQL 的版本化 `.tar.gz`，分别在 Linux 和 macOS 托管运行器验证归档、提取和离线启动检查。Docker 按 `deploy/Dockerfile` 分别构建 `runtime` 和 `site` 目标，覆盖 Linux AMD64 与 ARM64，导出可由 `docker load` 读取的压缩镜像归档并核对镜像架构。PR、默认分支推送、Release 发布和手动触发均运行构建验证。只有 Release 发布任务获得写入 Release 资产的权限。

不改应用运行逻辑、数据库结构、迁移或初始化 SQL，不推送镜像仓库，不执行生产部署、迁移或恢复。原生包不含 `.git`，其 `start`、`stop`、`restart` 可用，`update` 需要 Git 工作树。包在目标机仍需按部署说明准备 Python、uv、Node.js、npm 和 PostgreSQL 服务器。

## 验收条件

- Linux 和 macOS Actions 在 Python 3.13 下验证源码和解包后的启动脚本。原生 `.tar.gz` 包含指定版本目录、启动入口、配置模板、依赖锁和 SQL。
- 原生包不包含 `config.conf`、`deploy/.env` 或 `var/native/` 运行数据。
- Docker Actions 为 `runtime` 与 `site` 目标分别构建 `linux/amd64` 和 `linux/arm64` 镜像，压缩导出文件可导入 Docker，镜像平台与目标架构一致。
- 构建 checkout 使用触发事件的提交 SHA，不依赖可移动的 Release 标签解析源代码。
- 使用同一标签 `v1.2.3-版` 在 C 和 UTF-8 环境交叉验证原生打包、解包、Docker 构建和 Release 预检。四处按字节转换为 `v1.2.3----`，六个资产名必须匹配，`gh release` 仍使用原始标签。
- 发布 Release 时将两个原生包和四个 Docker 镜像文件作为 Release 资产上传。重跑时只跳过已上传完成且逐字节相同的资产。占位、下载失败、内容冲突或本地文件缺失时在上传前停止。所有 `gh release` 调用显式指定仓库。
- 部署说明写明 Docker 标签清理规则，并提供导入后 `docker compose up -d --no-build` 的 runtime 与 site 启动方式。
- 原生打包失败或中断时清除打包脚本创建的临时归档。
- 非发布构建仅生成并保留短期 Actions 产物。构建和测试任务仅有仓库读取权限，上传 Release 资产的任务单独申请 `contents: write`。
- 同步部署说明、贡献指南与本文件的验证结果。无数据库变更，无需执行 SQL。

## 验证记录

2026-12-28，SD-21、第 5 批、U15、P04。本次涉及部署交付，未改动 AI 工作流能力。按[部署产物工作流](../../../.github/workflows/release-artifacts.yml)提取并执行 Bash 步骤，使用合成标签 `v1.2.3+build.1`，文件名和镜像标签中的版本均为 `v1.2.3-build.1`。构建输入为 `HEAD`（`10e43a8`）。工作区的[打包脚本](../../../deploy/package_native.sh)用于生成归档，`git archive HEAD` 不含未提交的脚本和文档修订。

| 检查 | 操作与实测结果 |
| --- | --- |
| 工作流 | `actionlint .github/workflows/release-artifacts.yml`（1.7.12）、Ruby YAML 解析、四个内嵌步骤的 `bash -n`、`sh -n deploy/package_native.sh`、`sh -n lullomi.sh` 和 `git diff --check` 通过。核对四种触发条件、权限、两处 `github.sha` 及新增文件。 |
| 原生包 | macOS ARM64 与隔离 Linux ARM64 均使用 Python 3.13.7。运行 `sh deploy/package_native.sh v1.2.3+build.1 <临时目录>`，两包各约 9.7 MiB，提取后核对版本目录、入口、配置模板、依赖锁、SQL 和私有文件排除项。`./lullomi.sh --help` 通过。每个平台在源码和解包后各执行一次 `sh deploy/test_lullomi.sh`，四次均通过 21 项离线测试。评审中 Python 3.9.6 测试失败，工作流显式安装 3.13。 |
| 失败清理 | 在临时 `PATH` 中模拟 `gzip` 失败、`mv` 失败及 `TERM` 中断，分别返回 88、87、143。临时归档和目录均已清除，输出目录中的其他文件保留。空标签、点或短横线开头、超过 128 个字符的输入均返回 2。 |
| Docker | 隔离 Colima、Docker Engine 29.5.2、Buildx 0.38.0。首次获取基础镜像元数据超时，使用系统代理复测通过。`docker buildx build` 分别构建 `runtime`、`site`，两种架构共四个文件经 `gzip -n -1`、`docker load --input` 和 `docker image inspect` 校验通过。ARM64 原生，AMD64 使用 QEMU。`docker run --rm --pull never --network none` 检查四个镜像的 UID、Python 依赖、应用入口和仅整站镜像提供的 Web 首页，均通过。 |
| Compose | 按[导入说明](../../../deploy/README.md#导入-docker-镜像)使用临时合成配置。Compose 5.8.1 的 `config --format json` 与 `--dry-run … up -d --no-build --pull never` 通过。内置库和外接库分别验证后端、整站，API 和 Worker 均选择预期标签。未启动数据库或业务服务。 |
| 发布 | 无 Git 工作树且阻断联网时，`gh release view`（2.88.0）未指定仓库会报错，加 `--repo` 后正确解析目标仓库的 API 路径。使用临时 `gh` 替身和六个实际归档执行上传步骤，核对每次调用的仓库和原始标签。首次上传、补传三个、六个相同、`starter`、内容冲突、下载失败、查询失败、上传失败、本地缺件及空文件共 10 项断言通过。预检失败时未调用上传，上传失败时返回非零。 |

配套说明见[贡献指南](../../../CONTRIBUTING.md#持续集成)，交付摘要见[验证记录](../../../doc/15-后端实现与验证记录.md#2026-12-28-github-actions-部署产物)。无数据库变更，无需执行 SQL。

### 2026-12-28 非 ASCII 标签复测

修订前，在 macOS 分别以 `LC_ALL=C` 和 `LC_ALL=en_US.UTF-8` 运行 `sh deploy/package_native.sh v1.2.3-版 <临时目录>`，归档名中的版本分别为 `v1.2.3----` 和 `v1.2.3--`。修订后只对四处转换命令设置 `LC_ALL=C`。在 `C`、`en_US.UTF-8`、`zh_CN.UTF-8` 下逐一执行四处表达式，含中文、ASCII、加号、分支路径和混合多字节字符的 5 组输入全部符合预期。

使用同一标签 `v1.2.3-版` 重新执行上表中的工作流步骤。Linux ARM64（`C`、`C.utf8`）及 macOS ARM64（上述三种环境）均生成版本为 `v1.2.3----` 的原生包。同一平台的归档用 `cmp` 比较一致，每次源码和解包后各通过 21 项测试。三个失败清理场景通过。

Docker 构建步骤分别在 `en_US.UTF-8` 下构建 ARM64，在 `C` 下构建 AMD64（QEMU）。四个归档的版本、导入后标签、架构和镜像内容均符合预期。代入新标签的四种 Compose 配置和试运行通过。使用这六个实际文件，在 macOS 三种环境各复测上表 10 个模拟发布场景，均通过。首次上传均选中全部六件，`gh` 替身收到原始中文标签。未在 GitHub 上复现或发布。

## 已知限制与回退

未推送、发布或连接实际 Release。GitHub 托管运行器、Actions 产物传递、真实上传权限与重跑仍需在获授权的发布中核验。优先重跑失败的上传任务，保留原构建产物。同一提交重新构建时镜像字节可能变化，遇到冲突应先核对已有资产来源。P04 实机部署、升级和恢复另验。

回退时撤回本次工作流、打包脚本及配套说明，保留历史验证记录。已发布资产不会自动删除，无需数据库回退。
