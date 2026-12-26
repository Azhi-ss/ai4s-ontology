# v2

复用 agent.extra_tools 单缝新增 2 个强 Schema 原生轻量工具（draft_edit + validate_draft）+ v1 双态只读锁与轮末单次自愈 + 修复 incremental domain-rules.txt 覆盖缺陷（0 改 freehand_runtime 与 83 个 vendored skills）

## 变更动机（仅基于 v1 `train` 轨迹诊断）
1. **消除 CLI JSON 形态猜测与子进程开销**：`v1` 的 `tr_03` (`train`) 轨迹中模型因 CLI `--group` payload 形态猜测不匹配额外多发 3 次 bash 调用与 `grep`；在 `agent.extra_tools` / `agent.tool_handlers` 挂载强 JSON Schema 原生工具 `draft_edit`（`<5ms` 内存原子读写 + 即时 `G09` 校验 + 只读轮次友好拦截提示）与 `validate_draft`（`<50ms` 宿主机内存直跑确定性门禁），保留 `bash` 与 `extraction_cli.py` 作为读原文与搜文兜底。
2. **修复 `draft_ops.py` 增量覆盖 `domain-rules.txt` 缺陷**：`v1` 的 `ib_06#rep1` (`train`, judge=6.5) 暴露在增量模式下提交 `extraction_rules_addition` 时覆写了原有 `domain-rules.txt`；现改为非空时安全追加而非覆盖，保留基线已有抽取规则。
3. **同口径零作弊 exit code**：`validate_draft` 在门禁未通过时与 CLI 保持一致返回 `exit_code=2`，确保 `tool_error_free` 与 `v1` 严格同口径可比。
