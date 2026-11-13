# 局域应力与晶格畸变使用说明

## 能力与安装

分析器使用 OVITO 3.17.1 完成参考构型原子应变、周期晶胞处理与 Voronoi。
支持置换与空位、静态／有限温度指定帧、total／internal 两视角、全体系／分元素统计。
默认仅维里，应力为 GPa、拉伸为正；可读取明确定义的已有总应力。

在项目分析环境中安装可选依赖，不修改服务器 MD 容器：

```powershell
.venv/Scripts/python.exe -m pip install -e "packages/llm_materials[local-structure]"
```

通过 Codex 提出研究目标即可，由 Agent 讨论参考、邻域、弛豫或选帧方案并准备内部输入。
没有应力数据时可以只做应变，不自动提交补算。

## 示例一：已有结果分析

现有入口保持不变：

```powershell
.venv/Scripts/python.exe -m llm_materials.analysis.runner --request request.json --artifact-map artifact-map.json --output-dir analysis
```

`AnalysisRequest.property_kind` 设为 `local_stress_distortion`；`parameters` 示例：

```json
{
  "current_ref": "current",
  "analyses": ["strain"],
  "condition": "finite_temperature",
  "temperature_K": 300,
  "reference_temperature_K": 300,
  "reference_ref": "reference",
  "reference_frame": 0,
  "reference_kind": "same_temperature_parent",
  "strain_views": ["total", "internal"],
  "neighbors": {"mode": "cutoff", "cutoff": 3.1},
  "frames": {"indices": [20, 50, 80], "plan_ref": "artifact://analysis-plan-v1", "reason": "已讨论的代表采样"},
  "type_map": {"5": "Al", "17": "Cu"},
  "timestep_ps": 0.001
}
```

3.1 Å、温度和帧号均为示例，不是科研默认。顶层 request 仍需 analysis_id、study_id、run_refs、
artifact_refs、artifact_hashes、recipe_ref、unit_system、volume_definition 和 output_root。
JSON Schema：`schemas/analysis/local-structure-analysis-parameters.schema.json`。

`artifact-map.json`：

```json
{"files": {"current": "current.dump", "reference": "reference.data"}}
```

输入 refs 和哈希必须与实际工件一致。坐标、晶胞和 cutoff 当前要求 Å；时间由真实 step×timestep_ps 得出，
未提供时间步长时不猜物理时间。参考是明确构型，不把两条独立轨迹逐帧配对。

需要应力时将 stress 加入 analyses，显式提供 stress_source，例如已输出的 LAMMPS 标量列：

```json
{
  "kind": "lammps_stress_volume",
  "unit": "bar*angstrom^3",
  "contribution": "virial",
  "columns": ["v_sxx", "v_syy", "v_szz", "v_sxy", "v_sxz", "v_syz"],
  "order": ["xx", "yy", "zz", "xy", "xz", "yz"]
}
```

以上列若已在原脚本除体积换为 GPa，则必须改为 kind=normalized_stress、unit=GPa，不得再除一次。
每列名称以实际 OVITO 导入属性为准。raw configurational_virial 的应力转换包含负号，
LAMMPS stress-volume 已含应力符号；`sign` 表示在 kind 约定之外是否需翻转压缩为正的来源，不用于重复修正维里负号。
含动能的来源同时设置 source.contribution=total 和 stress_contribution=total，不会反推缺失速度。

## 空位与子晶格

相同原子 ID 可直接对应，不连续 ID 合法。若编号已改变，可提供 mapping_ref，指向如下 JSON 工件：

```json
{"current_to_reference": {"1001": 11, "1002": 14}, "sublattices": {"11": "A", "14": "B"}}
```

显式映射须覆盖全部当前原子，以上只是格式示例。缺失母相 ID 保存为空位位点，不生成虚构原子。
`neighbors.by_sublattice` 可按母相位点标签设置中心原子 cutoff；没有标签时不按掺杂元素猜子晶格。
固定 N 示例为 `{"mode":"fixed_reference_count","count":12}`，支持 3–63；若 N 切开等距壳层则返回明确缺口。
固定 N 可产生多个中心 cutoff，较统一 cutoff 昂贵，选用时结合体系规模讨论开销。

## 示例二：从结构开始准备计算

复用 LLM-MatGen 结构与映射输出、完整模型 type-map 和 `potential.mod`。按项目选择：

- 固定晶胞、只弛豫原子；或晶胞—原子共同弛豫；
- 有限温度已有采样方案；或对已确认选帧做 LAMMPS 单点／rerun。

保留 atom id、type、完整晶胞、坐标及明确的原子应力列。以下仅说明兼容的 LAMMPS 原子维里路径应如何声明，
不是所有 DP／LAMMPS 版本都已实机验证的通用输入：

```text
include potential.mod
compute local_stress all stress/atom NULL virial
dump local_out all custom 100 local.dump id type x y z c_local_stress[1] c_local_stress[2] c_local_stress[3] c_local_stress[4] c_local_stress[5] c_local_stress[6]
```

输出间隔 100 只是示例。`virial` 才明确排除动能，`NULL` 不是排除动能。实际 DP 插件须确实提供原子维里，
不盲目照搬 centroid/stress/atom，不按原子数分摊全局维里。
以上是项目输入片段，不是可直接提交的完整模拟脚本；资源、步数、路径和停止条件在研究项目中确定。
调用现有通用准备／DPDispatcher／收集入口，实机测试另行授权；不创建专用连续 runner。

## 产物与解释

`analysis-record.json` 供原有程序读取；`local-structure-result.json` 与 CSV 区分空间和时间统计；
`local-structure-frames.json` 列实际帧和 `frames/` 数值工件摘要。
`local-structure-distributions.svg` 和 `local-structure-method.md` 为中文图及方法附件。
缓存绑定帧内容、参考、映射、方法和软件版本；新增选帧只计算新增帧，不凭文件名／帧号复用。

应变 tensor 顺序 xx, yy, zz, xy, xz, yz；平均正应变=tr(E)/3，等效偏应变=sqrt((2/3)E_dev:E_dev)。
旧 Al 的 legacy_al_eps_eq=sqrt((3/2)E_dev:E_dev)，二者不能混用。
应力来源九分量不对称时不会丢弃后三项或默认对称化。无效应变不填零；缺某子项交付其余有效结果。

把图注、关键数值与机制解释融入项目持续主报告；此方法附件不等于科研报告已经完成。
首轮本地验收仅验证软件和受控方法，真实模型与节点计算、材料机制结论均需后续证据。
