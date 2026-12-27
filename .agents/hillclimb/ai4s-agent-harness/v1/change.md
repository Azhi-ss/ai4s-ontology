[axis=context_memory] [layer=plugin_hook] 零侵入 Before-Turn 历史工具输出动态折叠钩子与 0-Token 工作区大纲预索引

## 1. 旧版问题
在 `baseline` 的 `train` 集实测轨迹中观察到三类突出的上下文膨胀与盲目摸底开销：
1. 建本体长尾回合（`obr_04` 输入 Token 达 `66,771–80,262`、耗时 `47–49s`；`obr_01` 达 `32,827–40,280`；`obr_02` 达 `35,850`）首轮与次轮反复执行 `cat TARGET.md`、`ont summary`、`papers`、`draft show` 与 `SKILL.md`（单次工具输出 3.7–7.3 KB），且 `obr_04` 因不确定受控 `datatype` 额外消耗 2 轮 `grep` 源码与文档；
2. 多轮对话核对（`mpr_01`）直接将约 20 KB 的历史巡检记录原样注入提示词，仅核对一条参数即消耗 `30,150–30,574` 输入 Token；
3. 问答与自愈回合（`mpr_03` 达 `36,389–37,121` 输入 Token、`26–31s`；`csq_01` 需首轮额外查目录）因 `tool_output_max_chars=40000` 且缺乏 `Before-Turn` 旧工具结果折叠机制，导致多轮调用期间上下文呈二次增长。

## 2. 改动模块
仅在平台自有适配层新增并挂载轻量 `plugin_hook` 与 `0-Token` 预索引模块，严格保持 `backend/workbench/qa_engine/freehand_runtime/` 与 `backend/workbench/plugin_host/skills/` 零改动（`0 diff`）：
- 新增 `backend/workbench/qa_engine/context_compactor.py`（`ContextCompactingProviderProxy`、`compact_prior_conversation_block`、`fold_tool_output_text`、`build_builder_workspace_preindex`、`build_qa_workspace_preindex`）；
- `backend/workbench/extraction/job_prompts_and_stub.py`：收紧 `tool_output_max_chars` 至 `14000` 并通过 `agent.provider` 公共缝挂载 `ContextCompactingProviderProxy`；
- `backend/workbench/extraction/builder_commands.py` 与 `session_extraction_turn.py`：在首轮 `<workspace_context>` 注入 `0-Token` 建本体工作区大纲预索引（基线词项码、已挂载文献清单、现有草稿词项、受控 datatype 速查与 `[READONLY_TURN]` 只读横幅）；
- `backend/workbench/qa_engine/freehand_adapter.py` 与 `qa_contract_guard.py`：收紧 `tool_output_max_chars` 至 `14000`，挂载 `ContextCompactingProviderProxy` 并在首轮注入 `0-Token` 馆藏与模块状态速览。

## 3. 新版设计
1. **Before-Turn 动态折叠钩子**：在 `agent.provider.send` 执行前自动保留最近 2 条工具结果完整不损，将更早且超过 900 字符的陈旧工具输出折叠为紧凑 2 行结构化墓碑（保留头尾预览与所有 `ERROR`/`WARN`/`G01–G12` 诊断信号），同时将冗长 `<prior_conversation>` 折叠为保留最近 2 轮完整对话的紧凑上下文，从机制上阻断多轮 `O(T^2)` Token 爆炸；
2. **0-Token 工作区预索引**：将主机已持有的 `baseline/ontology.json` 词项清单、`papers/*.md` 篇目、`draft.json` 现状、只读锁状态与 QA `CATALOG.md` 概览在 0 额外模型轮次内前置注入，直接服务 `role_spec.json` 定义的全部三大通用场景（建本体与精修、多轮提案与门禁自愈、跨模块科学问答），零单题特判。

## 4. 同口径效果
**实测结论：未达严格 Pareto 晋升线，已按协议回滚至 `baseline`（`reverted_to_baseline`），保留本目录为不可变失败审计记录。**

| 口径 | `baseline` | `v1` | 差值 | 备注 |
|---|---:|---:|---:|---|
| **严格全运行分母（24 = train 18 + test 6，异常计 0）** | ALL **18/24 (75.0%)** · train 14/18 (77.8%) · test 4/6 (66.7%) | ALL **15/24 (62.5%)** · train 11/18 (61.1%) · test 4/6 (66.7%) | ALL **-12.5pp** · train -16.7pp · test 0.0pp | `errors.jsonl=0`（0 bytes）；因 `baseline` 遗留 GLM-5.4 `reasoning_effort=medium` 上游 HTTP 400 撞击 6/24（baseline 为 4/24）致通过率下降 |
| **按题聚合口径（12 题 = train 9 + test 3）** | ALL 75.0% · train 77.8% · test 66.7% | ALL 62.5% · train 61.1% · test 66.7% | ALL -12.5pp | 同模型 `glm-5.4` + 跨家族裁判 `qwen4-max` |
| **效率指标（全量 24 次均值）** | 输入 31,863 / 输出 1,330 / 耗时 20.99s | 输入 **23,498** / 输出 **1,077** / 耗时 **16.30s** | 输入 -26.3% / 耗时 -22.3% | 非 400 样本验证了上下文折叠降本收益，但按 Pareto 规则不晋升 |
