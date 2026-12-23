> **接力状态**：主理=哈基米 | 当前=v0.1.1 切片 2 实现 | 状态=进行中

# v0.1.1 切片 2 计划：可靠性加固与发版准备

## 目标
1. **REPL 超时与并发加固（`src/pscad_light/repl.py`）**：
   - `exec_repl` 发现 `state["busy"]` 为 `True` 时直接拒绝（`status="busy"`, `error="kernel_busy"`），不覆盖 `busy`。
   - `_CLIENT_CODE` 新增轻量 `"interrupt"` 模式（使用 `jupyter_client 8.8.0` 实核 API：`c.session.msg("interrupt_request", {})` + `c.control_channel.send(msg)` + `c._recv_reply(...)`）。
   - `exec_repl` 超时后发送一次短超时中断（~3s）；中断确认成功则复位 `busy=False`，否则保持 `busy=True` 并写入 `unhealthy=True`，返回 `status="timeout", interrupted=False, error="exec_timeout_still_busy"`。
   - Windows `_terminate_pid` 去掉 `/T`，仅 `taskkill /PID <pid> /F`，避免误杀子进程树。
2. **中文编码回退与清晰报错（`src/pscad_light/review.py` & `src/pscad_light/native.py`）**：
   - 文本证据与 `.inf` 索引优先 `utf-8-sig`，`UnicodeDecodeError` 时回退 `gb18030`。
   - 两者均失败时抛出明确 `ValueError("unsupported text encoding ...")`，不被吞并包装为 `"missing, changed or unauthorized evidence"`。
3. **`serve-project` 单坏例隔离与 `writing` 锁提示（`src/pscad_light/review.py` & `src/pscad_light/store.py`）**：
   - `ProjectReview.__init__` 遇到重复 `job_id` 时跳过冲突条目并记录到 `self.warnings`（并在 `notebook()` 返回中按需/非空暴露），避免整项目崩溃。
   - `store.publish` 的 `writing` 锁 `FileExistsError` 给出清晰锁路径与手动删除恢复提示。
4. **版本号升至 `0.1.1`**：更新 `pyproject.toml`、`packaging/plugin/plugin.json`，运行 `python -B tools/plugin_delivery.py --sync`。

## Non-Goals
- 不做重型文件锁状态机。
- 不做 `writing` 锁 PID + 时间戳自动过期机制。
- 不做大文本流式分页。
- 不新增第三方依赖，不破坏既有默认只读 MCP 返回结构。

## 改动文件
- `src/pscad_light/repl.py`
- `src/pscad_light/review.py`
- `src/pscad_light/native.py`
- `src/pscad_light/store.py`
- `pyproject.toml`、`packaging/plugin/plugin.json` 及 `tools/plugin_delivery.py --sync` 同步的镜像文件
- `tests/test_repl.py`、`tests/test_review.py`、`tests/test_project_review.py`

## 批准单测（5 个）
1. `test_repl_exec_rejects_when_busy`
2. `test_repl_exec_timeout_interrupts_or_marks_unhealthy`
3. `test_repl_stop_windows_taskkill_does_not_use_tree_flag`
4. `test_evidence_and_inf_fallback_to_gb18030_and_report_decode_error_distinctly`
5. `test_project_review_isolates_duplicate_job_id_with_warning`

## 软增量预警
- 全仓业务源码净增量：≤ 80 行（`repl.py` ≤ +35、`review.py` + `native.py` 编码回退 ≤ +25、`review.py` + `store.py` 隔离与锁提示 ≤ +18）。
- 测试增量：≤ 95 行。
