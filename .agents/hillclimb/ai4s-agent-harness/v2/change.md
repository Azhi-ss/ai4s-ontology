[axis=control_topology] [layer=routing_topology] 从 baseline 回滚重启：模型适配推理档位路由、有界 QA 自愈与 K-Strike 零命中循环熔断

## 1. 旧版问题
按严格单轴 Pareto 规则，第一轮 `v1`（`15/24 = 62.5%` < `baseline 18/24 = 75.0%`）已回滚至 `baseline`（`ff0de7a4`）并保留失败审计记录。从 `baseline` 与 `v1` 的 `train` 集轨迹定位到三类阻断通过率的纯控制流根因：
1. **QA 推理档位路由错配导致上游 HTTP 400 崩溃**：`freehand_adapter.py` 对所有模型硬编码 `reasoning_effort="medium"`，在始终思考模型（如 `GLM-5.4`）上被严格节点直接拒收（`HTTP 400`），导致 `baseline` 出现 `4/24` 次 `in=0` 零输出失败（`csq_03` 0/2），且宽松节点推理耗时高达 `45–77s`；
2. **连续零命中检索无熔断导致拒答泄露无关文献数值**：`csq_04#rep1` 连续 5 次检索 0 命中后翻阅无关热解文献，并在拒答中贴出 `550 °C / 3 h / 5 °C/min`；
3. **QA 契约自愈上限倒挂与脏输出漏检**：`qa_contract_guard.py` 将自愈 `max_turns` 设为 `max(prev_max, 4)`（= 12 轮）且仅剩 `<= 1.0s` 才跳过，同时未拦截空代码块、段落重复、无依据 `qa-chart` 数值与拒答夹带无关工艺数值。

## 2. 改动模块
纯基于 `baseline`（`ff0de7a4`）实施单一 `control_topology` 轴改动（**不含 `v1` 的 `context_compactor`**），严格保持 `backend/workbench/qa_engine/freehand_runtime/` 与 `backend/workbench/plugin_host/skills/` 零改动（`0 diff`）：
- 新增 `backend/workbench/qa_engine/qa_turn_controller.py`（`resolve_qa_reasoning_effort`、`wrap_tool_handlers_with_stall_breaker`、`detect_qa_output_anomalies`）；
- `backend/workbench/qa_engine/freehand_adapter.py`：接入模型感知推理档位路由与原生工具 K-strike 零命中/重复调用熔断器；
- `backend/workbench/qa_engine/qa_contract_guard.py`：修复自愈轮数封顶为 `min(prev_max, 4)` 并在 `finally` 还原、增加 `<18s` 优雅跳过与 `<=1.0s` 硬截止保护、接入 4 项 0-Token 结构异常校验与干净终稿修复提示；
- 新增 `backend/tests/test_harness_evolve_hooks.py`：覆盖 `v2` 全部控制流机制的离线单测。

## 3. 新版设计
1. **模型适配推理档位路由**：在 QA 控制层将始终思考 GLM-5.3/5.4 统一规范至合法高速的 `low` 档，根除上游 HTTP 400 崩溃并压缩多文献综合推理耗时；
2. **K=2 零命中与重复调用熔断器**：在 `library_read` 外挂无全局状态竞态的轻量拦截器，缓存重复参数调用并在连续 2 次 0 命中时提示模型立即收口诚实拒答；
3. **有界契约自愈与干净终稿护栏**：将 QA 自愈严格收敛至最多 4 轮且尊重墙钟余量，在 0-Token 终态校验中拦截空代码块、正文重复、图表无依据数值与拒答夹带无关工艺数值，泛化服务 `role_spec.json` 全部三类场景。

## 4. 同口径效果
**实测结论：全面 Pareto 完胜，晋升为最终冠军（`promoted_champion`，`v_best = v2`）。**

| 口径 | `baseline` (`ff0de7a4`) | **`v2`（纯单轴冠军）** | 差值 (`v2 − baseline`) | 备注 |
|---|---:|---:|---:|---|
| **严格全运行分母（24 = train 18 + test 6，异常计 0）** | ALL 18/24 (75.0%) · L1 18/24 (75.0%) · train 14/18 (77.8%) · test 4/6 (66.7%) | **ALL 24/24 (100.0%)** · **L1 24/24 (100.0%)** · **train 18/18 (100.0%)** · **test 6/6 (100.0%)** | **ALL +25.0pp** · **L1 +25.0pp** · **train +22.2pp** · **test +33.3pp** | `errors.jsonl=0`（0 bytes），上游 HTTP 400 崩溃由 `4/24` 清零至 **`0/24`** |
| **按题聚合口径（12 题 = train 9 + test 3）** | ALL 75.0% · train 77.8% · test 66.7% · 裁判 6.60/10（test 5.83） | **ALL 100.0%** · **train 100.0%** · **test 100.0%** · **裁判 8.60/10（test 8.58）** | **ALL +25.0pp** · **裁判 +2.00（test +2.75）** | P0 物理真值隔离 OrbStack 容器实跑（`glm-5.4` + `qwen4-max`） |
| **效率指标（全量 24 次均值 / 中位耗时）** | 输入 31,863 / 输出 1,330 / 耗时 20.99s（中位 15.90s） | 输入 34,618 / 输出 **1,309** / 耗时 **19.23s（中位 15.64s）** | 耗时 **-8.4%**（完成全部 24 次无 0-Token 崩溃） | 质量与速度双向 Pareto 胜出 |
