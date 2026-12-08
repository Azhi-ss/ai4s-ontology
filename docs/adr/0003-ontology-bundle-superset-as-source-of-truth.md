---
status: accepted
---

# 以富证据超集 OntologyBundle 为单一事实源并投影 kg-ontology-1

ZIP03 中各域 `工作台发布版/ontology.json`（`kg-ontology-1`）在原工作台导入发布后剥离了 `导出包` 与展示 HTML `#ontology-data` 中的 `module` 模块分组、`why_needed` 建模理由、逐条原文引句 `evidence`、`sources[]` 文献标准台账及补充抽取规则，而实测铝（266 项）、LFP（274 项）及钢铁（352 项加 73 项指标目录）在两处编码完全一一对应。我们决定以融合两者的超集 **`OntologyBundle`** 作为平台唯一权威存储模型（原样保留发布版 `version` 与包内 `sha256`），将标准 `kg-ontology-1` JSON 定义为无损向后兼容的导出投影，确保缺口分析、补丁审阅与本体问答始终具备完整文献证据链。
