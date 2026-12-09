---
status: accepted
---

# 原样 Vendor 三套建本体 Skill、贴合工作台契约并移除自动发布

平台内建本体固定采用 `materials-kg-method → domain-ontology-design → domain-ontology-studio` 三段链（`kg-project-adapter` 不进运行时，仅以其 `reference-project` 作换栈底本）。为保证咏欣验证过的建模方法不被平台改写走样，三套 Skill 原样 vendor 进平台代码仓插件目录，附来源包文件级 SHA-256 与改动记录，只在调度接入处做薄适配，各域专属 `domain-rules.txt` 留在数据仓；同时平台元模型与结构门禁全面改成贴合 `workbench-contract.md`，使平台抽取与本地 Codex 产出同一种草稿包、过同一道门禁。**对原 Skill 的唯一行为改动是去掉 `domain-ontology-design` 第 8 步的自动发布**：结构校验、引文核验与独立大模型建议审核全部照做，但任何步骤均不得自动写入正式 `OntologyRelease`，结果一律落为 `V0.x / draft_for_audit` 待审草稿，交单负责人（咏欣）批驳发版。
