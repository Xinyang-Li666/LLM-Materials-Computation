# LLM-Materials Computation（LLM-MC）

## 科研计算 Agent · 计算方法和模型选择

方法目录收录 14 项，含 4 项计算配方、1 项分析入口、3 项离线处理和 6 项指导。新增热膨胀、DeepMD 训练与两相、三相共存的准备示例。准备输入不会提交远端作业。

先用 `llm-materials methods --query MSD` 检索，再用 `llm-materials methods --show 方法ID` 核对输入、单位和适用条件。方法参考 docs/operations/computation-methods.md。
新委托或明确要求换模型时，先刷新当前宿主可选模型和推理强度，用 `llm-materials recommend-models --catalog models.json` 生成建议，见 docs/operations/model-recommendations.md。确认后再通过原绑定流程登记。不得静默替换在途模型，不把建议当成真实派发回执。


LLM-MC 是面向材料计算研究的本地科研编排与执行程序。它运行在研究者自己的 Windows 电脑上，通过 SSH 和调度器连接研究者获授权使用的计算服务器。程序提供配置、已有能力调用、输入输出与来源记录、任务准备、提交边界、监控、结果收集和恢复机制；研究问题讨论、方法选择、项目脚本和结果解释由研究者与 LLM 协作完成。

## 能力与边界

- 组织材料研究工作流，并记录运行身份、输入和结果来源。
- 集成 LLM-MatGen 的结构生成、装饰、转换和轨迹采样能力。
- 通过已有分析脚本和计算配方复用成熟方法。
- 通过 DPDispatcher 适配已实现的执行环境；当前代码包含 Slurm/SSH 执行路径。
- 保护本地配置与凭证，避免重复提交，并支持执行状态检查、收集和恢复。

程序不是材料计算算法集合，也不会替研究者决定科学方法或研究范围。科研协作入口和技能目前以 Codex 为基础。其他具备本地文件与命令执行能力的 LLM 可以按本仓库指南协助安装、配置和排查；这不代表该 LLM 已具备完整科研技能兼容性。涉及科研判断和提交时，研究者仍需按项目授权和现有批准流程操作。

## 近期更新（2026-11-13）

- 四角色共研：负责人、两位研究者和工程师；版本化模型池、实际身份与调用预算、宿主交接和中断恢复。见[共研使用说明](docs/operations/codex-co-research.md)。
- 局域应力与晶格畸变分析：复用分析脚本，支持替位及空位体系和经过选择的逐帧统计。见[使用说明](docs/operations/local-stress-lattice-distortion.md)。
- 默认普通 Slurm 作业和可读名称，数组需要单独授权；报告使用稳定中文主报告并续接研究上下文。

本次是软件与本地测试更新；真实不同模型共研、具体服务器和科学物性的验证按各自验收记录判断，不从单元测试推断。

## 运行环境

- Windows 10/11 本地电脑，Python 3.11 或更新版本；推荐使用 `uv` 管理 Python 与项目环境。
- 可访问所选模型服务的 Codex 环境，或按需配置 OpenAI-compatible 服务。
- 使用 SSH 的计算服务器账号、管理员提供的连接方式，以及该服务器实际安装的软件和调度器环境。
- 安装过程需要本地文件读写、命令执行和访问安装源的能力。不要把密码、API key、SSH 私钥或真实凭证粘贴到 LLM 对话或仓库。

本候选已在 Windows x64、Python 3.12.12、uv 0.13.1 的新环境完成安装及本地功能验证，包含非 editable 安装检查。真实服务器、模型服务和计算提交尚未验证；详见[验收范围](docs/operations/archive-validation.md)，不要把示例当作已连通的服务器配置。

## 安装与首次配置

先阅读[LLM 辅助安装配置指南](docs/operations/llm-assisted-onboarding.md)。指南可在主程序安装前阅读，说明依赖准备、配置初始化、模型设置、Windows SSH profile、验证和恢复。程序配置入口为 `llm-materials --project-root <项目目录> config init` 和 `config status`；指南解释了安装后调用方式。

下载并解压后，可将以下提示词交给具备本地文件及命令执行能力的 LLM。先审阅它准备执行的命令；凭证只在本机受保护的配置或凭证工具中录入：

> 请先阅读仓库根目录的 AGENTS.md、README.md 和 docs/operations/llm-assisted-onboarding.md，再检查本机与项目状态。按照指南协助我在 Windows 配置 LLM-MC，并接入我获授权使用的计算服务器。先复用已有有效配置，不覆盖任何私有配置；如需新建配置，先说明文件位置和内容再写入。不要将凭证、私钥、研究数据或个人路径写入聊天、日志或仓库。不要提交计算任务；先完成本地配置检查，并列出尚未验证的服务器环境事项。

## 仓库内容

主程序与两个同仓包位于 `packages/`；JSON Schema 位于 `schemas/`；`examples/` 含脱敏配置示例；`tests/` 含纯合成夹具；科研操作文档与科研技能分别位于 `docs/operations/` 和 `.agents/skills/llm-materials-research/`。个人配置、凭证、研究数据、运行状态、模型、轨迹、日志、缓存、虚拟环境和 Git 历史不属于发行归档。

集成 LLM-MatGen 的 MIT 许可证随包保存在 `packages/llm_matgen/LICENSE`，来源声明和摘要一并保留。主程序与 `scientific-reasoning` 当前没有许可证文件，本次不替权利人选择开源许可证；向其他研究者提供使用权限时，由权利人明确适用范围。详细文件边界与已知限制见[归档内容说明](docs/operations/archive-contents.md)。
