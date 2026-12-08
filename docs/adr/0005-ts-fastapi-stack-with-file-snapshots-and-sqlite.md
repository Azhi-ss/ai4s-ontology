---
status: accepted
---

# 采用 React/TypeScript 前端＋FastAPI 后端与 Git 友好的文件快照＋SQLite 存储

前端采用 `React + Vite + TypeScript + ECharts 5.6` 构建原生 Atlas 画布与结构化 Diff 审阅视图；后端采用 `Python FastAPI + Pydantic v2`，以便无缝衔接材料科学侧现有的 Python 构建与校验脚本（如后续到位的 ZIP01/02）。持久化放弃早期“浏览器 `localStorage` 过渡、后期迁 PostgreSQL”的双轨方案，直接一步到位采用**确定性不可变文件快照目录（存各版 `OntologyBundle`、标准导出 JSON、离线 HTML 与导入草稿归档，天然支持 Git 提交与打 Tag 同步至 DP GitLab）＋同机单文件 SQLite（WAL 模式，存草稿状态机、追加式审阅事件流、成熟度记录、缺口状态及 FTS5 全文检索索引）**，零外部运维依赖即可获得真实持久化与完整版本溯源。
