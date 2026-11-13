# 通用项目执行包

本入口用于已完成研究讨论、设计/计划/启动审批，并已准备好项目脚本和输入文件的任务。它不实现材料算法，不要求固定阶段 DAG，也不替代已有扩散、热导率或弹性配方。缺少专门配方入口时，可在已批准范围内由 LLM/用户组织项目脚本，并经现有任务台账与 DPDispatcher 执行链路运行。

## 路由选择

仅当已批准设计明确包含：

```json
{"execution_route": "prepared_package"}
```

运行时才调用通用包入口。它不会在专门配方抛错后自动 fallback。若设计选择现有专门配方，则继续沿专门入口执行。通用包在允许的准备、提交审查或前批执行完成状态按既有计划与工件继续；最终仍停在 `submission_review`，提交需用户批准准确的 `manifest_version` 与 `manifest_hash`。重复准备不代表授权新提交。

## 包文件与身份

项目目录中的 `prepared-execution-package.json` 描述 `tasks`、共享 `resources` 和 `execution_strategy`。任务所列 `forward_files` 必须已存在于执行 profile 的 workspace 下对应 `work_path`。文件不得含密钥或私有凭证。脚本和其他输入在计划审批前准备完成；推荐通过 `stage_execution_package(...)` 显式传入任务文件字节。它只写入清单声明的文件、拒绝覆盖不同的已有内容、将 UTF-8 `.sh`/`.bash` 规范为 LF，然后对最终字节计算 `input_hash`。

`prepared_package_hash(raw)` 计算计划需绑定的包身份，不计入每个任务的 `approval_hash` 回指字段，避免“任务哈希包含计划哈希、计划哈希又包含任务哈希”的循环。工作顺序是：先准备材料与任务 → 用 staging 函数取得真实输入哈希 → 写入包描述 → 将包身份写入研究计划并获批 → 将 `approval_hash` 填为获批计划哈希 → 写入项目包文件。包身份或任一转发文件变化后，旧计划/提交审批不再适用。

包可提供 `environment_preflight` 描述首次节点短预检所需的 `PreflightRequest`、setup 输入、potential.mod 和模型路径；此时 `runtime_profile` 必须保持未知，不能填合成版本/哈希。系统复用现有 bounded preflight renderer，生成一个普通 `ExecutionTask`。先观测基础环境，只启动一次 LAMMPS 短 MD，再由实际完成日志确认版本及动态插件能力；不在同一 srun 步额外启动 MPI 帮助进程。预检作为独立 `md_environment_preflight` stage 进入现有 submission review、DPDispatcher、ledger、worker 和 collector；不直连 `sbatch`。实际节点观测、退出码及日志与原 attempt 一起收集。

收集后由既有 preflight 输出检查器产生 passed/failed `md-environment-node` CheckReceipt。证据引用必须能解析到收集档案中的真实文件，并核对路径、存在性和 SHA-256；缺失或损坏时 fail closed。轻量索引只保存 owner 项目及回执指针，正文仍由 artifact store 管理。其他项目可候选查询同站点/队列/启动声明，但只有完整 runtime identity 与所有证据仍匹配才可复用；来源项目的科研审批不会继承。较新失败回执阻止回退旧 passed，也不会自动重提。

正常收集入口同时支持失败/终止作业的已有诊断文件，使用 `diagnostics_only` 与缺失文件清单明确区别于完整输出。
已有归档可通过 `ApprovedExecutionRuntime.run_cycle(..., collect_outputs=True, reviewed_diagnostic_rules=(rule,))`
显式判读，不修改冻结输入、不重提、不设置全局警告白名单。没有完整节点证据时不生成成功回执。
容器环境缓存命中后，准备入口检查宿主启动脚本哈希、镜像文件元数据及按需 SHA-256，识别同路径替换。
首次轻量基线直接核对旧回执的内容哈希，不重新跑 MD；未变化时不重复哈希大镜像。
变更或读取失败分别返回 `MD_ENVIRONMENT_ASSETS_CHANGED` / `MD_ENVIRONMENT_ASSETS_UNAVAILABLE`，
不自动提交复验。该检查不代表排队期间持续监控，也不覆盖额外挂载目录内全部软件。
调用、验证与剩余项见 [轻量接线交付记录](../reports/2026-10-09-runtime-diagnostics-followup.md)。

已验证环境后，通用项目任务继续生成独立 `prepared_execution_package` manifest；环境预检批准不能代替后续项目批次的精确提交授权。环境通过只证明指定节点/软件栈完成了有界诊断，不证明 DP 模型对新材料适用，也不代表扩散、热导率或其他物性结果已验证。组成、温度、步数、墙时和资源数量变化本身不触发完整环境重验；资源队列、节点/加速器类别、启动/镜像、可执行文件或运行库变化会改变身份或要求定向复验。

参考调用：

```python
from pathlib import Path
from llm_materials.workflow.prepared_package import (
    PACKAGE_FILENAME,
    prepared_package_hash,
    stage_execution_package,
)

package = stage_execution_package(
    tasks=task_templates,                 # ExecutionTask 列表；input_hash 将按实际字节重算
    resources=resource_request,
    execution_strategy=strategy_request,
    workspace_root=Path(workspace),
    files_by_task={"task-1": {"run.sh": b"#!/bin/bash\npython run.py\n"}},
)
package_hash = prepared_package_hash(package)
# 研究计划将 package_hash 作为 prepared_execution_package_hash 冻结。
# 计划审批后再将各 task 的 approval_hash 设置为获批计划哈希，并序列化至 PACKAGE_FILENAME。
```

`stage_execution_package` 是准备辅助函数，不会触发 LLM、SSH、调度器或科研计算。运行时再次读取已冻结文件并逐个核对实际输入哈希、profile、计划审批及执行策略，随后调用现有 DPDispatcher adapter 与 ledger 准备一次 attempt；不会提交。失败不自动重试，重复继续不会自动产生新 attempt。多任务可复用现有滑动窗口/数组策略；任务依赖只按选定 backend/controller 的既有支持执行。

扩散和热导率都使用同一包合同，不需要新增按材料或性质分支。任务命令可分别调用项目脚本；脚本复用已有计算输入和分析接口：

```json
{
  "tasks": [
    {"task_id": "diffusion-run", "command": "bash run_diffusion.sh"},
    {"task_id": "gk-run", "command": "bash run_transport.sh"}
  ]
}
```

实际清单仍须包含完整 `ExecutionTask` 字段、资源和执行策略；上述仅示意同一通用入口可表达不同项目脚本。

## 作业、阶段和包计数

- `state_points`：不同材料/温度/压力/组成的科研状态点。
- `routes`：针对状态点选择的研究路线。
- `replicas`：独立物理副本。
- `stage_instances`：实际准备的任务级阶段实例。
- `planned_tasks`：包中列出的执行任务数，不称作 Slurm 作业数。
- `scheduler_jobs`：有实际 scheduler job ID 的不同作业数；提交状态不确定且尚无 ID 时为 `null`，而非零。
- `submission_attempts` 与 `retry_attempts`：以 ledger 中实际 attempt 为准；准备好的任务不等于已提交作业。

一个项目脚本可以在同一调度作业内顺序完成多个模拟阶段；那仍是一个 scheduler job。辅助分析或尚未进入台账的手动工作不推算为任务数。


## 宿主编排与容器 MD 子进程

Python 等宿主控制器可通过 profile 的 `container_subprocess_wrapper` 指定相对路径，
同时保留真实的 `container_launcher` 和 `lammps_executable`。任务命令保持在宿主运行，
子进程脚本由 `render_lammps_subprocess_wrapper(profile)` 生成，必须作为冻结 forward file。
准备时逐字节核对该文件；缺失、越界或与声明启动方式不同则拒绝。
控制器调用该脚本启动 MD；控制器及输入仍独立受输入哈希、审批和输出验收约束。
未指定此字段时，原来的整任务容器启动行为不变。

环境复用依赖真实站点/队列/容器启动声明/软件观测/完整证据；项目 profile 名称不作为软件身份。
宿主编排仅复用 LAMMPS 子进程环境证据，不把控制器算法或收敛标记为通过。
首次环境短测试使用直接启动 profile，取得实际证据后再以相同启动声明接入宿主控制器。
