# OpenAI-compatible 模型运行时

本运行时只调用兼容的 `POST /chat/completions` 接口。规划、分析、复核等是逻辑角色，
不要求每个角色使用不同供应商；同一模型可以承担多个角色，但系统会如实标注“同模型复核”，
不会将其描述为独立复核。

## 环境变量

必须配置：

- `LLM_MC_LLM_BASE_URL`：兼容服务的 API 根地址，例如 `https://example/v1`；
- `LLM_MC_LLM_API_KEY`：只从环境读取，不写入配置、日志或审计文件；
- `LLM_MC_LLM_LOW_COST_MODEL`：抽取、格式化、状态解释等常规任务模型；
- `LLM_MC_LLM_STRONG_MODEL`：规划、脚本生成、异常解释和科研分析模型；
- `LLM_MC_LLM_REVIEWER_MODEL`：复核模型。独立复核要求它不同于强模型。

可选配置：

- `LLM_MC_LLM_TIMEOUT_SECONDS`，默认 `120`；
- `LLM_MC_LLM_MAX_RETRIES`，默认 `2`，允许范围 0—5；
- `LLM_MC_LLM_SUPPORTS_JSON_SCHEMA`，默认 `false`；
- `LLM_MC_LLM_PRICING_FILE`，指向显式维护的价格 JSON。

服务不支持 `developer` 角色、JSON object 或缓存 token 报告时，可通过
`ProviderCapabilities` 关闭对应能力。结构化输出按“JSON Schema → JSON object → 普通文本”
逐级降级，不假定所有兼容服务拥有 OpenAI 的全部扩展能力。

## 价格与审计

价格不会联网猜测。只有配置文件中存在实际模型 ID，且服务端返回完整 token 用量时才计算费用；
否则 `cost_usd` 为 `null`、来源为 `unknown`。模板见
`docs/operations/model-pricing.example.json`。

`ModelProvenanceWriter` 将调用元数据写入项目的 `audit/model-calls.jsonl`。其中包括逻辑角色、
请求模型、服务端报告模型、路由原因、token、耗时、重试次数及复核独立性；提示词和模型输出
只记录 SHA-256，不记录全文、API key 或 Authorization header。

Codex 展示可以使用 `summarize_model_sources(result)`，示例：

```json
{
  "review_independence": "independent",
  "calls": [
    {
      "model_id": "strong-model",
      "reported_model_id": "strong-model-2026-09",
      "role": "planning",
      "route_reason": "HIGH_RISK_TASK",
      "review_mode": false
    }
  ]
}
```

认证失败不重试；限流、服务端错误、连接和超时错误按有限预算重试。最终不可用时，路由结果进入
可诊断暂停状态，不会继续生成或提交 HPC 任务。
