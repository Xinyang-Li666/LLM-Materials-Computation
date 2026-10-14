# 站点资源分配与预算估计

执行配置可以填写可选的 `allocation_estimate`，声明该配置对应队列及调度方式下已知的每节点预计分配。CPU 和 GPU 数量均须提供。例如：

```json
"allocation_estimate": {"cpu_per_node": 48, "gpu_per_node": 4}
```

数值来自站点规则或既有作业分配记录；系统不猜测未知站点规则。不同队列或独占方式的分配规则不同时，使用各自的执行配置。未配置时，保持按请求资源预留预算的既有行为。

预算按 `节点数 × max(请求数量, 预计分配数量) × 时限小时数` 分别预留 CPU/GPU 小时；内存预算逻辑不变。预计分配不修改提交给 DPDispatcher 的节点数、CPU、GPU、队列或独占标志。实际记账仍通过现有使用量账本记录。

prepare 返回的 `ExecutionAttempt.resource_allocation` 和对应目录中的 `resource-allocation.json` 同时包含 `requested`、`estimated_allocated`、节点数及估计依据。该值是预算估计，不是调度器已经分配资源的证明。现场仍需用实际记账结果校正后续配置。

估计配置纳入执行配置哈希；改变它会改变配置身份，应重新生成对应绑定，不能沿用旧批准。未配置估计的历史配置保留原哈希，历史执行记录不强制补录估计。本次开发未修改任何私有执行配置。
