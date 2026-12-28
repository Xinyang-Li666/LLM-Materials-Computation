# LLM-MatGen · 材料晶体结构生成工具

LLM-MatGen 帮助研究者和科研智能体从已有晶体结构出发，构建缺陷、固溶体、表面和界面等初始模型，也可以从分子动力学轨迹中筛选有代表性的构型。你可以通过命令行、Python 或 MCP 调用它，无需绑定特定的大模型服务。

本版本提供 **10 类结构生成器**，支持导出 VASP POSCAR、CIF 和 LAMMPS 数据文件。生成时会记录输入来源、参数与检查结果，并提供离线结构预览。模型选择和凭据由调用端管理。

[安装](#安装) · [快速开始](#五分钟快速开始) · [结构生成](#功能) · [轨迹采样](#代表性构型采样) · [中文用户手册](docs/user-guide.zh-CN.md)

本包由 LLM-Materials Computation 工作区随附安装，保留独立的 Python 接口和命令行入口。更新时需显式同步并记录来源。参阅[原项目及后续开发说明](https://github.com/Xinyang-Li666/LLM-MatGen#后续开发与致谢)。

> 当前版本：`0.2.0`。生成结果不代表结构已经完成弛豫，也不保证热力学稳定性、动力学稳定性、可合成性或发表质量。

## 功能

| 生成器  | 命令行名称           | 用途                                  |
| ---- | ---------------- | ----------------------------------- |
| 空位   | `vacancy`        | 按数量或浓度删除指定元素                        |
| 间隙原子 | `interstitial`   | 在候选间隙位点插入元素                         |
| 取代掺杂 | `doping`         | 用掺杂元素替换基体元素                         |
| 固溶体  | `solid-solution` | 按组成生成随机或 SQS 固溶体                    |
| 表面   | `surface`        | 按 米勒指数生成带真空层的表面，可选近似正交晶胞 |
| 晶界   | `grain-boundary` | 按旋转轴与角度生成晶界                         |
| 界面   | `interface`      | 匹配薄膜和基底并构造界面                        |
| 层错   | `stacking-fault` | 按滑移面和位移矢量生成层错                       |
| 位错   | `dislocation`    | 使用各向同性弹性位移场生成 刃型、螺型或混合型位错 |
| 吸附   | `adsorption`     | 将刚性吸附物放置到用户选定的候选表面结构上 |

支持读取常见晶体结构文件，并可输出：

- VASP POSCAR（默认）
- CIF
- LAMMPS 数据文件

LAMMPS 数据文件仅包含结构和原子类型，不包含势函数或计算参数。

表面结构可显式启用近似正交晶胞模式。它只使用面内整数超胞，不施加连续应变；“近似正交”不保证含真空的三条边等长。面积倍率和实际晶胞诊断会写入运行清单。

```bash
llm-matgen generate surface \
  --input path/to/si.cif --miller 1,1,1 \
  --slab-size 12 --vacuum-size 15 \
  --cell-shape near-orthogonal --format poscar
```

## 安装

需要 Python 3.10 或更高版本。

```bash
git clone https://github.com/Xinyang-Li666/LLM-MatGen.git
cd LLM-MatGen
python -m pip install -e .
```

按需安装可选功能：

```bash
# MCP 服务
python -m pip install -e ".[mcp]"

# SQS 固溶体
python -m pip install -e ".[sqs]"

# 开发与测试
python -m pip install -e ".[dev]"
```

验证安装：

```bash
llm-matgen --help
llm-matgen generate --help
```

如果终端找不到 `llm-matgen`，可使用：

```bash
python -m llm_matgen --help
```

## 命令索引

| 命令 | 用途 |
| --- | --- |
| `llm-matgen search` | 搜索 Materials Project 结构 |
| `llm-matgen download` | 下载 Materials Project 结构 |
| `llm-matgen properties` | 查询材料性质 |
| `llm-matgen substrates` | 查询薄膜结构对应的基底候选 |
| `llm-matgen generate` | 使用十类生成器构造结构 |
| `llm-matgen check` | 执行轻量结构检查 |
| `llm-matgen export` | 转换 POSCAR、CIF 或 LAMMPS 数据文件 |
| `llm-matgen db` | 管理本地数据库快照 |
| `llm-matgen mcp` | 启动 MCP 服务 |
| `llm-matgen config` | 管理非敏感的本地配置 |

使用 `llm-matgen <命令> --help` 查看对应参数。接口密钥应通过环境变量或外部客户端管理，不写入本地配置。

## 五分钟快速开始

准备一个包含 Si 的 CIF 文件，并将下面的 `path/to/si.cif` 替换为实际路径。该命令生成一个 Si 空位并写出 POSCAR：

```bash
llm-matgen generate vacancy \
  --input path/to/si.cif \
  --target-element Si \
  --count 1 \
  --variants 1 \
  --seed 7 \
  --format poscar \
  --output-root output
```

Windows PowerShell 可写为一行：

```powershell
llm-matgen generate vacancy --input path/to/si.cif --target-element Si --count 1 --variants 1 --seed 7 --format poscar --output-root output
```

对已有结构执行轻量检查：

```bash
llm-matgen check path/to/si.cif
```

转换输出格式：

```bash
llm-matgen export path/to/si.cif --format cif --output-root output
llm-matgen export path/to/si.cif --format lammps-data --output-root output
```

每次生成都会保存结构文件及可复现信息，包括实际参数、结构哈希、随机种子、来源和运行清单。

## 查询 Materials Project 数据库

搜索、下载和性质查询需要用户自己的 Materials Project 接口密钥。请只通过环境变量提供，不要写入代码、脚本、README 或提交记录。

Linux/macOS：

```bash
export MP_API_KEY="your-mp-api-key"
llm-matgen search --formula Si
llm-matgen download mp-149 --output-dir downloads
```

Windows PowerShell：

```powershell
$env:MP_API_KEY = "your-mp-api-key"
llm-matgen search --formula Si
llm-matgen download mp-149 --output-dir downloads
```

`.env.example` 只提供变量名和虚假占位符。真实密钥、下载缓存和生成结果不应进入公开仓库。

固溶体支持随机替换和可选 SQS。SQS 需要额外安装 `.[sqs]`，并可用 `--sqs-iterations N` 控制优化迭代次数。SQS 依赖缺失或优化失败时，命令会给出原因并建议使用 `--method random` 继续生成；不会静默回退。

## 通过 MCP 接入智能体

安装 MCP 可选依赖后启动服务：

```bash
llm-matgen mcp --output-root output
```

MCP 客户端负责选择模型、管理模型凭据并把自然语言请求转换为工具调用。LLM-MatGen 只提供确定性的结构生成、查询、检查和导出工具，因此不绑定特定模型厂商。

自然语言工作流示例见 [自然语言工作流](docs/examples/natural-language-workflows.md)，MCP 接口说明见 [MCP 文档](docs/mcp.md)。

构建吸附结构时，先生成所有候选表面终止方式。选定其中一种后，再调用 `adsorption`。每次生成默认创建离线 `viewer.html`，可用
`--no-viewer` 关闭。案例库支持 `history_policy=off/prefer/require`，修订导入使用
第二版修订附属文件；MCP 只提供状态、查询和检查，不允许模型触发案例扫描。
这些功能仍然只负责结构生成与审计记录，不执行 DFT、弛豫或稳定性判定。

## Python 接口

生成器、参数模型、检查器和导出器均可直接作为 Python 库使用。公共接口与最小示例见 [API 文档](docs/api.md)。

## 默认轻量检查

生成流程默认检查格式可读性、晶格有效性、坐标有限性和异常近邻距离。检查结果分为提示、警告和错误：

- 警告用于提醒可能需要人工复核的结构，不等同于计算失败。
- 错误表示文件或几何存在明显问题。
- 轻量检查不是能量计算、结构弛豫、声子计算或稳定性判定。

## 可复现性

- 随机生成器接受 `seed`。
- 运行清单记录输入、实际参数、结构哈希和输出文件。
- 达到 `max_structures` 时会截断候选并产生警告。
- 达到 `max_atoms` 时会拒绝继续构建超大结构。
- 相同输入、参数和随机种子应得到确定性结果。

## 责任边界

本项目只负责结构生成与轻量检查。用户需要自行负责：

- 选择合理的材料、晶格、滑移系、界面和边界条件；
- 执行结构弛豫、能量和稳定性计算；
- 选择势函数、DFT 参数及收敛标准；
- 判断结构是否适合实验、工程应用或学术发表。

## 文档

- [中文用户手册](docs/user-guide.zh-CN.md)
- [Python 接口](docs/api.md)
- [MCP 接口](docs/mcp.md)
- [自然语言工作流](docs/examples/natural-language-workflows.md)
- [项目设计](docs/llm-matgen-design.md)

## 测试

```bash
python -m pytest --import-mode=importlib -q
python -m compileall -q llm_matgen integrations
```

## 多帧数据转换与轨迹采样

DeepMD 数据集可逐帧转换为 POSCAR/CIF/LAMMPS 数据文件，并在运行清单中保留原始帧索引：

```bash
llm-matgen convert deepmd path/to/deepmd \
  --output-root output --format poscar --stride 1
```

长轨迹支持 extended XYZ、XDATCAR 和 LAMMPS dump 的均匀或随机采样：

```bash
llm-matgen sample trajectory XDATCAR \
  --method uniform --count 100 --format poscar --output-root samples
llm-matgen sample trajectory production.dump \
  --method random --count 100 --seed 42 --format cif --output-root samples
```

## 检查分子动力学轨迹中的异常结构

轨迹审查使用 ASE 流式读取常见轨迹格式，默认检查数值/晶胞完整性和原子重叠，输出
正常与异常两组轨迹以及逐帧 JSONL 报告：

```bash
llm-matgen filter trajectory production.dump \
  --lammps-element 1=Ti --lammps-element 2=B \
  --output-root output
```

使用干净参考轨迹标定力和配位环境：

```bash
llm-matgen filter trajectory target.dump \
  --reference clean.dump \
  --checks overlap force coordination \
  --output-root output
```

每次执行都会创建唯一运行目录，包含 `clean.extxyz`、`anomalous.extxyz`、
`frame-review.jsonl`、`summary.json` 和阈值配置。没有元素映射时，程序会提示是否将 LAMMPS 原子类型编号作为原子序数；仅在已核实两者一致时才可显式使用 `--assume-type-is-z`。

## 代表性构型采样

从长轨迹中挑选少量结构差异较大的帧时，可以使用最远点采样（FPS）。先独立清理异常帧，再从清理后的 XYZ、扩展 XYZ、VASP XDATCAR 或 LAMMPS 轨迹中抽样。结构多样性不能保证构型物理合理、密度泛函理论计算收敛或模型训练质量。

### 用径向分布和近邻特征筛选

`rdf-fps` 综合分元素对的径向分布函数、配位与最近邻信息、晶胞和密度特征，按确定性规则选择差异较大的帧。若启用主成分分析（PCA），请先运行 `python -m pip install -e ".[fps]"` 安装可选依赖。

下面的命令按来源比例抽取 5000 帧，适合混合多个模型来源的数据集。

```bash
python -m llm_matgen sample representative trajectory.extxyz \
  --method rdf-fps --count 5000 --allocation proportional \
  --output-root output/tmb2
```

### 用局部原子环境筛选

运行 `python -m pip install -e ".[soap]"` 安装依赖后，可使用 `soap-fps`。它通过 DScribe 计算周期性 SOAP 描述符，按类别汇总均值和标准差，可选用主成分分析降维。计算耗时受 `r_cut`、`n_max`、`l_max`、原子数和帧数影响。处理数万帧之前，建议先用小样本估算耗时。复用已有起始样本时，元素种类与 SOAP 参数须一致。

### 输出和复用

两种方法可独立使用，也可把一种方法筛出的扩展 XYZ 文件作为另一种方法的输入。两者采用相同的配额分配、采样与结果记录流程。每次运行在新目录中保存 `selected.extxyz` 和 JSON、JSONL 审计文件。共享的描述符缓存可断点续用，输入摘要、元素映射或描述符设置变化后会失效。参考 [TMB2 采样示例](examples/sampling/)。
