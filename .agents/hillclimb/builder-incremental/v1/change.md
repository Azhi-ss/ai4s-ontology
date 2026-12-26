# v1

原子草稿 CLI（draft show/upsert/patch/remove 即时 G09 回显）+ 程序级双态只读保护锁 + 轮末单次确定性门禁热缓存自愈（0 改 freehand_runtime 与 83 个 vendored skills）

## 变更动机（仅基于 baseline `train` 轨迹诊断）
1. **消除手搓大型 Python 脚本报错与路径越界**：`baseline` 在 `train` 上 `tool_error_free` 仅 33.3%，主要源于手写内联 Python 脚本（`JSONDecodeError`、`unterminated string literal`）、尝试写 `/tmp/mk.py` 及 `cd ..` 越界触发 Seatbelt `Operation not permitted`，且多次误用 `ontology_graph` 查询未发布私有草稿导致非零退出。
2. **新增原子草稿 CLI (`extraction_cli.py draft show|upsert|patch|remove`)**：共享模块 `workbench/extraction/draft_ops.py` 原子读写 `draft.json`，即时校验必填字段与 `G09` 原文逐字引句命中状态，并在 `workbench-ops/SKILL.md` 与 `builder_commands.py` 中明确当前目录即为工作区根与 `draft show` 用法。
3. **程序级双态只读保护锁 (`builder_guard_and_heal.py`)**：对无 `/build`、无 `/refine` 且非确认前轮方案的普通对话轮次，三层加锁（`chmod 0444` + `EXTRACTION_DRAFT_READONLY=1` + finalize SHA-256 快照回滚），同时精准放行「上一轮助手列方案问确认 + 本轮用户自然回复确认」的正常双轮流。
4. **轮末单次热缓存确定性门禁自愈**：授权修改轮次若 `draft.json` 未通过确定性门禁（`build_bundle.py + G01–G10 + G12`），通过 `agent.append_note(...)` 回喂精确错误列表并最多执行 1 次 `agent.submit(..., clear_cancel=False)` 自愈修复，兼容 `/stop` 取消。
