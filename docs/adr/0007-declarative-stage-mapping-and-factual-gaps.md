---
status: accepted
---

# 以声明式环节映射（StageMappingSpec）打通成熟度与图谱且仅提取可核事实缺口

三域原始本体仅含域内自定义 `module`（钢铁 22 类、铝与 LFP 11 类）且存在跨环节共享基础类，不直接在实体上硬编码单一环节字段。我们为每个领域引入可版本化的声明式 **`StageMappingSpec`**，按 `module` 与父类子树规则将本体条目映射至四个共享工艺环节（`recipe / process / characterize / quality`）或跨环节共享底座，使点击成熟度单元格即可联动过滤 Atlas 图谱节点。缺口候选（`GapCandidate`）仅从三类可核事实（候选态或缺原文引句条目、缺失本地文件的来源文献、历史审计 `remaining` 待确认项）加领域负责人手工登记生成；成熟度等级仅允许来自显式演示种子（标 `seed_demo`）或负责人附证据确认，严禁按条目计数自动折算成熟度等级。
