# 持续提取系统：实现方法、架构与库

## 本案例的技术选择

| 组件 | 本机历史版本/配置 | 作用与选择理由 |
|---|---|---|
| Python | 3.10.19，已有conda yolo | 配置采用沿用环境；迁移时检查目标环境，不强制复制绝对路径 |
| Flask/Jinja | Flask 3.1.2 | 本地上传、任务、配置、审阅与导出；无需前端构建链 |
| Waitress | 3.0.2，默认127.0.0.1:5058 | 本地服务启动，未以开发debug服务对外部署 |
| requests | 2.34.2 | DeepSeek兼容消息请求、超时/重试/错误处理 |
| python-docx | 1.2.0 | Word段落/标题/正文解析，表格与图片另走视觉 |
| PyMuPDF | 1.26.7 | PDF逐页渲染，保留物理页码；本案例不以原生PDF文字代替视觉识别 |
| Pillow | 12.3.0 | 图像区域、表格图片、中文字体与格式压缩 |
| openpyxl/csv | 3.1.5/标准库 | XLSX原值/格式/公式缓存；CSV字符编码与单元格 |
| Neo4j Python驱动 | 6.1.0 | 实际图数据库同步、幂等MERGE、受限多跳 |
| sqlite3/Decimal | 标准库 | 元数据、原文、事实审计、精确数值和同步待办 |
| sentence-transformers | 5.6.1 | 本地真实嵌入，tokenizer长度检查，模型指纹 |
| 嵌入模型 | BAAI/bge-small-zh-v1.5，512维，CPU默认 | 面向本案例中文切片，本机已加载；不是唯一可选模型 |
| Zvec | 0.3.0 | 本地向量持久化与相似检索，用户原意中的“zvce”按Zvec实现 |
| pytest | 9.1.1 | 阶段性回归；不代替真实模型与领域验收 |

Torch历史版本2.9.1+cu126、NumPy2.2.6。未为本应用强行升级Torch。完整版本快照在参考应用docs；`requirements.txt`为兼容范围，不是依赖锁文件。目标机器需重新核验可用版本和运行能力。

## 模型调用不是“一次把全文扔进去”

访问安排DeepSeek同时承担视觉转录与本体抽取；2026-10-26核对官方接口后，本案例配置为 `deepseek-flash`。未来使用时必须查询账号模型与官方视觉能力，不能泛称所有DeepSeek模型都支持图片，也不能用早期“DeepSeek无视觉”结论代替核实。密钥由本机配置页/环境变量输入，不嵌入Skill。

第一阶段输入图片区域，输出保留行列、单位、符号和脚注的转录text/tables/warnings/confidence。第二阶段输入当前切片、本体白名单、有限实体目录/章节记忆，输出实体、关系、属性、numeric_facts及待核候选。提示词要求JSON、连续原文quote、Decimal字符串、不推导数值、不以记忆作证据。

实际提示词：参考应用 `prompts/vision.md` 与 `prompts/extraction.md`。目录由 `steelkg/schema.py` 动态压缩注入；超预算报错，不截断半个JSON。输出截断、空JSON、错误形状不作为成功事实，原始响应与轮次保留。

## 文件处理

- DOCX正文代码读取；表格/嵌入图片转区域图。复杂浮动对象/页眉页脚表格建议转PDF；旧DOC/XLS先转换，不伪称任意Office全支持。
- PDF每页按160dpi默认渲染，约1500px区域、100px重叠；图片多帧同理。区域保留页码和裁剪框，避免整页被视觉模型缩小后读错密集表。
- XLSX/CSV渲染表格，保留表头、原始行列、合并范围。简单固定小数/百分比显示位数保留；复杂格式提示核对，公式缺缓存不擅算；原生图表建议导PDF。
- 保存原件SHA256、原始图片、确定性单元格信息、视觉转录和分片；视觉转录可缓存，但不得将低质量或未完成转录标成正式完成。

## 长文、分轮提取与身份

默认2200字符提取片、180重叠、60000字符提示预算、5000字符记忆；它们是可配置的案例初值，不是模型token保证。章节/段落边界优先，保留asset和chunk双重字符偏移。

先广覆盖，再细节补充，再关系复核；关系轮只使用已有实体，不自行增类。低引文覆盖长片可在预算内补一轮，不能凑事实。近期章节检查点和实体目录辅助身份对齐，不是原文证据；当前仅原文切片向量化，未向量化全部记忆/图卡/关系链。

同一知识库内也不按名称模糊合并：不同文献的“样品A”、不同炉次和不同标准版本通常不是同一对象。别名需证据，合并需明确身份信息；可保存同名不同ID。类别缺失写候选，不能让模型绕开白名单。

## 接受候选前的检查

类型/code、父类继承、关系方向与端点、属性所属类/枚举、连续引文、置信度、数值字符串、原文明示数字、单位和范围依次检查。未知、低置信或矛盾内容进入reviews，而非隐式丢弃。引句匹配不能证明科学因果、适用范围和否定理解正确，仍需领域复核。

## 三库与知识库如何挂载

公共链：`knowledge_base_id → document_id → asset_id → chunk_id`。实体有mentions，关系有relation_evidence；属性、指标直接带chunk_id和quote。稳定ID用于幂等，不用UI颜色作业务类型。

- **SQLite**：原件元数据、assets、chunks、jobs、runs、checkpoints、entities/mentions/attributes/relations审核快照、numeric_facts、reviews、sync_tasks、vector_passages。WAL与事务；Decimal以字符串保存，用Decimal比较函数筛选，不能CAST REAL后声称无精度损失。
- **Neo4j**：实体与领域边，文档/切片/证据载体，指标节点只挂SQL表名和事实ID。SQLite有审计副本，但图多跳由实际Neo4j完成，不以SQLite邻接假装Neo4j在线。SteelKG前缀标签是实现载体，不是新增EMMO类。
- **Zvec**：嵌入子片向量；SQLite保存子片偏移、父切片、模型指纹。按知识库/模型隔离。约300字符再分嵌入子片，并用tokenizer检查长度，不静默截断。
- **原文知识库**：文件系统原件/图片+SQLite原文切片及来源位置，不是另一个必须购买的服务。

跨库没有分布式原子事务：先保存本地接受结果，再记录同步待办；图/向量错误有状态，可重试。后台任务单worker避免首版复杂并发；中断续跑和取消有边界。只给已解析切片做索引，不代表实体提取已完成。

Windows中文项目路径实验发现Zvec0.3拒绝中文绝对输入路径；本案例从项目根目录启动，向Zvec传ASCII相对路径，数据仍在同一项目。不要为了这个问题擅自搬项目、全局chdir影响线程或把数据散落到桌面。不同安装版本需复核。

## 后续问答的证据包

关键词/向量召回→多实体种子→Neo4j最多1—3跳且限节点/边数→关联原文与SQL指标→有界上下文。参考应用 `/api/retrieval` 返回证据包，尚不生成答案；图未连接、向量未索引、存在待同步要显式说明。最终回答模块、重排、图卡索引、专家编辑和大规模任务队列是后续迭代，不假称已具备。

## 参考代码阅读顺序

`app.py`（路由/工厂）→ `config.py`（配置）→ `parsing.py`/`chunking.py` → `schema.py`/`provider.py` → `validation.py`/`pipeline.py` → `store.py`/`integrations.py` → `retrieval.py`。

使用参考应用先复制到目标项目代码目录，保留原Skill资产不动。以新材料场景重建schema契约与验证规则，并修改界面文案/来源/知识库命名；不能把钢铁URN直接改前缀就称LFP映射完成。真实调用前配置自己的端点，遵循用户对文档内容外发和费用的要求。

官方接口入口（历史核对日2026-10-26）：[DeepSeek Vision](https://api-docs.deepseek.com/guides/vision/)、[JSON Mode](https://api-docs.deepseek.com/guides/json_mode/)、[Models](https://api-docs.deepseek.com/api/list-models/)、[Zvec](https://github.com/alibaba/zvec)。未来实施时重新核对。
