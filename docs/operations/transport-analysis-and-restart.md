# 热导率与 Green–Kubo 结果复用

热流/应力自相关、累计积分、窗口诊断、副本汇总、单位换算和结果图应优先复用 `analysis/transport.py`、`analysis/transport_runner.py` 及其绘图模块。项目脚本负责映射格式、来源及参数，不重写 Green–Kubo 科学算法。

```python
from llm_materials.analysis.runner import run_analysis

record = run_analysis("request.json", "artifact-map.json", "analysis-output")
print(record.terminal_status, record.statistics["transport_result"]["failure_codes"])
```

request 应绑定正式 recipe card、分析窗口/统计参数、每个时间序列的 `TransportSeriesContract`、资格证据以及输入文件哈希。extensive heat current 和 density heat-current 依照 `current_definition` 分支处理；现有 eV→J、Å→m、ps→s 的独立 SI 测试和 1e22 换算修复应保持，不要用输出后乘常数来补救旧缓存。分析缓存身份包含请求、输入映射、分析实现源码及相关 transport 配方/准备接线源码；修改单位实现、窗口或原始文件会生成新分析，不覆盖旧记录。若项目依赖 `runtime.zip`，把实际 zip 列入 `forward_files`；DPDispatcher 转发清单和 `ExecutionTask.input_hash` 对其实际字节计算 SHA-256，计划/提交审批因此绑定所用版本。无需另造 zip 部署框架。

## 采样轴和段来源

`TransportSeriesContract` 可冻结 `first_step`、`last_step` 与 `sample_every`。计数是包含首尾的采样点数；若生产步数未整除采样间隔，`last_step` 应写实际最后一条输出的步号，而不能直接填 MD 最终步。仅对历史合同缺少 `last_step` 的情况，读取器以 `first_step + i * sample_every` 兼容推导。原始输出必须顺序、连续、有限，不能静默截短、重排、补零或插值。热流/应力联合分析要求共同时间网格；未请求粒子流的单流诊断不应因其不存在而被拒绝。

restart 段沿用 LAMMPS restart 的速度、晶胞和位置；改变 timestep 或积分设置时，应明确验证适用性。每个阶段 receipt 可记录其 `parent_task_id`、`replica_id`、`segment_id`、`source_attempt_id`、`source_scheduler_job_id`、restart 路径与哈希。多个连续段属于同一物理 replica，不是多个独立副本。只有文件哈希不能证明 LAMMPS 实际成功读取了 restart；要以该阶段实际作业退出状态和日志证据判断。

例如，收集并验证漂移段之后，可把实际台账来源随 receipt 一起传入，并把 receipt 作为下一阶段的父证据；作业号应从该 attempt 的调度回执读取，不能按段号推测：

```python
receipt = qualify_transport_drift(
    series,
    parameters,
    parent_task_id=drift_task_id,
    model_hash=model_hash,
    restart_path="drift.restart",
    restart_hash=sha256_file("drift.restart"),
    source_attempt_id=attempt.attempt_id,
    source_scheduler_job_id=attempt.scheduler_job_id,
    segment_id="replica-1-drift",
)
# receipt 绑定 replica/段、实际步号与时间范围、attempt/job、来源和 restart 哈希。
# 下一阶段通过 build_transport_inputs(..., drift_receipts=(receipt,)) 复用其状态。
```

## 解读诊断图与结果

analysis record 中正式汇总与诊断估计分开。`NO_INTEGRAL_PLATEAU`、`INSUFFICIENT_SAMPLING` 等状态不会被作业退出码 0 覆盖。图表展示三方向 HCACF、累计积分、候选窗口、副本诊断和失败代码；温度曲线仅在相应数据存在时绘制。单副本可以报告方向平均，但跨副本标准误应保持缺失；x/y/z 不是三个独立副本。多组分热流定义、热质耦合和参考系处理需在具体项目说明，不能凭数量级接近就声称修正可忽略；如项目决定用 SporTran，由 LLM 核对现场版本/API 并编写薄调用脚本，不要求本项目新增专用集成层。
