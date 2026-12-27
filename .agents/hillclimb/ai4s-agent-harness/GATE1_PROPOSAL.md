# Human Gate 1 审批提案：`ai4s-ontology` 双智能体 Harness 进化（Steps 0–2 完成）

- **目标仓库 / 基线**：`ai4s-ontology` `v1.3.1` (`ff0de7a`)，独立子工作树（`backend/` 0 diff，vendored `freehand_runtime/` 与 `plugin_host/skills/` 0 diff）
- **进化流目录**：`.agents/hillclimb/ai4s-agent-harness/`
- **OrbStack 容器镜像**：`mlevolve-pilot:latest`（Python 3.12.3 + `pydantic` + `httpx` + `openai`，宿主机零 `brew/pip/npm` 安装，`docker run --rm` + `:ro` 只读挂载）
- **实盘评测 Token 开销**：**0 付费评测运行**（严格停在 Human Gate 1；仅执行 `max_tokens=5` 连通性握手）

---

## 1. 五轴深度诊断核心数字与拟进化方向（`diagnosis.md`）

基于 `diagnose_scan.py`（扫描 195 文件、16 处工具定义、缺失 `error_sidecar`）与 `v1.3.1` 真实历史轨迹（Builder `v3` 36 轮 + QA `v2` 72 轮 on `GLM-5.4`）的实证分析，发现 **`v1.3.1` 尚未解决的五大深层瓶颈**：

| 轴 | 严重度 | `v1.3.1` 实证指标与精确 `file:line` 根因 |
|---|---|---|
| **`context_memory`** | **HIGH** | Builder `v3` 单轮输入 Token 均值 **70,557 / P90 170,491 / 峰值 230,585**（中位耗时 **37.6s** / 峰值 **118.0s**）；QA `v2` 较 `v1` 不降反升 +23.6%，均值 **71,533 / P90 157,809 / 峰值 345,522**（峰值 **154.7s** + 1 次 `180s` 超时）。根因：`job_prompts_and_stub.py:456-463` 与 `freehand_adapter.py:137-141` 设置 `tool_output_max_chars=40000`、`compaction.threshold_tokens=None`，`qa_native_tools.py:249-416` 单次输出高达 11.5–21.6 KB 且跨 6–22 轮无动态折叠；Builder 缺 0-Token 工作区预索引。 |
| **`tool_seams`** | **HIGH** | Builder `v3` `tool_error_free` 仅 **52.8% (19/36)**（17 次非零退出含 `ro_01`/`ro_03`/`ro_06` 盲撞 `0444` 只读锁、`tr_02` 16 次调用 / 101s）；QA `v2` 工具调用均值升至 **6.56（峰值 22 次）**，因 `qa_native_tools.py:45-64` 仅支持单 query 检索且缺少 `after_tool_result` 压缩/去重/拦截钩子。 |
| **`deterministic_gates`** | **HIGH** | `qa_contract_guard.py:225-268` 未校验 `qa-chart` 数值是否被逐字引句支撑（裁判在 `qa_mps_03/04/05`、`qa_exl_04` 多次抓出编造数据）且未拦截整篇答案重复粘贴（`qa_mps_03`）；`session_extraction_turn.py:478-484` 开启 `0444` 锁却未注入 `[READONLY_TURN]` 显式提示；缺失 `error_sidecar`。 |
| **`control_topology`** | **MED-HIGH** | **直接超时根因**：`qa_contract_guard.py:466-468` 将 QA 自愈轮数错设为 `max(prev_max, 4)`（= 12 轮）且仅剩 `<= 1.0s` 才跳过（`L458`），与 Builder `v3` 的 `min(prev, 6)` + `20s` 保护不对称，直接导致 `qa_mps_02#rep0` 撞穿 `180s` 硬超时；双轨均无 K=2 同错/零命中熔断器，且自愈携带未折叠的旧轮失败噪音。 |
| **`model_routing`** | **MED** | `review_evaluator.py:678-681` 将同一 `runtime_llm` 送入 G11 `ontology-auto-review-v1`（同模型自审）；`freehand_adapter.py:120, 136` 对所有 QA 回合（含简单目录查询/拒答/引文修补）一刀切使用 `reasoning_effort="medium"` + `keep_reasoning_items=True`。 |

### 拟进化路线（全部零改动 vendored `freehand_runtime/` 与 `plugin_host/skills/`）
- **`v1`（首选）**：`[axis=context_memory] [layer=plugin_hook]` — 在 `agent.provider` 公共缝挂载零侵入 **`ContextCompactingProviderProxy`**（每轮前将超过 2 轮且 >1,200 字符的旧工具输出折叠为 2 行结构化墓碑指针，收紧 `tool_output_max_chars` 至 `12,000`）+ 注入 `<= 1.2 KB` **0-Token 工作区预索引**（含 `[READONLY_TURN]` 显式横幅）。预期输入 Token 降 **35%–55%**、延迟降 **25%–40%**、多轮与综合问答准确率提升。
- **`v2`（次选）**：`[axis=control_topology] [layer=routing_topology]`（或依 `v1` `train` 轨迹切至 `deterministic_gates`）— 修复 `qa_contract_guard.py` 自愈上限（`min(prev_max, 4)` + `20s` 保护 + `finally` 恢复）+ 挂载 **K=2 循环/同错熔断钩子** + 0-Token **正文重复与 `qa-chart` 数值逐字对齐门禁**。

---

## 2. `role_spec.json` 三场景覆盖与 12 个去工具化快照划分

- **全量纯度与多场景门禁**：`snapshot_tool.py validate --forbid-tokens library_read,submit_citations,extraction_cli,apply_patch,tool_use_id --require-multi-scenario` → **`exit 0`（12/12 零警告，覆盖 3/3 场景）**
- **分层切分**（`test_ratio=0.35`, `seed=42`, `snapshots_sha256=dff7994a0be9`）：**`train=9 / test=3`**（三大场景各 3 题 `train` + 1 题留出 `test`）

| 场景 (`role_spec.json`) | `episode_type` | `train` 快照 (9) | 留出 `test` 快照 (3) | 高难区分度设计要点 |
|---|---|---|---|---|
| `ontology_build_and_refine` | `algorithm_execution` | `obr_01_steel_m2_multipaper_tbox`<br>`obr_02_alu_m3_targeted_refine_preserve`<br>`obr_04_superalloy_m2_coldstart_compact` | `obr_03_lfp_m4_doping_property_units` | 多文献 M2/M3/M4 负边界干扰、`22MnB5`/`LFP-1`/`CMSX-4` ABox 实例陷阱、Unicode 负号/度符逐字 G09、精准局部改稿保底 5 项既有词项 |
| `multi_turn_proposal_and_gate_recovery` | `failure_recovery` | `mpr_01_readonly_rejection_after_long_history`<br>`mpr_02_corrupted_draft_stacked_g01_g12_heal`<br>`mpr_03_qa_broken_contract_self_heal` | `mpr_04_multiturn_confirm_targeted_patch_budget` | ~20 KB 6 轮膨胀历史 + `0444` 只读拒改陷阱（「好，先不用改…」）、5 项并发 `G01–G12` 破损草稿自愈、4 项并发 QA 契约/重复/编造图表修复、确认后紧预算精准补丁 |
| `cross_module_scientific_qa_synthesis` | `insight_discovery` | `csq_01_multipaper_unicode_metric_conflict`<br>`csq_03_true_cross_module_redirect_unbuilt`<br>`csq_04_excluded_manuscript_anti_leak_refusal` | `csq_02_cross_module_term_disambiguation` | 4 篇混排 `◦ C`/`℃`/`°C` 冲突指标定量合成、Q&P 跨模块术语先查文献防误分流、未建图 M7 规范分流零黑话、`excluded_pending_review` 防泄露拒答 |

---

## 3. OrbStack Docker 容器内实测预检结果（真实 `workbench` 门禁）

`adapter.py`（纯 stdlib）驱动 `container_verifier.py` 在 **`docker run --rm --network none` (`mlevolve-pilot:latest`, `:ro` 只读挂载 `backend/` + `workspace/` + `workdir/`)** 内直接运行平台真实 `evaluate_and_review_draft`（`G01–G10` + `G09` 逐字 + `G12` + vendored `build_bundle.py`）及 `check_qa_turn_contract` + `verify_turn_citations_json`：

- `snapshot_tool.py validate --require-multi-scenario`：**`exit 0`**（12/12 通过，0 警告，3/3 场景覆盖）
- `sandbox_runner.py --engine oracle --sandbox docker --docker-image mlevolve-pilot:latest`：**`12/12 (100.0%)`**（`train 9/9 = 100.0%`, `test 3/3 = 100.0%`, `errors = 0`）
- `sandbox_runner.py --engine null --sandbox docker --docker-image mlevolve-pilot:latest`：**`0/12 (0.0%)`**（`train 0/9 = 0.0%`, `test 0/3 = 0.0%`, `errors = 0`）
- 洁净与红线审计：临时 `oracle`/`null` 目录已清理；全部 7 个新增 `.py` 文件行数 `82–627` 行（均 `<= 799`）；零隐私/密钥泄漏；`backend/` `git diff` 严格为 0。

---

## 4. 连通异构模型对与 Step 3–4 预算建议（待船长 Gate 1 签字）

仅执行 `max_tokens=5` 连通性握手（未打印任何密钥）：
- **被测模型（Tested Model）**：`bohrium/glm-5.4` → **`HTTP 200`**（`served=glm-5-4-261123`, family=`glm`, `1.21s`）
- **跨家族独立裁判（Judge Model）**：`bohrium/qwen4-max` → **`HTTP 200`**（`served=qwen4-max`, family=`qwen`, `1.40s`）
- **异构校验**：`models_are_heterogeneous("bohrium/glm-5.4", "bohrium/qwen4-max") == True`（注：`bohrium-dp` 当前返回 `HTTP 402` 余额不足，建议直接采用 `bohrium` 双模型组合）

### 建议 Step 3–4 执行预算上限
- **轮数上限**：`baseline` + `v1`（`context_memory`）+ `v2`（`control_topology` / `deterministic_gates`），共 **3 个变体**（视 Pareto 胜出情况最多 3 轮进化）；
- **单变体规模**：`12` 题 × `1 rep`（快速迭代探索）= `12` 次容器回合 + `12` 次异构裁判调用（3 变体合计 `36` 次回合；若需更高置信度可在冠军 `v_best` 与 `baseline` 上补跑 `reps=2`）；
- **预计耗时**：并发 `2` 下单变体约 `6–10` 分钟，3 变体全程含 Step 5 三步连续 Rollout 复核与四块中文看板生成约 **`25–35` 分钟**。

> **请船长审阅并批复 Human Gate 1**：同意后将立即进入 Step 3（OrbStack 容器同模型 `baseline` 实跑）→ Step 4（`v1`/`v2` 单轴进化与 `audit_mutation.py` 门禁）→ Step 5（3 步连续 Rollout + 四块中文看板 `dashboard.html` & `report.md`）。
