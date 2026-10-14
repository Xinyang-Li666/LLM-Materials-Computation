# Markdown 知识库操作说明

SciCrucible 与人工 Markdown 始终保留为可阅读的主资料。自动生成内容不得覆盖人工修改；检测到基准
哈希变化时必须写 candidate。每个派生页通过 `source_id`、SHA-256、页码或章节和提取 identity 回溯
到本地来源。索引只读取相关 Markdown/派生 JSON，不把 PDF 全文直接送入模型。

## 日常编辑

人工只编辑 `pages/<document_id>/current.md`。保留 YAML frontmatter 中的
`document_id`，正文可按普通 Markdown 修改。保存后调用知识同步；同步会比较
`expected_body_hash`，并把新正文写入不可变历史修订。

人工正文不会直接成为已批准的模拟参数。任何改变后的命题均标记为
`needs_review`，证据绑定需重新核验，执行参数需重新结构化提取、校验和审批。

## 冲突处理

若基准 hash 已过期，同步返回 `conflict`。先比较当前正文与自己的修改，再以当前
hash 重试。机器生成内容遇到人工改动时只写入 `candidates/`，不会覆盖
`current.md`；用户审阅并手工合并后再同步。

## 历史与回退

`revisions/` 和 `metadata/` 是审计记录，不随当前页删除。可用 document_id 加
revision 或完整 body hash 定位历史版本。回退时把目标历史正文复制到 current.md，
再作为一次新的人工修订同步，禁止改写已有历史文件。

## 旧知识迁移

先生成迁移计划并检查源 hash、目标路径和冲突。旧 Markdown 保持在只读根目录，
无需迁移即可被统一索引；旧 JSON 只做确定性 Markdown 转换，不调用模型、不修改
源文件、不覆盖已有人工页。重复应用同一计划是幂等的。版本不兼容时停止写入，
保留旧根目录只读，并在兼容版本中重新生成计划。
