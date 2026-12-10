---
name: materials-kg-method
description: 材料领域知识图谱的完整实施方法，涵盖行业文献检索与全文获取、本体与来源登记、长文证据提取、精确指标和图谱向量关联存储。适用于钢铁、磷酸铁锂等场景的设计、开发和迁移指导，提供限于材料提取场景的参考实现。
---

# 材料知识图谱实施方法

按“场景问题—资料证据—本体设计—实例试填—持续提取—关联存储—评估迭代”推进。每个阶段给出目的、输入、产物与待解决项，并完成任务范围内的文件或代码。材料领域不同，通用骨架可以复用，专用工艺、参数和质量条款须重新核定。

## 按任务读取

| 当前任务 | 需要读取 |
|---|---|
| 从零起步或分步实施 | [工作流程](references/workflow.md) |
| 理解设计依据和方案取舍 | [设计依据](references/design-rationale.md) |
| 找论文、规范、手册并筛选 | [文献检索](references/literature-search.md)、[历史资料说明](references/source-guide.md) |
| 获取和核验全文 | [全文获取](references/fulltext-acquisition.md) |
| 确定实体、关系、属性 | [本体设计](references/ontology-design.md) |
| 长文分片、记忆与分轮提取 | [长文方法](references/long-document-extraction.md) |
| 事实回源、指标与增量导入 | [证据与增量](references/evidence-and-incremental.md) |
| 实现Flask及关联存储 | [系统架构](references/system-architecture.md) |
| 准备多路召回与图多跳 | [关联检索](references/hybrid-retrieval.md) |
| 磷酸铁锂迁移和候选图评审 | [迁移指导](references/lfp-transfer.md) |
| 样本评估和验收 | [验证边界](references/validation-boundaries.md) |

按需读取，不将全部参考和本体目录一次加入上下文。资料台账为 `references/source-registry.json`，完整目录为 `references/source-catalog.md`；使用离线查询：

```bash
python scripts/inspect_reference.py summary
python scripts/inspect_reference.py sources --kind paper --limit 8
python scripts/inspect_reference.py source paper:P06
python scripts/inspect_reference.py schema --limit 8
```

本包自行包含所需方法和资源，不要求安装其他方法包。`assets/steel-reference-app/` 是钢铁参考实现，`assets/templates/` 提供工作簿、词项登记和实例表达样本；复制到目标项目后再适配，不在方法包资产目录产生运行数据。

## 实施约束

1. **本体与实例分层。** 类型可作为本体图节点；具体材料、工艺执行、样品和结果是实例。普通图边标签不等于已经声明OWL公理。
2. **来源分层。** 区分EMMO核心、生态领域本体、StahlDigital、GPO、行业资料与项目自定义；原始定义、工作译名和工程解释分别登记。名称相近不直接声明等价。
3. **条件化事实。** 材料身份、角色和状态分开；工艺类别、计划与执行分开；规范、设定、名义、实测和计算结果分开。数值带单位、范围、基准和条件。
4. **候选后校验。** 模型结果先校验类型、方向、端点、证据和数值；不确定内容进入待核，未知类别不绕过白名单。
5. **保留证据。** 原件、图片、切片、定位与原文引句可追溯。记忆与向量是索引和辅助，不代替原文；引文命中不代表科学语义必然正确。
6. **范围与版本。** 知识库、文献版本、批次、运行和模型指纹隔离；同名不直接合并；候选、确认、实现、验证与弃用状态分别记录。
7. **先做小闭环。** 用真实方法段和结果表手工试填，修订本体，再做持续提取；不以节点数量或一次HTML展示作为验收标准。
8. **真实报告状态。** 资料未取得、未读正文、服务未配置、待同步和未验收均明确标注。验证安排与项目计划一致，不把参考实现说成已完成目标领域验收。

资料和依赖版本以所注明的2026-10-26基线为准，实际使用时核验官方现行信息和端点能力。保留授权边界，不转发凭据、运行库或未经许可的论文标准全文；不虚构来源或专家认可。
