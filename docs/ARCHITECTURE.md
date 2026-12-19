# 行业本体工作台（Ontology Workbench）工程实施蓝图

> 状态：**架构已定稿（ADR 0001–0010 全部锁死），授权直接全栈实现＋Playwright E2E 验收＋推送 GitHub**  
> 领域词汇唯一真源：[`../GLOSSARY.md`](../GLOSSARY.md)  
> 架构决策记录：[`./adr/0001`](./adr/0001-separate-tbox-registry-from-abox-workspaces.md) ～ [`./adr/0016`](./adr/0016-ontology-atlas-v1-modular-architecture.md)  
> 行业本体建构、证据校验与问答规范：[`./EXTRACTION-SPEC.md`](./EXTRACTION-SPEC.md)  
> 老工作台换栈对照与排期缺口：[`./STACK-MIGRATION.md`](./STACK-MIGRATION.md)

---

## 1. 双仓物理边界（ADR 0001, 0009）

系统严格拆分为**通用平台代码仓**与**本体资产数据仓**，通过环境变量 `ONTOLOGY_DATA_DIR`（默认指向同级目录 `/Users/dp/Projects/ontology-workbench-data`）解耦：

1. **通用平台代码仓（本仓 `/Users/dp/Projects/ontology-workbench`）**
   - 跨行业通用的软件工程代码（不写死只支持三域，新增任意第 4 个材料领域只需在数据仓新增域目录即可自动加载）。
   - **禁止**在平台代码仓内混入行业专属抽取规则（`domain-rules.txt`）、大体积领域本体数据或企业敏感文本；单元测试仅使用极小合成 fixture（`tests/fixtures/synthetic_domain/`）。
   - 全套单元测试与 Playwright E2E 测试通过后，将**本代码仓**推送至船长 GitHub 仓库（`Azhi-ss/ontology-workbench`，默认创建为 `--private`，绝不把本体资产数据仓推上公共 GitHub）。

2. **本体资产数据仓（`/Users/dp/Projects/ontology-workbench-data`，独立 Git 仓）**
   - 由平台提供的幂等种子初始化脚本（`python -m workbench.cli bootstrap-data --materials-dir /Users/dp/.orca/bots/ontology-workbench/materials/ --data-dir /Users/dp/Projects/ontology-workbench-data`）从只读材料目录无损合成初始化，**严禁修改 `/Users/dp/.orca/bots/ontology-workbench/materials/` 下的任何原文件**。
   - 数据仓目录结构：
     ```text
     ontology-workbench-data/                 # 独立 Git 仓（main 分支 + <domain>/<version> tags）
     ├── registry.json                        # 已注册领域列表（steel, alu, lfp ...）与当前 HEAD release 指针
     ├── domains/
     │   └── <domain_id>/                     # steel | alu | lfp | <future_domain>
     │       ├── domain.json                  # {id, display_name, owner, head_version}
     │       ├── stage-mapping.json           # StageMappingSpec：域内 module / parent 子树 → 四共享工艺环节映射
     │       ├── atlas-v1-mapping.json        # （可选）声明式 M1–M8 映射覆写（无该文件时退回通用语义规则）
     │       ├── maturity.json                # 四环节 MaturityAssessment（区分 seed_demo / rule_derived / owner_confirmed）
     │       ├── history-audits/              # ZIP03 版本审计 v1..v4、1..18 轮 JSON 与正文到图谱真实样例.json
     │       ├── releases/
     │       │   └── <version>/               # 如 0.4 | 1.0.0+import.15 | 1.0.0+import.13 | 1.1.0
     │       │       ├── bundle.json          # 权威超集 OntologyBundle
     │       │       ├── ontology.json        # 无损导出的标准 kg-ontology-1 投影
     │       │       ├── domain-rules.txt     # 随该版本演进的领域专属抽取规则（钢/铝/LFP 各域独立）
     │       │       ├── atlas.html           # 零外部依赖单文件离线展示快照（Offline Atlas Snapshot）
     │       │       └── manifest.json        # package_sha256, file_sha256, parent_version, released_by, released_at
     │       └── drafts/
     │           └── <draft_id>/              # 导入或提交的 TopicDraftBundle 归档及自动计算的 patch.json + gate-report.json
     └── .workbench/
         └── state.sqlite3                    # 单文件 SQLite（WAL + FTS5，写入数据仓 .gitignore，不污染纯资产 Git 历史；可从文件快照重建索引，同时持久化 proposals / review_events / gap_states）
     ```
   - **Git 留痕**：每次单 Owner 执行「批准并发版（Release）」，后端原子写入 `domains/<domain>/releases/<new_version>/` 并更新 `domain.json` / `registry.json`，随后在数据仓自动执行 `git add`、`git commit`（Author 取 `ActorContext`）及 `git tag <domain>/<new_version>`。
   - **Git 外共享论文库（[`./adr/0012`](./adr/0012-external-paper-corpus-and-included-literature-alignment.md)）**：原始论文与标准原件独立存放于 Git 外只读目录 `/Users/dp/.orca/bots/ontology-workbench/corpus`（保留旧路径 `/Users/dp/Projects/ontology-workbench-corpus` 软链兼容）；数据仓只收录各域文献对齐清单与正式计入文献的解析文本，详见 [`./EXTRACTION-SPEC.md`](./EXTRACTION-SPEC.md) 第 3 节。

---

## 2. 平台代码仓四大通用模块与目录结构（ADR 0002–0010）

```text
ontology-workbench/
├── GLOSSARY.md
├── docs/
│   ├── ARCHITECTURE.md
│   ├── EXTRACTION-SPEC.md                   # 行业本体建构、证据锚点、逐字校验门禁与问答规范
│   ├── STACK-MIGRATION.md                   # 老工作台模块逐项换栈对照与排期缺口
│   └── adr/0001..0016-*.md
├── backend/                                 # Python 3.11+ / FastAPI / Pydantic v2 / SQLite WAL + FTS5
│   ├── pyproject.toml
│   ├── workbench/
│   │   ├── main.py                          # FastAPI 入口（挂载 API + 同源托管前端构建产物，全站由结构化 OntologyBundle 原生渲染）
│   │   ├── config.py                        # ONTOLOGY_DATA_DIR, WORKBENCH_OWNER, LLM API 可选配置
│   │   ├── actor.py                         # ActorContext 依赖注入（免登录单 Owner 真实签名，预留 SSO 替换点）
│   │   ├── meta_schema/                     # 模块 ①：元模型（Meta-Schema）、转换器与结构门禁
│   │   │   ├── models.py                    # OntologyBundle, KgOntology1, OntologyPatch, TopicDraftBundle, StageMappingSpec, LiteratureAlignmentManifest
│   │   │   ├── converter.py                 # ZIP03（发布版 JSON + 导出包/HTML #ontology-data）↔ OntologyBundle ↔ kg-ontology-1 无损转换
│   │   │   ├── evidence_mappers.py          # 四种历史/Skill 证据格式确定性统一映射与派生 evidence-annotations 只读叠加
│   │   │   ├── verbatim_matcher.py          # 四项归一化连续逐字引句匹配与结构化 Markdown 章节/页码反查定位
│   │   │   ├── diff_engine.py               # subgraph_upsert（默认）与 full_snapshot 两种 Diff 计算 + 自动变基（Patch Rebase）
│   │   │   ├── structural_gate.py           # StructuralGate G01–G10 确定性门禁（含 G09 逐字引句核验与 G11 独立复核接口预留）
│   │   │   ├── atlas_v1.py                  # Ontology Atlas V1.0 (M1–M8) 权威纯函数模型与跨行业通用分类器
│   │   │   ├── stage_gaps.py                # StageMappingSpec 继承链四环节映射 + 两类不混计缺口纯函数提取（governance 与 qa_engine 共享单一真相源）
│   │   │   └── html_compiler.py             # Offline Atlas Snapshot 编译器（内嵌 ECharts + bundle 数据，产出零外链单文件 HTML）
│   │   ├── corpus/                          # 文献对齐清单、结构化全文解析器与发布版派生证据标注器
│   │   │   ├── parsers.py                   # JATS XML / HTML / PDF 结构化 Markdown 解析与扫描件识别
│   │   │   ├── manifest_builder.py          # 领域文献对齐清单（literature-manifest.json）与正式计入解析文本生成
│   │   │   └── release_annotator.py         # 发布版无侵入派生逐字核验标注（evidence-annotations/<version>.json）
│   │   ├── governance/                      # 模块 ②：TBox 本体治理、成熟度/缺口与单负责人版本发版后端
│   │   │   ├── snapshot_store.py            # 纯资产数据仓文件快照持久化
│   │   │   ├── state_db.py                  # SQLite WAL 治理状态库（proposals / review_events / gap_states）
│   │   │   ├── store.py                     # 统一治理存储门面
│   │   │   ├── git_repo.py                  # 资产数据仓 Git 初始化、发版自动 commit + tag 与提交历史查询
│   │   │   ├── maturity_gaps.py             # StageMappingSpec 映射计算 + 三源可核事实 GapCandidate 提取 + 状态管理
│   │   │   ├── atlas_coverage.py            # 全景覆盖矩阵加载器（按需读取数据仓可选 atlas-v1-mapping.json，调用纯函数 atlas_v1）
│   │   │   └── release_service.py           # ChangeProposal / TopicDraft 提审 → 批/驳 → 变基 → Release 发版事务
│   │   ├── plugin_host/                     # 模块 ③：Agent 抽取/出图插件宿主（Plugin Host）
│   │   │   ├── contract.py                  # TopicSpec 请求契约、TopicDraftBundle 结果契约与 PluginExecutor 抽象协议
│   │   │   ├── bundle_importer.py           # 一期主力：导入外部 Agent 产出的导出包目录/ZIP/JSON，自动对齐基线生成草稿与校验报告
│   │   │   ├── static_fallback.py           # 一期兜底：缺 ZIP02 时显式标识挂载现成 LFP 议题示例（含正文到图谱真实样例证据）
│   │   │   └── prompt_assembler.py          # 通用提示词组装底座（读取数据仓当前域 domain-rules.txt + 基线 Schema，预留二期异步 Worker）
│   │   ├── qa_engine/                       # 模块 ④：独立解耦的检索与可追溯问答模块（严禁与 governance 混耦合）
│   │   │   ├── fts_index.py                 # SQLite FTS5 trigram 索引管理
│   │   │   ├── graph_explorer.py            # FTS5 全文检索 + 继承感知多跳允许关系路径走查
│   │   │   ├── llm_config.py                # OpenAI 兼容模型配置加载与脱敏（严禁密钥泄露）
│   │   │   ├── sandbox.py                   # 系统级 OS 沙箱（macOS Seatbelt / Linux Docker，私有 $TMPDIR + 受控本地回环桥 + 禁写禁读凭据）
│   │   │   ├── sessions.py                  # 会话工作目录持久化（transcript.json / citations.json / 联网补充开关状态）
│   │   │   ├── freehand_runtime/            # Vendored microsoft/FreeHand@7d37015 原生运行时（单 bash 工具循环与只读 prompt.md）
│   │   │   ├── catalog_builder.py           # 锁定领域只读馆藏文献索引与业务术语导航 CATALOG.md 构建器
│   │   │   ├── web_search_bridge.py         # 受控本地 HTTP 回环检索桥（开放学术源 + 通用技术网页 + IP 绑定防 SSRF）与 qa_search.py
│   │   │   ├── citation_verifier.py         # 每轮 citations.json 毫秒级确定性核验（馆藏逐字引句/诚实页码摘要 + 外部真实链接防幻觉）
│   │   │   ├── graph_tool.py                # 共享本体图谱工具（供建本体 Builder Agent 与底层 TBox 查询复用）
│   │   │   ├── freehand_adapter.py          # 纯领域知识 QA FreeHand 单 bash 会话适配层、沙箱与受控检索桥生命周期、SSE 流式事件桥接
│   │   │   ├── offline_bash.py              # SSE 帧编码、多图谱引用抽取与离线沙箱 bash 确定性回退辅助
│   │   │   └── tbox_qa.py                   # 单轮有据 TBox 问答接口
│   │   ├── api/                             # FastAPI 路由层（/api/v1/...）
│   │   └── cli.py                           # CLI：bootstrap-data / import-draft / export-html / verify-gate / query
│   └── tests/                               # pytest 单元与契约测试（覆盖转换零丢失、门禁正反例、局部导入不误删、自动变基与冲突阻断、Git 打标）
├── frontend/                                # React 18/19 + Vite + TypeScript + ECharts 5.6
│   ├── package.json
│   └── src/
│       ├── pages/ / components/
│       │   ├── DomainShell.tsx              # 顶部领域切换（钢/铝/LFP/动态域）、当前发布版 version 条、离线 HTML 导出按钮
│       │   ├── AtlasCanvas.tsx              # 原生数据驱动 Atlas 主界面（分类继承树、模块/四环节双维筛选、ECharts 关系图、详情与原文引句面板、软废弃折叠开关、节点一键提改）
│       │   ├── MaturityView.tsx             # 成熟度抽屉 + 3×4 全域成熟度矩阵视图（显示等级/待评估、seed_demo 标识、alu×quality 空态演示；点格子联动过滤 Atlas 节点）
│       │   ├── GapDrawer.tsx                # 缺口候选与补全建议抽屉（区分候选缺证/来源未随包/historical_unconfirmed/owner_confirmed；定位图谱节点并一键转提改）
│       │   ├── TopicDraftStudio.tsx         # 议题结果阅读与草稿导入页（LFP V0.1 示例路径走查 + 上传/导入外部 Skill 草稿包并选 subgraph_upsert / full_snapshot）
│       │   ├── ReviewReleaseCenter.tsx      # 审阅与版本演进中心（待审草稿/提案、结构门禁报告、图谱与字段级红绿 Diff、单 Owner 批/驳、自动变基、确认版本号发版、Git Tag 版本时间线）
│       │   └── ChatWorkspace.tsx            # 一级独立三栏「智能问答」工作区（纯领域知识问答、领域范围首问锁定 + 联网补充开关、内联 [1][2] 角标与右侧馆藏文献/外部检索引用栏联动分段原文阅读抽屉）
├── e2e/                                     # Playwright 端到端全链路验收测试
│   ├── playwright.config.ts
│   └── workbench.spec.ts
└── Makefile / scripts/                      # 一键安装、初始化数据仓、启动前后端、跑全量测试与 E2E
```

---

## 3. 核心数据契约与不变量（必须 100% 满足）

### 3.1 `OntologyBundle` 合成与零丢失校验（ADR 0003）
`bootstrap-data` 从 `materials/yongxin-03/` 合成三域初始发布版时必须通过以下不变量断言：
- **钢铁**：`version = "0.4"`（保留发布版 `sha256`），合并 `钢铁工艺本体/工作台发布版/ontology.json`（112 实体 / 130 关系 / 110 属性 / 73 指标 = 425 条）与 `钢铁本体结构关系图.html` `#ontology-data`（352 条的 `module`、`why_needed`、`emmo_refs`）。
- **铝合金**：`version = "1.0.0+import.15"`，合并 `工作台发布版/ontology.json`（156 / 40 / 34 / 36 = 266 条）与 `导出包/` + `本体展示.html` `#ontology-data`（266 条零偏差对齐的 `module`、`why_needed`、`evidence`、57 条 `sources[]` 以及 `工作台发布版/抽取规则.txt` / `导出包/domain-rules.txt`）。
- **磷酸铁锂（LFP）**：`version = "1.0.0+import.13"`，合并 `工作台发布版/ontology.json`（159 / 40 / 34 / 41 = 274 条）与 `导出包/` + `本体展示.html` `#ontology-data`（274 条零偏差对齐的 `module`、`why_needed`、`evidence`、62 条 `sources[]` 及 `domain-rules.txt`）。
- **反向投影不变量**：从初始 `OntologyBundle` 导出的 `kg-ontology-1` 在语义核心（全部 `code`、`name`、`parent`、`source`、`target`、`owners`、`datatype`、`units`、`version`、`sha256`）上与原 `工作台发布版/ontology.json` 100% 一致；平台全站 100% 基于结构化 `OntologyBundle` 原生渲染，不在数据仓保存旧静态 HTML 副本，也不对外暴露 `/original-html` 旧文档托管接口；`materials/` 原件保持只读零改动。

### 3.2 `StructuralGate` 六条确定性门禁（ADR 0004, 0006, 0010；贴合契约与逐字校验门禁扩展见 [`./EXTRACTION-SPEC.md`](./EXTRACTION-SPEC.md) 第 5、7 节）
任何 `OntologyPatch` 在预检、变基及发版前必须执行以下检验并生成结构化报告（含 `errors[]` 阻断发版、`warnings[]` 提示确认）：
1. **全局编码唯一性**：实体、关系、属性、指标的 `code` 全局唯一；任何在历史发布版出现过的正式 `code` 与 `iri` 不得被篡改语义类型或被已删除项重用。
2. **引用闭合性**：`entity.parent`、`relation.source[]`、`relation.target[]`、`property.owners[]`、`replaced_by` 引用的所有 `code` 必须存在于合并后本体中。
3. **继承有向无环（DAG）**：所有 `entity_types` 的 `parent` 链不得存在自环或任意长度环路。
4. **关系端点与属性所有者约束**：禁止空端点或全类型通配（对齐咏欣第 4 轮审计原则，超出阈值给 warning/error）；属性 `datatype` 与指标 `units` 非空合法。
5. **证据完整性区分**：`adoption_status` 属于正式领域项时若缺少 `evidence` 且 `source_note` 为空，标记阻断错误（或明确降级为 `candidate` 警告）；候选词项允许保留为 warning。
6. **软废弃隔离**：已发布正式条目不允许物理删除（必须设为 `lifecycle_status = "deprecated"`）；任何活跃（非 `deprecated`）实体的 `parent`、活跃关系的 `source/target`、活跃属性的 `owners` 不得指向 `deprecated` 编码。

### 3.3 议题草稿与版本并表规则（ADR 0004, 0006）
- 预置一条可直接点验的 LFP 示例议题草稿（读取 `磷酸铁锂工艺本体/正文到图谱真实样例.json` 真实 DOI 引句与三元组 + LFP 展示数据，标注 `draft_label: "V0.1"`, `status: "draft_for_audit"`, `generation_mode: "existing_asset"`, 界面显式展示「现成资产展示／非本轮自动抽取」且与发布版 `1.0.0+import.13` 分区显示）。
- 同时支持在 UI 或 CLI 导入真实外部草稿包（`subgraph_upsert` 默认不误删未提及条目；`full_snapshot` 全量对账），由单 Owner 执行**驳回**（保留历史意见）或**批准并发版**（如发版生成新版本并在数据仓自动打 Git Tag，主界面随即能切换到新版本或回看旧版本，并一键导出新版本单文件离线 `atlas.html`）。

---

## 4. 前端视觉与 Playwright E2E 验收及 GitHub 交付门禁

1. **前端视觉品位**：全站采用克制雅致的**青绿＋古铜学术图册风**（宣纸底 `#f4f1ea`、暖白面板 `#fffcf6`、深墨文字 `#263b3a`、青松绿强调 `#296b68`、古铜点缀 `#b57750`、`1px solid #dddcd2` 细线框、宋体衬线标题与 Georgia 统计数字），严禁卡通硬阴影或杂乱装饰。
2. **Playwright E2E 全链路测试（`e2e/workbench.spec.ts`）必须真实起前后端服务跑通**：
   - **E2E-01 三域加载与学术图册风、旧静态 HTML 移除验证**：切换钢（`0.4`）、铝（`1.0.0+import.15`）、LFP（`1.0.0+import.13`），验证原生 Atlas 分类树、ECharts 图谱渲染、节点点击查看原文引句 `evidence` 与 `domain-rules.txt`；验证学术图册风计算样式生效、界面无 `link-original-html` 且 `/api/v1/domains/{domain}/original-html` 返回 404、`materials/` 原件 SHA-256 100% 不变。
   - **E2E-02 成熟度视图与空态联动**：打开当前域四环节抽屉与 3×4 全域成熟度视图，验证 `seed_demo` 占位标识及 `铝合金 × 质量控制` 的 `0` 级空态演示声明；点击 `LFP × 表征与检测` 联动过滤 Atlas 画布节点。
   - **E2E-03 缺口候选与节点提改**：打开缺口抽屉，核对三类事实缺口（含 `historical_unconfirmed` 标识），从缺口或具体图谱节点发起一条 `ChangeProposal`。
   - **E2E-04 LFP V0.1 议题结果与一级「智能问答」FreeHand + Seatbelt 沙箱联动**：打开 LFP 示例议题页，验证 `V0.1 / draft_for_audit` 与发布版 `1.0.0+import.13` 分离显示及降级声明；从图谱节点点击「就该节点提问」进入一级三栏「智能问答」页，验证「沙箱已启用 (seatbelt)」、工具调用轨迹（离线回退走沙箱 `bash` 命令行与 `exit 0`，在线支持显式 `ontology_graph` 图谱工具 + 沙箱 `bash`）、计量条、右栏概念证据卡片「在图谱中定位」回跳 `本体图谱`，以及多会话新建/切换与严格有据拒答。
   - **E2E-05 草稿包导入、`StructuralGate` 拦截与单 Owner 批驳发版 + Git Tag + 离线 HTML 导出**：
     - 导入一份故意带环路或断链的坏补丁，验证 `StructuralGate` 准确报错并阻断发版；
     - 导入一份合法的 `subgraph_upsert` 增量草稿包（例如在测试数据仓副本中为 LFP 拆分颗粒层级或补充候选转正式条目），验证未提及的其余 150+ 实体未被误删、红绿 Diff 正确展示；
     - 执行一次「驳回」（验证状态与意见留痕），再对另一条合法草稿执行「批准并发版」（例如发版为 `1.0.0+import.14`），验证数据仓自动生成新 release 目录与 Git Tag `lfp/1.0.0+import.14`、主界面版本切换生效、且导出的单文件离线 `atlas.html` 在无外网请求下可独立打开渲染新节点。
3. **GitHub 上传门禁**：
   - 仅当 `pytest` 与 `npx playwright test` 全部 100% 绿灯，且 `git status` 确认代码仓干净、未混入 `ontology-workbench-data` 或大体积敏感资产后，使用 `gh repo create Azhi-ss/ontology-workbench --private --source=/Users/dp/Projects/ontology-workbench --remote=origin --push`（若远端已建则 `git push -u origin main`）推送到船长 GitHub 仓库。
