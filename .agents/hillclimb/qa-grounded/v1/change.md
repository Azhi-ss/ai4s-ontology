# v1：原子引文 CLI + 轮末 1 次确定性契约自愈 + 网关 429/5xx 退避加固

保留 `freehand_runtime` 零改动，引入跨目录原子引文 CLI（`qa_cite.py`）消除 Seatbelt heredoc 与写目录权限失败，在轮末增加最多 1 次确定性契约校验自愈钩子并加固网关 429/5xx 退避重试。

## 改动摘要

1. **原子引文 CLI（`qa_cite_cli.py`）**：在会话目录写入只读 `qa_cite.py`（支持 `add` / `set` / `verify` / `clear`），始终原子写入 `<session_dir>/citations.json` 并当场调用 `verify_turn_citations_json` 反馈每条馆藏引文的 `verbatim_quote` 逐字命中结果，根治 `baseline` `train` 轨迹中频繁出现的 Seatbelt heredoc 与只读目录写 `citations.json` 失败。
2. **轮末 1 次确定性契约自愈与提示增补（`qa_contract_guard.py`）**：`<20ms` 确定性检查悬空 `[k]` 角标、损坏/未闭合 `qa-*` JSON 块、自分流（`target_module_id == current_module_id`）或分流与引文冲突、内部文件名/驼峰类名泄露、非逐字降级馆藏引文、以及诚实拒答却硬凑无关引文；若命中则通过 SSE `reset` 清空草稿并在同一热缓存会话触发最多 1 次定点自修。
3. **网关 429/5xx 退避代理**：通过 `RetryingProviderProxy` 在不修改 `freehand_runtime/` 的前提下为 HTTP 429/502/503/504/529 与瞬断流增加最多 4 次带抖动指数退避重试，同时将 `retry_budget_s` 提升至 `45.0s`。
