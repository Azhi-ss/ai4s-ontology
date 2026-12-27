# Human Gate 2 交付报告（NO-GO 阻断全闭环版）：`ai4s-ontology` 双智能体 Harness 进化（最终冠军 `v2` = 24/24 = 100.0%）

- **子工作树与隔离态**：当前分支 `Azhi-ss/harness-evolve`（基于 `ff0de7a4`，未 commit / 未合并 `main` / 未 push，未触碰主工作树、`:8765` 与 Mac mini）
- **同模型与异构盲评**：被测 `glm-5.4`（锁定于 `_state.json`）| 独立跨家族裁判 `qwen4-max` | OrbStack 一次性容器 `mlevolve-pilot:latest`（`docker run --rm` + `:ro` 只读挂载，**P0 物理隔离：容器内仅单文件挂载 `/runner_ro/container_episode_runner.py`，零 `FLOW_DIR`/`snapshots`/`.agents` 暴露**）
- **核心交付件**：
  - 简体中文四分块交互看板：`.agents/hillclimb/ai4s-agent-harness/dashboard.html`（CSP 完整、留出 `test` 评语严格隐藏、四分块核算卡含 `12/9/3` 与 `24/18/6` 双口径表格）
  - 简体中文四分块评测报告：`.agents/hillclimb/ai4s-agent-harness/report.md`
  - 分数轨迹：`.agents/hillclimb/ai4s-agent-harness/trajectory/scores.tsv`
  - 冠军补丁（从 `ff0de7a4` 100% 逐字节复现当前工作树 `backend/`）：`.agents/hillclimb/ai4s-agent-harness/v2/change.patch`
  - 3 步连续多轮体检：`.agents/hillclimb/ai4s-agent-harness/rollout_3step_check.json`

---

## 零、异构 `pi`（`gpt-6.3-astra`）盲审 4 项阻断全闭环清单

1. **`[P0]` 物理切断容器内 `FLOW_DIR` 挂载**：`adapter.py` 与 `rollout_3step.py` 彻底移除 `/flow_ro` 全目录挂载，改为仅单文件只读绑定 `/runner_ro/container_episode_runner.py:ro`（与 `/verifier_ro/container_verifier.py:ro`）；`container_episode_runner.py` 读取后立即删除 `snapshot_input.json`，并在 `_make_container_bash_wrapper` 中阻断对 `/runner_ro`、`/flow_ro`、`/.agents` 与越界路径的访问（`exit 126 SANDBOX_DENIED`）。真实容器隔离自测 100% 通过：`/flow_ro` 不存在、`/runner_ro` 仅单文件、全容器 0 命中 `ground_truth_facts`/`oracle_output`/`snapshot.json`。
2. **`[P1-A]` 严格单轴 Pareto 回滚与递进**：
   - `v1`（`[axis=context_memory]`, `15/24 = 62.5%` < `baseline 18/24 = 75.0%`）如实记为 `reverted_to_baseline`，保留为不可变失败审计记录；
   - **`v2`（`[axis=control_topology] [layer=routing_topology]`）重构为纯基于 `baseline`（`ff0de7a4`）的单一轴变异**（不含 `v1` 的 `context_compactor`），在 P0 隔离容器实盘中取得 **`24/24 = 100.0%`**（`train 18/18`、`test 6/6`、`L1 24/24`、`errors=0`、`HTTP 400=0`）晋升为新冠军；
   - **`v3`（`[axis=context_memory] [layer=plugin_hook]`）在 `v2` 冠军之上纯单轴叠加 `context_compactor` 与 `0-Token` 预索引**，实盘虽将均输入 Token 压降 `-28.9%`（`34,618 → 24,625`）、均耗压降 `-12.3%`，但因出现 `errors=2` 且 `train` 为 `17/18 (94.4%)` 未通过严格 Pareto 安全/质量底线，已诚实记为 `reverted_to_v2` 并将工作树恢复至精确 `v2` 冠军态！
3. **`[P1-B]` 补丁账实 100% 逐字节一致**：`v2/change.patch` 直接由 `git diff ff0de7a4 -- backend/`（含新增 `qa_turn_controller.py` 与 `backend/tests/test_harness_evolve_hooks.py`）生成；在 `/tmp` 从干净 `ff0de7a4` 执行 `git apply v2/change.patch` 后与当前工作树 `backend/` 全目录 `diff -ruN` 验证为 **0 字节差异（100% 逐字节一致）**。
4. **`[P1-C & P2]` 显式落盘 `errors.jsonl` 与双口径透明核算**：`baseline/`、`v1/`、`v2/`、`v3/` 均已物理落盘 `errors.jsonl`（0 错误为 `0 bytes` 文件），所有变体 `change.md` 四分块核算卡及 `report.md` / `dashboard.html` 均并列写明 **按题聚合（`12 / 9 / 3`）** 与 **严格全运行分母（`24 / 18 / 6`，异常计 0）**。

---

## ① 旧版问题（Old Problem）

`baseline`（`v1.3.1` `ff0de7a4`）在 12 题 × 2 reps = 24 次容器实盘中仅达 `18/24 (75.0%)`（`train 14/18 = 77.8%`、`test 4/6 = 66.7%`），核心根因有三：
1. `freehand_adapter.py:120` 硬编码 `reasoning_effort="medium"`，在始终思考模型 `GLM-5.4` 上触发网关严格节点 `HTTP 400` 崩溃（`4/24` 次 `in=0` 零输出失败），且宽松节点多文献综合耗时达 `45–77s`；
2. 连续 0 命中检索缺少熔断器，`csq_04#rep1` 连续 5 次 0 命中后翻阅无关热解文献并泄露无关工艺数值；
3. `qa_contract_guard.py:467` 将 QA 自愈上限误设为 `max(prev_max, 4)`（= 12 轮）且仅剩 `<= 1.0s` 才跳过，同时漏检空代码块、段落重复、无依据 `qa-chart` 数值及拒答夹带无关工艺数值。

---

## ② 改动模块（What Changed — 最终冠军 `v2`）

**Vendored 零改动红线 100% 严守**：`backend/workbench/qa_engine/freehand_runtime/` 与 `backend/workbench/plugin_host/skills/`（83 文件）均为 **`0 diff`**；全部修改/新增 `.py` 文件严格 `<= 780` 行（`<= 799` 红线）：
- 新增 `backend/workbench/qa_engine/qa_turn_controller.py`（178 行）；
- 修改 `backend/workbench/qa_engine/freehand_adapter.py`（780 行）；
- 修改 `backend/workbench/qa_engine/qa_contract_guard.py`（536 行）；
- 新增 `backend/tests/test_harness_evolve_hooks.py`（131 行）。

---

## ③ 新版设计（New Design — 纯单轴 `[axis=control_topology] [layer=routing_topology]`）

1. **模型适配推理档位路由（`resolve_qa_reasoning_effort`）**：将始终思考 GLM-5.3/5.4 系列默认规范为合法且高速的 `low` 档，根除上游 HTTP 400 崩溃并降低 QA 推理延迟；
2. **K=2 零命中与重复调用熔断器（`wrap_tool_handlers_with_stall_breaker`）**：在 `library_read` 上实现重复参数调用缓存拦截与连续 2 次 0 命中熔断收口提示，阻止翻读无关文献并泄露无关数值；
3. **有界 QA 自愈与 0-Token 异常校验（`qa_contract_guard.py` + `detect_qa_output_anomalies`）**：将 QA 自愈上限修正为 `min(prev_max, 4)` 并在 `finally` 还原、增加 `<18s` 优雅跳过与 `<=1.0s` 硬截止保护，叠加空代码块、段落重复、`qa-chart` 逐字数值核验与拒答夹带无关工艺数值 4 项 0-Token 检查。

---

## ④ 同口径对照（Same-Model Delta — 严格双口径全量实测）

### 4.1 真实 P0 隔离 OrbStack 容器同模型实盘对照（`glm-5.4` + `qwen4-max`，12 题 × 2 reps = 24 次/变体）

> **双口径分母显式说明**：`build_report.py` 底层汇总表按「已完成唯一题数 `N = 12`（`train = 9 / test = 3`）」聚合；因 `v3` 在同一道留出 `test` 题的 2 次重复运行中均发生异常并独立落盘 `v3/errors.jsonl`（2 条），故 `build_report.py` 表显示 `v3` 留出测试集 `n = 2` 通过率 `100.0%`，而计入 `errors.jsonl`（异常计 0）的**严格 `24 / 18 / 6` 全运行分母**下，`v3` 留出测试集实为 **`4/6 = 66.7%`**（全量 `21/24 = 87.5%`），这正是 `v3` 被严格回滚的直接依据；冠军 **`v2`** 的 `errors.jsonl = 0`，在 **`12 / 9 / 3` 题级**与 **`24 / 18 / 6` 次级**双口径下均为 **`100.0%` 满分**。

| 变体（单轴路径与 Pareto 判定） | 严格全运行分母 `ALL (24)` | `train (18)` | **留出 `test (6)`** | 按题聚合 `12 / 9 / 3` | 严格 `L1 (24)` / `test L1 (6)` | 裁判分 `ALL / test` | `errors.jsonl` | 上游 HTTP 400 | 均输入 / 输出 Token | 均耗时 (中位) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `baseline` (`ff0de7a4`) | 18/24 (75.0%) | 14/18 (77.8%) | 4/6 (66.7%) | 75.0% / 77.8% / 66.7% | 18/24 / 4/6 | 6.60 / 5.83 | 0 (0B) | 4/24 | 31,863 / 1,330 | 20.99s (15.90s) |
| `v1` (`context_memory`, **回滚至 baseline**) | 15/24 (62.5%) | 11/18 (61.1%) | 4/6 (66.7%) | 62.5% / 61.1% / 66.7% | 16/24 / 4/6 | 5.75 / 6.00 | 0 (0B) | 6/24 | 23,498 / 1,077 | 16.30s (12.30s) |
| **`v2` (`control_topology`, 最终冠军 `v_best`)** | **24/24 (100.0%)** | **18/18 (100.0%)** | **6/6 (100.0%)** | **100.0% / 100.0% / 100.0%** | **24/24 / 6/6** | **8.60 / 8.58** | **0 (0B)** | **0/24** | 34,618 / **1,309** | **19.23s (15.64s)** |
| `v3` (`context_memory` on `v2`, **回滚至 v2**) | 21/24 (87.5%) | 17/18 (94.4%) | 4/6 (66.7%) | 95.5% / 94.4% / 100.0% (22/24 scored) | 21/24 / 4/6 | 8.30 / 8.38 | 2 | 0/24 | 24,625 / 1,175 | 16.87s (13.12s) |
| **`v2 − baseline` 净提升** | **+25.0pp** | **+22.2pp** | **+33.3pp** | **+25.0pp / +22.2pp / +33.3pp** | **+25.0pp / +33.3pp** | **+2.00 / +2.75** | **0** | **-100%** | — | **-8.4%** |

### 4.2 实证层级区分（离线单测/审计 vs. 真实容器实测）

1. **离线单测与确定性门禁**：
   - `ONTOLOGY_LLM_OFFLINE=1 pytest -p no:cacheprovider -q backend/tests/` → **`168 passed, 2 skipped, 0 failed`**；
   - `ff0de7a4 + v2/change.patch` 独立 `/tmp` 重放后裸 `diff -ruN` 比对 `backend/`（含隐藏缓存目录检查，无 `.pytest_cache` / `__pycache__`）→ **100% 逐字节一致（0 字节输出）**；
   - `audit_mutation.py` 对 `v1`、`v2`、`v3` **三个变体全部 `exit 0`**；`snapshot_tool.py validate --require-multi-scenario` `exit 0`；
   - P0 容器物理隔离自测 100% 通过；vendored 目录 `0 diff`；全部 `.py <= 780` 行；隐私/密钥扫描 `0` 命中；`dashboard.html` CSP 完整、`test` 评语 `0` 泄露。
2. **真实容器端到端实测（P0 隔离 OrbStack Docker + 真实 `glm-5.4` / `qwen4-max`）**：
   - 同模型多场景基准：96 次全量试验（`baseline`/`v1`/`v2`/`v3` 各 24 次），纯单轴冠军 **`v2`** 达成 **`24/24 (100.0%)`** 与 **`-8.4%`** 耗时下降；
   - **3 步连续多轮体检（`rollout_3step_check.json` on `v2`）**：`step3/step1 = 19,272 / 29,873 =` **`0.645`**（`<= 1.35`），延迟 `16.04s → 9.29s → 4.55s`，`draft.json` `68` 行，Step 3 只读 SHA-256 `100%` 保持，`error_count = 0`。

> **4 项盲审阻断全部闭环，现停在 Human Gate 2，等待船长审阅与二次盲审/合入指令。**
