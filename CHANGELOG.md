# AI4S Ontology 变更日志（CHANGELOG）

## [v1.1.0] - 2026-12-26

品牌全面升级为 **AI4S Ontology**，完成正式视觉体系与文档体系重构。

- **品牌升级与全新矢量徽标**：
  - 全站界面、浏览器标题、离线单文件 HTML 导出与后端元数据统一更名为 **`AI4S Ontology`**（保留四项中文主导航与正文）。
  - 新增分子晶格 × 本体层级纯矢量徽标（`frontend/public/logo.svg`、`frontend/public/favicon.svg` 与零硬编码 hex 的 `BrandLogo.tsx` 组件）。
- **正式风格登录页重做**：
  - 按 Scholarly Atlas 视觉规范重做 `AuthGateScreen`：暖宣纸细网格背景、象牙白双框卡片、衬线主标题、密码显隐切换与优雅错误提示；移除前台自助注册切换入口，回归受控团队账号登录。
  - 同步优化 `AccountAndTeamModal` 账号与成员管理弹窗视觉与品牌文案。
- **全仓标识对齐与路径平滑兼容**：
  - 更新前端包名（`ai4s-ontology-frontend`）、后端包名（`ai4s-ontology`）、顶栏 GitHub 外链（`https://github.com/Azhi-ss/ai4s-ontology`）及 Docker/部署配置模板。
  - 专用配置目录升级为优先读取 `~/.ai4s-ontology/` 并自动回退兼容 `~/.ontology-workbench/`；默认同级数据/论文库目录优先查找 `ai4s-ontology-data` / `ai4s-ontology-corpus` 并自动回退旧路径。
- **中英双语文档体系重写**：
  - 全面重写简体中文主 [README.md](./README.md) 与英文版 [README_EN.md](./README_EN.md)，补充实拍高清界面截图与准确反映现行 Panorama V1.0 (`M1–M8`)、AntV G6 与双智能体架构的说明；同步刷新并脱敏 `GLOSSARY.md`、`docs/ARCHITECTURE.md` 与 `docs/DEPLOYMENT.md`。

## [v1.0.0] - 2026-12-25

当前演示版（Demo）。平台功能已完整打通，供团队内部演示与试用。

- **元模型与画布**：Pydantic v2 元模型契约、`kg-ontology-1` 双向转换、补丁引擎与六项确定性 `StructuralGate`，前端 React + Vite + TypeScript + Atlas 本体画布。
- **治理与发版**：文件快照 + SQLite WAL/FTS5 存储，四共享工艺环节成熟度映射与缺口提取，单负责人提改 / 批驳 / 变基 / 发版并自动在数据仓打 Git 标签。
- **在线建本体与 QA**：`plugin_host` 外部导出包导入、静态兜底挂载；`qa_engine` FTS5 全文检索、继承感知多跳走查与有据 TBox 问答（无据严格拒答）。
- **部署**：`deploy.sh` 按 Git 标签部署，`docker-compose.yml` 单机双容器（`workbench` + `caddy`），容器内 `bubblewrap` 断网沙箱 fail-closed 自检。

对应提交 `28d7e98`（`style(releases): use atlas status tokens`）。

演示版数据与本体资产不在本仓，见独立数据仓 `ai4s-ontology-data`。
