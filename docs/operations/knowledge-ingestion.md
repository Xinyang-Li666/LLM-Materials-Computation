# 科学知识摄入与只读挂载

内置知识模块支持用户指定的 PDF、Markdown、UTF-8 纯文本和 HTML。系统不会自动批量下载论文或
书籍全文；全文由用户提供，或来自明确允许的开放内容。外部 SciCrucible 风格 wiki 可以只读挂载，
无需复制到本项目。

## 本地资料存放与来源登记

项目私有资料默认位于 `.local/knowledge/`：`sources/` 保存程序托管的原始文件与本地登记记录，
`scicrucible/` 保存显式同步的 SciCrucible Markdown，`managed/` 保存解析后的页面、修订、chunks
和方法卡，`index/knowledge.sqlite3` 是可删除重建的统一索引。大型资料也可选择 external_reference，
此时只保存路径与 SHA-256，本项目不复制原文件。

SciCrucible 同步分为 plan 与 apply。它只扫描相关 Markdown，不遍历或复制 PDF；上游变化且本地未改时
生成修订并更新，上游与本地同时变化时只写入 `.candidates/`，源删除只标记 orphan，绝不自动删除。
同步前应检查动作清单，冲突由用户决定如何合并。

论文、书籍和手册由用户明确提供；默认只在本地处理。PDF、HTML 与 Markdown 先登记来源、版本、许可
状态和哈希，再进入同一解析—分块—检索—提取管线。直接复制到 `sources/` 顶层但尚未登记的文件
只会出现在 metadata audit 中；审计记录相对路径、大小和 SHA-256，不根据文件名猜测软件版本或许可。
扫描 PDF 返回 OCR_REQUIRED，不会伪造空文本。
官网手册仅在知识缺口或版本核验时访问一条经批准的 HTTPS 页面，不跟随站内链接或站点地图。

备份应包含 `sources/`、`scicrucible/`、`managed/` 和配置文件；索引与 cache 可省略并重建。
恢复后先运行配置诊断，再做一次 dry-run 同步，确认没有 candidate/orphan 后继续摄入。

## 零-token 准备与按需摄入

默认流程分为两个明确阶段：

1. 来源登记：用户确认 `source_id`、资料类型、软件及版本、访问范围和再分发状态。
2. 零-token 准备：`KnowledgePreparationCoordinator` 执行 `PARSED -> INDEXED`，保留 PDF 页码或
   文档章节，确定性切块并建立双链，只写入 chunks、来源 manifest 和进度记录。
3. 按需提取：研究任务提出具体问题后，`IngestCoordinator` 复用已有 chunks，只检索相关片段，随后执行
   `EXTRACTED -> VALIDATED -> COMMITTED` 并生成专题 Markdown 页面。

零-token 准备不会构造 extractor、LLM client、模型路由或提示词，也不会生成 `pages/`、`extractions/`
或方法卡。这里的“零 token”仅适用于项目内置的确定性 parser/chunker；如果未来启用外部 OCR、视觉模型
或第三方解析 API，必须单独显示预计成本、数据去向，并在调用前获得用户同意。

任一阶段失败都会保留失败记录，不更新正式索引。扫描型或没有文本层的 PDF 返回
`OCR_REQUIRED`；首版不会隐式 OCR。相同内容哈希重复准备会复用原 `ingest_id` 和 chunks，不重新解析；
相同查询的重复提取同样不会再次调用模型。

## 选择性检索预算

检索同时受 `top_k`、`max_chunks` 和 `max_characters` 控制。英文使用归一化词项，中文使用
bi-gram/tri-gram；候选集合内较稀有的词和连续命令短语获得更高权重，标题命中高于章节，章节高于
正文。主命中后可在剩余预算内补充直接链接、同页和相邻页上下文，且最多扩展一轮。审计轨迹记录
候选数、命中数、选中数、字符数和停止原因。

## 外部知识目录

将 `LLM_MC_SCICRUCIBLE_WIKI` 指向现有 wiki 根目录，可启用可选只读验收：

```text
LLM_MC_SCICRUCIBLE_WIKI=<用户自己的 SciCrucible wiki 目录>
```

缺少 `index.md` 时后端回退到相关 Markdown 扫描；读取过程中不创建索引、不改写页面。公开发布包
不得包含该目录、论文/书籍全文、解析缓存、私有方法卡、模型文件或凭据。

## 方法卡与证据

方法卡同时提供严格 JSON 和 Markdown，区分官方手册的命令语义、论文的科研用法和书籍的理论
背景。不同软件版本保留独立视图；同版本参数差异进入 `conflicts`，由强模型或用户判断，不自动
覆盖。所有步骤、判据和错误修复必须绑定 evidence ID。
