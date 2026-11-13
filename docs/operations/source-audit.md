# SciCrucible 来源、许可证与复用边界审计

## 1. 审计结论

- 审计对象：本地 `D:\科研\SciCrucible`，上游 `git@github.com:Xinyang-Li666/SciCrucible.git`。
- 固定版本：提交 `95bfa6c15d4545e481c0a354a73e208f2592788c`（2026-07-21）。
- 仓库许可证：GNU GPL v3.0；`LICENSE` SHA-256 为 `ca964a9c61091b233fae23d0352c88bf18e21e32ca820b8f2c7d519d374aad8e`。
- 2026-09-17，用户以 SciCrucible 开发者身份明确授权本项目迁入和改造其自有代码、skills 与提示流程。首版改为**选择性迁入所需能力并保留来源记录**，不再要求 SciCrucible 独立安装。
- `wiki/`、`raw/`、`brainstorming/`、`manuscripts/`、`references/`、用户数据库、论文全文、模型和凭据均属于运行时私有资产，不进入公共包。
- 本文是工程来源审计，不替代专业法律意见。若未来计划直接合并 GPL/AGPL 代码或闭源发布，必须重新进行许可证决策。

## 2. 能力与文件来源

| 能力 | 已审计来源 | SHA-256 | 首版决定 |
|---|---|---|---|
| 文献摄入 | `.claude/skills/forge-ingest/SKILL.md` | `72c12a21cb5843afb565fdc7740295b10b04dc73c2dab11e6370ef4abcc17f0b` | 迁入并扩展为论文、手册、书籍和用户笔记的多类型摄入 |
| 知识检索 | `.claude/skills/forge-search/SKILL.md` | `54ee8c56784096ae4c9ed00476e5c58972cd90cbe96b52e21ec322bd223c91b0` | 迁入主项目，工程化为选择性本地检索与证据返回 |
| 协作思考 | `.claude/skills/forge-think/SKILL.md` | `39ebfc2757349128fb33ffb7c12b9602246d1e148b0a2a98c5afb9381ea60a08` | 迁入主项目，保留事实/解释/假设/冲突/缺口分层 |
| 健康检查 | `.claude/skills/forge-health/SKILL.md` | `e2dc05460c5866735d322d07ab4f85112b934c57a174afcc3472275673a98122` | 迁入相关只读检查与确定性脚本，修复仍需批准 |
| 学术写作 | `.claude/skills/forge-writing/SKILL.md` | `2a5df7ea789703593e4830deb7b42db6d95b2938c7f85d44ce70d6a0d0963d58` | 独立实现“主张—证据”报告，不复制提示词或模板 |
| PDF 文本提取 | `scripts/extract_pdf.py` | `7a409abba56c72a86df3cd4ea12f40c704f2e219764a40f2068ec50995f46ae8` | 不迁入；见 PyMuPDF/AGPL 风险 |
| 摄入入口 | `scripts/forge-ingest.sh` | `2cc22b6a9ee76106af919b5af5c7fb17160c474a4ee69385467bad8b00e031cf` | 不迁入 |
| 健康检查入口 | `scripts/forge-health.sh` | `c99920290a64433ceb6a38682dd85e022ce0e8ec28a0bed0f8e1ff4aa75f3c34` | 不迁入 |
| 期刊评级数据 | `journal-ratings.xlsx` | `800de5e8ee5545b901dc2dba86d56de71f4a2356493daa2d0a15edaf5fdce173` | 来源和再分发许可未记录；禁止打包，仅可作为用户本地可选输入 |

`.agents/skills/` 是本机兼容副本且被 SciCrucible 的 `.gitignore` 排除；审计基准采用上游实际跟踪的 `.claude/skills/` 文件。
机器可读的固定清单位于
`packages/scientific_reasoning/src/scientific_reasoning/knowledge/UPSTREAM.toml`；它只列出上述四项
skill 来源，不授权或复制任何运行时知识资产。每个第三方依赖仍须独立完成许可证和发布审计。

## 3. 许可证与外部依赖

### 3.1 SciCrucible

SciCrucible 仓库整体声明 GPLv3。2026-09-17，用户以该项目开发者身份授权迁入和改造其自有实现，因此本项目改用选择性迁移策略。来源提交、迁入文件和改造内容仍需记录；第三方代码、依赖和数据不因该授权而自动获得新的分发权限。正式发布许可证在发布候选阶段统一决定。

### 3.2 PyMuPDF 与 PyMuPDF4LLM

SciCrucible 的 PDF 提取脚本导入 PyMuPDF，`forge-extract` 还使用 PyMuPDF4LLM。PyMuPDF 官方仓库声明开源版本采用 GNU AGPL v3，另提供商业许可证：

- <https://github.com/pymupdf/PyMuPDF>
- <https://github.com/pymupdf/pymupdf4llm>

因此二者不进入本项目默认依赖。后续若需要本地 PDF 解析，必须单独批准以下方案之一：采用许可证兼容的独立解析后端、将用户自管解析器置于端口之后，或取得适当商业许可。

### 3.3 ScanSci PDF

SciCrucible 文档中的旧链接已失效或与当前仓库所有者不一致；当前可核验项目为 <https://github.com/Rimagination/scansci-pdf>，声明 Apache-2.0，但包含 OA、机构订阅以及 Sci-Hub/LibGen 等多种来源路由。许可证允许复用代码并不等同于允许获取任意全文。

本项目首版不集成其下载能力。若以后接入，只允许公开元数据、开放许可全文和用户已经合法取得的本地文档；机构登录、付费墙绕过、Sci-Hub/LibGen 和未经授权的批量全文获取均不在自动化范围内。

### 3.4 SciMaster、OpenAlex 与 Semantic Scholar

- SciMaster 仅作为外部检索服务候选；未在 SciCrucible 仓库中找到可再分发许可证或固定 API 合同，首版不嵌入其代码或缓存其私有响应。
- OpenAlex、Semantic Scholar 等只可通过后续批准的连接器获取公开元数据，并记录访问时间、来源和各自服务条款。

## 4. 资产分类与发布决定

| 分类 | 示例 | 决定 |
|---|---|---|
| 迁入主项目 | SciCrucible ingest、search、think、health 中与计算科研直接相关的能力 | 允许；记录来源提交、文件哈希与改造说明 |
| 主项目独立实现 | 证据引用合同、知识缺口、冲突证据、方法卡、主张—证据图 | 允许；与迁入能力共同组成内置知识模块 |
| 外部运行数据 | 用户本地知识库、论文、书籍、手册和项目数据库 | 允许配置读取；不作为程序源代码打包 |
| 需额外许可决策 | PyMuPDF/PyMuPDF4LLM、SciCrucible GPL 源码直接复用 | 默认禁用 |
| 禁止进入公共包 | 用户论文全文、书籍全文、`wiki/`、`raw/`、`brainstorming/`、`manuscripts/`、私人数据库、DP 模型、SSH/API 凭据 | 发布门禁阻断 |
| 暂不可再分发 | `journal-ratings.xlsx` 及其他来源/许可不明的数据表 | 仅用户本地输入，不作为科学权威依据 |

## 5. 版权和知识获取边界

1. 系统自动获取范围限定为公开元数据、开放许可证内容、官方公开手册和开放数据。
2. 论文、书籍和手册全文默认由用户通过文档接口提供；系统记录文件哈希、许可声明和访问范围，不推断其可公开再分发。
3. 用户提供全文可用于其私有研究，但不得自动进入发布包、模型提示外发或第三方知识库。
4. 未确认许可的数据只能产生“待核验线索”，不能成为正式结论的唯一证据。
5. 任何外部模型调用都必须在后续 `KnowledgeScope` 中显式允许，且只发送批准的最小必要摘录。

## 6. 强制发布门禁

`llm_materials.reporting.release_audit.audit_release_tree` 对候选公开树执行保守扫描，阻断：

- 用户知识库目录和论文/书籍全文；
- 私人研究数据库；
- DP 模型二进制；
- SSH 私钥材料；
- 来源和再分发许可未确认的期刊评级表。

构建缓存、Git 元数据和虚拟环境不属于发布树，扫描时排除。该门禁只能防止已知高风险资产误入仓库，不能替代依赖许可证清单、人工发布审查和数据可用性检查。

## 7. 后续动作

1. P6 任务 2 独立实现 `KnowledgeScope`、`EvidenceRef`、许可和本地/外发权限合同。
2. 正式发布前由用户确认最终软件许可证，并复核迁入代码与第三方依赖清单。
3. 若用户希望保留期刊评级能力，需补充数据来源、版本、许可和科学适用性说明；此前只允许用户本地挂载。
4. 真实发布前再次运行发布门禁，并生成依赖 SBOM、许可证清单及人工审查记录。
