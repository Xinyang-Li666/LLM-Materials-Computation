# LLM-MatGen 工作区集成来源

本目录是 LLM-Materials Computation 工作区随包安装的 LLM-MatGen 实现，保留 `llm_matgen` 包名、
CLI 和公开 Python API。主程序只通过 `MatGenAdapter` 接入，不复制结构生成算法。

集成基线：上游项目 `https://github.com/Xinyang-Li666/LLM-MatGen` 的 v0.2.0，提交
`cfb86d49537f5f9aaebe1856c527a901cf780f25`，包版本 `0.2.0`。已知上游当前提交为
`c6202b3c8fce4bdae079269742d5e8d37c8f9a63`。导出器
`llm_matgen/io/exporters.py` 已同步该提交对应实现；对比摘要：
`9ec53ae95ae60c8f6d304e63d676f310fe29c30ce8b009b76d70b763286dcb46`。

上游在 v0.2.0 之后的其他提交改动逐项评估；只同步已确认需要的功能，不导入上游工作目录中的
未跟踪文件。

该实现使用 pymatgen 的 restricted-triclinic LAMMPS box 导出，可保存非正交晶胞；完整模型
`lammps_type_map` 同时用于质量表和原子类型。主程序再以 pymatgen 标准读取器反读，并检查晶胞度量、
周期坐标、逐原子元素和完整质量表。新的上游改动应通过逐项同步和回归验证引入，不整体覆盖本目录。

不得把 API key、模型文件、用户数据、轨迹或本地环境复制到此包或发布物。

## 2026-10-07 随机固溶修复

集成包的 `solid-solution` 在 `method="random"` 时允许最终组成包含母体元素，例如
`target_element="Al", substituents={"Al": 0.9, "Cu": 0.1}`。比例表示目标子晶格的最终组成，
仍须为正且总和为 1；非目标位点不变。大超胞随机置换直接复用此生成器，不通过 doping 枚举组合。
原有整数计数、随机打乱及来源记录实现保持不变；SQS 保持原限制。

本补丁仅在本仓库集成包中实现。显式 external 绑定不会自动获得该修复，也不会自动切换来源。

## 2026-10-14 归档来源核实

`UPSTREAM.sha256` 与 `UPSTREAM.toml` 保留原上游基线，不将集成改动伪装为上游原件。
`INTEGRATION.sha256.json` 单独登记同步文件、2026-10-07 母体保留随机固溶修复及其回归测试的当前摘要；
这是当前集成状态记录，不是新增上游版本声明。快照测试同时检查原件、明确改动集合和集成摘要。
可再生成的 `*.egg-info`、`build`、`dist` 和测试/字节码缓存不属于源快照。
