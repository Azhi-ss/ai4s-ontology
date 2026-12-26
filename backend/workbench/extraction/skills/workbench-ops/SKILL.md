---
name: workbench-ops
description: Sandbox workspace layout, extraction_cli.py atomic batch draft/ont/papers/validate commands, draft.json schema, and zero-error deterministic validation gate.
---

# Workbench Sandbox Operations (`workbench-ops`)

你在受控 Seatbelt 沙箱工作区执行行业通用本体（TBox）构建。公网直连已阻断，所有操作均在**当前工作目录 `.`** 内完成（**禁止 `cd ..`、禁止访问或写入 `/tmp/` 与工作区外路径**；无需反复 `cat` 长篇参考文档或 `grep` `extraction_cli.py`/`build_bundle.py` 源码）。

## 1. 工作区文件约定（全部位于当前目录 `.`）
- `baseline/ontology.json`：已发布基线（用 `ontology_graph` 工具或 `extraction_cli.py ont` 查询；禁改基线已有 `code`）。
- `TARGET.md`（单模块锁定 `M1–M8` 时自动挂载）：本模块范围、标准锚点与负边界红线。
- `domain-rules.txt`：领域抽取补充规则（冷启动必填；增量追加时保留已有规则）。
- `papers/<source_id>.md` 与 `literature-manifest.json`：带 `[¶n]` 段落号的已解析全文（**若 `papers/` 已有文件直接阅读，无需再跑 `fetch --selected`**）。
- `draft.json`：当前私有草稿（**查私有草稿一律用 `python3 extraction_cli.py draft show`，勿用 `ontology_graph` 查草稿词项**）。

## 2. `extraction_cli.py` 核心命令（批量建稿一次提交，禁止手搓 Python 脚本）
- **查看草稿**：`python3 extraction_cli.py draft show --summary` ｜ `draft show --code CODE1`
- **单次批量原子写稿（建稿首选，1 次提交全量 JSON，即时回显 `G09` 逐字引句命中状态）**：
  ```bash
  python3 extraction_cli.py draft upsert --stdin <<'JSON'
  {"analysis":{"scope":"...","competency_questions":["..."],"modeling_decisions":["..."]},"extraction_rules_addition":"","additions":{"entity_types":[...],"relation_types":[...],"properties":[...],"parameter_catalog":[...]},"evidence":[{"code":"...","source_id":"...","quote":"连续逐字原句","modeling_reason":"..."}],"conflicts":[]}
  JSON
  ```
- **局部精修单个词项**（保留无关词项 `definition` 零误改，即时回显 `G09`）：
  `python3 extraction_cli.py draft patch --code CODE --json '{"name":"新名","units":["°"],"evidence":{"source_id":"...","quote":"...","modeling_reason":"..."}}'`
- **原子删除词项**（级联清理关联 `evidence` 与悬空关系/属性）：
  `python3 extraction_cli.py draft remove --code CODE1 CODE2`
- **查基线与校验**：`extraction_cli.py ont summary|search|show` ｜ `extraction_cli.py papers` ｜ `extraction_cli.py validate`

## 3. 精炼建模、单模块锁定与只读护栏
- 聚焦用户要求的 4～10 个高价值核心词项，定义简洁（1～2 句），`quote` 取最短精确连续原句（不含 `[¶n]` 前缀）。
- 存在 `TARGET.md` 时，新增词项 `module` 统一写 `M_i 模块名`（如 `M2 制备与工艺`），严禁混入其他模块词项。
- **普通对话只读轮次**（无 `/build`、无 `/refine` 且非确认前轮方案）：系统自动对 `draft.json` 加只读保护锁，请核查后列出拟改方案并询问确认。

## 4. `draft.json` 必填字段（禁写 `iri` 或 `upstream_refs`）
- `entity_types`: `{code, name, definition, parent, module}`
- `relation_types`: `{code, name, definition, source:[...], target:[...], module}`
- `properties`: `{code, name, definition, owners:[...], datatype, module}`
- `parameter_catalog`: `{code, name, definition, units:["原文有据物理单位，无量纲填1，禁填enum:..."], module}`
- `evidence`: `{code, source_id, quote, modeling_reason}`（冷启动仅顶层抽象骨架 `<=14` 项可用 `S0`，属性与指标禁用 `S0`）
- 每次写入或修改 `draft.json` 后必须在当轮运行 `python3 extraction_cli.py validate` 至退出码 `0`。
