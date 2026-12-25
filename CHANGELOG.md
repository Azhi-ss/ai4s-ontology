# 变更日志（CHANGELOG）

## v1.0.0 — 2026-12-25

当前演示版（Demo）。平台功能已完整打通，供团队内部演示与试用。

- **元模型与画布**：Pydantic v2 元模型契约、`kg-ontology-1` 双向转换、补丁引擎与六项确定性 `StructuralGate`，前端 React + Vite + TypeScript + Atlas 本体画布（`.github/` 之外）。
- **治理与发版**：文件快照 + SQLite WAL/FTS5 存储，四共享工艺环节成熟度映射与缺口提取，单负责人提改 / 批驳 / 变基 / 发版并自动在数据仓打 Git 标签。
- **在线建本体与 QA**：`plugin_host` 外部导出包导入、静态兜底挂载；`qa_engine` FTS5 全文检索、继承感知多跳走查与有据 TBox 问答（无据严格拒答）。
- **部署**：`deploy.sh` 按 Git 标签部署，`docker-compose.yml` 单机双容器（`workbench` + `caddy`），容器内 `bubblewrap` 断网沙箱 fail-closed 自检。

对应提交 `28d7e98`（`style(releases): use atlas status tokens`）。

演示版数据与本体资产不在本仓，见独立数据仓 `ontology-workbench-data`。
