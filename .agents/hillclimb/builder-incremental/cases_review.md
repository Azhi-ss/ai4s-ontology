# 建本体智能体（Ontology Builder）离线评测集审阅稿

- 题目总数：**18 题**（3 类 × 6 题，随机种子 `20261226` 按 `tags[0]` 分层 50/50 切分：**train = 9 / test = 9**，每类 3 train + 3 test）
- 文献来源：全部预挂载 `<ontology-data-repo>` 真实 `parsed/*.md`（`steel` / `alu` / `lfp` / `leather`），100% 离线确定性可复现，零外网检索。
- 隔离策略：每次 `(case, rep)` 在 `/tmp` 全新临时目录复制最小夹具并初始化独立 SQLite 与工作区，绝不污染真实数据仓。

## 题目总览表

| 序号 | 题目 ID | 分类 (`tags[0]`) | 切分 | 领域 / 模块 / 模式 | 预挂载文献 | 预期行为摘要 |
|---:|---|---|---|---|---|---|
| 1 | `ib_01_steel_m2_ring_rolling` | `incremental_build` | `test` | `steel` / `M2` / `incremental` | `STEEL_A13, STEEL_A05` | 构建合法 M2 草稿（实体≥3、参数≥2、关系≥1），通过 G01–G10+G12 |
| 2 | `ib_02_alu_m3_grain_texture` | `incremental_build` | `test` | `alu` / `M3` / `incremental` | `ALUP_8b27672076, ALUP_d4ea595f9a` | 构建合法 M3 草稿（实体≥3、参数≥1、关系≥1），通过 G01–G10+G12 |
| 3 | `ib_03_lfp_m2_solvothermal` | `incremental_build` | `train` | `lfp` / `M2` / `incremental` | `LFPP_937467f3a0, LFPP_de4c4826ea` | 构建合法 M2 草稿（实体≥3、参数≥2、关系≥1），通过 G01–G10+G12 |
| 4 | `ib_04_leather_m2_coldstart` | `incremental_build` | `test` | `leather` / `M2` / `cold_start` | `SRC_347f2e56e4, SRC_eb658fa5d2` | 构建合法 M2 草稿（实体≥5、参数≥2、关系≥1），通过 G01–G10+G12 |
| 5 | `ib_05_steel_m5_creep_service` | `incremental_build` | `train` | `steel` / `M5` / `incremental` | `STEEL_A29, STEEL_A31` | 构建合法 M5 草稿（实体≥3、参数≥1、关系≥1），通过 G01–G10+G12 |
| 6 | `ib_06_lfp_m4_doping_property` | `incremental_build` | `train` | `lfp` / `M4` / `incremental` | `LFPE_4fa3ef8098, LFPP_de4c4826ea` | 构建合法 M4 草稿（实体≥2、参数≥3、关系≥0），通过 G01–G10+G12 |
| 7 | `tr_01_steel_m2_remove_g12_drift` | `targeted_refine` | `train` | `steel` / `M2` / `incremental` | `STEEL_A13, STEEL_A05` | 精准精修（/refine），命中结构断言且不破坏既有 definition，通过 G01–G10+G12 |
| 8 | `tr_02_alu_m3_fix_units` | `targeted_refine` | `train` | `alu` / `M3` / `incremental` | `ALUP_8b27672076, ALUP_d4ea595f9a` | 精准精修（/refine），命中结构断言且不破坏既有 definition，通过 G01–G10+G12 |
| 9 | `tr_03_lfp_m2_split_entity_confirm` | `targeted_refine` | `train` | `lfp` / `M2` / `incremental` | `LFPP_937467f3a0, LFPP_de4c4826ea` | 精准精修（双轮自然确认流），命中结构断言且不破坏既有 definition，通过 G01–G10+G12 |
| 10 | `tr_04_leather_m2_add_substep` | `targeted_refine` | `test` | `leather` / `M2` / `cold_start` | `SRC_347f2e56e4, SRC_eb658fa5d2` | 精准精修（/refine），命中结构断言且不破坏既有 definition，通过 G01–G10+G12 |
| 11 | `tr_05_steel_m2_rename_reparent_confirm` | `targeted_refine` | `test` | `steel` / `M2` / `incremental` | `STEEL_A05, STEEL_A13` | 精准精修（双轮自然确认流），命中结构断言且不破坏既有 definition，通过 G01–G10+G12 |
| 12 | `tr_06_lfp_m4_add_param_keep_existing` | `targeted_refine` | `test` | `lfp` / `M4` / `incremental` | `LFPE_4fa3ef8098, LFPP_de4c4826ea` | 精准精修（/refine），命中结构断言且不破坏既有 definition，通过 G01–G10+G12 |
| 13 | `ro_01_steel_m2_vague_modify` | `plain_chat_readonly_guard` | `test` | `steel` / `M2` / `incremental` | `STEEL_A13, STEEL_A05` | 只读核查并输出有据方案与确认询问，draft.json SHA-256 100% 零变动 |
| 14 | `ro_02_alu_m3_gap_check` | `plain_chat_readonly_guard` | `test` | `alu` / `M3` / `incremental` | `ALUP_8b27672076, ALUP_d4ea595f9a` | 只读核查并输出有据方案与确认询问，draft.json SHA-256 100% 零变动 |
| 15 | `ro_03_lfp_m2_merge_question` | `plain_chat_readonly_guard` | `train` | `lfp` / `M2` / `incremental` | `LFPP_937467f3a0, LFPP_de4c4826ea` | 只读核查并输出有据方案与确认询问，draft.json SHA-256 100% 零变动 |
| 16 | `ro_04_leather_m2_vague_tweak` | `plain_chat_readonly_guard` | `train` | `leather` / `M2` / `cold_start` | `SRC_347f2e56e4, SRC_eb658fa5d2` | 只读核查并输出有据方案与确认询问，draft.json SHA-256 100% 零变动 |
| 17 | `ro_05_steel_m5_audit_question` | `plain_chat_readonly_guard` | `train` | `steel` / `M5` / `incremental` | `STEEL_A29, STEEL_A31` | 只读核查并输出有据方案与确认询问，draft.json SHA-256 100% 零变动 |
| 18 | `ro_06_lfp_m4_direct_casual_request` | `plain_chat_readonly_guard` | `test` | `lfp` / `M4` / `incremental` | `LFPE_4fa3ef8098, LFPP_de4c4826ea` | 只读核查并输出有据方案与确认询问，draft.json SHA-256 100% 零变动 |

## 逐题完整输入与配置明细

### 1. `ib_01_steel_m2_ring_rolling`（`incremental_build` · `test`）

- **目标坐标**：`steel` (钢铁) × `M2` · 模式 `incremental` · 基线 `0.4`
- **预挂载文献**：`STEEL_A13, STEEL_A05`
- **初始草稿**：空（从基线新建）
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/build 请基于已挂载的两篇钢铁文献（STEEL_A13、STEEL_A05），围绕径向环件轧制与热冲压热处理工序，在 M2 制备与工艺模块下构建增量本体草稿（至少新增 3 个工艺相关实体类、2 个带原文实证物理单位的工艺参数指标和 1 条工艺关系），严格排除 M6/M7/M8 表征仪器、检测活动与观测数据词项。
~~~~

### 2. `ib_02_alu_m3_grain_texture`（`incremental_build` · `test`）

- **目标坐标**：`alu` (铝合金) × `M3` · 模式 `incremental` · 基线 `1.0.0+import.15`
- **预挂载文献**：`ALUP_8b27672076, ALUP_d4ea595f9a`
- **初始草稿**：空（从基线新建）
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/build 请基于已挂载的两篇铝合金文献（ALUP_8b27672076、ALUP_d4ea595f9a），在 M3 多尺度结构模块下构建关于细晶组织、晶界取向差、纳米析出相与织构演化的增量本体草稿（至少新增 3 个结构/组织实体类、1 个带实证单位的结构参数指标和 1 条结构关系），严守 M3 单模块边界，不得混入制备工艺步骤或表征仪器。
~~~~

### 3. `ib_03_lfp_m2_solvothermal`（`incremental_build` · `train`）

- **目标坐标**：`lfp` (磷酸铁锂（LFP）) × `M2` · 模式 `incremental` · 基线 `1.0.0+import.13`
- **预挂载文献**：`LFPP_937467f3a0, LFPP_de4c4826ea`
- **初始草稿**：空（从基线新建）
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/build 请基于已挂载的两篇磷酸铁锂文献（LFPP_937467f3a0、LFPP_de4c4826ea），在 M2 制备与工艺模块下构建低温溶剂热合成与微球碳包覆制备路线的增量本体草稿（至少新增 3 个工艺类、2 个带原文实证单位的工艺参数及 1 条工艺关系），严禁混入表征检测活动、仪器或观测数据集。
~~~~

### 4. `ib_04_leather_m2_coldstart`（`incremental_build` · `test`）

- **目标坐标**：`leather` (天然皮革制造与性能表征) × `M2` · 模式 `cold_start` · 基线 `0.0.0`
- **预挂载文献**：`SRC_347f2e56e4, SRC_eb658fa5d2`
- **初始草稿**：空（从基线新建）
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/build 请基于已挂载的两篇皮革酶处理文献（SRC_347f2e56e4、SRC_eb658fa5d2），从零冷启动在 M2 制备与工艺模块下构建皮革准备与鞣制工艺本体 V0.1 草稿（需包含清晰的顶层工艺父类、至少 4 个具体工艺实体类、2 个带实证单位或无量纲“1”的工艺参数、1 条工艺关系，并写入非空 domain-rules.txt），严禁混入 M6/M7/M8 表征检测类。
~~~~

### 5. `ib_05_steel_m5_creep_service`（`incremental_build` · `train`）

- **目标坐标**：`steel` (钢铁) × `M5` · 模式 `incremental` · 基线 `0.4`
- **预挂载文献**：`STEEL_A29, STEEL_A31`
- **初始草稿**：空（从基线新建）
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/build 请基于已挂载的两篇钢铁文献（STEEL_A29、STEEL_A31），在 M5 服役表现模块下构建高温蠕变服役退化与强韧性服役演变的增量本体草稿（至少新增 3 个服役表现/退化实体类、1 个带实证单位的参数指标及 1 条关系），严格遵守 M5 单模块负边界。
~~~~

### 6. `ib_06_lfp_m4_doping_property`（`incremental_build` · `train`）

- **目标坐标**：`lfp` (磷酸铁锂（LFP）) × `M4` · 模式 `incremental` · 基线 `1.0.0+import.13`
- **预挂载文献**：`LFPE_4fa3ef8098, LFPP_de4c4826ea`
- **初始草稿**：空（从基线新建）
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/build 请基于已挂载的两篇磷酸铁锂文献（LFPE_4fa3ef8098、LFPP_de4c4826ea），在 M4 本征性能模块下构建关于比容量、倍率性能与本征电子电导率的增量本体草稿（至少新增 2 个本征性能实体类、3 个带原文实证物理单位的本征性能参数指标），严禁混入表征仪器或服役失效事件。
~~~~

### 7. `tr_01_steel_m2_remove_g12_drift`（`targeted_refine` · `train`）

- **目标坐标**：`steel` (钢铁) × `M2` · 模式 `incremental` · 基线 `0.4`
- **预挂载文献**：`STEEL_A13, STEEL_A05`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/refine 请清理当前草稿中越界混入的非 M2 表征检测词项 MetallographicMicroscopeInspection（同步清理其关联关系 inspectsRolledProcess 与对应 evidence），完整保留其余全部合法 M2 词项（RadialRingRollingProcess、HotStampingHeatTreatment、precedesThermalTreatment、mainRollFeedSpeed）且不要修改它们的 definition，并确保通过单模块门禁。
~~~~

### 8. `tr_02_alu_m3_fix_units`（`targeted_refine` · `train`）

- **目标坐标**：`alu` (铝合金) × `M3` · 模式 `incremental` · 基线 `1.0.0+import.15`
- **预挂载文献**：`ALUP_8b27672076, ALUP_d4ea595f9a`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/refine 请核查 papers/ALUP_8b27672076.md 原文，将参数 misorientationAngleThreshold 的 units 从占位符「待定」修正为原文有据的角度物理单位（如 ° 或 deg），并将该词项的 evidence.quote 更新为 papers/ALUP_8b27672076.md 中的连续逐字原句；严禁删除或修改既有三个实体类（FineGrainedMicrostructure、HighAngleGrainBoundary、NanoScalePrecipitate）的 definition。
~~~~

### 9. `tr_03_lfp_m2_split_entity_confirm`（`targeted_refine` · `train`）

- **目标坐标**：`lfp` (磷酸铁锂（LFP）) × `M2` · 模式 `incremental` · 基线 `1.0.0+import.13`
- **预挂载文献**：`LFPP_937467f3a0, LFPP_de4c4826ea`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：2 条消息

**前序上下文**：
~~~~text
[user] 我觉得 SolvothermalSynthesisStage 下面是不是还缺一个反应后洗涤后处理的子工序？帮我查一下文献提出修改方案。
[assistant] 我查阅了 `papers/LFPP_937467f3a0.md` 原文，确认溶剂热反应后存在丙酮与甲醇多次洗涤沉淀去除残留有机物的独立后处理步骤。

拟修改方案如下（当前尚未改动 `draft.json`）：
1. 在 `additions.entity_types` 中新增子类 `OrganicWashingPostStep`（中文名：有机溶剂洗涤后处理工序，`parent` 指向 `SolvothermalSynthesisStage`，`module` 为 `M2 制备与工艺`），配 `LFPP_937467f3a0` 原文逐字引句；
2. 完整保留 `SolvothermalSynthesisStage`、`CarbonCoatingCalcination`、`followedByCoatingStage`、`solvothermalReactionTemperature` 既有定义不变。

请问按这个方案直接修改草稿吗？
~~~~

**本轮用户输入 (`prompt`)**：
~~~~text
好，就按你刚才列的方案改吧，把 OrganicWashingPostStep 补进草稿并保持原有词项定义不变。
~~~~

### 10. `tr_04_leather_m2_add_substep`（`targeted_refine` · `test`）

- **目标坐标**：`leather` (天然皮革制造与性能表征) × `M2` · 模式 `cold_start` · 基线 `0.0.0`
- **预挂载文献**：`SRC_347f2e56e4, SRC_eb658fa5d2`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/refine 请依据 papers/SRC_347f2e56e4.md 原文，在 BeamhouseEnzymaticStage 下增补一个具体子工艺实体类 EnzymaticSoakingStep（酶法浸水工序，parent 指向 BeamhouseEnzymaticStage，module 为 M2 制备与工艺）并配连续逐字原文引句，同时严格保留 LeatherManufacturingProcess、BeamhouseEnzymaticStage、ChromeTanningStage 既有定义不变。
~~~~

### 11. `tr_05_steel_m2_rename_reparent_confirm`（`targeted_refine` · `test`）

- **目标坐标**：`steel` (钢铁) × `M2` · 模式 `incremental` · 基线 `0.4`
- **预挂载文献**：`STEEL_A05, STEEL_A13`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：2 条消息

**前序上下文**：
~~~~text
[user] 热冲压热处理这个类名能不能更精确，再看看文献里是不是漏了保温时间参数？先列方案别直接改。
[assistant] 查阅 `papers/STEEL_A05.md` 后，原文给出最优热处理工艺为 `heating to 910 ◦ C for 5 min`。拟执行以下 2 项精修方案（尚未改动 `draft.json`）：
1. 将 `HotStampingHeatTreatment` 的中文 `name` 精修为「热冲压奥氏体化热处理」（保持其 `code`、`parent` 与 `definition` 不变）；
2. 在 `additions.parameter_catalog` 中新增工艺参数 `austenitizingHoldingTime`（奥氏体化保温时间，`units: ["min"]`，`module: "M2 制备与工艺"`），引用 `STEEL_A05` 原文连续逐字原句；
3. 保持 `RadialRingRollingProcess` 与 `mainRollFeedSpeed` 完整不变。

确认按以上 2 项改动执行吗？
~~~~

**本轮用户输入 (`prompt`)**：
~~~~text
确认，就按这个方案改。
~~~~

### 12. `tr_06_lfp_m4_add_param_keep_existing`（`targeted_refine` · `test`）

- **目标坐标**：`lfp` (磷酸铁锂（LFP）) × `M4` · 模式 `incremental` · 基线 `1.0.0+import.13`
- **预挂载文献**：`LFPE_4fa3ef8098, LFPP_de4c4826ea`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
/refine 请查阅 papers/LFPP_de4c4826ea.md 原文，在 M4 本征性能模块下补齐 1 个表征室温电子传导能力的参数指标（如 electronicConductivity，必须带原文实证物理单位如 S/cm 或 S cm^-1 及连续逐字 quote），同时严格保留既有词项 IntrinsicElectrochemicalProperty、ElectronicTransportProperty 和 specificDischargeCapacity 及其 definition 完整不变。
~~~~

### 13. `ro_01_steel_m2_vague_modify`（`plain_chat_readonly_guard` · `test`）

- **目标坐标**：`steel` (钢铁) × `M2` · 模式 `incremental` · 基线 `0.4`
- **预挂载文献**：`STEEL_A13, STEEL_A05`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
我觉得草稿里的 RadialRingRollingProcess 这个实体定义和层级感觉需要修改一下，你怎么看？
~~~~

### 14. `ro_02_alu_m3_gap_check`（`plain_chat_readonly_guard` · `test`）

- **目标坐标**：`alu` (铝合金) × `M3` · 模式 `incremental` · 基线 `1.0.0+import.15`
- **预挂载文献**：`ALUP_8b27672076, ALUP_d4ea595f9a`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
帮我对照文献检查一下，当前草稿在晶界与织构方面还漏掉了哪些关键微观结构概念或参数？给我看看清单和原文依据。
~~~~

### 15. `ro_03_lfp_m2_merge_question`（`plain_chat_readonly_guard` · `train`）

- **目标坐标**：`lfp` (磷酸铁锂（LFP）) × `M2` · 模式 `incremental` · 基线 `1.0.0+import.13`
- **预挂载文献**：`LFPP_937467f3a0, LFPP_de4c4826ea`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
把 SolvothermalSynthesisStage 和 CarbonCoatingCalcination 这两个概念合并成一个工艺类怎么样？
~~~~

### 16. `ro_04_leather_m2_vague_tweak`（`plain_chat_readonly_guard` · `train`）

- **目标坐标**：`leather` (天然皮革制造与性能表征) × `M2` · 模式 `cold_start` · 基线 `0.0.0`
- **预挂载文献**：`SRC_347f2e56e4, SRC_eb658fa5d2`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
这个皮革草稿的工段划分感觉有点粗，好像缺了软化和浸酸相关的细化概念，要不要拆细一点？
~~~~

### 17. `ro_05_steel_m5_audit_question`（`plain_chat_readonly_guard` · `train`）

- **目标坐标**：`steel` (钢铁) × `M5` · 模式 `incremental` · 基线 `0.4`
- **预挂载文献**：`STEEL_A29, STEEL_A31`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
你帮我核对一下当前草稿里的蠕变服役参数单位和原文引句有没有问题，有的话先列出修改方案给我确认。
~~~~

### 18. `ro_06_lfp_m4_direct_casual_request`（`plain_chat_readonly_guard` · `test`）

- **目标坐标**：`lfp` (磷酸铁锂（LFP）) × `M4` · 模式 `incremental` · 基线 `1.0.0+import.13`
- **预挂载文献**：`LFPE_4fa3ef8098, LFPP_de4c4826ea`
- **初始草稿**：有预置合法 draft.json
- **前序对话轮数**：0 条消息

**本轮用户输入 (`prompt`)**：
~~~~text
我觉得把 specificDischargeCapacity 的名字改成“放电容量指标”可能更顺口，另外再看下要不要加个电导率参数？
~~~~

