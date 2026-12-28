# Slurm 真实环境验收

这些脚本会访问真实计算环境，默认的 pytest 测试不会运行它们。请在服务器上新建独立验收目录，使用 DPDispatcher 1.0.3 和已获批准的低资源队列。脚本中不得包含 SSH 凭证或私钥。

- `run_dpdispatcher_smoke.py` 提交并监控一个不涉及材料计算的作业，随后下载结果。
- `run_dpdispatcher_cancel.py` 提交一个长时间等待的作业并立即取消。
- `run_dpdispatcher_recovery.py` 分别用独立进程执行 `submit` 和 `recover`，核对恢复后调度器中没有重复作业。
- `run_dpdispatcher_failure.py` 关闭内部重试，主动以非零状态码退出，验证失败处理。
- `probe_lammps_environment.sh` 在不加载真实模型的情况下检查 LAMMPS、DeePMD 和格林–久保方法所需的环境支持。

当前未提供真实深度势模型的科学预检。开展该检查前，需要用户提供模型并明确授权使用范围。
