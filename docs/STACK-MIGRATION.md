# 老工作台换栈对照与排期缺口（STACK-MIGRATION）

> 状态：**定稿（基于 `kg-project-adapter` 附带 `reference-project` 全量源码核对）**  
> 对照底本：`/Users/dp/Projects/ontology-workbench-corpus/raw/02/kg-project-adapter安装包/kg-project-adapter/assets/reference-project/`  
> 代码索引出处：同包 `references/code-map.md`、`references/module-index.json`、`references/snapshot.json`、`references/contracts.md`  
> 配套规范：[`./EXTRACTION-SPEC.md`](./EXTRACTION-SPEC.md) ｜ 架构蓝图：[`./ARCHITECTURE.md`](./ARCHITECTURE.md)

---

## 1. 底本说明与 `01` 包到位后的差异核对范围

老工作台采用 **Flask + Jinja2 多页模板 + 原生 JS/CSS + 每库独立 SQLite + 可选 Neo4j / `bge` 向量库** 架构，将「行业本体建模（建本体）」与「批量实例抽取与多路检索（抽事实）」合在同一单机应用内。新平台采用 **React/TypeScript + FastAPI/Pydantic v2 + Git 文件快照 + SQLite（WAL/FTS5）+ FreeHand 系统沙箱** 架构，第一版聚焦共享 **行业本体** 层，将实例抽取剥离至后续 **项目图谱** 层。

### `01` 包到位后只需核对的 4 项差异文件

交叉核对 `03` 包内 `原总包索引/逐文件清单.tsv`（`01_工作台/领域知识工作台.zip` 共 187 项）与 `02` 包 `kg-project-adapter/references/snapshot.json` 证实：扣除离线依赖轮子（`packages/*.whl`）与本地嵌入模型权重（`models/bge-small-zh-v1.5/`）后，**全部 37 个 `steelkg/*.py` 业务模块、14 个 `templates/*.html`、33 个 `static/*` 前端文件、2 个 `prompts/*.md` 及 `skills/domain-ontology-design/SKILL.md` 的 SHA-256 100% 一致**（`steel-method-origin.md` 在 `01` 中的散列与 `02` 独立技能包完全相同）。

因此无需等待 `01` 包即可锁定换栈方案；`01` 包到位后只需核对以下 **4 个（组）外围差异文件**：

| 序号 | 文件路径 | 差异原因 | 对新平台影响 |
|---|---|---|---|
| 1 | `app.py` | `reference-project` 打包时移除了写原开发主记录的本地特殊路径 | 核对是否有额外本地路由参数，不影响核心模块 |
| 2 | `启动程序.py` | 仅在 `01` 存在（1,522 B），桌面端启动入口封装 | 新平台用 `Makefile` / `uvicorn` 启动，无需迁移 |
| 3 | `启动工作台.command` 等脚本 | 仅在 `01` 存在（含 `安装环境.command`、`运行环境.sh`），离线 wheel 安装脚本 | 新平台不沿用旧 wheel 包分发，仅核对环境变量 |
| 4 | `data/ontology_v0.4.json`（含 `provenance`） | `reference-project` 将本机证据绝对路径改为相对路径，词项与 IRI 未改 | 数据仓已从 `03` 正式发布包初始化，零影响 |

---

## 2. 后端模块逐项对照（`app.py` 与 `steelkg/*.py` 共 38 个文件）

状态列仅取 **`已有` / `部分有` / `缺`**；处理方式列仅取 **`复用思路` / `重写` / `不做`**。加 `★` 为第 4 节重点展开模块。

### 2.1 应用入口、工作区与基础存储

| 老工作台模块 | 老工作台做什么 | 新平台对应位置（状态） | 处理方式 | 简要说明 |
|---|---|---|---|---|
| `app.py` | Flask 工厂、页面与全量 REST 路由注册 | `workbench/main.py`、`api/*.py`（已有） | 重写 | 已迁为 FastAPI 分域路由与同源静态托管 |
| `steelkg/__init__.py` | 包文档声明 | `workbench/__init__.py`（已有） | 重写 | Python 包入口 |
| `steelkg/config.py` | 全局服务配置、模型路径与密钥脱敏 | `workbench/config.py`、`qa_engine/llm_config.py`（已有） | 复用思路 | 环境变量＋服务端密钥脱敏保持一致 |
| `steelkg/domains.py` | 每库领域名、模板与 `extraction_rules` 配置 | 数据仓 `domain.json` + `releases/<ver>/domain-rules.txt`（已有） | 重写 | 领域规则随版本入资产 Git 仓而非写 SQLite |
| `steelkg/workspaces.py` ★ | `catalog.sqlite3` 路由＋每库独立 Flask/SQLite 实例 | `governance/store.py` 多域注册表（部分有） | 复用思路 | 行业本体层按 `domains/<id>` 隔离；个人多库留项目图谱期 |
| `steelkg/workspace_migration.py` | 旧单库 `steelkg.sqlite3` 拆库与文件搬迁 | 无（缺） | 不做 | 老系统历史兼容迁移脚本，新平台无旧单库包袱 |
| `steelkg/store.py` | SQLite 连接、事务、稳定哈希 ID 与基础表 | `governance/state_db.py`、`snapshot_store.py`（已有） | 重写 | 改为不可变文件快照为主、SQLite WAL 存治理状态 |

### 2.2 本体导入、增量建模与版本演进

| 老工作台模块 | 老工作台做什么 | 新平台对应位置（状态） | 处理方式 | 简要说明 |
|---|---|---|---|---|
| `steelkg/schema.py` | 加载当前库本体并提供类/关系/属性继承查询 | `meta_schema/models.py`、`qa_engine/graph_explorer.py`（已有） | 复用思路 | Pydantic v2 强类型元模型＋继承闭包走查 |
| `steelkg/ontology_import.py` ★ | `kg-ontology-1` 严格校验、预览对比、`+import.N` 发布与通用提示词生成 | `plugin_host/bundle_importer.py`、`meta_schema/structural_gate.py`（部分有） | 复用思路 | 需按契约补齐正则、长度、2 MB、`datatype/units` 与 `modeling-notes.json` |
| `steelkg/ontology_design.py` ★ | 读 `domain-ontology-design` 逐片跑增量设计、独立模型建议复核、自动发版 | `plugin_host/`（缺） | 复用思路 | 迁至 FreeHand 运行时调度，保留四槽位与模型复核，**去掉自动发布** |
| `steelkg/ontology_evolution.py` ★ | 不可变版本表、候选词项池、证据落盘、人工审批与 Markdown 审计账本 | `governance/release_service.py`、`git_repo.py`、`diff_engine.py`（部分有） | 复用思路 | 已升级为补丁变基＋Git Tag；需补未过逐字门禁自动降候选流转 |
| `steelkg/ontology_management.py` | 在线编辑活动本体词项、保留历史事实不断链 | `governance/release_service.py` 软废弃与提案补丁（已有） | 重写 | 统一收口为 `ChangeProposal` / `OntologyPatch` 批驳发版，禁直接改线上版 |
| `steelkg/ontology_authoring.py` | 自然语言/维值表/访谈辅助生成本体草稿 API（页面入口已移除） | 本地或平台调用 `domain-ontology-studio` 导入（部分有） | 复用思路 | 不恢复旧独立表单页，统一走 `studio` Skill 产出标准草稿包 |
| `steelkg/ontology_qa.py` | 按本体类、父类、子类与允许端点做只读查询 | `qa_engine/graph_explorer.py`、`cli.py query`（已有） | 复用思路 | CLI 与 API 均已支持按锁定版本查询类树与端点路径 |

### 2.3 文档解析、切片、抽取管线与证据校验

| 老工作台模块 | 老工作台做什么 | 新平台对应位置（状态） | 处理方式 | 简要说明 |
|---|---|---|---|---|
| `steelkg/parsing.py` ★ | 解析 PDF/DOCX/XLSX/CSV/JSON/图片，PDF 渲染切图供视觉转录 | 无（缺） | 重写 | 第一版重写轻量解析器：JATS XML 按章节转 Markdown、PDF 提分段文本；不做切图 OCR |
| `steelkg/chunking.py` ★ | 按标题与句界切分 2200 字重叠切片并保留精确字符偏移 | 无（缺） | 复用思路 | 建本体与原文问答复用「章节分段＋字符偏移映射」，支撑引句反查 `location` |
| `steelkg/json_ingestion.py` | LLM 判别上传 JSON 类型（本体/实例/文献块/元数据）并声明式映射 | `plugin_host/bundle_importer.py`（部分有） | 不做 | 本体包按确定性格式识别；任意实例 JSON 路由留给项目图谱期 |
| `steelkg/extraction_context.py` | 跨切片抽取时装配已抽实体目录记忆与提示词快照 | 无（缺） | 不做 | 属「抽事实」跨片实体对齐能力，第一版不做，留项目图谱期 |
| `steelkg/provider.py` | DeepSeek 兼容 HTTP 调用、JSON 语法有界修复、`OUTPUT_TRUNCATED` 识别 | `qa_engine/freehand_runtime/providers.py`、`llm_config.py`（部分有） | 复用思路 | 多供应商调用已有；建本体 JSON 输出解析可复用有界语法校验与截断报错 |
| `steelkg/evidence_alignment.py` ★ | `QUOTE_RULES` 引句规范与保守 TeX 公式/单位字符投影回源定位 | 无（缺） | 复用思路 | 直接吸收进平台「逐字校验门禁」与引句反查 `location` 模块 |
| `steelkg/validation.py` ★ | `locate()` 连续原文校验＋实例实体/关系端点/精确 `Decimal` 数值校验 | `meta_schema/structural_gate.py`（部分有） | 复用思路 | `locate()` 升级为新草稿正式词项逐字校验门禁；实例与数值事实校验留项目图谱期 |
| `steelkg/pipeline.py` ★ | 单线程队列调度解析、视觉转录、本体设计、实例抽取、拆片与同步 | `plugin_host/`（缺） | 重写 | 第一版重写为「本机单实例全局互斥锁＋FreeHand 建本体三段链→产出待审草稿包」 |

### 2.4 图谱检索、问答运行时与会话治理

| 老工作台模块 | 老工作台做什么 | 新平台对应位置（状态） | 处理方式 | 简要说明 |
|---|---|---|---|---|
| `steelkg/integrations.py` | Neo4j 镜像多跳同步、`SentenceTransformer`（`bge`）与本地 Zvec 向量索引 | 无（缺） | 不做 | 第一版明确不建向量库与 Neo4j；`bge` 与大规模图存储留给项目图谱期 |
| `steelkg/retrieval.py` ★ | 关键词＋向量＋Neo4j 种子多跳混合召回并组装有界证据包 | `qa_engine/fts_index.py`、`graph_explorer.py`（部分有） | 重写 | 行业本体层改为「FTS5/图谱与证据索引定位 `source_id` → 沙箱 `bash` 读原文章节全文」 |
| `steelkg/federated.py` | 多知识库有界检索结果融合与来源库隔离标注 | `qa_engine/sandbox.py`、`freehand_adapter.py` 多域 `allowed_scopes`（已有） | 复用思路 | 已在 OS 沙箱层按选定 `domain@version` 掩码隔离并强制分域标注引用 |
| `steelkg/qa_tools.py` ★ | 15 个受控只读 Function Calling 工具（查本体、查文档、读切片、走路径等） | `workbench/cli.py query` + FreeHand 单 `bash` 工具（部分有） | 重写 | 用沙箱受控 `bash` + 只读 CLI 替代固定 JSON 工具表；需补文献目录与原文章节精读子命令 |
| `steelkg/qa_runtime.py` ★ | 多步工具循环、三类依据区分、上下文压缩、取消与异步运行管理 | `qa_engine/freehand_adapter.py`、`freehand_runtime/agent.py`（部分有） | 复用思路 | FreeHand 循环已就绪；需补「只允许原文引句加引号，禁把来源摘要当原话」约束 |
| `steelkg/memory.py` | 会话持久化、用户显式未验证笔记（最多 20 条）与有界历史窗口投影 | `qa_engine/sessions.py`（已有） | 复用思路 | 已支持会话目录、`transcript.json` 与工作区 `notes.md` |
| `steelkg/journal.py` ★ | 追加式不可变 `qa_events` 事件流、90 秒心跳租约防并发冲突与断线恢复 | `qa_engine/sessions.py`、`governance/state_db.py`（部分有） | 复用思路 | 审阅事件已追加落库；需复用「单任务互斥锁/租约」保护本机单实例抽取 |
| `steelkg/tokens.py` | 上下文窗口预算计量、超限压缩触发与单轮耗时/Token 统计 | `qa_engine/freehand_adapter.py`、`offline_bash.py`（已有） | 复用思路 | 已实现 per-turn Token 与费用计量及输出截断保护 |
| `steelkg/chat_files.py` | 会话级临时附件上传解析，仅当轮可读不写主图谱 | 无（缺） | 不做 | 第一版聚焦已登记论文库原文问答与受控建本体，不做聊天临时附件 |
| `steelkg/chat_trash.py` | 已移入回收站会话的显式确认物理清除 | `qa_engine/sessions.py` 会话管理（部分有） | 不做 | 轻量会话删除即可，无需独立二级回收站表 |

### 2.5 实例图谱视图与事实/文献维护

| 老工作台模块 | 老工作台做什么 | 新平台对应位置（状态） | 处理方式 | 简要说明 |
|---|---|---|---|---|
| `steelkg/graph_view.py` | 本地 SQLite 已接受实例事实图谱查询与节点/边详情 | `AtlasCanvas.tsx`、`meta_schema/html_compiler.py`（部分有） | 重写 | 第一版渲染行业本体类关系图（Atlas）；大规模实例事实图留项目图谱期 |
| `steelkg/graph_snapshots.py` | 冻结某时刻实例图谱子图视图与边证据快照 | `governance/snapshot_store.py`、`html_compiler.py`（已有） | 复用思路 | 本体层每次发版自动产出不可变 `bundle.json` 与单文件离线 `atlas.html` |
| `steelkg/graph_exports.py` | 保存前端渲染的图谱 PNG 截图到服务端 | 前端离线 `atlas.html` 导出（部分有） | 不做 | 离线交互式单页 HTML 信息量优于服务端存 PNG |
| `steelkg/fact_management.py` | 实例事实人工改删、前后审计留痕与 Neo4j/向量重同步标记 | 无（缺） | 不做 | 属实例图谱（ABox）数据维护，留项目图谱期 |
| `steelkg/document_management.py` | 删除单篇文档、保留跨文档共享实体并异步清理索引 | 数据仓文献对齐清单（部分有） | 重写 | 行业本体层通过文献对齐清单受控管理 `included` / `excluded_pending_review` |
| `steelkg/studio_workspace.py` | 文献列表、已抽实例知识总览与会话转抽取入口注册 | `api/registry_routes.py`、`governance_routes.py`（部分有） | 重写 | 本体层拆分为领域图谱、文献证据面板、草稿导入与审阅中心 |

---

## 3. 页面模板、静态脚本、提示词与内置技能对照

### 3.1 页面模板与前端静态资源（`templates/*.html` + `static/*`）

老工作台使用 14 个 Jinja2 模板与 33 个原生 JS/CSS 文件；新平台已重写为 React + TypeScript 单页应用（青绿＋古铜学术图册风）：

| 老工作台模板与配套静态资源 | 老工作台页面职责 | 新平台对应组件（状态） | 处理方式 |
|---|---|---|---|
| `base.html`、`_icons.html`、`static/app.{js,css}`、`warm.css`、`page-backgrounds.css` | 顶部导航壳、全局样式与背景图 | `App.tsx`、`DomainShell.tsx`、`src/styles/`（已有） | 重写 |
| `index.html`、`static/extraction-warm.css`、`json-ingestion.js` | 上传资料并触发解析/抽取任务首页 | 首页「总览」（`MaturityView.tsx` 改版）＋建本体入口（部分有） | 重写 |
| `workspaces.html`、`static/workspaces.{js,css}`、`workspace-nav.js` | 多领域知识库卡片列表与新建库弹窗 | `DomainShell.tsx` 动态领域切换＋`MaturityView.tsx` 3×4 总览（已有） | 重写 |
| `ontology.html`、`static/ontology.{js,css}` | 当前库本体目录浏览、JSON 导入预览与发布、补充规则框 | `AtlasCanvas.tsx`、`ReviewReleaseCenter.tsx`（已有） | 重写 |
| `ontology_manager.html`、`static/ontology-manager.{js,css}` | 候选词项审批、在线改词项与版本历史表 | `ReviewReleaseCenter.tsx`、`GapDrawer.tsx`（已有） | 重写 |
| `ontology_design.html`、`static/ontology-design.js` | 查看逐篇 `domain-ontology-design` 运行记录与模型复核意见 | `ReviewReleaseCenter.tsx` 草稿溯源与门禁报告（部分有） | 重写 |
| `ontology_authoring.html`、`static/ontology-authoring.{js,css}` | 已下线的独立本体表单页（后端重定向至本体管理） | 无（缺） | 不做 |
| `graph.html`、`static/graph.{js,css}`、`graph-renderer.js`、`graph-studio.css` | 实例图谱力导向画布、筛选、快照与导图 | `AtlasCanvas.tsx` ECharts 本体关系画布＋离线 HTML 导出（已有） | 重写 |
| `chat.html`、`static/chat.{js,css}`、`chat-answers.css`、`chat-studio.css` | 多轮工具问答、思维链折叠、引用高亮与会话笔记 | `ChatWorkspace.tsx`、`MarkdownAnswer.tsx`（部分有，缺原文段落/PDF 预览卡片） | 重写 |
| `library.html`、`document.html`、`static/studio-pages.{js,css}`、`document-management.css` | 文献台账列表与单篇原文切片/视觉框对照阅读页 | 文献对齐清单视图＋问答原文段落/PDF 引用抽屉（缺） | 重写 |
| `manager.html`、`static/fact-editor.js`、`management-layout.css` | 已抽取实例实体、关系、数值事实与待核队列增删改 | 无（缺，属抽事实层） | 不做 |
| `settings.html` | 模型 API Key、Neo4j、本地嵌入模型路径与高容量预算设置 | `ChatWorkspace.tsx` 模型配置弹窗与 `workbench/config.py`（已有） | 重写 |

### 3.2 提示词与内置技能（`prompts/*` + `skills/*`）

| 老工作台路径 | 老工作台做什么 | 新平台对应位置（状态） | 处理方式 |
|---|---|---|---|
| `prompts/extraction.md` | 按已发布本体抽取实例实体、关系、十进制数值事实与 `schema_candidates` | 无（缺，属抽事实阶段） | 不做（留项目图谱期） |
| `prompts/vision.md` | PDF/图片切片视觉转录与表格保真 JSON 提示词 | 无（缺） | 不做（第一版直接解析 XML 与文本型 PDF） |
| `skills/domain-ontology-design/SKILL.md` 及 `references/steel-method-origin.md` | 逐篇文献本体增量设计八步法与钢铁方法来源说明 | `plugin_host/vendored_skills/`（缺，待原样 vendor） | 复用思路（连同 `materials-kg-method`、`domain-ontology-studio` 一并原样 vendor，仅去掉第 8 步自动发布） |

---

## 4. 十三项重点模块迁移取舍详述

1. **`ontology_design`（逐篇增量建模与建议复核）**
   - 老实现：Python 硬编码单次 JSON 请求循环，逐片喂入 `{CURRENT_ONTOLOGY, REFERENCE_CATALOG, OUTPUT_SCHEMA, SOURCE, DOMAIN}`，跑完确定性校验与独立 `auto_review` 后，在事务内直接向 `ontology_versions` 自动发布 `auto-1.N` 新版本。
   - 新平台：改为在 FreeHand 沙箱首条上下文挂载原样 vendor 的 Skill，平台按 [`EXTRACTION-SPEC.md`](./EXTRACTION-SPEC.md) 第 8.2 节供给四个槽位，保留结构门禁、逐字校验与独立模型建议复核，**彻底移除自动发布**，统一落为 `V0.x / draft_for_audit` 草稿等咏欣批驳。
2. **`ontology_import`（契约校验与预览导入）**
   - 老实现：`normalize()` 强制校验 `kg-ontology-1` 的 `2 MB` 上限、每组 `1500` 项、`code` 正则、必填定义、`datatype` 白名单、`units` 范围与默认项目 URN 生成，但发布时剥离了 `modeling-notes.json` 的逐条引文与模块分组。
   - 新平台：保留超集 `OntologyBundle` 不丢证据的优势，同时把 `normalize()` 与 `build_bundle.py` 的全部硬约束补入 `StructuralGate`，并原生读取 `modeling-notes.json`。
3. **`ontology_evolution`（版本快照、候选池与审计留痕）**
   - 老实现：SQLite 触发器防删改版本表、维护 `ontology_candidates` 待审池并同步导出 `ontology_review_ledger.md`。
   - 新平台：已升级为数据仓不可变 `releases/<version>/` 目录＋Git 自动提交与打 Tag＋`subgraph_upsert` 局部增量与自动变基；需吸收其候选池思想——新草稿未过逐字门禁的正式词项自动降为 `candidate`（「待专家审定」）。
4. **`qa_runtime`（多步取证问答循环）**
   - 老实现：自研 OpenAI Function Calling 循环，区分「项目本体 / 文献证据 / 通用解释」三类依据，超窗口时生成有损压缩检查点。
   - 新平台：已统一为 FreeHand 单 `bash` ReAct 循环与 SSE 流式计量；需补充引用渲染门禁——仅「原文引句」可加引号展示为原话，历史「来源摘要」禁止冒充原句。
5. **`qa_tools`（受控只读检索工具集）**
   - 老实现：封装 15 个 Python 函数工具（`read_ontology`、`search_document`、`read_chunk`、`read_context` 等），在 SQL 层锁死 `allowed_kbs`。
   - 新平台：不维护庞大 JSON Tool Schema，改由 OS 沙箱（Seatbelt/Docker）在内核层锁死只读目录范围，模型通过 `bash` 调用 `python -m workbench.cli query ...` 及标准文本命令读取本体索引与解析后原文章节。
6. **`retrieval`（混合召回策略）**
   - 老实现：SQL `LIKE` 关键词＋`bge-small-zh-v1.5`/Zvec 向量检索＋Neo4j 实例多跳融合召回。
   - 新平台：行业本体层仅数十至百篇精选文献，不引 `bge` 与 Neo4j；采用「先查 FTS5 本体与文献证据索引定位 `source_id`，再进沙箱按章节结构精读原文全文」的两段式确定性检索。
7. **`parsing`（多格式文献解析）**
   - 老实现：把所有 PDF 页按 DPI 渲染切成网格图片走视觉大模型转录，重且慢，面向扫描件与复杂工程表。
   - 新平台：论文库主力为 PMC JATS XML 与原生文本 PDF。第一版重写轻量确定性解析器：JATS XML 按章节树转结构化 Markdown，PDF 用 PyMuPDF 提取物理页分段文本落入数据仓，原版 PDF 原封保留供前端卡片预览。
8. **`chunking`（带精确偏移的章节分片）**
   - 老实现：`split_assets` 在切分重叠文本块时保留每个片段回到原始 `asset` 的精确起止字符区间与章节标题。
   - 新平台：复用「章节标题＋段落序号＋原文字符偏移表」设计，既供长论文喂入 `domain-ontology-design` 的 `SOURCE` 槽位，又供平台用 `quote` 反查补全 `location`。
9. **`pipeline`（后台任务编排与并发控制）**
   - 老实现：`ThreadPoolExecutor(max_workers=1)` 串行跑「解析→视觉→本体设计→实例抽取→图/向量同步」，按文档加互斥校验。
   - 新平台：第一版不跑实例抽取与外部库同步，简化为本机全局单实例抽取互斥锁（同一时间最多 1 个建本体任务，冲突即提示），跑完三段 Skill 链后直接交 `bundle_importer` 生成待审草稿。
10. **`validation`（确定性接受门禁）**
    - 老实现：包含两部分——`locate()` 原文连续子串核验，以及 `Validator.accept()` 对实例三元组与 `Decimal` 数值事实的逐项校验。
    - 新平台：第一版抽取并强化 `locate()` 为新草稿正式词项的 **逐字校验门禁**（NFKC/空白/连字符归一化）；`Decimal` 实例数值校验留给项目图谱期。
11. **`evidence_alignment`（引句保真规范与保守公式投影）**
    - 老实现：定义 `QUOTE_RULES`（要求原样保留 LaTeX 反斜杠、上下标与有效数字），并提供 `_projection` / `locate_formula` 将公式排版差异无歧义映射回原文偏移（多处歧义即拒绝）。
    - 新平台：完整复用 `QUOTE_RULES` 与无歧义公式投影思路，作为逐字校验门禁的第四步保守兼容层。
12. **`workspaces`（多库隔离架构）**
    - 老实现：`WorkspaceDispatcher` 在 WSGI 层按 `kb` 参数分发到各自独立的 `knowledge.sqlite3`。
    - 新平台：行业本体层以数据仓 `domains/<domain_id>/` 目录与 REST `/api/v1/domains/{domain_id}` 路由隔离，问答沙箱用 Seatbelt/Docker 掩码屏蔽未授权域；未来个人「项目图谱」层再借鉴独立 SQLite 工作区模式。
13. **`journal`（追加式事件日志与执行租约）**
    - 老实现：SQLite 触发器保护 `qa_events` 只增不改，并用带心跳超时的 `qa_leases` 防止同一会话并发写或进程崩溃悬挂。
    - 新平台：治理侧 `review_events` 已采用追加式日志；抽取侧借鉴 `Lease` 机制实现本机单实例抽取锁与异常中断自动释放，防止崩溃后死锁。

---

## 5. 新平台待补齐与需排期能力清单

按拍板演进顺序（**规范 → 论文原文问答 → 平台内建本体 → 总览改版 → 项目图谱**），汇总新平台当前标为「缺」或「部分有待补」的全部排期项：

### 阶段一：契约贴合与逐字门禁（紧接本规范落地）

1. **元模型与 `StructuralGate` 贴合契约**（部分有 → 补齐）：补齐 [`EXTRACTION-SPEC.md`](./EXTRACTION-SPEC.md) 第 2.3 节列出的 9 项差异（`code` 正则、1500/2 MB 上限、必填定义与字数上限、缺省项目 URN、`datatype`/`units` 受控校验、`KgOntology1` 可选字段往返、`modeling-notes.json` 原生导入）。
2. **文献对齐清单与逐字校验门禁**（**缺**）：实现域级文献对齐清单加载（过滤排除项）、NFKC/空白/连字符归一化＋保守公式投影逐字匹配器、缺失 `source_id` 与 `location` 反查补全，以及未命中正式词项自动降为 `candidate`（「待专家审定」）。
3. **证据展示区分「原文引句」与「来源摘要」**（**缺**）：前端详情面板与门禁报告按 `quote_kind` 区分渲染，历史三域发布版不重做。

### 阶段二：论文原文问答

4. **正式计入论文解析入数据仓**（**缺**）：编写确定性解析脚本，将论文库中各域 `included` 的 JATS XML 按章节转为带段落号的 Markdown、PDF 提取物理页分段文本写入数据仓，排除待复核文献不入库。
5. **断网沙箱全文挂载与原文检索 CLI**（**缺**）：在问答 Seatbelt/Docker 沙箱只读挂载论文库原件与数据仓解析文本，扩展 `workbench.cli query` 支持由概念/证据索引定位 `source_id` 后检索并精读原文章节，强制回答仅对逐字原文引句使用引号。
6. **问答引用卡片原文段落与 PDF 预览**（**缺**）：前端 `ChatWorkspace.tsx` 右栏证据卡片支持展开对应原文章节段落及内嵌调阅论文库原版 PDF。

### 阶段三：平台内建本体

7. **三套建本体 Skill 原样 Vendor**（**缺**）：将 `materials-kg-method`、`domain-ontology-design`、`domain-ontology-studio` 原样迁入平台代码仓插件目录，附 `02` 包文件级 SHA-256 清单与「去掉第 8 步自动发布」改动记录。
8. **FreeHand 建本体执行器与四槽位组装**（**缺**）：复用 FreeHand 运行时，首条上下文注入 Skill，平台供给 `CURRENT_ONTOLOGY / REFERENCE_CATALOG / SOURCE / OUTPUT_SCHEMA` 四槽位并执行独立大模型建议复核，最终经 `studio` 打包导入为 `V0.x / draft_for_audit` 草稿。
9. **本机单实例抽取锁与学术源白名单联网沙箱**（**缺**）：实现全局单抽取任务互斥锁（冲突返回锁占用提示）；扩展 `sandbox.py` 支持抽取模式按学术源域名白名单放行网络，并落实遇登录/验证码/付费墙即停机制。

### 阶段四：总览改版与缺口二分

10. **首页改名「总览」与缺口两类拆分**（部分有 → 改版）：首页保留 3 域 × 4 工艺环节矩阵并正式改名「总览」；将 `maturity_gaps.py` 与 `GapDrawer.tsx` 中的混合缺口拆分为独立的 **「已入图，缺证据锚点」** 与 **「待专家审定」** 两类且互不混计（跨域连接图谱待咏欣定形式后另行排期）。

### 阶段五：项目图谱（远期排期，第一版不做）

11. **个人/项目级实例图谱与「抽事实」全链路**（**缺，远期**）：独立项目图谱工作区、锁定行业本体发布版后的海量论文批量实例与精确 `Decimal` 数值抽取、跨切片实体对齐记忆、`bge` 向量嵌入与多跳图检索、实例事实人工增删改管理。
