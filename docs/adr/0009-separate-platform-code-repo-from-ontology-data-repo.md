---
status: accepted
---

# 物理分离跨行业通用平台代码仓与本体资产数据仓

我们将跨行业通用的软件工程代码与各行业专属本体资产彻底分仓管理：

1. **通用平台代码仓（`/Users/dp/Projects/ontology-workbench`，E2E 验收通过后推送 GitHub `Azhi-ss/ontology-workbench`）**：只承载与具体材料领域解耦的四大通用工程模块——① 前端可视化交互层（原生 Atlas 图谱、四环节成熟度视图、缺口与补全建议抽屉、议题草稿阅读页、版本结构化 Diff 界面及单文件离线 HTML 导出）；② TBox 本体治理与单负责人提改、批驳、变基、发版后端；③ 元模型（Meta-Schema）结构定义、`kg-ontology-1` 双向转换器与 `StructuralGate` 校验引擎（外加读取领域规则组装提示词的通用引擎底座）；④ Agent 插件宿主（`Plugin Host`：一期落地外部 Agent 产出的 `TopicDraftBundle`／`导出包` 导入器与静态兜底，预留后续网页端异步调度 ZIP02 四技能 Worker 接口）及独立解耦的问答模块（一期内置确定性多跳走查与可选有据 TBox 问答，二期独立挂载 ABox 实例问答，绝不与 TBox 治理代码混杂）。代码仓仅保留极小合成测试 fixture，不混入具体行业知识或专属规则。
2. **本体资产数据仓（默认 `/Users/dp/Projects/ontology-workbench-data`，经 `ONTOLOGY_DATA_DIR` 挂载的独立纯资产 Git 仓）**：承载钢铁、铝合金、磷酸铁锂及未来新增领域的 `OntologyBundle` 发布快照、标准 `kg-ontology-1` 与原始/离线 HTML 快照、**随领域版本同步演进的专属抽取规则（`domain-rules.txt`／`抽取规则.txt`）**、域级 `StageMappingSpec`、文献证据索引与历史审计记录。每次领域负责人批准并发版时，后端自动在资产数据仓落盘不可变版本目录并执行结构化 `git commit` 与 `git tag <domain>/<version>`，后续可直接关联公司 DP GitLab 远端做纯资产归档。
