---
status: superseded by 0011-industry-ontology-and-project-graph-layers.md
---

# 拆分本体治理中心（TBox）与下游知识工作区（ABox）

原工作台（ZIP01 `领域知识工作台`）将行业本体定义（TBox）与文档切片、实例事实三元组抽取、向量库及实例问答（ABox）耦合在同一单库应用中。我们决定将平台核心限界在**本体治理中心（Ontology Registry）**——专职承载跨项目复用的行业本体包、文献标准证据、成熟度评估、草稿审阅与版本发布（含基于本体与建模证据的 TBox 问答）；实例抽取与实例问答剥离为引用某一固定 `OntologyRelease` 的下游独立上下文 **知识工作区（Knowledge Workspace）**，待 ZIP01 源码到位后按需挂载，防止项目级实例噪声污染受控行业本体底座。
