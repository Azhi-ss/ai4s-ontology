---
name: workbench-ops
description: Sandbox workspace layout, extraction_cli.py commands (search, fetch, papers, ont, validate), candidates.json / draft.json schemas, and zero-error deterministic validation gate.
---

# Workbench Sandbox Operations (`workbench-ops`)

你在受控 Seatbelt 沙箱工作区执行行业通用本体（TBox）构建。公网直连已阻断，所有文献检索、全文拉取与校验均通过 `python3 extraction_cli.py` 调用本地回环桥完成；严禁自动发布。

## 1. 工作区文件约定
- `baseline/ontology.json`：当前领域基线本体（冷启动为空骨架；禁止重写基线已有 `code`）。
- `TARGET.md`（若本会话锁定单模块 `M1–M8` 则自动挂载）：本模块范围、顶层标准锚点、留白清单与负边界红线。
- `domain-rules.txt`：领域抽取补充规则（冷启动建稿时必须写入非空规则）。
- `candidates.json`：候选文献 JSON 数组（前端据此渲染选文勾选卡）。
- `papers/<source_id>.md` 与 `literature-manifest.json`：带章节与 `[¶n]` 段落号的已解析全文及清单。
- `draft.json` 与 `modeling-notes.json`：本体增量提案草稿与建模说明（`validate` 通过后自动生成 `studio_bundle/`）。

## 2. `extraction_cli.py` 核心命令
- 查基线本体：`python3 extraction_cli.py ont summary` ｜ `ont search --query "词1|词2"` ｜ `ont show --code CODE1`
- 四源检索并写出 `candidates.json`：`python3 extraction_cli.py search --query "<英文核心检索式>" [--limit 8] [--append]`
- 拉取全文至 `papers/`：`python3 extraction_cli.py fetch --selected`（或 `--candidate-id cand_xxx` / `--pmcid PMC...` / `--doi 10.xxxx/...` / `--arxiv ...` / `--oa-url ...`）
- 查看已挂载全文清单：`python3 extraction_cli.py papers`
- 毫秒级确定性门禁校验（`build_bundle.py` + G01–G10 结构与连续逐字引句核验 + 单模块锁定时的 `G12_MODULE_BOUNDARY` 负边界检测，不含慢速 G11）：`python3 extraction_cli.py validate`（结果同步写入 `last_validate_result.json`）

## 2.5 单模块锁定规范（存在 `TARGET.md` 时强制执行）
- 先读取 `TARGET.md`，确认本次坐标键 `(材料/领域 × M_i)`、标准复用锚点与禁用负边界。
- `draft.json` 中所有新增词项的 `module` 字段统一写为 `M_i 模块名`（如 `M2 制备与工艺`）。
- 严禁把其他模块的术语混入当前单模块图谱（例如锁定 `M2 制备与工艺` 时，严禁纳入 `M6` 表征仪器、`M7` 表征检测活动、`M8` 观测数据集/判定记录或 `M5` 服役失效事件）。
- 若 `validate` 报告 `[G12_MODULE_BOUNDARY]` 错误，必须移除越界词项并留待目标模块独立会话构建。

## 3. `candidates.json` 字段规范（顶层为 JSON 数组）
每项包含：`candidate_id`, `title`, `authors`, `year`, `venue`, `doi`, `pmcid`, `arxiv_id`, `oa_url`, `is_oa_fulltext`, `source`, `abstract`, `selected`, `relevance_reason`。`extraction_cli.py search` 会自动生成规范字段并保留已上传文献。

## 4. `draft.json` 格式与 `validate` 零错误门禁
`draft.json` 采用 `domain-ontology-design` 标准增量结构（不要手写 `iri` 或 `upstream_refs`）：
```json
{
  "analysis": {
    "scope": "本次 TBox 覆盖范围与明确排除边界（排除具体样品批号、商用型号与单次实验值）",
    "competency_questions": ["拟支撑回答的 2-5 个领域能力问题"],
    "modeling_decisions": ["复用基线已有码、类/关系/属性/指标划分与排除实例的取舍理由"]
  },
  "extraction_rules_addition": "冷启动必填的领域补充抽取规则（同时写入 domain-rules.txt）",
  "additions": {
    "entity_types": [{"code": "PascalCase", "name": "中文类名", "definition": "显式工作定义", "parent": "父类code或null", "module": "模块"}],
    "relation_types": [{"code": "camelCase", "name": "中文关系名", "definition": "有向语义定义", "source": ["起点code"], "target": ["终点code"], "module": "领域关系"}],
    "properties": [{"code": "camelCase", "name": "中文属性名", "definition": "属性含义", "owners": ["归属实体code"], "datatype": "xsd:string 或 enum:A|B", "module": "数据属性"}],
    "parameter_catalog": [{"code": "camelCase", "name": "中文指标名", "definition": "测量口径定义", "units": ["原文有据物理单位，无量纲填1，禁填enum:..."], "module": "指标"}]
  },
  "evidence": [
    {"code": "词项code", "source_id": "papers清单中的source_id（冷启动仅顶层抽象骨架<=14项可用S0，属性与指标禁用S0）", "quote": "从 papers/<source_id>.md 连续逐字复制的原句（严禁改写或含[¶n]前缀；指标须含单位依据）", "modeling_reason": "建模依据"}
  ],
  "conflicts": []
}
```
每次创建或修改 `draft.json` 后，必须在当轮运行 `python3 extraction_cli.py validate`，修复所有结构错误直至退出码为 `0`（若提示某引句未逐字命中被降级，优先回查 `papers/*.md` 修正为精确连续原句）。
