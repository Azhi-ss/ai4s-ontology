---
status: accepted
supersedes: 0008-deterministic-tbox-search-before-citation-bound-llm-qa.md
---

# 问答与抽取共用 FreeHand 沙箱运行时，原文问答不建向量库并按模式隔离联网

ADR 0008 曾将问答限制在仅读取 `OntologyBundle` 内短引句。现升级为 **论文原文问答** 并与 **平台内建本体** 共用同一套 FreeHand 单 `bash` ReAct 运行时与 OS 沙箱（Seatbelt / Docker）：

1. **论文原文问答（完全断网）**：行业本体层仅数十至百篇文献，暂不建向量库（`bge` 留给项目图谱层）。沙箱完全断网并只读挂载数据仓解析文本（JATS XML 章节 Markdown、PDF 分段文本）与论文库原件，遵循「先查图谱与证据索引定位 `source_id` → `bash` 精读原文章节 → 输出仅对逐字原文引句加引号的回答」，前端引用卡片支持直接查看原文段落与原版 PDF。
2. **平台内建本体（学术源白名单联网＋单实例锁）**：启动时将 vendor Skill 正文置于首条上下文，本机单实例通过全局互斥锁限制同一时间只跑一个抽取任务；沙箱网络仅放行公开学术源白名单（PMC / Europe PMC、Crossref、`doi.org`、arXiv 等），一旦遇到登录墙、人机验证码或付费墙立即停止该入口并记缺口，严禁绕过验证或读取宿主机凭据。
