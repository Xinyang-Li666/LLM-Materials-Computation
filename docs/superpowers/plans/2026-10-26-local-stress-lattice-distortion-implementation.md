# 局域应力与晶格畸变功能卡实施计划

日期：2026-10-26  
依据：[已确认设计](../specs/2026-10-26-local-stress-lattice-distortion-design.md)。  
状态：P1–P6 已完成；本地验收通过，实机测试另行确定。  
交付目标：方法卡、可复用成熟工具适配、统一统计与图表、现有入口最小接线、本地定向验收。实机测试另行确定。

## 执行约束

- P1 → P2 → P3 → P4 → P5 → P6 串行推进。每包只读相关实现和直接调用者，不重复阅读全部历史材料。
- 使用项目 `.venv`；先写描述新行为的失败测试，再做最小实现和必要重构。工具行为探测可以先用测试验证，不以自行实现科学算法使其通过。
- 复用 LLM-MatGen、通用准备包、执行器、现有分析 runner、缓存／工件、报告和研究上下文，不新增专用模拟 runner、审批状态机或全局科学资格门。
- 分析所需选帧由研究对话明确并记录，执行层只接受明确帧集合。已确认方案内不逐帧审批；默认不计算全部帧。
- 本轮允许在本地安装必要分析依赖，不改服务器或 MD 容器，不连接服务器，不提交科研作业，不更改模型路由，不启动子 Agent。
- 保留混合工作区、Al 原始研究目录和旧报告。不自动提交 Git，不清理或覆盖其他变更。每包更新本计划和简短续接记录，不每包另造一份总结报告。
- 普通适配细节自行解决；成熟工具无法覆盖而需要新科学算法、显著改动环境或扩大范围时，说明具体缺口后讨论。

## 文件布局与必要接线

下列新文件为建议的实现边界；同职责的已有实现优先复用，不为凑文件数拆分。

| 文件 | 职责 |
| --- | --- |
| `.agents/skills/llm-materials-research/cards/local-stress-lattice-distortion.md` | 新功能卡，讨论项、默认方法、调用和边界 |
| `.agents/skills/llm-materials-research/SKILL.md` | 仅增加简短触发路由 |
| `packages/llm_materials/src/llm_materials/analysis/local_structure_models.py` | 参数、帧选择、参考态、张量来源及部分结果定义 |
| `.../analysis/local_structure_io.py` | 成熟读取器适配、帧元信息、ID／位点映射和输入归一化 |
| `.../analysis/local_structure.py` | OVITO 调用、两种应变视角、应力转换及张量派生量 |
| `.../analysis/local_structure_statistics.py` | 分元素／全体系空间统计与时间统计 |
| `.../analysis/local_structure_outputs.py` | 数值文件、图表、中文方法与图注数据 |
| `.../analysis/local_structure_runner.py` | 分析子函数，挂在现有 runner 下；不是模拟连续 runner |
| `.../analysis/runner.py`、`cache.py`、`__init__.py` | 分支、可选导出、依赖身份和输出清单 |
| `.../recipes/base.py`、`schema_export.py` | 必要性质类型与公开参数 schema |
| `packages/llm_materials/pyproject.toml` | 分析可选依赖组 `local-structure` |
| `docs/operations/local-stress-lattice-distortion.md` | 用法、已验证能力与实机测试边界 |

测试按 `tests/unit/analysis/test_local_structure_*.py`、`tests/scientific/analysis/test_local_structure.py` 和 `tests/integration/analysis/test_local_structure_runner.py` 布置。小型可公开测试数据放 `tests/fixtures/analysis/local_structure/`，不复制模型、完整 Al 轨迹或私人文件。

## 统一接口约定

新增性质标识：`PropertyKind.LOCAL_STRESS_DISTORTION = "local_stress_distortion"`。
分析参数存于现有 `AnalysisRequest.parameters`，使用 `LocalStructureAnalysisParameters` 校验，不另造顶层请求协议。

参数对象应包含以下实际执行信息：

- `analyses`：非空的 stress／strain 子集；不可用的子项与实际选择区分。
- `condition`：static／finite_temperature；记录参考及当前温度来源，不凭文件名猜测。
- `reference_ref`、`reference_frame`、`reference_kind`：strain 必填；kind 为 static_parent／same_temperature_parent；不默认 frame 0。
- `mapping_ref`：位点映射工件；若用共有唯一 ID 直接对应，显式记录此模式及缺失 ID。ID 不连续合法，重复或冲突不合法。
- `strain_views`：total／internal 的非空子集；用户在方案中选择，结果分别保存。
- `neighbors`：cutoff（全局或按中心子晶格配置）或 fixed_reference_count；壳层在讨论中转换为可复现数值。子晶格标签来源必须明确，不能仅按置换后的元素猜测。
- `frames`：显式帧索引列表、选择方案引用、选择理由；索引非负、去重、边界合法。静态也显式选定构型，不用 `all` 或隐含全选。
- `stress_source`：lammps_stress_volume／normalized_stress／configurational_virial 的明确枚举语义；提供分量列映射、单位、符号、virial／total 及体积来源。没有应力时可省略。
- `stress_contribution` 默认 virial。已有 total 输出不能因默认值而改标 virial；无法分离时保留其真实定义或不计算该子项。
- `volume_method` 默认 voronoi；已经归一化的输入不重复除体积；全局晶胞体积继续沿用原 `AnalysisRequest.volume_definition`，原子体积单独记录，不把两者混成一种定义。
- `statistics`：明确所选分位数及时间汇总方式，默认不给置信区间。

以上为数据与复现参数，不增加一套审批记录。方案引用必须来自项目实际讨论／产物，不能让参数中的一个 `approved=true` 充当科研授权。

内部接口建议：

```text
inspect_local_structure_source(path) -> SourceInfo
load_selected_local_frames(path, selection) -> Iterator[LocalFrame]
analyze_local_structure_frame(current, reference, parameters) -> FrameResult
summarize_local_structure(frame_results, parameters) -> LocalStructureSummary
run_local_structure_analysis(request, resolved, identity, output_dir) -> AnalysisRecord
```

`LocalFrame` 保存 ID、元素／类型映射、坐标、完整晶胞与原点、PBC、帧号、步数、时间及可选张量／体积／速度。数组使用内部对象，不把数万个原子塞进 Pydantic JSON 请求。JSON 中无效指标用 null 配合有效性／原因；原始数值数组允许 NaN，但有独立有效掩码，不向 JSON 写 NaN。

## P1：成熟工具与科学定义小样本验证

- [x] P1 完成

**先读**：设计第 5–9 节、Al 的 `relax.in`／`compute_all_strain.py`，现有分析依赖与 `analysis/cache.py`；只读相关官方 API 说明。

1. 新增工具契约测试：无形变、均匀拉伸、旋转、非正交 PBC、删除母相原子后共有 ID 对应、退化邻域无效标记。
2. 在 `.venv` 安装当前 Python／平台可用的 OVITO 版本，记录安装前后直接依赖变化；运行小样本。不能静默升级 NumPy 等核心依赖到项目约束之外，也不能用跳过全部工具测试宣称成功。
3. 将实际通过验证的版本固定到 `local-structure` 可选依赖组；基础包仍可在未安装 OVITO 时导入，实际调用时给出明确安装提示。不要加入全局强制依赖。
4. 验证 total 视角对应的整体形变保留、internal 视角的晶胞仿射消除。记录实际工具映射模式及 tensor 分量顺序。
5. 对齐三类指标：`mean_normal_strain = tr(E)/3`；`equivalent_deviatoric_strain = sqrt((2/3) E_dev:E_dev)`；只为历史对照提供 `legacy_al_eps_eq` 的旧公式。不按工具原生 shear strain 名称代换它们。
6. 检查按中心子晶格 cutoff 的可实施方式；可以分别调用成熟 modifier 后按中心 ID 合并。检查固定参考 N：优先成熟工具现成功能；若不存在，不在本包自行实现最小二乘或邻居搜索器，记录可选模式缺口并暂停该模式，cutoff 主路线继续。未解决时最后交付必须标 partial，不能宣称所有模式完备。

**定向验证**：`python -m pytest tests/scientific/analysis/test_local_structure.py -q`。

**完成证据**：实际工具版本、公式对照、每项探测结果写入本计划续接记录。没有取得工具验证结果时不得用 Al 自写算法偷偷替代。

## P2：参数、输入与指定帧读取

- [x] P2 完成

**先读**：`analysis/models.py`、`analysis/io.py`、`analysis/diffusion_io.py`、`recipes/elastic.py` 的晶胞读取相关函数及 P1 结果。

1. 先写参数失败测试：重复 ID、缺失必要参考、负索引／越界索引、未知张量定义、空选择、多子晶格配置缺标签；不靠输入错误触发整项目重验。
2. 实现 `local_structure_models.py` 和 `local_structure_io.py`。调用 OVITO／既有成熟导入能力识别 LAMMPS data 与 dump；包含 `ITEM:` 的 `.xyz` 按实际格式处理。其他格式交由成熟导入能力，不新增通用文件解析框架。
3. 将非正交晶胞和边界交给成熟读取器；不重复实现 tilt 换算。按 ID 配对，允许随机行顺序、不连续 ID，保存映射及空位位点；过滤母相仅用明确 ID 集合，不写回源文件。
4. 轻量元信息探查与科学分析分开。只能对指定帧进入 modifier 计算；无法随机读取时可扫描文件定位，但不得为探查计算所有帧的 Voronoi 或应变。
5. 写三帧测试源，只选择其中两帧，用调用计数验证第三帧未做科学分析；记录帧、步数及时间映射。不等间隔的时间不按帧号构造等间隔轴。
6. 有限温度参考使用明确的一份同温度参考构型或已批准代表参考，不自动配对独立轨迹。不实现未选用的坐标平均流程。

**定向验证**：`python -m pytest tests/unit/analysis/test_local_structure_models.py tests/unit/analysis/test_local_structure_io.py -q`。

**完成标准**：取得规范化的已选帧与可追溯参考映射；坐标数据足够时可应变分析，没有应力不自动补算。

## P3：应变、应力与空位薄适配

- [x] P3 完成

**先读**：P1/P2 新增实现、成熟工具张量定义、Al `plot_mises.py` 中数据读取及单位含义、现有单位处理方式。

1. 写应变失败测试并实现成熟 modifier 调用，按 selected view 分别输出六分量及已定义标量，不把 internal 标成 D_min²。
2. 空位只分析存留原子。先确定参考邻域再应用共有 ID 语义，缺邻不补更远原子；用 P1 已验证方式实现。保存无效掩码和原因，不填零。
3. 写应力单位／符号测试：LAMMPS 压力乘体积除原子体积再换 GPa；对 `units metal` 验证 bar→GPa 的 1e-4 因子；原始 configurational virial 的符号与 LAMMPS stress-volume 区分，已经归一化的应力不重复转换。
4. 复用成熟 Voronoi 实现，验证正有限体积、空位邻域及非正交 PBC。非周期或混合边界默认不启用整体周期仿射消除；体积分配不可靠时说明范围，不构造无限／负体积应力。
5. 总应力选项支持读取已包含动能的结果；若从维里补动能，则必须有真实速度、质量及明确速度偏置定义。没有数据时保留维里结果并指出缺口，不凭温度平均分配原子动能。
6. 六分量应力计算平均正应力与 von Mises。九分量来源只有在定义明确且对称性验证足够时才转为六分量；不直接丢掉后三项。强制对称化不是默认策略。
7. 对称张量的刚体旋转测试检查标量不变。近邻退化、部分应力缺失、未知来源分别返回有原因的部分结果，错误不被吞成有效零值。

**定向验证**：`python -m pytest tests/scientific/analysis/test_local_structure.py tests/unit/analysis/test_local_structure_stress.py -q`。

**完成标准**：受控变形数值、两视角、空位有效性、应力转换通过；不以能运行就声称原子维里分配具有唯一物理定义。

## P4：统计、产物、选帧复用与现有分析入口

- [x] P4 完成

**先读**：现有 `analysis/runner.py`、`cache.py`、`models.py`，直接调用的 `reporting/builder.py`、相关 runner 集成测试和 schema 导出路径。

1. 先测再实现全体系与分元素的每帧空间均值、标准差、median 和配置分位数；有效计数／无效计数单独输出。空组、单原子组和全部无效组不得产生 JSON NaN。
2. 时间统计按同一 ID 或同一已定义帧统计量分别计算；同时记录所用帧数、真实时间和权重，不把联合原子—帧分布的 std 冒充时间误差。无独立性依据不输出 CI。
3. 在 `PropertyKind`、`runner.py` 和输出选择中新增最小分支，调用 `run_local_structure_analysis`，复用现有 `AnalysisRecord`。不引入全局科学门；复用既有状态字段记录部分结果及具体缺口，不机械套用 elastic 质量判定。
4. 为 `cache.py` 增加该性质的文件清单、OVITO 版本身份和输出分支。现有 analyzer_identity 已扫描 analysis 顶层 `.py`，新增文件保持可被身份绑定；如改为子包则同步纳入，不能漏算实现版本。
5. 每帧工件置于本次分析现有输出目录，记录当前帧内容摘要、参考及映射摘要、邻域、视角、贡献／单位／体积定义和工具身份。相同帧和定义复用，新增帧只算新增；改变参考／方法必须重算受影响帧。
6. 整体请求缓存仍使用现有锁、完整性和原子写机制；每帧产物是其附属工件，不新建数据库／全局缓存系统。整文件来源身份必须更新；若轨迹新增但旧帧内容相同，不能只凭旧文件路径或帧号复用。
7. 核对 `build_analysis_execution_package` 的 backward files：数值文件、图表和帧数据清单须被真实收集。大型逐原子结果保留项目产物引用，不塞入 LLM 上下文；没有新模拟依赖的旧数据分析在本地 runner 直接运行，不创建假 parent task。
8. 公开参数加入 `schema_export.py`；先导出到临时目录，只更新新 schema 和受 `PropertyKind` 引用实际影响的快照。不覆盖混合工作区里无关 schema。

**最小产物**：`analysis-record.json`、`local-structure-result.json`、`local-structure-statistics.csv`、`local-structure-frames.json`、选定帧数据工件及图表数据。只应力／只应变的图表和字段按实际结果出现，不创建虚假占位物性。

**定向验证**：`python -m pytest tests/unit/analysis/test_local_structure_statistics.py tests/integration/analysis/test_local_structure_runner.py -q`；再针对新增／变化 schema 的测试项验证，不要求重跑不相关全仓测试。

**完成标准**：正式本地 runner 可复现输出；两次同请求不重复调用分析，新加一帧只新增一次调用，参数变化拒绝错误复用；必要工件进入通用准备／收集包。

## P5：功能卡、计算入口说明与中文报告接线

- [x] P5 完成

**先读**：主科研技能、已确认设计、`references/analysis-and-reporting.md`、现有通用准备包说明及报告 builder 的输入产物要求。

1. 编写独立卡片，主技能只增加简短路由。明确两种数据入口、置换与空位、静态两种弛豫、两种视角、参考态、邻域、选帧讨论及仅维里默认值。不增加层层重复审批话术。
2. “从结构开始”通过卡片指导 LLM 使用已有 LLM-MatGen 和项目级输入脚本，再走通用准备／执行入口；不得为新卡增加专用科研状态机或固定加载流程。
3. 提供两个小型非提交示例：已有结构／dump 分析请求；结构弛豫或选定帧 rerun 的项目脚本组织说明。明确 `potential.mod`、完整 type-map、原子 ID、晶胞、输出频率及 virial 贡献；不把示例原子应力命令当作所有 DP 版本均支持的能力证明。
4. 对已有 DP/LAMMPS 原子维里能力，先检查实际接口与文档／已有成功案例；没有实机证据时把示例标为待实机验证，不用全局维里平均造原子结果。无需为写卡连接服务器。
5. `local_structure_outputs.py` 输出必要的分布图和比较图、中文坐标／单位／方法及图注材料。沿用图表风格与报告工件，不新建论文写作引擎。
6. 方法说明至少包含参考、两种视角、邻域、应力贡献、Voronoi、帧范围及指标公式；按科学问题解释，强调成分比较需要可比条件。
7. 用现有报告系统验证新分析材料可引用；指导 LLM 融入路径稳定的项目主报告、同步概述／结论／下一步，并按现有动作更新研究上下文。不修改 Al 原报告，也不自动把方法完成当成科学结论。

**定向验证**：扩展 `tests/integration/analysis/test_local_structure_runner.py` 检查图表及方法元信息引用；仅在改到报告 builder 时补跑其直接受影响测试。静态检查新卡路由、路径和示例参数与实际公开 schema 一致。

**完成标准**：新窗口按技能能发现并调用真实分析入口；不要求用户独立操作 CLI，不把仅文档示例宣称为实机通过。

## P6：本地联合验收与交付

- [x] P6 完成

1. 只读选择 Al 既有案例的一个组成／一份参考与一帧数据。原数据缺少某项时明确记录，用受控小结构验证相应接线，不能伪造 Al 原始证据。
2. 优先使用完整原子帧计算，不能为减小样本任意裁掉邻居而改变 PBC／Voronoi；取少量中心原子仅用于数值比对，完整结构仍作为邻域环境。允许不把大型文件提交到 Git。
3. 保存代表验收产物到 `docs/acceptance/2026-10-26-local-stress-lattice-distortion/`；测试原始小样本放既定 fixtures，Al 本地路径只写入非公开验收来源说明，不作为通用自动测试必需文件。
4. 对齐旧公式、邻域和参考后比较张量／统计；不一致时先定位方法差异。若旧算法存在问题，不为“回归通过”复现错误，保留修订依据而不重写旧研究数据。
5. 联合运行新增单元、科学及分析 runner 集成测试；额外回归限于本次直接改到的输出路由、schema 和已有分析分支。正常情况下每包通过后不反复重跑。
6. 运行变更文件 Ruff、必要类型检查。实际查看代表图表的中文字体、图注、单位、图例和文件加载，记录视觉检查，不以文件存在代替视觉通过。
7. 核对部署边界：基础环境缺 OVITO 可导入，分析调用给出准确提示；可选安装说明可执行；没有服务器调用、作业、模型路由改变或自动 Git 提交。
8. 更新本计划勾选与设计状态；交付 `docs/reports/2026-10-26-local-stress-lattice-distortion-implementation-result.md`，列实际测试命令／数量、工具版本、产物、剩余能力缺口和后续实机测试建议。

建议联合命令（实现文件名遵照本计划时）：

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/analysis/test_local_structure_models.py tests/unit/analysis/test_local_structure_io.py tests/unit/analysis/test_local_structure_stress.py tests/unit/analysis/test_local_structure_statistics.py tests/scientific/analysis/test_local_structure.py tests/integration/analysis/test_local_structure_runner.py -q
```

**交付判定**：区分软件接线、本地方法验证和实机验证。未做实机的准确状态是“本地验收通过，待实机”；若核心或约定可选模式仍缺失，逐项列出并标 partial，不能把模式缺失用工具限制一笔带过。

## 设计覆盖映射

| 已确认要求 | 工作包 |
| --- | --- |
| 置换与空位、可靠原子对应 | P1、P2、P3 |
| 静态／有限温度，两种入口、两种弛豫 | P2、P5 |
| 总体变化／内部畸变，参考温度 | P1、P2、P3 |
| 参考壳层、子晶格与固定 N 可选方式 | P1、P2、P3 |
| 仅维里默认、总应力可选、Voronoi | P2、P3 |
| 选帧先讨论、逐帧后统计、避免全帧分析 | P2、P4、P5 |
| 空间／时间统计分离与增量复用 | P4 |
| 中文图注、科学解释与持续主报告 | P5、P6 |
| Al 对照与必要本地定向验证 | P1、P6 |
| 功能完备后另行实机测试 | P6 后，不在本次执行授权中 |

## 实机测试衔接

本地功能完备后与用户确认实机材料、实际 DP 模型及原子维里路径、静态／温度条件、帧数、资源和停止条件，再沿用正式授权与通用入口验证准备—提交—运行—收集—分析—主报告的全流程。

不预先承诺作业数、模型兼容或具体材料机制成立；不为补齐本地测试而偷偷启动实机。数组与失败重提分别遵守项目现有授权规则。

## 续接记录

- P6：最后联合测试 152 passed，24 条既有 spglib／MDAnalysis 警告，14.10 秒；Ruff 通过，新增 6 个源码模块 mypy 通过，技能校验通过。只读分析 Al 一个 13,500 原子完整构型（12 帧中明确选最后第 11 帧），对齐旧指标公式均值相差约 0.048%，保留方法差异，不改旧结果。代表中文图表已实际查看，统一分箱后无明显文字截断；原始研究文件未修改。
- 交付报告：`docs/reports/2026-10-26-local-stress-lattice-distortion-implementation-result.md`。未连接服务器、未提交计算、未修改模型路由、未自动提交 Git。小型受控 fixture 在测试内通过 ASE／OVITO 成熟工具构造，无需再复制一套相同静态数据。

- P5：功能卡和简短技能路由已接入，8 项读取／缓存恢复／报告集成定向测试通过，主技能 quick_validate 通过。没有新增报告引擎或科学状态机。首次技能目录写入权限评审超时，缩小补丁重试后成功；未绕过权限。

- P4：16 项统计／分析入口／真实工具定向测试通过。正式 runner 支持部分结果、帧工件收集、同请求零分析重算、新增一帧仅新增一次分析、邻域变化重算。schema 先生成到临时目录，仅同步新增参数及新增性质导致变化的三份快照，保留无关文件。

- P3：11 项应力／真实工具测试通过。固定参考 12 邻居使用 OVITO NearestNeighborFinder 在完整母相确定截断边界，再删去空位并调用原生应变 modifier，不补缺邻；截断恰好切开简并壳层时准确提示，改选完整壳层。支持按中心子晶格分别调用 cutoff。没有复制旧近邻／拟合算法。

- P2：12 项参数／实际 dump 读取测试通过；覆盖非连续 ID、误导扩展名、非等间隔实际时间、越界／重复选择。系统临时目录权限异常，定向测试改用新建的项目 `.tmp/local-structure-*` 目录，无需扩大系统权限。

- P1：OVITO 3.17.1 已安装；新增 traits 7.2.0、PySide6-Essentials/shiboken6 6.12.0，未改变 NumPy 2.2.6。6 项真实工具测试通过，覆盖零变形、均匀变形、internal 映射、旋转／非正交、空位及退化邻域。固定 N 将评估成熟近邻查询确定参考截断边界的薄适配，不重写拟合。

- 2026-10-26（计划编写时历史记录）：当时未安装 OVITO、未编写生产实现、未运行本计划测试、未连接服务器。其后用户批准执行，完成情况见上方 P1–P6 记录及交付报告。
