# 通用材料配置与增量分析

## 材料与任务矩阵

MP 采集接口 `ElasticMPSource.collect(targets)` 必须显式提供 `ElasticMPTarget` 列表。每项包含
`material_key`、`formula`、`composition`，可以限定 `material_id` 和 `crystal_system`。结构来源
也可以是用户文件；MP 不是进入弹性流程的强制前提。材料名称、数量不写在协调器中。

`ElasticCampaignCoordinator.prepare_reference_stage` 接受任意非空、唯一材料清单。应变阶段
必须对应已冻结的参考清单；依据每份方法卡中的六个模式、正负号及幅度组合验证任务完整性。
任务数由材料数及方法卡决定，不要求固定 24 或 72 项。缺失或重复任务、未知材料、模型/方法/
资源绑定漂移会拒绝准备。参考提交通过已有 campaign state 定位，不假设 submission v1 必为弛豫。

参考验收阈值可以用 `ElasticReferenceQualification` 随参考阶段冻结。运行时的
`elastic-preparation.json` 支持可选 `reference_qualification`，含
`max_force_eV_per_A`、`stress_tolerance_GPa`、`target_stress_GPa`、`max_iterations`、
`max_evaluations`。未提供时兼容原有默认值；非默认值进入任务和请求身份。参数须来自当前
研究方案，程序不自行放宽门限。支持配置目标应力不代表非零压力弹性稳定性算法已自动验收。

## 分析复用与质量

新任务调用已有 `analysis.runner.run_analysis`，输入使用 `AnalysisRequest` 与
`AnalysisArtifactMap`。每次显式分析先核对输入内容哈希，再比较请求、参数、实际源码和依赖身份。
全部匹配且三项输出完整时复用已有 `AnalysisRecord` 和时间戳。源码/参数/输入变化或图件损坏时，
旧输出保存到 `history/<旧输出集合摘要>/` 后重新分析。此检查发生在分析入口，轮询不调用分析器。

应变数据缺少正负配对时，不对称性为未评估或仅部分评估，结果不能为 `VERIFIED_RESULT`。
记录每个模式、幅度及正负任务身份，便于定位质量问题；重复任务或重复应变点不能静默覆盖。
现有完整配对的拟合算法、门限和科学结论口径保持不变。本地再分析无需提交新模拟。

## 结构读取与组件验证

LAMMPS data 通过 `MatGenAdapter.read_structure` 或 `matgen.lammps_io.read_lammps_structure`
调用 pymatgen 标准读取器，并提供显式类型映射。不会把 LAMMPS type ID 猜作原子序数。
生成请求包含 LAMMPS data 输入时，须提供 `StructureRequest.lammps_type_map`；适配器通过
现有来源接口读取该文件，再调用原有生成器。输出 data 时同一完整映射传给组件导出器。
`MatGenAdapter.export` 核对实际输出哈希、晶胞度量、周期位置、逐原子类型与完整质量表；
仅当这些检查通过才记录能力回执。包含未占用类型的模型完整映射也必须保留。

已有快照测试用于快速回归；实际运行组件更新时，显式设置 `LLM_MC_TEST_MATGEN_ROOT` 为
选定组件根目录，运行 `tests/integration/matgen/test_actual_component_binding.py`。该测试在
隔离进程读取真正的绑定，测试正交/非正交导出、稀疏占用类型和标准反读。默认未配置则跳过，
不要求每次科研运行重复检查。该变量仅用于测试，不会更改程序私有配置。

当前支持集成发行包与显式外部组件绑定；以实际配置选定的来源为准。无论部署方式如何，
验证与来源记录都应对应实际运行的同一份实现。

站点预计分配与请求资源的区别见 [资源预算说明](execution-resource-estimates.md)。

集中审批、条件式研究授权、固定 Slurm 数组和 PMIx 诊断规则见
[审批与批次执行](approval-and-batch-execution.md)。这些策略按项目显式选择，不自动改写旧项目。
