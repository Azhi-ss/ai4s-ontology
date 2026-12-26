# QA 轨道盲审闭环补充说明（双口径统计 + 215 条轨迹零偷看审计）

本补充说明针对异构 `pi`（`gpt-6.3-astra`）盲审提出的统计口径透明化与评测真值隔离核查要求，在**不改动原始评测结果且不重跑 216 次付费调用**的前提下补充客观实证记录。

---

## 一、双口径统计对照（标准分栏口径 vs 全分母保守口径）

在 `v2` 全量 72 次运行中，仅 `qa_mps_02#rep0`（`test` 集）触发 1 次 `180s` 硬墙钟超时并按 `build-eval` 规范独立记入 `v2/errors.jsonl`（未混入 `results.jsonl`）。下表并列展示两种口径：

1. **标准 `build_report.py` 口径**：仅统计正常完成并落盘 `results.jsonl` 的样本（异常单独列于 `errors.jsonl`）；
2. **全分母保守口径（严口径）**：将 `v2` 的 1 条 `timeout` 视为 `contract_pass = 0` 纳入全部 `72`（全量）/ `36`（`test`）分母。

| 变体 | 标准口径 ALL `contract_pass` | **全分母严口径 ALL (72 trials)** | 全分母较基线差值 | 标准口径 TEST | **全分母严口径 TEST (36 trials)** | TEST 全分母较基线差值 | `errors.jsonl` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `baseline` | 63.9% (46/72) | 63.89% (46/72) | — | 61.1% (22/36) | 61.11% (22/36) | — | 0 |
| `v1` | 93.1% (67/72) | 93.06% (67/72) | +29.17pp | 94.4% (34/36) | 94.44% (34/36) | +33.33pp | 0 |
| **`v2`** | **98.6% (70/71)** | **97.22% (70/72)** | **+33.33pp** | **97.2% (34/35)** | **94.44% (34/36)** | **+33.33pp** | 1 (`timeout: 1`) |

- **结论稳定性**：即使采用最严全分母保守口径，`v2` 全量仍以 **97.22%（70/72）** 领先 `v1`（93.06%）与 `baseline`（63.89%，**+33.33pp**），且在 `test` 留出集上保持 `verbatim_rate = 100.0%`、`tool_error_free = 100.0%`、`factual_groundedness = 7.87/10`（vs `v1` 7.33、`baseline` 7.57）与最低中位耗时（`26.6s`）。

### `verbatim_rate` 计分分母口径说明

- `verbatim_rate`（馆藏逐字引句命中率）仅对**有馆藏引文预期的正例题**（`single_paper_fact` 6 题 + `multi_paper_synthesis` 6 题 = 共 12 题 × 2 reps = **24 次试验**）计分；跨模块分流（12 题）、馆藏空白拒答（6 题）与排除文献防泄露（6 题）预期 0 馆藏引文，故不计入 `verbatim_rate` 分母以免失真。
- 在 `v2` 中，因 `qa_mps_02#rep0` 超时未计分，实际计入 `verbatim_rate` 的已完成正例试验数为 **23 次**（`train` 12 次 + `test` 11 次），逐字命中率均为 **100.0%**（`baseline` 为 24 次 `82.0%` / `test` `73.5%`；`v1` 为 24 次 `95.8%` / `test` `91.7%`）。

---

## 二、既有 215 条轨迹零偷看 `.agents/` 离线核查证据

针对盲审指出的「沙箱曾未显式屏蔽 `<repo_root>/.agents`」结构性风险，现已完成两项闭环：

1. **历史 215 条落盘轨迹全量扫描**：对 `.agents/hillclimb/qa-grounded/{baseline,v1,v2}/traces/*.json` 全部 **215 份轨迹文件**（`baseline: 72`、`v1: 72`、`v2: 71`）中的 **1,744 条 `tool_call` / `tool_result` 事件**检索 `.agents`、`hillclimb`、`cases.json`、`cases_draft.json`、`grader.py`、`run_eval.py`、`results.jsonl`：
   - **实测命中数：`0` 次**（既有评测结果 100% 未发生真值泄露）。
2. **结构性沙箱加固（事后封堵防回归）**：
   - macOS Seatbelt（`backend/workbench/qa_engine/sandbox.py`）：在 `_build_seatbelt_profile` 与 `build_strict_seatbelt_profile` 中显式拒绝读取 `<repo_root>/.agents`，并新增真实 Seatbelt 离线单测 `test_sandbox_denies_repo_agents_eval_truth` 验证内核级 `Operation not permitted` 拦截；
   - Linux `bwrap` 与 Docker（`backend/workbench/qa_engine/sandbox_linux.py`）：对 `<repo_root>/.agents` 挂载 `--perms 000 --tmpfs` / `tmpfs-mode=000` 遮罩（同时保持 `--network none` 网络隔离语义不变）。
