# 行业本体建构、证据校验与问答规范（EXTRACTION-SPEC）

> 状态：**定稿（依据 2026-12-09 21 条架构拍板）**  
> 适用对象：**平台内自动建本体执行器**与**本地 Codex / 人工产出草稿包**（走同一套契约、过同一道门禁）  
> 术语真源：[`../GLOSSARY.md`](../GLOSSARY.md) ｜ 换栈对照：[`./STACK-MIGRATION.md`](./STACK-MIGRATION.md)

---

## 1. 两层边界与「建本体 / 抽事实」分工

### 1.1 行业本体与项目图谱

平台按资产规模、共享属性与治理粒度划分为上下两层。`TBox` 与 `ABox` 仅用于描述两层的相对关系，不再写死等同于特定子系统名称：

| 维度 | 行业本体（上层） | 项目图谱（下层） |
|---|---|---|
| 定位 | 共享受控概念与约束底座 | 个人或单项目实例知识库 |
| 典型规模 | 单域约 100 实体 | 上万至数十万实例节点 |
| 文献输入 | 几十篇精选论文与行业标准 | 海量论文、实验记录与报告 |
| 治理要求 | 逐条原文取证、单负责人审定发版 | 绑定固定本体版本批量抽取 |
| 共享范围 | 跨项目复用、全员可审计 | 项目内自用，不必跨项目共享 |
| 相对角色 | 相对项目图谱充当 TBox | 相对行业本体充当 ABox |

平台演进顺序固定为：**规范 → 论文原文问答 → 平台内建本体 → 总览改版 → 项目图谱**。首页暂保留 3 域 × 4 工艺环节矩阵并改名 **「总览」**；跨域连接图谱待领域负责人（咏欣）确定形式后再排期。

### 1.2 「建本体」与「抽事实」的区别

平台第一版**只做建本体**，不做抽事实。两者边界严格分开：

| 对比项 | 建本体（第一版范围） | 抽事实（项目图谱期范围） |
|---|---|---|
| 核心问题 | 行业用哪些类型、关系与单位表达知识 | 某篇文献或某次实验具体发生了什么 |
| 输入材料 | 代表性论文、标准、手册、维值表、访谈 | 锁定本体版本后的大批量业务文档 |
| 产出对象 | 实体类、关系类、数据属性、指标目录、规则 | 具体样品、批次、工序执行、实测数值三元组 |
| 数值处理 | 声明指标名称、操作定义与允许单位目录 | 提取精确十进制值、上下限、比较符与角色 |
| 契约出处 | `domain-ontology-design` / `domain-ontology-studio` | `domain-ontology-studio/scripts/build_bundle.py` `prompt()` |

> 出处：`/Users/dp/Projects/ontology-workbench-corpus/raw/02/domain-ontology-design安装包/domain-ontology-design/SKILL.md`（目标与 `## 设计步骤` 第 2–6 步）；`/Users/dp/Projects/ontology-workbench-corpus/raw/02/domain-ontology-studio安装包/domain-ontology-studio/references/modeling-method.md`（`## 自然语言`、`## 设计与来源`）。单次出现的样品专名、炉批号或某次实验具体测量值属于实例事实，建本体阶段严禁将其建为同名实体类。

---

## 2. 本体包格式规范

所有提交到平台的本体草稿包以咏欣定义的 `workbench-contract.md` 及配套校验脚本 `build_bundle.py` 为准。平台内建本体与本地 Codex 建模产出同一种草稿包，过同一道结构门禁。

> 出处：  
> - `/Users/dp/Projects/ontology-workbench-corpus/raw/02/domain-ontology-studio安装包/domain-ontology-studio/references/workbench-contract.md`（`## design.json`、`## modeling-notes.json`）  
> - `/Users/dp/Projects/ontology-workbench-corpus/raw/02/domain-ontology-studio安装包/domain-ontology-studio/scripts/build_bundle.py`（`validate()` 第 26–91 行、`notes_for()` 第 94–125 行）

### 2.1 `design.json` / `ontology.json`（`kg-ontology-1`）字段与限制

#### 顶层结构与包级限制

| 字段 / 限制项 | 类型 | 必填 | 约束规则 |
|---|---|---|---|
| `format` | `string` | 是 | 固定为 `"kg-ontology-1"` |
| `domain` | `string` | 是 | 去首尾空白后非空，最多 `100` 字 |
| `version` | `string` | 是 | 去首尾空白后非空，最多 `100` 字 |
| `entity_types` | `array` | 是 | `1..1500` 项（至少 `1` 个实体类型） |
| `relation_types` | `array` | 是 | `0..1500` 项 |
| `properties` | `array` | 是 | `0..1500` 项 |
| `parameter_catalog` | `array` | 是 | `0..1500` 项 |
| `extraction_rules` | `string` | 否 | 领域补充抽取规则，最多 `8000` 字；导出为 `domain-rules.txt` |
| 整包字节上限 | UTF-8 JSON | 是 | 紧凑序列化（无多余空白）不超过 `2,000,000` 字节（`2 MB`） |

`extraction_rules` 仅补充领域业务拆分准则，不得取消原文证据、范围或类型闭合约束，也不得改写系统输出协议。各领域的 `domain-rules.txt` 存放在数据仓，不放入平台代码仓。

#### 四组目录公共字段

| 字段 | 类型 | 必填 | 约束规则 |
|---|---|---|---|
| `code` | `string` | 是 | 四组全局唯一，`2..80` 位，正则 `^[A-Za-z][A-Za-z0-9_]{1,79}$` |
| `name` | `string` | 是 | 去首尾空白后非空，最多 `100` 字 |
| `definition` | `string` | 是 | 去首尾空白后非空，最多 `2000` 字；区分原文、工作定义与上游定义 |
| `iri` | `string` | 否 | 全局唯一，最多 `1000` 字，正则 `^[A-Za-z][A-Za-z0-9+.-]*:[^\s]+$` |
| `source_note` | `string` | 否 | 字符串，最多 `2000` 字 |
| `upstream_refs` | `string[]` | 否 | 字符串数组，紧凑 JSON 长度不超过 `20000` 字 |
| `adoption_status` | `string` | 否 | 来源侧采用状态说明，不代替平台实际审核与发布记录 |
| `module` | `string` | 否 | 域内业务模块名；缺省时展示层回退为 `domain` |

缺省 `iri` 时，统一按契约确定性算法生成项目命名空间 URN，不声明与外部上游本体等价：

```text
urn:kg:import:<sha256(UTF8(domain))前16位十六进制>:<code>
```

#### 四组目录专属必填字段

| 所属数组 | 字段 | 类型 | 约束规则 |
|---|---|---|---|
| `entity_types` | `parent` | `string \| null` | 非空时必须引用本包 `entity_types` 中的 `code`；继承链禁止有环 |
| `relation_types` | `source` | `string[]` | 非空数组，每项必须引用本包 `entity_types` 中的 `code` |
| `relation_types` | `target` | `string[]` | 非空数组，每项必须引用本包 `entity_types` 中的 `code` |
| `properties` | `owners` | `string[]` | 非空数组，每项必须引用本包 `entity_types` 中的 `code` |
| `properties` | `datatype` | `string` | 非空，最多 `500` 字，取值受控（见下表） |
| `parameter_catalog` | `units` | `string[]` | `1..20` 个非空字符串，每项最多 `50` 字；无量纲统一填 `"1"` |

#### `properties.datatype` 受控取值清单

| 类别 | 允许值 / 格式 | 说明 |
|---|---|---|
| 基础 XSD / RDF 类型 | `xsd:string`、`xsd:boolean`、`xsd:integer`、`xsd:decimal`、`xsd:dateTime`、`xsd:date`、`xsd:anyURI`、`xsd:gYear`、`rdf:langString` | 共 9 种标准字面量类型 |
| 受控编码 | `controlled-code` | 指向受控编码表的值 |
| 枚举值集合 | `enum:A\|B`（正则 `^enum:[^\|,]+([\|,][^\|,]+)+$`） | 至少含 2 个枚举项；单个默认值不得写成枚举 |

### 2.2 `modeling-notes.json` 结构

`modeling-notes.json` 由建模 Agent（Codex 或平台 FreeHand 执行器）整理，保存建模范围、文献台账、逐词项证据与未决问题：

| 顶层字段 | 类型 | 必填 | 内容与闭合规则 |
|---|---|---|---|
| `scope` | `string` | 是 | 本次建模覆盖范围与未覆盖边界 |
| `competency_questions` | `string[]` | 是 | 希望本体支撑回答的领域能力问题列表 |
| `sources` | `object[]` | 是 | 来源文献数组；每项 `id` 非空且在数组内唯一，含 `name`、`kind`、`reading_status` |
| `dimension_mapping` | `object[]` | 否 | 维值表映射记录（`source_id`、`location`、`dimension`、`values`、`representation`、`target_code`、`reason`）；非空 `source_id` 与 `target_code` 必须闭合 |
| `terms` | `dict[code, object]` | 是 | 键必须是本包实际存在的 `code`；值含 `reason`、`status`、`source_kind`、`evidence[]` |
| `open_questions` | `string[]` | 否 | 尚未解决的语义冲突或边界问题 |
| `assumptions` | `string[]` | 否 | 显式工程假设，严禁冒充文献事实 |

`terms[code].evidence[]` 中每条记录在契约侧至少包含有效 `source_id`（存在于 `sources`）、`location` 与非空连续原话 `quote`；进入平台后统一对齐到第 4 节的证据锚点结构。

### 2.3 平台现有元模型与契约的差异清单

对照平台现有代码（`backend/workbench/meta_schema/models.py`、`structural_gate.py`、`converter.py` 与 `backend/workbench/plugin_host/bundle_importer.py`）和 `workbench-contract.md` / `build_bundle.py`，共有 9 处差异，全部按 **「平台改成贴合契约」** 收敛：

| 序号 | 差异项 | 契约要求（`workbench-contract.md`） | 平台现有代码状态 | 收敛决定 |
|---|---|---|---|---|
| D1 | `code` 语法与长度 | `2..80` 位，满足 `^[A-Za-z][A-Za-z0-9_]{1,79}$` | `models.py` 为裸 `str`，门禁仅查重未验正则与长度 | 平台改成贴合契约 |
| D2 | 单组容量与 `2 MB` 上限 | 每组 `<= 1500` 项，实体 `>= 1` 项，紧凑 JSON `<= 2 MB` | 未限制 1500 项、最少 1 实体及 2 MB 体积上限 | 平台改成贴合契约 |
| D3 | 文本非空与字数上限 | `domain`/`version`/`name <= 100` 非空，`definition <= 2000` 非空，`source_note <= 2000`，`upstream_refs <= 20000`，`extraction_rules <= 8000` | `definition` 允许空串，各文本字段均未设字数上限 | 平台改成贴合契约 |
| D4 | 缺省 `iri` 生成与格式 | 缺省自动生成 `urn:kg:import:<hash16>:<code>`；`<= 1000` 字且符合 URI 正则 | 缺省留空串 `""`，未验 URI 正则与 1000 字上限 | 平台改成贴合契约 |
| D5 | `datatype` 白名单 | 仅限 10 种受控类型或多值 `enum:A\|B`，`<= 500` 字 | 门禁仅检查 `datatype` 非空，任意字符串可过 | 平台改成贴合契约 |
| D6 | `units` 数量与无量纲 | `1..20` 个非空串，每项 `<= 50` 字，无量纲填 `"1"` | 门禁仅检查列表非空，未验条数、单条长度与空白项 | 平台改成贴合契约 |
| D7 | `KgOntology1` 可选字段投影 | 词项支持可选 `module`，顶层支持可选 `extraction_rules`；指标无必填 `owners` | `ParameterDef.owners` 为超集可选字段，但导出 `KgOntology1` 漏掉 `module` 与 `extraction_rules` | 平台改成贴合契约 |
| D8 | `modeling-notes.json` 原生导入 | 标准交付由 `ontology.json` + `modeling-notes.json` + `domain-rules.txt` 构成 | `bundle_importer.py` 仅从展示 HTML `#ontology-data` 提证据，未直接读 `modeling-notes.json` | 平台改成贴合契约 |
| D9 | 证据与文献登记扩展字段 | 文献需含 `sha256`/编号/计入状态/论文库路径；锚点需含 `role/modeling_reason` 与引句类别 | `SourceRecord` 与 `EvidenceAnchor` 缺少上述核验与区分字段 | 平台改成贴合契约 |

---

## 3. 文献登记与三仓存放边界

### 3.1 物理存放边界

| 存储位置 | 路径 | 存放内容 | 禁止存放 |
|---|---|---|---|
| 平台代码仓 | `/Users/dp/Projects/ontology-workbench` | 通用前后端代码、vendor 的三套建本体 Skill、极小合成测试数据 | 任何行业本体数据、`domain-rules.txt`、论文全文 |
| 本体资产数据仓 | `/Users/dp/Projects/ontology-workbench-data` | 各域发布版与草稿快照、`domain-rules.txt`、**文献对齐清单**、**正式计入文献的解析文本** | 原始 PDF/XML 大文件、「候选排除待复核」文献的解析文本 |
| 论文库（git 外） | `/Users/dp/.orca/bots/ontology-workbench/corpus` | 跨领域共享的原始论文 PDF、JATS XML、标准页 HTML、手册原件及原始压缩包 | 运行时临时状态或可变数据库 |

- **排除项不入库**：处于「候选排除待复核」状态的文献（如铝域以复合材料为主对象或纯数值模拟的文献、LFP 域纯老化机理或分析消解文献）原件留在论文库备查，**一律不得转入数据仓解析文本目录，也不得作为正式或候选本体词项的取证来源**。
- **解析文本标准化**：正式计入文献在入数据仓时预先生成只读结构化解析文本——JATS XML 按章节树转为带标准标题与段落序号（`¶1, ¶2...`）的 Markdown；PDF 按物理页提取带页码与段落序号的分段文本，供问答沙箱与逐字校验门禁共用。
- **数据仓固定相对路径约定**：
  - 域级文献对齐清单：`domains/<domain_id>/literature-manifest.json`（含 `summary`、`entries[]` 与未对齐记录 `unaligned_sources[]`）；
  - 正式计入文献解析文本：`domains/<domain_id>/parsed/<slug>.md`（仅限 `inclusion_status == "included"` 且非不可读扫描件的文献；`parsed_rel_path` 记录相对数据仓根目录的路径）；
  - 历史已发布快照的派生逐字核对标注：`domains/<domain_id>/evidence-annotations/<version>.json`（只读叠加 `quote_kind` 与 `resolved_location`，不修改 `domains/<domain_id>/releases/<version>/` 下的不可变发布快照）。

### 3.2 文献对齐清单字段规范

每个领域在数据仓维护一份文献对齐清单，每条登记记录必须包含以下字段：

| 字段 | 类型 | 必填 | 规范要求 |
|---|---|---|---|
| `source_id` | `string` | 是 | 域内唯一来源主键（如 `LFPE_31302562a6`、`L1`、`E01`） |
| `code_number` | `string` | 是 | 域内文献编号或标准编号（如 `P06`、`A02`、`T/SNLCY 002-2022`） |
| `doi` | `string \| null` | 是 | 去除 URL 前缀并转小写的标准 DOI；无 DOI 的标准/手册/环评填 `null` |
| `inclusion_status` | `string` | 是 | 受控枚举：`included`（正式计入）或 `excluded_pending_review`（候选排除待复核） |
| `exclusion_reason` | `string \| null` | 条件 | 当 `inclusion_status == "excluded_pending_review"` 时必填排除理由 |
| `sha256` | `string` | 是 | 论文库原始文件的完整 64 位小写十六进制 SHA-256 |
| `corpus_rel_path` | `string` | 是 | 相对 `/Users/dp/.orca/bots/ontology-workbench/corpus/` 的原件路径 |
| `pdf_rel_path` | `string \| null` | 否 | 若主解析源为 JATS XML 且论文库同时存有同篇原版 PDF，记录对应 PDF 相对路径 |
| `parsed_rel_path` | `string \| null` | 条件 | `included` 文献在数据仓内的解析文本相对路径；排除项固定为 `null` |
| `title` | `string` | 是 | 文献或标准正式标题 |
| `kind` | `string` | 是 | `research_article` / `standard` / `handbook` / `industrial_doc` / `interview` / `project_design` |
| `reading_status` | `string` | 是 | 实际已读范围（如具体章节/条款），严禁用“全文已下载”冒充“已读全文” |

> 出处：文件头核验、SHA-256 登记、DOI 去重与阅读状态记录遵循 `/Users/dp/Projects/ontology-workbench-corpus/raw/02/materials-kg-method安装包/materials-kg-method/references/fulltext-acquisition.md`（`## 核验文件`、`## 阅读与转发`）与 `references/literature-search.md`（`## 去重与字段冲突`）。

---

## 4. 证据锚点统一规范

### 4.1 统一结构（四要素＋引句类别标记）

任何本体词项的每条证据锚点（`EvidenceAnchor`）统一收敛为以下结构：前四项是 Q20 定的四要素，`quote_kind` 是标记引句性质的附加字段。

| 字段 | 类型 | 必填 | 含义与约束 |
|---|---|---|---|
| `source_id` | `string` | 是 | 引用当前域文献对齐清单中 `inclusion_status == "included"` 的 `source_id`（公共骨架填 `S0`） |
| `location` | `string` | 是 | 原文精确位置（如 `2.3. Preparation of the LiFePO4/C Composite ¶1` 或 `物理第16页`） |
| `quote` | `string` | 是 | 来自该文献的**连续逐字原文片段**（保留原始公式、LaTeX 反斜杠、有效数字、单位与标点） |
| `modeling_reason` | `string` | 是 | 该对象/工序在原文中的角色及建模为该词项的理由（兼容别名 `role`） |
| `quote_kind` | `string` | 是 | `"verbatim_quote"`（原文引句，新草稿唯一允许值）或 `"source_summary"`（仅限历史已发版兼容） |

> 出处：引句保真要求出自 `/Users/dp/Projects/ontology-workbench-corpus/raw/02/domain-ontology-design安装包/domain-ontology-design/SKILL.md` 第 7 步与 `kg-project-adapter/assets/reference-project/steelkg/evidence_alignment.py` `QUOTE_RULES`（`evidence-quote-format-v1`）：不拼接、不用省略号、不修约数字、不把中文解释混进 `quote`。

### 4.2 四种现有证据格式到统一结构的映射

| 现有格式来源 | 原文路径与结构 | 映射到统一字段规则 | 缺失项补全方式 |
|---|---|---|---|
| ① `domain-ontology-design` 机器输出 | `domain-ontology-design/SKILL.md` `## 机器输出约定`：`evidence[{code, quote, modeling_reason}]` | `quote -> quote`；`modeling_reason -> modeling_reason`；按 `code` 挂入对应词项 | `source_id` 由平台从当前输入槽位 `SOURCE` 注入；`location` 由平台用 `quote` 反查原文补齐 |
| ② `domain-ontology-studio` `modeling-notes.json` | `workbench-contract.md` `## modeling-notes.json`：`terms[code].{reason, status, evidence[{source_id, location, quote}]}` | `evidence[].source_id -> source_id`；`location -> location`；`quote -> quote`；`terms[code].reason -> modeling_reason` | 若 `source_id` 为局部临时号（如 `S1`），按 DOI/路径对齐域级 `source_id`；粗略 `location` 反查细化 |
| ③ 已发布三域 `bundle.json` | 数据仓 `domains/{steel,alu,lfp}/releases/<ver>/bundle.json`：词项 `why_needed` + `evidence[{source_id, location, quote, doi}]` | `source_id -> source_id`；`location -> location`；`quote -> quote`；`why_needed -> modeling_reason` | 铝/LFP 逐字原句标 `verbatim_quote`；钢铁 `0.4` 中文阅读概括与 `S0` 骨架说明标 `source_summary` |
| ④ `04/05` 自带证据表（TSV 与 JSON） | `raw/04`、`raw/05` 下 `领域实体_角色与原句复核.tsv`（6 列）与 `正式论文证据索引.json`（`articles[].evidence[]`） | TSV：`正式来源` 对齐 `source_id`，`定位 -> location`，`连续原文片段 -> quote`，`正文中该对象或工序的角色 -> modeling_reason`；JSON：`doi/local_file` 对齐 `source_id`，`section -> location`，`quote/result_quote -> quote`，`boundary -> modeling_reason` | 若 `定位` 缺段落序号或仅给复合章节，由平台在对应 XML/PDF 解析文本中反查精确段落定位 |

### 4.3 平台补全 `source_id` 与 `location`（引句反查定位）规则

当外部或平台抽取产出的草稿缺少 `source_id` 或 `location` 时，平台导入管道按以下确定性次序补全：

1. **解析 `source_id`**：
   - 若来自单篇受控抽取上下文，直接绑定当前槽位 `SOURCE.source_id`；
   - 若记录携带 `doi`、`pmcid`、标准编号或 `local_file` 文件名，在当前域文献对齐清单（仅限 `included`）中精确匹配对应 `source_id`；
   - 若均未提供，在当前议题锁定的 `included` 文献集合内用 `quote` 全文反查：**唯一命中单篇文献**时填入该 `source_id`；命中 0 篇或命中多篇无法唯一消歧时，禁止猜测，按第 5 节门禁将该词项降为候选。
2. **反查 `location`**：
   - 读取 `source_id` 对应的解析文本，按第 5.1 节归一化规则定位 `quote` 在原文中的字符区间 `[start, end)`，并将 `quote` 修正为原文对应区间的精确原串；
   - 由字符区间反查所属结构块：JATS XML 生成 `<章节标题> ¶<段落号>`（或 `Table <N>` / `Figure <N>`），PDF 生成 `物理第<页码>页 ¶<段落号>`；
   - 若原文中完全找不到连续匹配片段，禁止编造章节或页码，直接触发第 5.2 节降级规则。

---

## 5. 逐字校验门禁与展示/问答引用边界

### 5.1 逐字匹配归一化规则

新提交草稿中，所有正式领域词项（`formal`）的 `evidence.quote` 必须在论文库对应文献的解析文本中连续逐字命中。匹配时**仅允许**以下四项确定性字符归一化，严禁使用编辑距离模糊匹配、词干还原、跨句拼接或数值换算：

| 归一化步骤 | 规则说明 | 禁止行为 |
|---|---|---|
| ① Unicode NFKC | 执行标准 `NFKC` 归一化，统一全半角兼容字符、上下标兼容码位及 `µ`/`μ` 等等价符号 | 禁止替换同义词或改写化学式结构 |
| ② 空白折叠 | 将连续空格、制表符、`\r\n`/`\n`、`\u00A0` 折叠为单个空格 `' '`（汉字间硬换行可消去，拉丁词与数字间保留单空格词界） | 禁止把不同段落跨标题拼成一句 |
| ③ 连字符与引号统一 | 将 `-`（U+002D）、`‐`（U+2010）、`‑`（U+2011）、`–`（U+2013）、`−`（U+2212）统一为 `-`，处理 PDF 行尾断词连字符；弯直单双引号统一 | 禁止删除负号或改变数值区间上下界 |
| ④ 保守公式格式投影 | 对含 TeX 命令的片段，允许按 `evidence_alignment.py` 做无歧义格式投影（如 `\mathrm{Cu}`、`^\circ\mathrm{C}` 与 `°C`/`℃`）；多处歧义匹配一律拒绝 | 禁止数学求值、修约有效数字或换算单位 |

### 5.2 找不到逐字原文的处置与缺口两类拆分

- **新草稿未命中即降候选**：新草稿中任何正式词项若缺证据锚点、`source_id` 非正式计入文献、或归一化后仍未在原文逐字命中，平台**自动将其采用状态降级为候选（`candidate`，对应缺口类别「待专家审定」）**，保留词项与未命中明细写入门禁报告，不得作为已核验正式词项发版。
- **已发布三域不重做**：钢铁（`0.4`）、铝合金（`1.0.0+import.15`）、磷酸铁锂（`1.0.0+import.13`）现有发布快照保持只读不变，不回溯重抽。
- **页面区分「原文引句」与「来源摘要」**：
  - `quote_kind == "verbatim_quote"` 渲染为 **「原文引句」**，带引号样式与精确章节/页码定位；
  - `quote_kind == "source_summary"`（如钢铁 `0.4` 中的中文段落阅读概括）渲染为 **「来源摘要」**，不加原文引号，显式挂「来源摘要」角标。
- **缺口候选两类拆分（互不混计）**：
  - **「已入图，缺证据锚点」**：已作为正式词项收录入当前图谱、但缺少逐字原文证据锚点（无证据或仅有来源摘要）的存量条目；
  - **「待专家审定」**：处于设计候选状态、或新草稿因逐字校验未过被降级的候选条目；**「已入图，缺证据锚点」独立统计，绝不计入「待专家审定」**。

### 5.3 论文原文问答的检索与引用铁律

- **不建向量库，走结构化索引（`ontology_graph`）＋沙箱 `bash` 读全文**：行业本体层只有几十篇至百篇级论文，暂不引入向量切片库（`bge` 嵌入留给下游项目图谱层）。问答统一分两步取证：① 先通过进程内范围锁定的 `ontology_graph` 图谱工具（或 CLI 索引）查当前锁定版本的本体图谱与文献证据索引，定位相关概念 `code` 与 `source_id`；② 在完全断网的只读沙箱内通过 `bash` 读取该 `source_id` 对应的章节 Markdown 或 PDF 分段文本核对上下文。
- **引用卡片与引号铁律**：前端引用卡片支持直接展开对应**原文段落**及调阅论文库**原版 PDF**。问答回答中**只有逐字核验无误的「原文引句」（含当轮直接从原文全文读出的连续原句）才允许加引号显示为论文原话**；历史「来源摘要」仅作定位线索，严禁加引号冒充原文。

---

## 6. 草稿标签、单负责人审批与禁自动发布

| 治理项 | 硬性规范 |
|---|---|
| 草稿标签与状态 | 所有待审包统一标 `draft_label`（如 `V0.1`、`V0.2`）与 `status = "draft_for_audit"`，绑定 `baseline_version` 与 `baseline_sha256` |
| 严禁覆盖发布版 | 草稿独立存放在数据仓 `domains/<domain>/drafts/<draft_id>/`，不得修改或覆盖 `releases/<version>/` |
| 免账号署名提改 | 无多用户账号/RBAC；任何人可提交变更提案（`ChangeProposal`）或草稿包，只需填写实名署名（`proposed_by`） |
| 单负责人最终裁决 | 只有领域负责人（咏欣，`WORKBENCH_OWNER`）可执行草稿与提案的批准发版或驳回；发版自动在数据仓生成不可变快照与 Git Tag |
| 单实例抽取互斥锁 | 本机单实例部署，平台内建本体抽取任务全局同一时间只允许运行 `1` 个；运行中再次触发时立即返回占用锁与当前任务提示 |
| **禁止自动发布** | **任何脚本、管线或 Skill 步骤均不得自动发布新本体版本**；程序门禁与模型复核通过后，一律停在 `draft_for_audit` 等领域负责人批准 |

> **对 `domain-ontology-design` 第 8 步的唯一行为改动说明**：  
> 原 Skill（`/Users/dp/Projects/ontology-workbench-corpus/raw/02/domain-ontology-design安装包/domain-ontology-design/SKILL.md` `## 设计步骤` 第 8 步「建议审核、版本化后再抽取」，以及参考实现 `steelkg/ontology_design.py` 第 153–175 行）在结构校验与建议性大模型审核完成后会自动写入新 `ontology_versions` 发布记录并继续抽实例。平台引入该 Skill 时，**保留全部结构校验、引文定位与独立大模型语义建议审核（未过项标「待人工复核」），唯一改动是去掉自动发布动作**——产出物一律转为 `V0.x / draft_for_audit` 议题草稿包送交咏欣审阅，并将此项差异正式写入 vendor 改动记录。

---

## 7. 结构门禁规则清单

草稿包导入、自动变基（Patch Rebase）与批准发版前，必须统一执行以下门禁规则集（合并平台现有 `StructuralGate` `R1–R6`、`workbench-contract.md` 契约限制与逐字校验门禁）：

| 规则号 | 规则名称 | 检查什么 | 不过怎么办 |
|---|---|---|---|
| `G01` | 包头与容量上限 | `format=="kg-ontology-1"`；`domain`/`version` 非空 `<=100` 字；四组每组 `<=1500` 项且实体 `>=1` 项；紧凑 UTF-8 JSON `<=2 MB` | `error`：阻断导入与发版 |
| `G02` | 编码语法与字段长度 | `code` 匹配 `^[A-Za-z][A-Za-z0-9_]{1,79}$`；`name <=100` 非空；`definition <=2000` 非空；`source_note <=2000`；`upstream_refs` JSON `<=20000`；`extraction_rules <=8000` | `error`：阻断发版 |
| `G03` | 编码与 IRI 唯一及历史锁定 | 缺省补项目 URN；`iri <=1000` 且符合 URI 正则；`code` 与 `iri` 全局唯一；历史已发版 `code` 禁改词项种类、禁改 `iri`、禁重用曾删编码 | `error`：阻断发版 |
| `G04` | 内部与文献引用闭合 | `parent`、`source[]`、`target[]`、`owners[]` 指向合并后存在的实体；`replaced_by` 指向同类活跃编码；`evidence.source_id` 存在于 `sources[]`（新正式项须为 `included` 文献）；`modeling-notes` 引用闭合 | `error`：阻断发版 |
| `G05` | 继承有向无环 | `entity_types` 的 `parent` 链无自环与任意长度环路 | `error`：阻断发版 |
| `G06` | 关系端点非空与禁通配 | 活跃关系 `source[]`、`target[]` 非空；单侧覆盖活跃实体比例禁止达 `100%`（`>80%` 过宽预警） | `100%` 报 `error` 阻断；`>80%` 报 `warning` 待确认 |
| `G07` | 属性类型与指标单位受控 | 活跃属性 `owners[]` 非空，`datatype` 属于 10 种受控值或双值以上 `enum:A\|B`（`<=500` 字）；活跃指标 `units[]` 为 `1..20` 个 `<=50` 字非空串，无量纲填 `"1"` | `error`：阻断发版 |
| `G08` | 正式词项证据完整性 | 新增或修改的正式领域词项（非 `skeleton`）必须具备至少 1 条完整证据锚点（第 4.1 节） | 自动降为 `candidate` 并报 `warning`；拒降级则 `error` 阻断 |
| `G09` | 正式词项引句逐字校验 | 新增或修改正式词项的 `quote` 经 NFKC/空白/连字符归一化后，须在对应 `source_id` 原文中连续逐字命中并定位 `location` | 未命中自动降为 `candidate`（「待专家审定」）并报 `warning`；已发布三域不重做 |
| `G10` | 软废弃隔离与整包对账确认 | 已发版编码禁物理删除（须标 `deprecated`）；活跃词项禁指向 `deprecated` 编码；`full_snapshot` 模式未逐条确认 `pending_deprecations` 禁发版 | `error`：阻断发版 |
| `G11` | 独立大模型语义复核 | 独立复核器按 `domain-ontology-design` 核查类/实例边界、复用冲突与引文支撑度 | `warning`（建议性）：不阻断草稿入库，未过项标「待人工复核」 |
| `G12` | 单模块负边界检查（`G12_MODULE_BOUNDARY`） | 建本体会话锁定 `target_module_id`（`M1–M8`）后，校验新增/修订词项的 `module` 声明及名称/编码是否落入该模块的跨模块负边界（如 `M2` 禁混入 `M6/M7/M8/M5`） | 显式跨模块声明或强越界特征报 `error` 阻断；模糊边界线索报 `warning` 提示移除或转至目标模块独立会话（历史无模块旧会话只读兼容跳过） |

---

## 8. 建本体三段链与运行时边界

### 8.1 Skill Vendor 规则与三段职责

平台内建本体固定串联咏欣在 `02_四个本体与图谱技能.zip`（包 SHA-256 `45c019e792b67fa5517310411729e353055e81be590201117d90c65c8fd1d312`）中的三套技能；**`kg-project-adapter` 不进入平台运行时**（其 `assets/reference-project/` 仅作 [`STACK-MIGRATION.md`](./STACK-MIGRATION.md) 的换栈对照底本）：

1. **`materials-kg-method`（前置研究与文献核验上下文）**
   - 原文出处：`raw/02/materials-kg-method安装包/materials-kg-method/SKILL.md` 及 `references/{literature-search,fulltext-acquisition,ontology-design}.md`。
   - 职责：围绕议题拆解能力问题与检索矩阵，获取并核验文献文件头与 SHA-256，产出正式计入（`included`）与候选排除（`excluded_pending_review`）文献对齐清单。
2. **`domain-ontology-design`（逐篇文献增量设计）**
   - 原文出处：`raw/02/domain-ontology-design安装包/domain-ontology-design/SKILL.md` 与 `references/steel-method-origin.md`。
   - 职责：逐篇阅读正式计入文献，复用现有类型、提炼最小新增类型骨架与关系/属性/指标约束，逐条绑定连续原文引句与建模理由，经独立模型建议复核后汇总增量（已去掉第 8 步自动发布）。
3. **`domain-ontology-studio`（汇总校验、打包与展示编译）**
   - 原文出处：`raw/02/domain-ontology-studio安装包/domain-ontology-studio/SKILL.md`、`references/{workbench-contract,modeling-method}.md` 与 `scripts/build_bundle.py`。
   - 职责：将逐篇增量（或维值表、专家访谈整理结果）整合为标准 `design.json` 与 `modeling-notes.json`，运行 `build_bundle.py` 生成标准草稿包目录（含 `ontology.json`、`modeling-notes.json`、`domain-rules.txt`、`本体展示.html`），交平台导入器封装为 `V0.x / draft_for_audit` 议题草稿包并送入结构门禁。

三套 Skill **原样 vendor** 进平台代码仓插件目录（附来源包文件级 SHA-256 清单与改动记录文件），不改写建模准则正文，仅在平台调度入口做薄适配；领域专属的 `domain-rules.txt` 始终留在数据仓。

### 8.2 `domain-ontology-design` 四个输入槽位的平台供给规范

对照 `domain-ontology-design/SKILL.md`（第 4、7、8 步与 `## 机器输出约定`）及参考实现 `steelkg/ontology_design.py`（第 88–93 行），平台在逐篇调度时负责向四个标准槽位注入确定性数据：

| 输入槽位 | Skill 原文用途 | 平台供给内容与数据来源 |
|---|---|---|
| `CURRENT_ONTOLOGY` | 查现有定义与端点，优先复用现有 `code`，识别重名与语义冲突 | 数据仓当前域锁定的基线发布版 `releases/<baseline_version>/ontology.json` 紧凑视图，叠加本议题前序文献已通过预检的待审增量词项，并附该版本 `domain-rules.txt` 约束 |
| `REFERENCE_CATALOG` | 核对是否有可验证的上游本体（EMMO / MaDO / MDO / CHAMEO）定义；无则声明为项目自定义 | 数据仓显式挂载的带固定版本哈希与原始 TTL/RDF 定义的上游词条白名单；未挂载时传空数组 `[]`，强制禁止模型凭记忆编造上游 IRI 或等价映射 |
| `SOURCE` | 当前待分析单篇文献原文，所有新增词项 `quote` 必须从中逐字连续复制 | 数据仓内状态为 `included` 的单篇文献章节/切片数据包，含 `source_id`、`doi`、`title`、`location`（章节标题＋段落/页码）及未改写原文 `text` |
| `OUTPUT_SCHEMA` | 规定 `additions` 四组目录每行必须遵守的字段结构 | 按第 2.1 节契约下发的四组行模板（`entity_types`、`relation_types`、`properties`、`parameter_catalog` 字段说明）及顶层 `{analysis, additions, evidence, conflicts}` 输出协议 |

### 8.3 共用 FreeHand 运行时与按模式联网控制

抽取（建本体）与智能问答共用平台的 FreeHand ReAct 运行时（支持会话范围锁定的显式只读图谱工具 `ontology_graph` 与受控 `bash`）及 OS 沙箱（macOS Seatbelt / Linux Docker），启动时将当前阶段对应的 vendor Skill 正文置于会话**首条上下文**，但按运行模式严格隔离文件系统与网络权限：

| 沙箱维度 | 问答模式（论文原文问答） | 抽取模式（平台内建本体） |
|---|---|---|
| 并发度 | 多会话只读并行 | 全局单实例互斥锁（同一时间只跑 1 个抽取任务） |
| 数据仓权限 | 只读（仅限会话锁定的 `domain@version` 及正式计入解析文本） | 基线发布版只读；输出仅写入会话草稿暂存目录，经导入器落 `drafts/` |
| 论文库权限 | 只读挂载 `/Users/dp/.orca/bots/ontology-workbench/corpus`（问答沙箱内阻断直读原件，仅后端经清单门禁提供只读预览） | 已有原件只读；新获取开放原件经文件头与 SHA-256 核验后登记入库 |
| 网络策略 | **完全断网** | **仅放行学术源域名白名单**，其余公网与内网一律阻断 |

**抽取模式学术源白名单与受限即停红线**：
- 默认放行域名白名单：`api.openalex.org`、`openalex.org`、`pmc.ncbi.nlm.nih.gov`、`eutils.ncbi.nlm.nih.gov`、`www.ebi.ac.uk`（Europe PMC）、`europepmc.org`、`api.crossref.org`、`doi.org`、`dx.doi.org`、`arxiv.org`、`export.arxiv.org`（如需开放获取期刊/机构知识库或开放标准公开信息页，须显式加入受控配置白名单并在每次重定向跳点逐跳核验）。
- **遇阻即停**（遵循 Q16 与 `materials-kg-method/references/fulltext-acquisition.md` 第 4 条）：请求过程中一旦遇到**登录墙、人机验证码（CAPTCHA / Turnstile）、付费墙、机构权限拦截或返回 HTTP 200 的登录/验证伪装页**，必须**立即停止该入口抓取**，严禁绕过验证、读取宿主机浏览器 Cookie/密码或反复重试同一受限链接，直接将该文献标记为全文未取得缺口交人工补件。
