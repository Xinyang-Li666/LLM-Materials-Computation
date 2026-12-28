# LLM-Materials Computation · 材料科研计算 Agent

**把一个材料问题变成可检查、可执行、可追溯的计算任务。** 你可以先用自然语言描述想研究的物性，让 Agent 找到合适的方法、解释需要哪些输入，再决定是否运行。程序负责保留参数、作业号、输出来源和恢复记录，方便下一轮研究接着做。

[计算方法目录](docs/operations/computation-methods.md) · [安装配置](docs/operations/llm-assisted-onboarding.md) · [多角色共研](docs/operations/codex-co-research.md) · [任务审批与批量执行](docs/operations/approval-and-batch-execution.md)

> **选哪个仓库？** 想在终端、项目脚本或 Codex 中组织科研计算，使用这个仓库。希望在浏览器里查看材料表、主报告、任务状态和协作轨迹，下载 [材料科研工作台](https://github.com/Xinyang-Li666/LLM-Materials-Workbench)。工作台已经包含计算编排程序，无需重复安装。

## 从一个问题开始

假设你手里有一组分子动力学轨迹，想比较不同温度下的离子扩散。可以把下面这段交给能访问本地项目的 Agent。

> 我想比较不同温度下的离子自扩散系数。请先查找已有 MSD 方法，检查轨迹是否能追踪同一原子、怎样处理跨周期边界，以及时间和长度单位是否明确。列出缺失信息和拟合区间的选择依据，再给出分析方案。先不要提交计算。

在这个例子中，Agent 应先判断数据能否支撑比较。如果轨迹缺少稳定的原子身份，或无法恢复跨边界运动，就应说明影响。完成分析后，保留所选原子、时间区间、单位换算、拟合结果与原始轨迹的对应关系。参阅 [MSD 自扩散工作流](docs/operations/self-diffusion-workflow.md)。

## 可以用它做什么

| 研究环节 | 可以复用的能力 | 你能检查的结果 |
| --- | --- | --- |
| 选方法 | 按物性、软件或关键词检索已有方法 | 所需输入、适用条件、可调用入口和限制 |
| 准备结构 | 调用随仓库提供的 LLM-MatGen 生成、装饰、转换结构和采样轨迹 | 结构来源、组成、参数及生成结果 |
| 制定方案 | 在支持的宿主上组织负责人、两名研究者与工程师协作 | 独立提案、分歧、模型身份和交接记录 |
| 准备与提交 | 整理输入、估算资源，通过已配置的 SSH、Slurm 和 DPDispatcher 执行 | 待审执行包、批准范围、作业号和任务台账 |
| 跟踪与恢复 | 核对排队、运行和结果回收状态，处理连接中断 | 已完成项、待核实项和可继续的步骤 |
| 分析与报告 | 复用已有分析脚本，关联结果、参数和输入来源 | 可追溯的结果表、研究上下文与持续更新的主报告 |

## LLM-MatGen · 项目沿革与致谢

特别感谢 [@wyz-eceshi](https://github.com/wyz-eceshi) 在[原版 LLM-MatGen](https://github.com/Xinyang-Li666/LLM-MatGen) 基础上持续投入开发，进一步拓展了材料晶体结构建模能力。也感谢所有为 LLM-MatGen 贡献代码、文档和使用反馈的同事。

如果你正在构建缺陷、晶界、异质界面或位错模型，欢迎查看 [@wyz-eceshi 维护的 LLM-MatGen](https://github.com/wyz-eceshi/LLM-MatGen) 及其[发布记录](https://github.com/wyz-eceshi/LLM-MatGen/releases)。该扩展项目提供 11 类结构生成器，支持导出 POSCAR、CIF 和 LAMMPS data 文件。

本仓库随附的 LLM-MatGen 版本为 **0.2.0**，详见[集成来源](packages/llm_matgen/UPSTREAM.toml)。两个仓库独立发布，版本号不能直接比较。扩展项目中的功能请以对应版本的说明为准。

## 14 项计算方法，分别能做到哪一步

| 复用方式 | 方法 | 如何使用 |
| --- | --- | --- |
| 4 项计算配方 | Green–Kubo 热导率、Green–Kubo 剪切黏度、MSD 自扩散系数、有限应变弹性常数 | 按项目参数构建计算卡，核对条件后准备执行包 |
| 3 项离线处理 | 线热膨胀系数、多相共存、DeepMD 训练准备 | 在本机处理已有数据或准备输入。多相共存含两相熔点和三相共晶示例，三相仍待实测 |
| 1 项分析工具 | 局域应力与晶格畸变 | 安装 `local-structure` 可选依赖，指定参考结构和分析帧 |
| 6 项方法指导 | 熔点曲线拟合、双向热力学积分、氧化轨迹碳链及产气追踪、开放数据氧化热力学、Al–Cu 时效硬度建模、氧乙炔线烧蚀率预测 | 用于选择方法、核对条件。需另查项目脚本与已审核实例 |

查看[方法的输入、输出及复用限制](docs/operations/computation-methods.md)，或直接阅读 [Green–Kubo 输运](docs/operations/green-kubo-transport.md)和[局域应力与晶格畸变](docs/operations/local-stress-lattice-distortion.md)的操作说明。

## 第一次使用，先在本机算一个能手算核对的例子

准备 Windows 10/11、[uv](https://docs.astral.sh/uv/) 和可访问的依赖源。在仓库根目录打开 PowerShell。安装依赖需要网络，下面的示例计算无需模型、数据库或集群账号。

~~~powershell
uv python install 3.12.12
uv sync --python 3.12.12 --locked --all-packages --no-default-groups --extra diffusion --extra transport --extra fps --extra soap --extra sqs
$mc = (Resolve-Path .\.venv\Scripts\llm-materials.exe).Path
& $mc methods --query MSD
& $mc methods --show linear-thermal-expansion
~~~

用内置合成数据计算线热膨胀系数。下面的命令会在系统临时目录新建一个独立文件夹，保留输入供复查。

~~~powershell
$demo = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
$inputFile = Join-Path $demo.FullName 'cte.json'
& $mc methods --example cte | Set-Content -LiteralPath $inputFile -Encoding UTF8
& $mc methods --run linear-thermal-expansion --input $inputFile
~~~

**怎样判断结果合理？** [示例输入](packages/llm_materials/src/llm_materials/recipes/examples/cte.json)从 300 K 升到 600 K。取平均体积的立方根作为等效长度，端点分别为 10.00 Å 和 10.03 Å。长度相对增加 0.003，除以温差 300 K，得到 **10 × 10⁻⁶ K⁻¹**。因此 `alpha_linear_secant_per_MK` 应接近 `10`，`submitted` 应为 `false`。等效长度只能描述整体变化，不能用来判断各晶轴的膨胀差异。

## 接入自己的研究项目

1. **准备本地配置。** 按[安装指南](docs/operations/llm-assisted-onboarding.md)检查已有环境，用 `config status` 确认配置状态。凭证只保存在本机受保护的位置。
2. **按需启用共研。** 由负责人读取宿主最新可用的模型和推理强度，再运行 `llm-materials recommend-models --catalog models.json`。推荐只覆盖兼容的模型，用户确认后再绑定。已有任务继续保留原绑定。见[模型选择](docs/operations/model-recommendations.md)。
3. **核对执行环境。** 准备获授权的服务器账号、软件、势函数和类型映射。优先复用已验证的运行配置，检查[资源估算](docs/operations/execution-resource-estimates.md)与[执行包](docs/operations/prepared-execution-package.md)。
4. **按批准范围执行。** 默认使用普通 Slurm 作业，数组任务须另行授权。若连接中断且提交结果未知，先核对调度器与本地台账，避免重复提交。见[分析与续算](docs/operations/transport-analysis-and-restart.md)。

<details>
<summary><strong>复制给本机 Agent 的安装提示词</strong></summary>

> 请阅读仓库根目录的 AGENTS.md、README.md 和 docs/operations/llm-assisted-onboarding.md。先检查并复用已有配置，不覆盖私人文件。按指南安装，在独立临时目录运行合成热膨胀示例，报告结果、单位、输入位置和仍未验证的依赖。不要读取或输出凭证，不调用付费模型，不连接服务器，不提交计算。

</details>

## 使用范围与许可

科研协作入口以 Codex 为主。其他能读写本地文件和运行命令的 Agent 可根据指南协助安装，完整的角色派发与回收需单独验证。离线示例只核对计算步骤，真实材料的模型适用性、采样充分性和结论仍需研究者判断。

[程序包](packages/) · [配置示例](examples/) · [测试](tests/) · [科研技能](.agents/skills/llm-materials-research/) · [归档内容与边界](docs/operations/archive-contents.md)

LLM-MatGen 保留[原 MIT 许可证](packages/llm_matgen/LICENSE)。主程序与 scientific-reasoning 未单独声明开源许可证，使用和再分发前请向权利人确认授权范围。
