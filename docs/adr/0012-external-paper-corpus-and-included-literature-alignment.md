---
status: accepted
---

# 原始论文库独立置于 Git 外且数据仓只收录正式计入文献的解析文本

三域及后续领域的原始研究论文、技术标准与手册原件（PDF、JATS XML、HTML，总计 GB 级且含版权分发边界）既不能放入推送至 GitHub 的通用平台代码仓，也不宜塞入纯文本版本化的本体资产数据仓导致 Git 历史膨胀。我们决定将原始论文统一存放在 Git 外的跨层共享只读目录 **`$ONTOLOGY_CORPUS_DIR`（默认同级 `ai4s-ontology-corpus`）**；本体资产数据仓（`$ONTOLOGY_DATA_DIR`，默认 `ai4s-ontology-data`）只保存各域 **文献对齐清单**（含 `source_id`、编号、DOI、计入状态、原件 `sha256`、论文库相对路径）以及状态为 **「正式计入（`included`）」** 文献的结构化解析文本（JATS XML 章节 Markdown 与 PDF 分段文本）。处于 **「候选排除待复核（`excluded_pending_review`）」** 的文献原件仅留论文库备查，绝不生成数据仓解析文本，防止抽取与问答误引已被领域排除的文献。
