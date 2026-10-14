# 本地配置与私有知识目录

LLM-Materials Computation 将用户环境配置集中在项目根目录的 `.local/config.json`。首次使用由
Codex 调用内部 `config init` 初始化模板；该命令可重复执行，但绝不会覆盖已有文件，即使已有文件
损坏也会停下交由用户处理。

## 查找与覆盖顺序

MD 容器环境已有有效回执后，通用准备入口会自动检查启动脚本和镜像是否改变，不需要用户新增配置。
首次轻量基线将当前文件与回执哈希核对，之后复用 `.llm-materials/environment-assets/` 元数据缓存；
镜像未变化不重复计算完整哈希，也不重新运行 MD。若报告 `MD_ENVIRONMENT_ASSETS_CHANGED`，
确认是否有预期的环境更新，再安排定向复验；若为 `MD_ENVIRONMENT_ASSETS_UNAVAILABLE`，先检查连接或路径，
不要直接重提节点任务。缓存不是新的节点成功回执。详情见
[通用准备包](prepared-execution-package.md)。

新配置的 `knowledge.scicrucible_source` 默认是 `knowledge/sources`（允许空目录），相对配置文件所在目录解析。旧私有配置不会被覆盖或自动迁移；历史绝对路径需要按用户自己的目录审阅迁移。

SSH 执行使用 profile 中的 `env://` 凭证引用和受信任 `known_hosts`；本地 `ssh.private_key_path` 不会自动注入执行器。具体输入方式与支持边界见 [LLM 安装配置指南](llm-assisted-onboarding.md)。

程序按以下顺序选择第一份存在的配置：显式路径、`LLM_MC_CONFIG`、项目
`.local/config.json`、平台用户配置目录。相对路径一律相对于配置文件所在目录解析，因此模板中的
`knowledge/scicrucible` 实际指向 `.local/knowledge/scicrucible`。

允许环境变量临时覆盖 OpenAI-compatible 服务字段和 `MP_API_KEY`。空环境变量不会删除 JSON
中的值。运行时启动时读取一次并固定配置哈希；运行中修改文件不会改变已经启动的任务，新任务才会
读取新版本。

## LLM 模式

`llm.mode = "codex"` 不需要模型 API。Codex 根 Agent 与子 Agent 使用配置中的模型路由：routine
为 `gpt-5.6-luna`、standard 为 `gpt-5.6-terra`、expert 为 `gpt-5.6-sol`、critical 为
`gpt-6-astra`、review 默认 `gpt-5.6-sol` 并避免与被复核主模型相同。默认推理强度均为
`medium`；任何模型或强度偏离必须先获得用户批准。

`llm.mode = "openai_compatible"` 时必须填写 URL、Key 和三个模型名称。Key 可以保存在 JSON，
但该文件属于高敏感本地资产。

## 科研协作模式

全局默认可在私有配置中选择与模型路由相互独立的科研协作方式：

```json
{
  "research": {
    "collaboration_mode": "collaborative"
  }
}
```

支持 `autonomous`（范围内自主分析并给出决策）、`collaborative`（先形成初步发现和建议，再与用户讨论关键方向，默认值）以及 `co_research`（重要科研分岔处与用户共同推敲）。三种模式都要求完整科学分析；它们不改变所用模型、推理强度、研究授权或提交批准。对单个项目的明确选择保存在项目研究上下文，并优先于全局默认；新一轮明确选择优先于已保存项目设置。更新进展时省略模式字段会保留项目已保存选择，明确设置为 `null` 则恢复继承全局默认。旧配置缺少 `research` 时按 collaborative 读取，无须手工迁移。

阶段报告完成后，可由Codex把研究目标、当前结论与证据范围、竞争解释、未决问题、推荐下一步及相关报告链接保存到该项目。新会话通过恢复项目读取上下文；这份摘要用于科研续接，不授予计算或提交权限。

## 安全与备份

- `.local/` 和本地配置导出名已被 Git 忽略，发布审计也会硬阻断它们。
- 状态与诊断只显示“是否配置/是否可用”，不会显示 Key、私钥路径或私人知识绝对路径。
- 不要把 `.local/config.json`、SSH 私钥、模型文件和论文全文复制到源码或报告目录。
- 备份时使用受控加密存储；恢复时先放回 `.local/config.json`，再运行 `config status` 检查。
- 若权限收紧失败，程序只返回安全警告码；应在操作系统中限制该文件仅当前用户可读。

新配置默认使用同一发行包中的集成 LLM-MatGen（版本要求不低于 0.2.0）。现有配置若含
`components.llm_matgen.root` 且未填写 `mode`，会继续按显式 external 模式读取。需要使用外部
开发目录时配置 `mode: "external"` 与 `root`；集成模式不需要路径。绑定失败时程序暂停，
不会静默切换实现。运行身份记录版本、Git 提交（若有）和组件内容摘要，不记录私人绝对路径。

LAMMPS data 导出支持六方及一般三斜晶胞。导出器保留 LAMMPS restricted-triclinic box，
并要求显式完整类型映射。导出后通过标准读取器核对晶胞度量、周期坐标、逐原子类型和完整质量表；
不得只根据体积或 tilt 字段认定成功。

源码工作区的基础安装候选入口是 `uv sync --all-packages`，但当前还缺少同仓
`scientific-reasoning` 的显式来源映射，且基础同步不会选择全部功能 extra。
请先按[安装指南](llm-assisted-onboarding.md)处理待修正项与功能依赖选择，不把该基础命令视为完整功能安装验收。
不使用 uv 时，也可在同一环境中安装 `packages/llm_matgen`、`packages/scientific_reasoning`
和 `packages/llm_materials`。部署时应以实际安装包和导入路径为准；仅在源码树中存在文件不算
集成成功。MP API key 可保存在私有 `.local/config.json` 的
`external_services.materials_project.api_key`，不得写入仓库或结构操作请求。

## SSH 项目工作根

### 首次 MD 配置：优先学习成功案例

首次接入一个站点/软件环境时，优先请用户提供一个已成功完成的最小案例路径：
提交脚本及实际启动脚本（DPDispatcher 的 `.sub` 和 `.sub.run`）、输入/`potential.mod`、
完成日志和作业号即可。已有服务器案例可只读引用，不要求复制模型、轨迹或凭证。
没有案例也可按站点手册配置；这不是新的强制门。

从实际案例提取分区、MPI 进程/线程数、资源、环境脚本、容器与绑定路径、容器内环境、
可执行文件和插件加载方式，并映射到已有 execution profile。区分通用启动信息与案例专属的
温度、模型、步数、独占节点和墙时，不照搬科研参数或继承原审批。
以完成日志/调度状态确认案例确实成功；DeepMD 插件可能只在正常运行时加载，
不能仅因 `lmp_mpi -h` 不列出它就判定不可用。
环境探测不在同一 `srun` 步内先额外启动 LAMMPS 帮助进程再启动 MD；保持成功案例的
单次 MPI 启动方式，从实际短运行日志获取版本与插件能力，不让探测本身改变启动行为。

复用有效环境回执；确需首次验证时仅作一次获准的有界短运行，记录真实身份和证据。
后续同环境不重复索要案例或重建配置，只有启动环境变化或具体异常才定向检查。
成功案例是配置依据，不冒充当前节点回执或新模型适用性证明。

使用 SSH 后端准备 DPDispatcher 任务时，profile 中的 `approved_remote_root` 必须与
`remote_root` 完全一致。调用执行适配器还须提供稳定的 `project_id`，以及所有项目共用的
本地私有状态目录所创建的 `RemoteRootRegistry`。它按 SSH 主机、端口和项目记录已确认
的远端根；同一项目重复准备可复用，其他项目占用相同或上下级目录则在上传前阻断。
登记文件仅含项目标识和目录，不含密钥；不要为每个任务新建独立登记目录，否则无法
发现跨项目冲突。真正提交前还会只读核对该登记，丢失或变化即暂停。变更已绑定的
项目根须单独审阅，不会在继续或轮询中静默切换。
