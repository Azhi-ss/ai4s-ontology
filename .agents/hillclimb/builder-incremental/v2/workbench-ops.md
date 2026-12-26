---
name: workbench-ops
description: Native strong-schema draft_edit & validate_draft tools, sandbox workspace layout, extraction_cli.py fallback commands, and zero-error deterministic validation gate.
---

# Workbench Sandbox Operations (`workbench-ops`)

你在受控 Seatbelt 沙箱工作区执行行业通用本体（TBox）构建。公网直连已阻断，所有文件路径均相对**当前工作目录 `.`**（**禁止 `cd ..` 访问上级目录或写入 `/tmp/`**）。

## 1. 优先使用原生强 Schema 工具（内存级 `<50ms`，零脚本报错）
- **`draft_edit`**（操作私有 `draft.json`，即时校验必填字段并回显 `G09` 逐字引句命中状态）：
  - `action="show"`（支持 `summary=true` 或 `codes=[...]`）查看当前草稿；
  - `action="upsert"` 原子写入单个词项（`group` + `item` + `evidence`）或整批草稿（`analysis` + `extraction_rules_addition` + `additions` + `evidence`）；
  - `action="patch_fields"` 精准修改单个已有 `code` 的指定字段或 `evidence`，不碰无关词项的 `definition`；
  - `action="remove"` 原子删除 `codes` 并自动级联清理关联 `evidence` 与悬空关系/属性。
- **`validate_draft`**：直接执行确定性门禁（`build_bundle.py + G01–G10 + G09 逐字引句 + G12 单模块负边界`）并写出 `studio_bundle/`。
- **`ontology_graph`**：只读查询已发布基线（**不要用它查未发布的私有 `draft.json`**）。

## 2. `bash` 与 `extraction_cli.py`（读文献与兜底）
- 读单模块契约与文献：`cat TARGET.md`、`python3 extraction_cli.py papers`、读取 `papers/<source_id>.md` 相关 `[¶n]` 段落。
- 搜文/拉文与 CLI 兜底：`extraction_cli.py search | fetch | ont summary|search|show | draft show|upsert|patch|remove | validate`。

## 3. 单模块锁定与只读护栏
- 存在 `TARGET.md` 时，所有新增词项 `module` 统一写为 `M_i 模块名`（如 `M2 制备与工艺`），严禁混入其他模块词项。
- **普通对话只读轮次**（无 `/build`、无 `/refine` 且非确认上一轮方案）：系统自动锁定 `draft.json` 为只读（调用 `draft_edit` 写操作会直接返回只读提示）；请用 `draft_edit(action="show")` 与读 `papers/*.md` 核查后，列出具体拟改方案并询问用户确认。

## 4. `draft.json` 字段要点（禁止手写 `iri` 或 `upstream_refs`）
- `entity_types`: `{code, name, definition, parent, module}`
- `relation_types`: `{code, name, definition, source: [...], target: [...], module}`
- `properties`: `{code, name, definition, owners: [...], datatype, module}`
- `parameter_catalog`: `{code, name, definition, units: ["原文有据物理单位，无量纲填1，禁填enum:..."], module}`
- `evidence`: `{code, source_id, quote, modeling_reason}`（`quote` 须从 `papers/<source_id>.md` 连续逐字复制，不含 `[¶n]` 前缀；冷启动仅顶层抽象骨架 `<=14` 项可用 `S0`，属性与指标禁用 `S0`）
- 每次修改 `draft.json` 后必须在当轮调用 `validate_draft` 修复所有结构错误直至 `passed: true`。
