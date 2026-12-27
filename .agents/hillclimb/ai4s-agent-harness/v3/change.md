[axis=context_memory] [layer=plugin_hook] 在 v2 冠军之上叠加零侵入 Before-Turn 上下文折叠钩子与 0-Token 工作区预索引

## 1. 旧版问题
在 `v2` 冠军（全量 `24/24 = 100.0%`，零 HTTP 400 崩溃）的 `train` 集实测轨迹中，通过率已收敛至满格，但建本体与多轮对话场景仍存在显著的上下文膨胀与摸底 Token 热点：
1. `obr_04` 冷启动仍消耗 `74,755–76,181` 输入 Token、`40.2–50.6s`；`obr_01#rep0` 消耗 `52,100` 输入 Token；
2. `mpr_01#rep0` 多轮只读核对因携带约 20 KB 未折叠历史对话消耗 `41,411` 输入 Token、`21.0s`；`mpr_03#rep0` 消耗 `41,783` 输入 Token；
3. `tool_output_max_chars=40000` 且缺少 `Before-Turn` 陈旧工具结果折叠机制，在连续多轮场景下存在 `O(T^2)` 上下文增长风险。

## 2. 改动模块
纯基于 `v2` 冠军实施单一 `context_memory` 轴改动，严格保持 `backend/workbench/qa_engine/freehand_runtime/` 与 `backend/workbench/plugin_host/skills/` 零改动（`0 diff`）：
- 新增 `backend/workbench/qa_engine/context_compactor.py`（`ContextCompactingProviderProxy`，保留最近 3 条工具结果完整不损并将更早且 `>1600` 字符的陈旧输出折叠为紧凑 2 行结构化墓碑，同时折叠冗长 `<prior_conversation>`；`build_builder_workspace_preindex` 与 `build_qa_workspace_preindex`）；
- `backend/workbench/extraction/job_prompts_and_stub.py`、`builder_commands.py`、`session_extraction_turn.py`：收紧 `tool_output_max_chars` 至 `14000`，挂载 `ContextCompactingProviderProxy` 并在首轮注入 `0-Token` 建本体工作区/草稿/只读锁预索引；
- `backend/workbench/qa_engine/freehand_adapter.py`、`qa_contract_guard.py`：收紧 `tool_output_max_chars` 至 `14000`，在 `RetryingProviderProxy` 内层挂载 `ContextCompactingProviderProxy`（保持 `isinstance(..., RetryingProviderProxy)` 契约不变）并注入 `0-Token` QA 目录速览；
- `backend/tests/test_harness_evolve_hooks.py`：补充 `context_compactor` 全套离线单测。

## 3. 新版设计
在已消除上游 HTTP 400 噪声的 `v2` 干净冠军基座上，采用更稳健的保留窗口（`keep_recent_tools=3`、`fold_threshold_chars=1600`），确保多文献 QA 的跨文逐字引句不被提前折叠，同时通过 `Before-Turn` 折叠与 `0-Token` 工作区预索引直接削减建本体与多轮对话的冗余探索轮次与 Token 开销，保障多轮连续增长严格受控（`step3/step1 <= 1.35`）。

## 4. 同口径效果
**实测结论：虽验证了显著 Token/延迟压缩（均值输入 Token -28.9%、均耗 -12.3%），但因出现 `errors.jsonl=2` 及 `train` 跌至 `17/18 (94.4%)` 未满足对 `v2`（`24/24 = 100.0%`, `errors=0`）的严格 Pareto 安全/质量底线，已诚实回滚至 `v2`（`reverted_to_v2`），保留本目录为不可变审计记录。**

> **双口径分母说明**：`build_report.py` 底层汇总表按「已完成唯一题数 `N = 12`（`train = 9 / test = 3`）」聚合；因 `v3` 在同一道留出 `test` 题的 2 次重复运行中均触发异常并独立记入 `v3/errors.jsonl`（2 条），故 `build_report.py` 表显示 `v3` 留出测试集 `n = 2`（仅计已完成 2 题）通过率 `100.0%`，而在计入 `errors.jsonl`（异常计 0）的**严格 `24 / 18 / 6` 全运行分母**下，`v3` 留出测试集实际为 **`4/6 = 66.7%`**（全量 `21/24 = 87.5%`），这正是 `v3` 被严格回滚的直接依据；反观冠军 `v2` 的 `errors.jsonl = 0`，在 `12 / 9 / 3` 题级与 `24 / 18 / 6` 次级双口径下均为 **`100.0%` 满分**。

| 口径 | `v2`（父冠军） | `v3`（叠加 `context_memory`） | 差值 (`v3 − v2`) | 备注 |
|---|---:|---:|---:|---|
| **严格全运行分母（24 = train 18 + test 6，异常计 0）** | ALL **24/24 (100.0%)** · train 18/18 (100.0%) · test 6/6 (100.0%) | ALL **21/24 (87.5%)** · train 17/18 (94.4%) · test **4/6 (66.7%)** | ALL **-12.5pp** · train -5.6pp · test **-33.3pp** | `errors.jsonl=2`（同 1 道 test 题 2 次异常；`v2` 为 `0`），按严格全分母未通过安全底线 |
| **按题/有效计分口径（`build_report.py` 聚合：scored=22/24，11 题 = train 9 + test 2）** | ALL 100.0% (12/12) · train 100.0% (9/9) · test 100.0% (3/3) | ALL 95.5% (21/22, n=11) · train 94.4% (17/18, n=9) · test 100.0% (4/4, n=2) | ALL -4.5pp · train -5.6pp | P0 物理真值隔离 OrbStack 容器实跑（`glm-5.4` + `qwen4-max`） |
| **效率指标（有效计分均值 / 中位耗时）** | 输入 34,618 / 输出 1,309 / 耗时 19.23s（中位 15.64s） | 输入 **24,625** / 输出 **1,175** / 耗时 **16.87s（中位 13.12s）** | 输入 **-28.9%** / 耗时 **-12.3%** | 上下文折叠降本显著，后续可作为独立优化项在解决异常后复测 |
