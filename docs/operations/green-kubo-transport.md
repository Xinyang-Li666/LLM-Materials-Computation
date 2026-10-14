# Green–Kubo 热导率与剪切粘度

本地已实现参数合同、分阶段输入准备、数值分析和报告接线。实际 LAMMPS/DeepMD 与服务器案例尚未验收；当前结果的最高科学声明状态为 `PROVISIONAL`。

## 请求与计算流程

`TransportParameters` 接受 `thermal_conductivity`、`shear_viscosity` 或两者联合请求；独立副本数 `replicas` 默认 5，用户可指定正整数。仅支持三维周期体系、`units metal` 和固定晶胞 NVE 生产。目标温度、压力、步长、各阶段长度、采样及人工检查帧间隔、种子、质量容差均写入冻结合同。

流程为接口探针 → 共享 NPT 晶胞平衡 → 每副本固定晶胞 NVT → 短 NVE 漂移检查 → NVE 生产。联合请求每个副本仅生产一次，生成两个单性质分析请求，各自绑定方法卡和资格回执，共享同一原始文件哈希。修改分析窗口只重分析。

`probe` 输入的 `run 0` 只检查接口可调用性，不能证明热流正确。热导率正式生产前还需要绑定实际模型、后端及版本的小规模热流回归证据。回执身份变化后必须重新核验。多组分扩散体系的热流修正不在当前能力范围内。

粘度只解释为液体/熔体剪切粘度。相变及液体适用性由人工检查生产帧，回执记录检查人及原始数据哈希；不自动识别相变。未检查或不适用时保留候选数值与诊断，不能形成合格汇总。

## 分量、单位与误差

- 热导率：κxx、κyy、κzz 和三者算术平均，结果单位 W/(m·K)。分量对应模拟坐标系。
- 粘度：ηxy、ηxz、ηyz 和三者算术平均，结果单位 Pa·s。三个剪切通道不等同于沿 x、y、z 的三个方向。
- 三通道不当作三个独立副本。先在每副本内求三通道平均，再跨独立副本计算平均值的标准差及标准误。
- 单副本仍输出数值，副本标准误为未知（空值），不伪造为零。分块误差仅为条件诊断，尚未校准相关块下的置信区间覆盖率。

LAMMPS 输出瞬时时序，热流为未除体积的广延量，压力包含动能和 virial。Python 使用去均值 FFT 自相关、有效样本对数归一化和累积梯形积分，按 metal→SI 转换。重启连续段不跨边界构造相关；拒绝步号重叠、缺帧、错列、错哈希、资格过期或超过内存预算的数据。

积分窗口、邻近窗口及容差预先写入分析参数。平台、温度、体积、能漂、副本差异、相态及时间步/采样证据不合格时输出失败代码和全部副本诊断，不自动挑选“好副本”、延长模拟或修改窗口。分量差异用于观察各向异性；实际解释还需要考虑统计误差。

## 开发入口与提交边界

`recipes.transport.build_transport_recipe_cards` 生成方法卡；`workflow.transport_steps.TransportPreparationSteps.prepare` 生成文件映射和 `ExecutionTask`，不触发提交。实际提交文件哈希采用现有 dispatcher 的字节哈希规则，包含冻结参数与来源合同文件。

已有 runtime 的 `green_kubo_transport` 分支读取项目目录中的 `transport-preparation.json`。快照包含 `request` 和既有 DPDispatcher 的 prepared attempts；批准的科研 plan 内容必须绑定 `transport_parameters_hash`、`transport_binding_hash` 和 `transport_profile_hash`。每阶段包冻结后继续走现有精确范围的提交批准、执行、收集和恢复流程；阶段前置回执及快照应来自实际产物。重复准备复用已有包，阶段推进要求前一阶段已执行完成。

`analysis.runner.run_analysis` 接收普通 `AnalysisRequest`，参数中增加 `transport_analysis`、`transport_contracts`、`transport_qualifications`、`transport_recipe` 和 `model_hash`。每个性质单独绑定完整方法卡哈希。复用既有受控分析任务、输入校验和缓存机制。

输出为 `analysis-record.json`、`transport-plot-data.json`、相关函数/积分/副本汇总三个 SVG 和 `transport-results.csv`。CSV 分列候选值、合格汇总值、标准误和失败代码。安装使用项目环境及 `llm_materials` 的 `transport` 可选依赖（SciPy、matplotlib）。

## 验收层级

185 项本地定向测试通过，覆盖合同、单位换算、直接相关对照、随机过程有限截断、重启段处理、资格、报告/缓存、实际提交字节哈希和受影响的既有入口。三个图表已实际渲染检查。

尚未完成：参考 LAMMPS 的同约定内置相关对照、实际 DeepMD 热流小规模回归、真实服务器分阶段执行/收集/恢复，以及具体体系的采样和尺寸收敛。当前本机没有可用 LAMMPS 可执行程序，未提交远程任务。接口探针、合成数据测试和资格回执模型均不能替代这些物理验收。
