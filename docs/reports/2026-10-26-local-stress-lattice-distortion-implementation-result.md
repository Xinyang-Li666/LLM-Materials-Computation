# 局域应力与晶格畸变功能卡实施交付

日期：2026-10-26。状态：P1–P6 完成，本地功能与方法接线验收通过；实机测试未开展。

## 1. 可使用的能力

- 独立功能卡已接入主科研技能，面向局域应力和晶格畸变，不路由到力学加载曲线。
- 已有结果可以走正式 `analysis.runner.run_analysis`，性质标识 `local_stress_distortion`；从结构开始仍由 LLM 调用已有建模、输入和通用执行能力，不新增专用模拟 runner。
- 支持置换与空位、非连续 ID、显式编号重映射；缺失位点保留，无效拟合不填零。
- 支持 total／internal 两种应变视角、正交／非正交周期晶胞、参考 cutoff、按母相中心子晶格 cutoff，以及由成熟参考近邻确定边界的固定 N。
- 默认仅维里应力，可读取明确包含动能的总应力；统一符号、压力乘体积与压力单位、Voronoi／已提供体积和已有归一化输入。
- 六／九分量来源先核对定义；不默认丢弃非对称张量分量。
- 仅分析明确选择帧，保留实际步数／时间；空间与时间统计分开。缺应力保留应变，某视角不适用时保留其他有效视角。
- 已有分析缓存与逐帧附属工件支持同请求复用、新增帧增量分析、定义变化重算和产物缺失重算；没有第二套数据库或缓存台账。
- 输出中文图、图注／方法、CSV、分析记录、逐帧清单及数值工件；已通过既有 ReportBuilder 证据引用集成，不新增报告引擎。

功能卡采用简短研究决策指引，不把 Al 的参数、科研结论或复杂审批话术推广为通用要求。研究选帧与可选专题仍由对话决定。

## 2. 实际修改位置

- `.agents/skills/llm-materials-research/cards/local-stress-lattice-distortion.md` 与主技能路由。
- analysis 包新增 `local_structure_models.py`、`local_structure_io.py`、`local_structure.py`、`local_structure_statistics.py`、`local_structure_outputs.py`、`local_structure_runner.py`。
- 既有 `analysis/runner.py`、`cache.py`、`recipes/base.py`、`schema_export.py` 的最小注册和输出接线。
- 新参数 schema；新增性质涉及的 analysis-request、recipe-card schema 快照。没有批量覆盖无关 schema。
- `packages/llm_materials/pyproject.toml` 的 `local-structure` 可选依赖组。
- [使用说明](../operations/local-stress-lattice-distortion.md)、能力边界说明、设计和实施计划状态。

已有混合工作区变更保留；上述列表只描述本轮工作，不能把 git 全部差异都归于本次实现。

## 3. 依赖与验证

本地安装 OVITO 3.17.1；新增 traits 7.2.0、PySide6-Essentials／shiboken6 6.12.0，原 NumPy 2.2.6 未升级。
OVITO 和 matplotlib 版本进入分析身份。未修改服务器环境或容器。

最终联合命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/analysis/test_local_structure_models.py tests/unit/analysis/test_local_structure_io.py tests/unit/analysis/test_local_structure_stress.py tests/unit/analysis/test_local_structure_statistics.py tests/scientific/analysis/test_local_structure.py tests/integration/analysis/test_local_structure_runner.py tests/unit/contracts/test_schema_snapshots.py tests/integration/analysis/test_runner_pipeline.py tests/integration/analysis/test_transport_runner.py tests/integration/analysis/test_diffusion_runner.py -q -p no:cacheprovider --basetemp=.tmp/local-structure-p6-final03
```

实际：**152 passed，24 warnings，14.10 秒**。警告来自既有 spglib 弃用提示和 MDAnalysis 测试夹具质量猜测，不是本轮本地指标失败。没有声称运行全仓测试。

Ruff：本轮新增源码／测试、涉及的 cache、runner、性质类型、schema 导出和验收脚本均通过。
新增 6 个源码模块 mypy（follow-imports=silent）通过。主科研技能 quick_validate 通过。
独立 Python 进程禁止导入 OVITO 时，基础 models、参数和正式 runner 仍可导入；实际缺依赖调用有安装指引。

测试包括受控零变形、均匀拉伸、剪切六分量顺序、刚体转动、非正交 PBC、空位、ID 重映射、子晶格 cutoff、固定 N、应力符号及 bar／eV 转换、总应力来源、非选帧不分析、部分结果、共享直方分箱、增量缓存、缺失产物恢复、通用包收集清单、schema 和原有弹性／扩散／热输运入口回归。

## 4. Al 案例对照与图表

[验收材料入口](../acceptance/2026-10-26-local-stress-lattice-distortion/README.md) 保留实际来源、参数和产物。
只读使用一个 13,500 原子完整构型，不裁剪周期邻域，不重算弛豫、不修改 Al 原目录。

旧兼容应变公式均值 0.0114428648139，新方法同公式均值 0.0114373980512，相对差异约 0.048%。
全原子平均绝对差 1.7483×10⁻⁵，最大差 3.4396×10⁻⁴，均为无量纲应变。
旧脚本用参考晶胞包裹两态位移，新实现交由成熟工具处理实际晶胞；不能仅凭均值接近证明所有局域定义等价。

没有改写旧数值以消除差异，也不将旧报告的力场说明当作实际模型验证。旧原子应力来源保留 total 定义；新计算默认仍为 virial。

实际查看了代表 PNG：中文标题／坐标／图例可读，无明显截断。检查中修正各元素不同直方分箱造成的比较问题，采用指标内共享分箱并加测试。图注明确纵轴为选定帧等权的区间概率，不是置信区间。

## 5. 实际边界与下一步

当前支持参考位点对应明确的晶体；不能可靠匹配、发生扩散换位或明显重构时不强行解释参考态应变。
固定参考 N 当前范围 3–63；N 切开简并壳层时明确提示选完整壳层／cutoff，多 cutoff 模式成本高于统一 cutoff。
internal 晶胞映射及默认 Voronoi 路线要求合适的周期边界；非周期情形保留可解释部分，不构造无界体积应力。
当前几何／cutoff 单位要求 Å。已计算的总应力可读，但不会凭温度重构缺失原子动能。

有限温度流程完成本地指定帧与统计验证，未开展新的有限温度研究计算；DP 插件的实际原子维里路径、新模型适用性和节点环境兼容仍须实机确认。没有未声明的核心实现缺口，也没有把这些尚未进行的实机工作标成通过。

下一步按用户安排制定有界实机方案，验证实际结构准备／输入、原子维里计算、提交、监控、收集、分析及主报告。优先复用成功环境；具体材料、模型、状态点、帧数、资源及停止条件另外确定。

本轮没有连接服务器、提交作业、修改模型路由、启动子 Agent 或提交 Git。部署或下一轮计算建议不构成授权。
