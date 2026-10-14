# LLM 辅助安装与首次配置（Windows）

本文面向获授权的研究者及协助其配置的 LLM。可在主程序安装前阅读。LLM 应先检查实际文件与环境，再提出需要执行的命令；每步报告结果，不猜测服务器配置。研究者在本机输入凭证。不得将密码、API key、SSH 私钥、私有配置内容、研究数据或私人路径写入对话、命令输出、日志或仓库。

已在 Windows x64、CPython 3.12.12、uv 0.13.1 的独立新环境完成三包及功能依赖安装，并验证本地结构生成、导出及分析。非 editable 安装也通过本地结构操作检查。真实 SSH、模型 API、MP 服务和服务器计算尚未验证；详见[本地验收记录](archive-validation.md)。

## 1. 检查项目与现有环境

确认仓库根目录，先阅读 `AGENTS.md`、本指南、[本地配置说明](local-configuration.md)、[执行与批准流程](approval-and-batch-execution.md)、[准备执行包](prepared-execution-package.md)及科研技能入口 `.agents/skills/llm-materials-research/SKILL.md`。科研入口以 Codex 为基础；其他 LLM 可协助配置，不应宣称完整科研技能兼容。

检查 Windows 版本、磁盘空间、网络、Python 3.11+、Git（源码克隆时）和 `uv`。只报告现有 `.local/config.json`、虚拟环境和成功运行记录是否存在及脱敏状态，不打印文件内容或私钥。已有有效私有配置应保留并复用；`config init` 不覆盖已有文件。损坏配置应停止并交由用户处理，不擅自重建。

LLM 可在已有安装授权内执行以下检查与缺失工具准备，遇到账号登录、系统权限或凭证输入时交给用户在本机完成。先检查 `uv --version`、`git --version`、`ssh -V`，缺少 Git 时可使用获授权的源码下载，缺少 `uv` 时按[官方 Windows 安装说明](https://docs.astral.sh/uv/getting-started/installation/)执行：

```powershell
winget install --id=astral-sh.uv -e
```

若需要复现本次工具版本，且已有 Python/pip，可先选择一个不存在或为空的独立工具目录，再运行 `python -m pip install --target "<独立空工具目录>" "uv==0.13.1"`，随后用 `<独立空工具目录>\bin\uv.exe` 替代下文的 `uv`。这是本次验证采用的工具隔离方式；不向原项目虚拟环境安装 uv，不覆盖已有工具目录。

新终端确认 `uv --version` 后，已验收基线为 Windows x64 + Python 3.12.12 + uv 0.13.1；首次安装建议使用相同版本：

```powershell
uv python install 3.12.12
```

源码要求 Python >=3.11，不表示所有版本已验证。工具已存在且适用时复用，不自动升级；其他版本应单独验证。winget 工具安装命令按官方文档核对，未在本机执行；本次 uv 用独立临时工具目录安装，未改动原开发环境。

## 2. 安装工作区程序包

从获授权的私有仓库下载并解压到用户选择的目录，在仓库根目录运行下列命令。根 `pyproject.toml` 已明确将 `llm-matgen` 和 `scientific-reasoning` 绑定到本工作区，`uv.lock` 统一记录依赖。使用 `--locked` 避免静默更新锁文件。

```powershell
uv sync --python 3.12.12 --locked --all-packages --no-default-groups --extra diffusion --extra transport --extra fps --extra soap --extra sqs
```

此单条命令已在干净 Windows 环境验证；`--all-packages` 将所列 extra 应用于声明它的工作区成员，无须拆成三次同步。参见 [uv sync 命令文档](https://docs.astral.sh/uv/reference/cli/#uv-sync)与[工作区说明](https://docs.astral.sh/uv/concepts/projects/workspaces/)。

三个包分别为 `packages/llm_materials`（主程序）、`packages/llm_matgen`（结构组件）和 `packages/scientific_reasoning`（知识与推理组件）。`diffusion` 安装 MDAnalysis、tidynamics、SciPy；`transport` 安装 SciPy、Matplotlib；`fps` 安装 scikit-learn；`soap` 安装 DScribe、scikit-learn；`sqs` 安装 sqsgenerator。基础包还按各自元数据安装其余依赖。

命令一次安装三个包和全部已声明功能依赖。不要默认启用 `all-llm`、`anthropic`、`openai` 或 `mcp` extra，只有选择对应集成才需要。日常运行使用下文的 `--no-sync`，避免另一条不带这些 extra 的同步命令移除功能依赖。不要仅安装 MatGen 包内的历史局部锁文件。

维护者运行测试时，可在相同同步命令末尾加 `--extra dev`；普通研究者不需要开发依赖。若希望使用非 editable 安装，可加 `--no-editable`，该方式也已验证；仍需保留仓库内指南、技能、Schemas 和示例。

若安装失败，保留脱敏错误摘要和命令，不要反复升级或放宽依赖版本。记录 Python、uv、Windows、失败包和错误码供维护者分析。

## 3. 初始化本地私有配置

源码工作区的全局选项 `--project-root` 放在子命令之前。安装后可运行：

```powershell
uv run --no-sync --package llm-materials llm-materials --project-root "<仓库目录>" config init
uv run --no-sync --package llm-materials llm-materials --project-root "<仓库目录>" config status
```

激活环境后也可调用 `llm-materials --project-root "<仓库目录>" config init` 和 `config status`。先通过 `--help` 核对本机入口。`config init` 创建 `<仓库目录>\.local\config.json` 与必要目录，任何已有文件（包括损坏文件）均不会被覆盖。`config status` 输出脱敏诊断；状态异常时记录错误码，不复制私有字段。

新配置的 `knowledge.scicrucible_source` 默认是 `knowledge/sources`，相对 `.local/config.json` 所在目录解析，即 `.local/knowledge/sources`。空目录可以用于首次启动，无须导入私人知识库。初始化会创建必要目录。

已有配置不会因新默认值被重写。若旧配置包含开发者机器路径，由 LLM 提出具体字段迁移建议，用户确认后仅修改相应字段，保留其他设置和备份；不要用模板替换整份配置。随后运行 `config status` 检查脱敏状态。

## 4. 配置模型服务

默认 `llm.mode` 为 `codex`，使用 Codex 环境，无须另存 API key。若用户选择 OpenAI-compatible 服务，在本机 `.local/config.json` 设置 `llm.mode: "openai_compatible"`，启用 `llm.openai_compatible` 并填写 `base_url`、`api_key`、`low_cost_model`、`strong_model`、`reviewer_model`。模型名应由用户从其服务确认。优先用本地环境变量或系统凭证工具注入密钥；应用需要写入本地私有配置时，限制文件为当前 Windows 用户可读，并确认 `.local/` 被忽略。不要把密钥放入命令行参数、PowerShell 历史、聊天、截图或日志。

实际可覆盖私有配置的变量是 `LLM_MC_LLM_BASE_URL`、`LLM_MC_LLM_API_KEY`、`LLM_MC_LLM_LOW_COST_MODEL`、`LLM_MC_LLM_STRONG_MODEL` 和 `LLM_MC_LLM_REVIEWER_MODEL`。环境变量不会自动选择服务模式；仍需设置 mode 和 enabled。现有模型路由先复用，新配置中的默认模型名称不是用户账号可用性的证明，应按其实际账号和已有批准调整。

Materials Project 是可选外部服务，仅在调用相关结构查询功能时需要 `MP_API_KEY` 或私有字段 `external_services.materials_project.api_key`。不需要这一功能时无需配置。`config status` 不回显密钥，但“configured”只表示配置满足合同，不表示服务请求成功；空知识库的 index 显示 missing 也不等于安装失败。本阶段未执行模型或 MP 请求。

## 5. 准备 Windows SSH + Slurm 执行 profile

向用户/服务器管理员核实主机名、端口、用户名、远端 POSIX 工作根、调度队列、启动脚本以及软件或容器信息。可以只读参考用户已有的成功作业脚本、`.sub`/`.sub.run`、完成日志和作业号；不复制研究参数、独占资源或凭证。无成功案例时按站点手册填写，不猜测队列和软件模块。

复制[Windows SSH + Slurm 示例](../../examples/profiles/windows-ssh-slurm.example.yaml)到私有 `.local/profiles/` 目录，替换 `<USER>`、`replace-with-*`、`login.example.invalid` 等占位项。该 profile 描述 Windows 本地工作根经 SSH 访问服务器，不是服务器本地 `LocalContext`。`local_root` 必须是本机绝对 Windows 路径，`remote_root` 是服务器绝对 POSIX 路径。`backend_options` 含实际 `hostname`、`username`、`port` 和 `retry_count: 0`；队列名单来自管理员确认。公开合同仍使用 `context_type: SSHContext`；适配器内部映射到 `SecureSSHContext`，不要手工改公开合同枚举。

凭证引用使用 `credential_ref: env://LLM_MC_SSH_CREDENTIAL`。对应环境变量必须是 JSON 对象，只允许 `key_filename`、`password`、`passphrase` 三个可选字符串字段；变量缺失、格式无效或未知字段会停止连接。可用空对象 `{}` 选择本机 SSH agent/默认密钥发现，实际站点认证仍需验证。`secret://` 仅保留在历史合同中，目前无凭证存储提供方，不能使用且不会静默回退。程序不会自动从 `.local/config.json` 的 `ssh.private_key_path` 注入凭证；已有该设置时，应在本机将其用于环境变量的 `key_filename`，不得向聊天输出。

例如用户只在自己的交互终端输入密钥路径（不把值写进脚本或聊天）：

```powershell
$sshKeyPath = Read-Host "本机 SSH 私钥文件路径"
$env:LLM_MC_SSH_CREDENTIAL = @{ key_filename = $sshKeyPath } | ConvertTo-Json -Compress
Remove-Variable sshKeyPath
```

加密密钥的口令或密码由用户通过受保护的本机凭证工具注入相同 JSON，LLM 不读取、不打印变量值，不用明文赋值命令写入历史。变量须注入实际运行 LLM-MC 的进程；上述终端设置仅对子进程有效，重开终端后需重新注入。认证值仅在连接时解析，不进入 profile、任务序列化文件或连接异常文本。`backend_options.key_filename` 兼容旧配置，但优先使用环境引用避免路径进入运行记录；冲突设置会被拒绝。

服务器公钥必须来自管理员等可信渠道，并核对指纹。程序读取 Windows 用户目录 `.ssh/known_hosts`，或私有 `backend_options.known_hosts` 指定的文件，使用 Paramiko `RejectPolicy` 核对本次实际连接；未知、变化或无法读取的主机密钥均停止，重连也重新检查。不自动接受首次密钥，不单凭 `ssh-keyscan` 结果建立信任。非默认端口的记录使用 `[主机]:端口`。官方语义见 [Paramiko SSHClient](https://docs.paramiko.org/en/stable/api/client.html)。OpenSSH 的别名和配置文件不会自动导入，profile 须填写实际主机名。

支持的连接选项还有 `timeout`、`look_for_keys`、`allow_agent`、`tar_compress`。当前适配明确不支持 `proxy_command`、`execute_command`、TOTP/交互式 MFA；若站点必需这些方式，先记录缺口，不能绕过身份检查或声称该站点已可用。所有连接与站点验证须另按用户授权执行，本次归档没有真实登录。

示例将 `approved_remote_root` 设为 `null`，代表尚未确认；用户确认后才将它设置为与 `remote_root` 完全相同，并重算哈希。首次 SSH 提交前还需要共享私有状态目录中的 `RemoteRootRegistry` 登记。不要伪造批准记录或提交任务。

`config_hash` 必须按当前 `ExecutionProfile` 合同计算，配置变化后重算。使用仓库中的 `profile_config_hash` 和 Pydantic 模型校验；不得手工复制别的站点哈希。示例哈希不是实际站点配置。

实际恢复绑定的 `profile_path` 入口读取 JSON，不直接读取 YAML。LLM 应在本机将私有 YAML 解析成字典，删除 `config_hash` 及值为 null 的 `container_launcher`、`lammps_executable`、`approved_remote_root`，调用 `profile_config_hash` 后赋回 `config_hash`，再用 `ExecutionProfile.model_validate` 校验并以 `model_dump_json` 保存到新的 `.local/profiles/<站点>.json`。使用独占创建模式，文件已存在时先复用或审阅差异，不覆盖。将这个 JSON 路径记录在项目已有执行绑定中；实际字段见[执行与批准流程](approval-and-batch-execution.md)。

会话恢复时复用该 JSON、本地 `.local/config.json`、项目绑定、共享私有状态目录中的远端根登记及已有环境回执；不要从聊天摘要重建批准。YAML 到 JSON 的转换、哈希与模型合同本阶段可在合成示例上检查，不能据此宣称已登录服务器。

## 6. 核对服务器环境与验证边界

DPDispatcher 是 Windows 本地主程序依赖；服务器需要 SSH/SFTP、远端 shell、站点调度命令以及实际研究所用的 LAMMPS/DeepMD 或其他计算软件。服务器端项目脚本用到 Python 时，按实际 imports 准备 NumPy、SciPy、ASE 等对应依赖，不默认安装整个 LLM-MC，也不照搬本机环境。Slurm 是已有示例和已实现的验证后端；不能将枚举中的其他调度器理解为全部已支持。

按[执行与批准流程](approval-and-batch-execution.md)和[准备执行包](prepared-execution-package.md)核对 profile、容器/模块启动、可执行文件和作业状态。首次 MD 环境需按项目授权执行有界短预检；安装过程中不提交作业，不改动站点共享软件栈或正在运行的环境。

本地可检查 `config status`、CLI 帮助、文件路径及 profile schema。它们不能证明 SSH 登录、远端根可写、Slurm 队列可用、容器/软件兼容或计算成功。所有未实际运行的步骤都应标记为待验证。

## 7. 故障恢复

- `config init` 表示配置已存在：停止初始化，保留原文件，检查脱敏 `config status`；不得覆盖。
- 知识源路径不存在：新配置默认是相对目录；旧配置可能保留历史绝对路径，先审阅迁移而非覆盖。
- uv 安装失败：记录脱敏错误、平台与版本，保留现场，不擅自放宽版本。
- profile 校验失败：检查字段、枚举、绝对路径格式、`retry_count: 0`、SSH `credential_ref` 和哈希；不嵌入密钥。
- 旧 SSH 检查点：新适配不会自动改写旧传输身份；恢复遇到 `SSH checkpoint` 错误时保留原记录，核对已有作业号并制定迁移方案，不能重新提交替代恢复。
- SSH、传输、队列或环境失败：记录脱敏错误码和管理员提供的公开启动说明，不提交私钥、环境转储、研究输入或未授权服务器信息。

先定位失败发生在本地环境、配置、SSH 身份验证、传输、调度还是远端软件启动，再按原因恢复；不要通过盲目重试可能重复收费的作业。
