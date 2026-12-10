# 本体文件与工作台对接

对应当前工作台 kg-ontology-1 导入器；其他系统需先读取实际模板。

## design.json

format 固定为 kg-ontology-1，domain、version 为非空字符串，最多100字。四组目录是数组：

| 数组 | 字段 |
|---|---|
| entity_types | code、name、definition、parent（可空） |
| relation_types | code、name、definition、source[]、target[] |
| properties | code、name、definition、owners[]、datatype |
| parameter_catalog | code、name、definition、units[] |

每组最多1500项，至少1个实体类型，完整紧凑UTF-8 JSON不超过2MB。code全局唯一，2—80位，以字母开头，其余为字母、数字、下划线。name最多100字、definition最多2000字。父类、起终点和属性归属只引用本文件实体code；继承不能有环；source/target/owners非空。units为1—20个非空字符串，每个最多50字，无量纲用1。

datatype支持xsd:string、xsd:boolean、xsd:integer、xsd:decimal、xsd:dateTime、xsd:date、xsd:anyURI、xsd:gYear、rdf:langString、controlled-code和enum:A|B。单个默认值不是枚举集合。

可加iri、source_note、upstream_refs、adoption_status、module。无iri时脚本生成稳定项目urn，与工作台算法一致，不声明上游等价。原文、工作定义与上游定义分开。

可选顶层extraction_rules为领域补充规则，最多8000字。不取消证据、范围或类型约束，不改写系统输出协议。脚本保留这份规则并导出domain-rules.txt。

## modeling-notes.json

由Codex整理，不要求客户手写：

```json
{
  "scope":"范围和未覆盖边界",
  "competency_questions":["希望回答的问题"],
  "sources":[{"id":"S1","name":"访谈稿.txt","kind":"interview","reading_status":"已读全文"}],
  "dimension_mapping":[{"source_id":"S1","location":"第2段","dimension":"课程层次","values":["本科","研究生"],"representation":"enum_property","target_code":"courseLevel","reason":"课程取值而非对象类别"}],
  "terms":{
    "Course":{"reason":"需要连接课程与教学执行","status":"设计候选，待确认","source_kind":"user_material","evidence":[{"source_id":"S1","location":"第2段","quote":"连续原话"}]}
  },
  "open_questions":["未决问题或冲突"],
  "assumptions":["显式假设，不冒充事实"]
}
```

terms引用实际code；source_id引用sources的id。缺依据显示提醒，不补造来源。脚本不能证明引文真实和语义正确，Codex须对照材料核查。

## 进入工作台

1. “领域知识库”创建新领域知识库，或明确选择既有库。
2. 在该库“导入本体”选择ontology.json，点击“检查并预览”；核对定义和约束，填写说明并确认发布。
3. “领域与抽取配置”展开“独立抽取配置”，粘贴domain-rules.txt到“领域补充抽取规则”并保存。
4. 上传资料。只沿用本次本体时选择按已发布本体抽取；需要继续扩展时选择自动建模。然后检查本体管理、知识管理与图谱。
5. extraction-prompt.md为独立使用和核对用的完整提示词。工作台发布本体后自动生成基础提示词，当前没有上传Markdown替换系统提示词的界面，不将整份提示词重复粘进补充规则。
6. 本体展示.html直接在浏览器打开，不发布本体或写实例。modeling-notes.json保留设计依据。

已有事实的库可能只接受兼容增量；先导出并保留旧代码、IRI、定义和约束再合并。来源中的采用状态不代替工作台实际发布与审核记录。
