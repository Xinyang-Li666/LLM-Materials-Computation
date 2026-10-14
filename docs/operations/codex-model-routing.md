# Codex 模型路由与审批

Codex 模式使用一个负责沟通与编排的根 Agent，并按结构化任务角色决定是否直接处理或生成有界子 Agent
请求。默认映射为：routine→`gpt-5.6-luna/medium`，standard→`gpt-5.6-terra/medium`，
expert→`gpt-5.6-sol/medium`，critical→`gpt-6-astra/medium`；根 Agent 为
`gpt-5.6-sol/medium`。review 默认用 Sol，但被复核结果来自 Sol 时改用 Astra。

单个简单 routine 任务可由根 Agent 处理；独立批量任务最多按配置的三个槽并行。相关任务、共享文件写入
和审批动作必须串行。程序只生成并持久化 dispatch 请求，真正的子 Agent 由 Codex 协作界面执行。

## 变更审批

配置内路由无需额外批准。任何模型替换或 reasoning effort 变化（包括 high→medium 或 medium→low）
都会生成提案并暂停。批准必须精确绑定 project、task/phase、配置哈希、提案哈希、actor 和有效期；普通
“继续”无效。模型不可用时不得静默回退，critical 尤其如此。

批准前应向用户说明费用、延迟和能力影响。用量价格不是固定常量，应以当前产品/服务的实际用量信息为准。
若频繁出现不可用模型，先运行配置状态检查；若恢复后仍显示 pending dispatch，应查询原 dispatch 状态，
不要重新创建。结果只有在 expected contract 校验后才进入规划或分析。

每个关键结果显示 desired/actual model、desired/actual effort、logical role、route reason、fallback、
review independence 和 dispatch/invocation id。相同模型的角色复核标记为 `role_separated_only`，不宣称
模型独立。所有显示均不得包含 Key、私人配置路径或全文资料。
