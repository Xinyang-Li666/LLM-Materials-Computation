# LLM-MatGen v0.2.0 请求示例

这些 JSON 仅使用公开可复现的铝及铝镁示例语义，不包含私有数据或势函数文件。路径都是工作区内的逻辑引用，运行前需由用户提供对应输入。

- `vacancy-request.json`：固定随机种子的 Al 空位模型。
- `solid-solution-request.json`：Al–Mg 固溶体候选结构。
- `surface-selection.json`：已注册表面候选的用户选择事件格式；示例哈希是占位值，实际运行必须由候选结构生成。
- `trajectory-review-request.json`：LAMMPS 轨迹异常检查和 RDF-FPS 抽样。

示例由 `tests/contract/matgen/test_examples.py` 按公共 Pydantic 合同自动校验。抽样轨迹只能用于审查或训练数据准备，不能作为扩散系数、热导率等正式时序物性分析的输入。
