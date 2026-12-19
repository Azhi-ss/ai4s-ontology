---
status: accepted
---

# 采用 Ontology Atlas V1.0 (M1–M8) 正交双域架构与严格单模块会话锁定

为统一全景导航、本体图谱、建本体与知识问答四个页面的顶层知识坐标，平台自 V1.0 起采用 **Ontology Atlas V1.0**：

1. **两域八模块正交坐标**：上排客观本体域 `OnticDomain (C-PSPP)` 包含 `M1 成分与配方`、`M2 制备与工艺`、`M3 多尺度结构`、`M4 本征性能`、`M5 服役表现`；下排认知观测域 `EpistemicDomain` 包含 `M6 工具与手段`、`M7 认知活动`、`M8 观测数据`。同一模块下的图谱仅按材料/领域区分，唯一坐标为 `(材料/领域 × M_i)`。
2. **纯函数分类与声明式覆写分层**：`backend/workbench/meta_schema/atlas_v1.py` 保持完全纯净（不导入 `governance` 层），内置跨行业通用 `M1–M8` 顶层语义分类规则（不含领域专属实体编码或指标词表）；领域专属映射覆写统一放在数据仓可选文件 `domains/<domain_id>/atlas-v1-mapping.json`，由 `workbench/governance/atlas_coverage.py` 按需读取并传入纯函数。
3. **存量三域零侵入兼容**：历史 `steel (0.4)`、`alu (1.0.0+import.15)`、`lfp (1.0.0+import.13)` 原始 `ontology.json` 保持零修改；常规质量/检验记录归入 `M8/M7`，三域 `M5 服役表现` 严格为 `0`（未建）。
4. **新建会话强制单模块锁定与 `G12_MODULE_BOUNDARY`**：新建建本体会话（`POST /api/v1/extraction/sessions`）与新建/首次锁定问答会话（`POST /api/v1/agent/sessions`、`PATCH /api/v1/agent/sessions/{id}`、`POST /api/v1/agent/chat`）均强制要求合法非空的 `M1–M8` 模块编号，缺失或非法一律返回 HTTP `422`；前端移除「通用/不限模块」与「全部/兼容整域」绕过选项，仅对磁盘/数据库既有历史旧会话保持只读兼容。建本体校验新增 `G12_MODULE_BOUNDARY` 负边界门禁，问答侧维持双层纯中文 `CATALOG.md`、跨模块禁联网代答与 ```` ```qa-module-redirect ```` 分流卡片。
5. **全景双视图与标准关系对照**：视图 A（已挂接领域图谱）呈现实时覆盖卡片与深链；视图 B（顶层标准关系对照）提供 `Pure L0`（纯净 8 模块空骨架）、`CHAMEO 主干` 与 `SOSA 轻量化主干` 三档对照，SVG 箭头按标准独立定义（含 `pano-mk-dcat`）并做卡片/文本避让。
