# Slurm 作业名称与数组使用

普通作业自动命名为 `项目ID（无则run_id）-task_id-8位摘要`，最长 63 个 ASCII 字符。
长名称截断，特殊字符转为连字符。建议使用简短、有意义的项目与 task_id，
例如 `HTO-melt-x008`。短摘要绑定项目／运行、任务和输入，便于区分，但不是唯一身份；
仍以 attempt_id、Slurm 作业号和提交清单进行追踪。

用户可以在执行 profile 的 `backend_options.job_name` 中设置名称主体；
程序仍附加短摘要。该配置属于 profile 身份的一部分，准备新批次时按现有机制重新计算
config_hash 和冻结授权，不修改运行中批次。不在 custom_flags 中另加 `--job-name` 或 `-J`。

名称通过 DPDispatcher 的 custom_flags 正式序列化，不是仅修改本地预览脚本；
恢复后仍生成相同名称。DPDispatcher 内部哈希、工作目录及防重复提交机制保持不变。
每个新 attempt 的 `artifacts/execution/<attempt_id>/scheduler-name.json`
记录名称、项目、run_id、task_id 和 attempt_id；按 attempt_id 对照现有 ledger 中的 Slurm 作业号。
经独立授权的数组以项目／自定义主体、array 和成员数量描述批次，不使用首个状态点冒充整个数组。

## 数组授权

默认使用普通作业。不得因为任务较多而自动切换数组。
普通作业入口在准备时和提交前检查实际生成的 Slurm 脚本，拒绝 `--array`、`-a`（包括紧连取值），
以及声明的 `SBATCH_ARRAY_INX` 环境变量。GPU 行覆盖也不能夹带数组指令。
普通入口不接受数组机器类型。

只有用户明确同意数组成员范围、并发上限和资源预算，且这些内容进入冻结提交方案，
才可使用已有 fixed-array 后端；该后端保留独立策略授权核对、成员映射和防重复提交。
不增加第二套调度系统，不自动重试或拆成大量普通作业。

DPDispatcher 打包任务与 Slurm 数组不是一回事；普通任务打包不会仅因成员多个而被数组检查拦截。
本地检查针对程序管理的正式调度入口，不宣称能够约束用户在外部终端的独立提交。
