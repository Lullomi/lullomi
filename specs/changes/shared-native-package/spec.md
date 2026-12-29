# Linux 和 macOS 共用原生部署包

## 目的与范围

关联 SD-21、第 5 批、U15、P04。原生包以 Git 跟踪的源码、脚本、依赖锁和部署资料为内容，依赖在目标系统准备。Actions 只在 Linux 构建和验证，Linux 和 macOS 用户共用 `native-linux` 归档。调整[打包脚本](../../../deploy/package_native.sh)、[部署产物工作流](../../../.github/workflows/release-artifacts.yml)、[部署说明](../../../deploy/README.md#github-releases-部署产物)和[贡献指南](../../../CONTRIBUTING.md#持续集成)。

保留四个 Docker 镜像归档、事件提交锁定、标签转换和已有资产保护。无应用、AI 工作流或数据库变更，无需执行 SQL。

## 验收条件

- 每次运行仅在 Linux 打包一次，生成 `lullomi-<版本>-native-linux.tar.gz`。所有触发方式均不调度 macOS 任务。使用 `v1.2.3-版` 验证跨区域设置的命名一致性。
- 在 `build-native` 上传 Actions 产物前检查压缩流、解包结果、必需文件、禁止路径、启动帮助和离线测试。任一检查失败即阻止上传。只上传检查通过的文件，Linux 下载后复检同一份包。
- Linux 复检及 Docker 两种架构的任务均通过后，发布 Release 才附加一份原生包和四份镜像归档。
- 重跑时保留历史 macOS 附件，核对现行五个文件并只补传缺件。占位、同名内容冲突、下载失败或本地缺件时，在上传前停止。

## 验证记录

### 2026-12-29 初版双平台复检

2026-12-29，macOS ARM64 和隔离 Linux ARM64，Python 3.13.7。使用工作区脚本和工作流步骤，`git archive HEAD` 取自 `ddeaf4c`，归档内容不含未提交的脚本和文档修订。

- 用 `gh run download 52218298886 -n native-linux -n native-macos` 取得同一次历史构建的两个包。用 Python `tarfile` 和 `hashlib` 比较，压缩文件哈希不同，360 个条目的路径、类型、权限、链接目标和文件内容一致。历史 Linux 包另在 macOS 解包，通过启动帮助和 21 项离线测试。
- 两端源码各运行 `sh deploy/test_lullomi.sh`，均通过 21 项。Linux 在 `LC_ALL=C` 下运行 `sh deploy/package_native.sh v1.2.3-版 <临时目录>`，转换后的版本为 `v1.2.3----`。同一文件传到 macOS 前后 SHA-256 均为 `ff4bae48161a1f45e8300c1a130ffeb9b9cfc36aa21a3689942a05c447d0927b`。分别在 Linux 的 `C.utf8` 和 macOS 的 `en_US.UTF-8` 下执行工作流解包步骤。必需文件、私有路径排除及 `./lullomi.sh --help` 通过，解包后各通过 21 项离线测试。macOS 本地打包也沿用 Linux 文件名，空标签、开头为连字符或点、超过 128 字符均被拒绝。
- 在无 Git 工作树的临时目录用 `bash -e` 执行上传步骤，使用上述原生包、四个模拟镜像文件和 `gh` 替身。`C` 和 `en_US.UTF-8` 下各通过 10 种场景。首次仅选五件，部分缺失只补缺件，五件一致时零上传。仅有旧 macOS 附件和历史六件齐全时均保留旧附件。占位、内容冲突、下载失败、缺件和空文件均阻止上传。调用保留原始标签和显式仓库。
- 改动前 YAML 断言发现打包仍在双平台矩阵内。改动后 Ruby YAML 核对四种触发条件、权限、事件 SHA、单次构建、两个验证平台和发布依赖通过。`actionlint .github/workflows/release-artifacts.yml`（1.7.12）、五个运行步骤的 `bash -n`、`sh -n deploy/package_native.sh`、`sh -n lullomi.sh`、文档链接和 `git diff --check` 通过。

初版本地验证未触发托管工作流或真实发布，未重建镜像，未测目标设备部署和恢复。依赖旧 `native-macos` 文件名的下载脚本需改用 `native-linux`。回退时一并恢复工作流、打包脚本和下载说明，保留已发布附件。

### 2026-12-29 上传前检查复测

修订前，Ruby YAML 断言确认 `build-native` 在打包和上传之间缺少检查。修订后，构建任务和双平台下载任务复用同一步骤。仅在全部检查通过时写出 `steps.inspect.outputs.archive`，上传步骤只读取该路径。Docker 和 Release 任务与修订前一致。

- 从 YAML 提取步骤并用 `bash -e` 执行。沿用上述提交、合成标签和 Python 版本，在隔离 Linux 重新打包。上传前检查、模拟下载后的 Linux 和 macOS 复检均通过 `gzip -t`、解压、内容检查、启动帮助和 21 项离线测试。传输前后 SHA-256 与上方一致。
- 两端各用 Python `tarfile` 生成一组样本。在同目录放置额外同后缀文件，正常样本只输出预期归档路径。截断 gzip、无效 tar、逐个缺少七个必需文件、空依赖锁、四种禁止路径、失效的 `deploy/.env` 符号链接、启动失败、帮助文本不匹配、离线测试失败共 18 个异常样本均返回非零，`GITHUB_OUTPUT` 均为空。
- `actionlint .github/workflows/release-artifacts.yml`（1.7.12）、ShellCheck 0.11.0、Ruby YAML 顺序与依赖断言、六个运行步骤的 `bash -n` 和 `git diff --check` 通过。未实际上传 Actions 产物。若下游平台复检失败，已经通过 Linux 上传前检查的 Actions 产物仍按原策略保留，Release 附件上传会被阻止。

### 2026-12-29 仅在 Linux 验证

在 PR #18 的 `2271e30` 上，`gh run view 52424521611` 显示 Linux 打包、下载复检和两个 Docker 架构均通过，macOS 复检仍在排队。此前已用 `gh run download 52424521611 -n native-linux` 取回该次 Linux 归档，在本地 macOS 上通过启动帮助和 21 项离线测试。

按本次要求移除原生复检矩阵，保留 `Native package (linux)`，不再调度 macOS。Ruby YAML 断言先在原配置下因存在矩阵失败，修订后通过。比对确认仅原生复检的运行器、任务名称表达式和矩阵发生变化。四种触发方式、上传前检查、Linux 下载复检步骤、Docker 构建和五件附件发布条件均未变。`actionlint .github/workflows/release-artifacts.yml`（1.7.12）、ShellCheck 0.11.0、六个步骤的 `bash -n`、`git diff --check` 通过。`git grep -in macos -- .github/workflows/` 无匹配。

新版运行结果见 PR #18 的检查记录。本次未执行实际 Release 上传或目标设备部署。后续 macOS 特有的兼容性问题需在本地验证。若要恢复双平台复检，回退本次运行器调整即可。无数据库变更，无需执行 SQL。
