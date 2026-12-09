---
status: superseded by 0015-shared-freehand-runtime-fulltext-qa-and-mode-scoped-network.md
---

# 本体治理中心内置确定性多跳检索，有据 TBox 问答不引入向量切片库

本体治理中心（Ontology Registry）标配零模型依赖的确定性查询底座：基于 SQLite FTS5 的概念/指标/单位/DOI/原文引句全文检索，以及沿允许关系端点约束的多跳结构路径走查（如 `工艺步骤 → 检测活动 → 检测结果`）。当配置了大模型接口时，可在此之上开启轻量 TBox 问答，强制仅依据确定性检索命中的当前发布版子图与 `EvidenceAnchor` 生成附 `code`、版本号及 DOI/标准号引用的回答，超出证据范围直接拒答；核心平台不引入 `bge` 向量嵌入库或文档切片（该能力仅属于下游 `Knowledge Workspace` 上下文）。
