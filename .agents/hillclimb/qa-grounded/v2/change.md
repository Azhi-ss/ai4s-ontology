# v2：原生双工具 Schema（library_read + submit_citations）+ v1 契约自愈 + bash 兜底

在 `freehand_runtime` 零改动前提下，复用既有 `agent.extra_tools` / `agent.tool_handlers` 单缝挂载 `library_read`（Unicode 符号归一全文检索与馆藏直读）与 `submit_citations`（强 Schema 原子引文提交与逐字核验）两个极薄原生工具，保留 `v1` 轮末 1 次确定性契约自愈、`429/5xx` 退避及 `bash` 兜底。

## 改动摘要

1. **原生双工具（`qa_native_tools.py`）**：
   - `library_read`：提供 `catalog` / `search` / `read` 三种受控只读动作，严格校验锁定 `allowed_scopes` 与 `included` 状态（0 泄露 `excluded_pending_review` 与跨领域文件），内置科学符号归一（自动兼容 `400 °C` / `400 ◦ C` / `400℃`、`19 µm` / `19 um`、破折号与空白差异），返回未改动的原始段落文本及精确物理页码/段号，根治单 `bash` `grep` 漏检与断章取义。
   - `submit_citations`：通过 JSON Schema 强类型数组原子写入 `./citations.json` 并立即运行 `verify_turn_citations_json` 返回逐条 `verbatim_quote` 核验回执，彻底消除 shell 转义与 heredoc 报错。
2. **证据强约束与零凑引文提示微调（`qa_contract_guard.py`）**：结合 `v1` `train` 诊断，明确要求正文与图表核心数值须由 `submit_citations` 逐字原句直接支撑；馆藏 0 命中诚实拒答时传 `[]` 且不硬凑无关替代工艺数值或表格。
3. **单缝零侵入接入（`freehand_adapter.py`）**：仅在 `variant == "v2"` 时向既有 `agent.extra_tools` 与 `agent.tool_handlers` 注册双工具，保留 `bash`（及联网开启时的 `qa_search.py`）作为兜底，`freehand_runtime/` 保持 0 行改动。
