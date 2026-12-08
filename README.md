# 行业本体工作台（Ontology Workbench）

跨行业通用受控本体治理（TBox）与结构化演进平台，严格遵循双仓物理分离架构（详见 [GLOSSARY.md](./GLOSSARY.md)、[docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) 与 [docs/adr/](./docs/adr/)）。

## 架构概览

1. **双仓物理分离（ADR 0009）**
   - **平台代码仓（本仓）**：承载跨行业通用的元模型校验、治理状态机、插件宿主与检索问答代码，不混入行业专属规则（`domain-rules.txt`）或大体积领域本体资产。
   - **本体资产数据仓（经 `ONTOLOGY_DATA_DIR` 挂载的独立 Git 仓）**：承载各领域 `OntologyBundle` 发布快照、`kg-ontology-1` 投影、`domain-rules.txt`、`stage-mapping.json`、`maturity.json`、文献证据及每次发版自动产生的 Git Commit 与 `<domain>/<version>` Tag；`.workbench/state.sqlite3` 写入数据仓 `.gitignore`。

2. **四大通用模块**
   - `backend/workbench/meta_schema/`：Pydantic v2 元模型契约、`kg-ontology-1` 双向转换器、`subgraph_upsert` / `full_snapshot` 补丁引擎、自动变基、六项确定性 `StructuralGate` 与零外链单文件离线 HTML 编译器。
   - `backend/workbench/governance/`：文件快照与 SQLite WAL+FTS5 存储、声明式 `StageMappingSpec` 成熟度映射与三源可核事实缺口提取、单负责人提改/批驳/变基/发版与 Git 自动打标。
   - `backend/workbench/plugin_host/`：`TopicDraftBundle` 契约、外部导出包（目录/ZIP/JSON）导入器、静态兜底挂载器与通用领域规则提示词组装器。
   - `backend/workbench/qa_engine/`：与 `governance` 物理脱耦的 FTS5 全文检索、继承感知多跳路径走查，以及可选的有据 TBox 问答（无据严格拒答，不引入向量切片库）。

3. **前端工作台（`frontend/`）**
   - React + Vite + TypeScript + ECharts 5.6 实现的原生 Atlas 本体画布、全域成熟度矩阵视图、缺口与变更提案抽屉、议题草稿工作坊、审阅与发版 Diff 中心及多跳检索问答面板。

## 快速启动

```bash
# 1. 安装后端虚拟环境与前端/E2E 依赖
make install

# 2. 从只读材料目录幂等初始化独立本体资产数据仓
backend/.venv/bin/python -m workbench.cli bootstrap-data \
  --materials-dir /path/to/materials \
  --data-dir /path/to/ontology-workbench-data

# 3. 构建前端并启动同源全栈服务（默认 PORT 8000）
make build
ONTOLOGY_DATA_DIR=/path/to/ontology-workbench-data backend/.venv/bin/uvicorn workbench.main:app --host 127.0.0.1 --port 8000
```

## 测试与验收

```bash
# 后端单元测试与契约测试
make test

# Playwright 全链路端到端验收（覆盖 E2E-01 ~ E2E-05）
make e2e
```
