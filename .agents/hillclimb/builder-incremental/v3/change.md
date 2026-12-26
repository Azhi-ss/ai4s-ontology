# v3

安全收口（草稿路径穿越拦截 + Seatbelt/bwrap 屏蔽 .agents）+ 尾部超时根治（贯通 deadline_monotonic、收紧重试与自愈 6 轮上限、4 步单次批量原子 CLI 高速路径、稳健双态只读拒绝/取消清理）

## 变更动机（响应异构 pi 盲审与 v1 `train` 尾部耗时诊断）
1. **P1 安全加固**：
   - `draft_ops.py` / `sandbox_cli.py` / `builder_native_tools.py` 入口强制 `resolve_safe_draft_path` 锚定 `session_dir`，拒绝 `..`、绝对路径与任意符号链接逃逸；
   - `extraction/sandbox.py` 在 macOS Seatbelt `(deny file-read* (subpath ".../.agents"))` 与 Linux bwrap `--tmpfs <repo_root>/.agents` 结构性屏蔽评测真值目录。
2. **根治 `v1` 尾部 300s 超时（仅基于 `train` 轨迹诊断）**：
   - `v1` 在 `ib_05`/`ib_06` 等 `train` 样本中反复展开 3 份长篇参考 Skill、多轮 `grep` `extraction_cli.py`/`build_bundle.py` 源码并冗余调用 `fetch --selected`，输出 6,000–8,400 tokens 导致长尾逼近 300s；
   - `v3` 在 `builder_commands.py` 与 `workbench-ops/SKILL.md` 固化 4 步高速闭环（合并摸底 → 跳过已挂载 `fetch` → 单次批量 `draft upsert --stdin` → `validate`）并显式禁止源码 `grep`；
   - 贯通 `deadline_monotonic`，单轮 `max_turns` 收紧至 `25`，轮末自愈专属 `max_turns` 封顶 `6`（`finally` 恢复）且剩余时间不足 20s 自动跳过自愈，收紧 `retry_budget_s=25s` 与 `max_retries=2`。
3. **双态只读锁边界加固**：
   - `builder_guard_and_heal.py` 新增拒绝词正则（如「好，那先不用改了」「算了先不改」），严防误解锁；`/stop` 取消路径与 `finally` 同步清理 `.state/pending_proposal.json` 并还原文件写权限。
