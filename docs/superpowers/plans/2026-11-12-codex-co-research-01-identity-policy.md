# 子计划一：真实身份与批准模型池

依赖：[总控](2026-11-12-codex-co-research-implementation.md)。范围 S1、S2；不产生真实模型调用。

## S1：先修正来源事实

先读 `routing/codex_policy.py`、`dispatch.py`、`provenance.py`、`workflow/views.py`、`config/models.py`，以及它们的直接调用者和既有 routing 测试。

1. 在 `tests/unit/routing/test_codex_policy.py` 写失败用例：primary_model=None 不判 different_model；拟选模型／强度不得写 actual；无依据别名不得算不同；请求覆盖后须按最终选择计算差异。
2. 调整 ResolvedModelRoute，将“可以按策略分派”和“已经实际调用”解耦；未知差异用 unverified 等明确值，不混成 same-model 或 not_applicable。即使已知主模型与拟选模型不同，也只能记录预期配对，真实 different_model 在返回身份核验后判定。保留旧字段读取兼容，新增计划消费者用 desired，不再依赖 actual 非空才能生成请求。
3. 给 provenance 加回归：没有核验宿主调用时 actual 为空，model_id／reported_model_id 不再以 desired 伪装实际身份；展示请求值使用独立标签。schema／界面确需占位时用明确 unknown，不借占位假装调用。
4. 新增 `HostInvocationEvidence`、扩展 CodexDispatchResult：绑定 project_id、discussion_id、evidence_hash、dispatch/task、host_agent_id、host_invocation_id 或可核对的 turn 标识、request/actual 模型与强度、identity_source_ref 和输出摘要。纯文本自报身份无效；宿主不暴露的字段允许未知，但不能通过关键讨论完成判定。
5. DispatchLedger.complete 沿冻结请求逐项比较身份、项目、证据版本、模型／强度、expected_contract 和 validator；错模型即使属于池内也不能登记成原请求成功。验证证据来自宿主来源适配器，不是仅比较 LLM 传来的两个字符串。
6. 给台账加必要项目级锁／写入前比较，沿用现有锁和原子落盘；覆盖冲突结果、缺意图、越界 ID、重复完成与并发认领。同一请求重复完成应幂等，不给未知状态第二次分派机会。
7. 历史记录读取时标记来源未核验，保留原 bytes；不批量回写 actual，不补历史模型调用。

验证：`.venv/Scripts/python.exe -m pytest tests/unit/routing/test_codex_policy.py tests/unit/routing/test_codex_dispatch.py -q`，补齐来源转换和新证据单测；必要时在 `tests/unit/workflow/test_codex_bridge.py` 验证显示兼容。先观察失败再实现。

完成：C03/C04/C05 均有失败→通过证据；计划仍可生成，但未调用不再产生真实调用摘要。没有全仓改名或删旧台账。

## S2：模型池与绑定

先读 `routing/approval.py`、`config/models.py`、`config/loader.py`、`bootstrap.py` 和现有模型覆盖批准测试；不输出本地凭证配置。

1. 增加版本化 `CoResearchPolicy` 配置，字段至少含 policy_version、content_hash、role_models（模型→允许强度）、research_pool、default_max_research_calls=4、触发类型及默认组合建议。配置与批准引用绑定，不由用户文本随意扩充。
2. 将设计的四模型／强度和研究用途限制写入公开模板，不直接覆写 `.local/config.json`。旧 gpt-5.6 白名单保留明确旧版本兼容入口，新版本以批准池为依据，不留下单一旧常量阻止新政策。
3. 负责人在批准池内选择／替换不再触发逐次覆盖审批；池外、强度越界、Luna 参与关键双模型须有相应政策变更批准，否则拒绝。冻结后返回身份偏离仍由 S1 拒绝，不自动“池内即合法”。
4. 记录可用性 advertised／verified／unavailable／unknown，不从池配置推导可用。根会话期望与实际分开，不靠 root 配置推断实际身份或自动切换用户主模型。
5. 课题绑定 policy version/hash、批准来源和覆盖。共享默认更新不改变旧课题有效绑定。模型选择批准与研究执行授权分开。
   区分研究者与工程师能力：研究者只读证据／生成方案，不能审批或提交；工程师可在批准项目相对路径内写技术产物，并请求既有执行入口运行精确获准包，但不能自行审批、绕过提交校验或运行任意包。不能为工程职责简单把现有 cannot_approve_or_submit 整体关闭；冻结请求须携带适用执行范围引用并由程序校验。
6. 增量导出所需 schema，先输出到临时目录，比较后只同步相关快照，不覆盖混合工作区无关文件。

验证：新增 `tests/unit/routing/test_co_research_policy.py`，覆盖池内替换、越界强度、别名未知、同模型不同强度不满足差异、旧配置读取不迁移、新旧政策绑定不串用；回归 `tests/integration/workflow/test_codex_model_routing.py` 的实际受影响项。

完成：不用真实调用即可证明策略边界和来源事实正确；记录配置模板尚未应用到旧课题。更新总控 S1/S2。

## 执行记录

S1/S2 软件项完成。身份/来源回归、冻结请求比较、宿主证据契约、锁和并发认领、批准池、工程交接范围、旧绑定不随默认变更等已进入联合定向测试。公开模板和六份 routing schema 已交付；未改私有路由或历史身份。实际结果见 `docs/reports/2026-11-12-codex-co-research-implementation-result.md`。
