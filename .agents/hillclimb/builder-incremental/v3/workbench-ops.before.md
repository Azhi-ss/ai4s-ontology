---
name: workbench-ops
description: Sandbox workspace layout, extraction_cli.py atomic draft/search/fetch/papers/ont/validate commands, candidates.json / draft.json schemas, and zero-error deterministic validation gate.
---

# Workbench Sandbox Operations (`workbench-ops`)

你在受控 Seatbelt 沙箱工作区执行行业通用本体（TBox）构建。公网直连已阻断，所有操作均在**当前工作目录 `.`** 内完成（**禁止 `cd ..` 访问上级目录或写入 `/tmp/`**）。

## 1. 工作区文件约定（全部位于当前目录 `.`）
- `baseline/ontology.json`：当前领域已发布基线（用 `ontology_graph` 工具或 `extraction_cli.py ont` 查询；禁止重写基线已有 `code`）。
- `TARGET.md`（若本会话锁定单模块 `M1–M8` 则自动挂载）：本模块范围、标准锚点与负边界红线。
- `domain-rules.txt`：领域抽取补充规则（冷启动建稿必填）。
- `papers/<source_id>.md` 与 `literature-manifest.json`：带 `[¶n]` 段落号的已解析全文及清单。
- `draft.json`：当前私有草稿（**注意：`ontology_graph` 只查已发布基线，查私有草稿请一律用 `python3 extraction_cli.py draft show`！**）。

## 2. `extraction_cli.py` 核心命令（优先使用原子命令，禁止手搓大型 Python 脚本写草稿）
- **查看草稿**：
  - `python3 extraction_cli.py draft show --summary`（查看结构索引与计数）
  - `python3 extraction_cli.py draft show` 或 `draft show --code CODE1 CODE2`
- **原子增量写入/更新草稿**（自动校验 JSON、必填字段并即时回显 `G09` 逐字引句命中状态）：
  - 批量写入（推荐建稿）：`python3 extraction_cli.py draft upsert --stdin <<'JSON' ... JSON`（传入含 `analysis`/`extraction_rules_addition`/`additions`/`evidence`/`conflicts` 的标准 JSON）
  - 单项写入：`python3 extraction_cli.py draft upsert --group entity_types --stdin <<'JSON' ... JSON`
- **精准局部修改单个词项**（保留无关词项 `definition` 零误改，即时回显 `G09`）：
  - `python3 extraction_cli.py draft patch --code CODE --json '{"name":"新名","units":["°"],"evidence":{"source_id":"...","quote":"...","modeling_reason":"..."}}'`
- **原子删除词项**（自动级联清理关联 `evidence` 与悬空关系/属性）：
  - `python3 extraction_cli.py draft remove --code CODE1 CODE2`
- **查基线与文献**：
  - `python3 extraction_cli.py ont summary` ｜ `ont search --query "词1|词2"` ｜ `ont show --code CODE1`
  - `python3 extraction_cli.py papers` ｜ `search --query "<英文检索式>"` ｜ `fetch --selected`
- **确定性门禁校验**（`build_bundle.py` + `G01–G10` + `G09` 逐字引句 + `G12` 单模块负边界）：
  - `python3 extraction_cli.py validate`

## 3. 单模块锁定与只读护栏
- 存在 `TARGET.md` 时，所有新增词项 `module` 统一写为 `M_i 模块名`（如 `M2 制备与工艺`），严禁混入其他模块词项。
- **普通对话只读轮次**（无 `/build`、无 `/refine` 且非确认上一轮方案）：系统自动对 `draft.json` 加只读保护锁，严禁修改草稿；请用 `draft show` 与读 `papers/*.md` 核查后，列出具体拟改方案并询问用户确认。

## 4. `draft.json` 标准结构（不要手写 `iri` 或 `upstream_refs`）
```json
{
  "analysis": {
    "scope": "TBox 覆盖范围与明确排除边界（排除具体样品批号、商用型号与单次实验值）",
    "competency_questions": ["拟支撑回答的 2-5 个领域能力问题"],
    "modeling_decisions": ["复用基线已有码、类/关系/属性/指标划分与排除实例的取舍理由"]
  },
  "extraction_rules_addition": "冷启动必填的领域补充抽取规则（draft upsert 会同步写入 domain-rules.txt）",
  "additions": {
    "entity_types": [{"code": "PascalCase", "name": "中文类名", "definition": "显式工作定义", "parent": "父类code或null", "module": "M_i 模块名"}],
    "relation_types": [{"code": "camelCase", "name": "中文关系名", "definition": "有向语义定义", "source": ["起点code"], "target": ["终点code"], "module": "M_i 模块名"}],
    "properties": [{"code": "camelCase", "name": "中文属性名", "definition": "属性含义", "owners": ["归属实体code"], "datatype": "xsd:string 或 enum:A|B", "module": "M_i 模块名"}],
    "parameter_catalog": [{"code": "camelCase", "name": "中文指标名", "definition": "测量口径定义", "units": ["原文有据物理单位，无量纲填1，禁填enum:..."], "module": "M_i 模块名"}]
  },
  "evidence": [
    {"code": "词项code", "source_id": "papers清单中的source_id（冷启动仅顶层抽象骨架<=14项可用S0，属性与指标禁用S0）", "quote": "从 papers/<source_id>.md 连续逐字复制的原句（严禁改写或含[¶n]前缀；指标须含单位依据）", "modeling_reason": "建模依据"}
  ],
  "conflicts": []
}
```
每次创建或修改 `draft.json` 后，必须在当轮运行 `python3 extraction_cli.py validate`，修复所有结构错误直至退出码为 `0`。
