<div align="center">

<img src="./frontend/public/logo.svg" alt="AI4S Ontology Logo" width="76" height="76" />

# AI4S Ontology

**科学智能领域本体构建、图谱审视与受控演进平台**

[简体中文](./README.md) · [English](./README_EN.md)

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-296b68?style=flat-square)](#快速启动)
[![React 18 + Vite](https://img.shields.io/badge/Frontend-React%2018%20%2B%20Vite-296b68?style=flat-square)](#核心技术栈)
[![AntV G6 5](https://img.shields.io/badge/Graph-AntV%20G6%205-b57750?style=flat-square)](#2-交互式本体图谱scholarly-atlas--antv-g6)
[![Docker + bwrap](https://img.shields.io/badge/Sandbox-Seatbelt%20%2F%20bwrap%20%2F%20Docker-5c6b66?style=flat-square)](#docker-与团队部署按-git-tag-发布回滚)

</div>

---

**AI4S Ontology** 面向科学智能（AI for Science）与材料工程团队，提供从**顶层科学本体骨架（M1–M8）**、**多领域交互式图谱审视**、**文献循证双智能体协同**到**双仓物理分离与受控发版治理**的一体化 TBox 工程平台。全站采用克制端庄的 **Scholarly Atlas** 视觉体系（暖宣纸画布 `#f4f1ea` · 象牙面板 `#fffcf6` · 青瓷主色 `#296b68` · 古铜强调 `#b57750`）。

## 界面预览

### 全景本体骨架（Panorama V1.0 · `M1–M8`）
![AI4S Ontology 全景本体骨架](./docs/images/panorama-m1-m8.png)

### 交互式本体图谱（Scholarly Atlas & AntV G6）
![AI4S Ontology 交互式本体图谱](./docs/images/ontology-atlas-g6.png)

### 双智能体工作区（文献建本体 & 循证知识问答）
![AI4S Ontology 双智能体工作区](./docs/images/dual-agent-workspace.png)

---

## 系统架构

平台严格遵循 **双仓物理分离（Dual-Repo Separation）** 与 **沙箱最小权限隔离**：通用平台代码仓（`ai4s-ontology`）仅承载通用引擎、UI 与校验契约，领域本体资产、专属抽取规则及 Git 版本标签独立沉淀在外部数据仓（`ai4s-ontology-data`）。

```mermaid
flowchart LR
    subgraph Client["前端工作台 (React 18 + TypeScript + AntV G6)"]
        UI1["全景骨架 (Panorama V1.0 M1-M8)"]
        UI2["本体图谱 (Scholarly Atlas & Inspector)"]
        UI3["双智能体 (QA Split Canvas & Builder)"]
        UI4["变更与发版 (Diff & Release Center)"]
    end

    subgraph Backend["FastAPI 后端服务 (Python 3.12 + SQLite WAL/FTS5)"]
        Auth["团队认证 (scrypt + HMAC Cookie)"]
        Meta["元模型与门禁 (Meta-Schema & StructuralGate)"]
        Gov["治理与发版引擎 (Governance & Git Tagging)"]
        Harness["双智能体引擎 (Session Isolation + OS Sandbox)"]
        Export["离线编译器 (Zero-Link Offline HTML)"]
    end

    subgraph Storage["双仓物理分离存储"]
        DataRepo["领域资产数据仓 (ai4s-ontology-data)"]
        Corpus["只读论文库 (External Paper Corpus)"]
        StateDB["索引与审校状态 (.workbench/state.sqlite3)"]
    end

    Client --> Auth
    Auth --> Meta
    Auth --> Gov
    Auth --> Harness
    Meta --> Export
    Gov --> DataRepo
    Gov --> StateDB
    Harness --> DataRepo
    Harness -. "按清单受控只读" .-> Corpus
```

---

## 四大核心能力

### 1. 全景本体骨架（Panorama V1.0 `M1–M8`）
- **客观域与认知域正交解耦**：顶层严格划分为 `OnticDomain`（**M1 成分与配方 → M2 制备与工艺 → M3 多尺度结构 → M4 本征性能 → M5 服役表现**）与 `EpistemicDomain`（**M6 工具与手段 → M7 认知活动 → M8 观测数据**）两层正交骨架。
- **`(材料领域 × 单模块)` 坐标体系**：支持跨材料体系（钢铁、铝合金、磷酸铁锂及后续任意新领域）按模块挂载卡片与顶层标准对照（CHAMEO / SOSA / Pure L0），并显式保留未建模块空态，防止概念越界混杂。

### 2. 交互式本体图谱（Scholarly Atlas & AntV G6）
- **正交继承树与全图关系双视图**：基于 **AntV G6 5** 渲染类层级继承谱系、本类/继承属性卡片及实体关系拓扑，支持按 M1–M8 模块与子模块实时筛选。
- **跨模块共用对象与术语审视器（`AtlasTermInspector`）**：右侧面板集中呈现词项定义、建模理由、外部标准 IRI 对齐（如 EMMO）、逐字文献证据锚点（DOI + 页码/段落定位）以及原文段落/原版 PDF 抽屉预览，并支持一键「就该节点提问」或「针对节点提改」。

### 3. 双智能体极简引擎（Dual-Agent Harness）
- **会话并发隔离与操作系统级沙箱**：每个会话按 `session_id` 独立隔离工作区，命令执行在 macOS **Seatbelt** 或 Linux/Docker **bubblewrap (`bwrap`)** 断网沙箱内运行，敏感凭据与未计入文献严格不出边界。
- **科学问答智能体（Knowledge QA）**：采用「左阅读流 + 右三切画板（证据卡片 / 图谱定位 / 文献阅读器）」分栏交互，以本体图谱作为隐身检索骨架并支持受控联网学术检索，回答严格绑定可核验出处，无据拒答。
- **文献建本体智能体（Ontology Builder）**：按需加载领域建模 Skills，支持 `/search`（文献检索与筛选）→ `/build`（先确认建模方案再落草稿）→ `/refine`（分层审校与修订）闭环，产出结构化 `TopicDraftBundle` 进入正式治理队列。

### 4. 双仓物理分离与受控治理发版（Governance & Dual-Repo）
- **代码与资产物理隔离**：通用平台代码仓（`ai4s-ontology`）与领域资产数据仓（`ai4s-ontology-data`）通过 `ONTOLOGY_DATA_DIR` 解耦；新增领域无需修改平台代码。
- **确定性结构门禁与受控发版**：支持 `subgraph_upsert` 增量并表与 `full_snapshot` 全量对账、自动变基（Rebase）、六项核心确定性 `StructuralGate` 结构与逐字证据校验；领域负责人批准发版后自动在数据仓落盘不可变快照并创建 `git tag <domain>/<version>`。
- **零外链离线 HTML 导出**：任意发布版或草稿可一键编译为完全自包含的单文件离线本体图谱快照，断网环境亦可直接打开浏览。

---

## 核心技术栈

| 层级 | 技术选型 |
| --- | --- |
| **前端** | React 18 · TypeScript 5 · Vite 5 · AntV G6 5 · KaTeX · Scholarly Atlas CSS Tokens |
| **后端** | Python 3.12 · FastAPI · Pydantic v2 · SQLite (WAL + FTS5) · Uvicorn |
| **安全与隔离** | `scrypt` 密码哈希 + HMAC-SHA256 `HttpOnly` Cookie · macOS Seatbelt / Linux `bubblewrap` 沙箱 |
| **部署与反代** | Multi-arch Docker (`linux/amd64`, `linux/arm64`) · Caddy 2（零缓冲 SSE 透传）· Git Tag 发布脚本 |

---

## 仓库目录结构

```text
ai4s-ontology/
├── backend/                     # FastAPI 后端与核心领域引擎
│   ├── pyproject.toml           # Python 包定义 (ai4s-ontology)
│   ├── workbench/
│   │   ├── main.py              # 应用入口、API 路由与同源静态托管
│   │   ├── auth.py              # 团队账号认证、角色鉴权与限流
│   │   ├── config.py            # 环境变量与目录平滑回退配置
│   │   ├── meta_schema/         # 元模型契约、Atlas V1 分类、结构门禁与离线 HTML 编译
│   │   ├── governance/          # 快照存储、SQLite WAL/FTS5、提案/草案审校与 Git 发版
│   │   ├── extraction/          # 文献建本体智能体会话引擎、学术检索与沙箱调度
│   │   ├── qa_engine/           # 科学问答智能体、内存图谱工具、沙箱桥接与模型配置
│   │   └── plugin_host/         # TopicDraftBundle 导入器与按需加载的建本体 Skills
│   └── tests/                   # 后端单元测试与契约回归套件
├── frontend/                    # React + Vite + TypeScript 前端应用
│   ├── public/                  # 矢量徽标 (logo.svg) 与站点图标 (favicon.svg)
│   └── src/
│       ├── components/          # 全景、AntV G6 图谱、双智能体、登录门禁与发版中心
│       └── styles/              # Scholarly Atlas 统一设计 Token 与模块化样式
├── e2e/                         # Playwright 端到端验收测试套件
├── docs/                        # 架构蓝图、部署指南、ADR 与界面实拍图
├── Dockerfile                   # 多架构生产镜像 (含 bwrap 与 poppler-utils)
├── docker-compose.yml           # 单机双容器编排 (ai4s-ontology + Caddy)
├── deploy.sh                    # 基于 Git Tag 的一键部署与回滚脚本
└── Makefile                     # 常用开发、构建与测试快捷命令
```

---

## 快速启动

### 前置依赖
- Python `>= 3.11`（推荐 `3.12` + `uv`）
- Node.js `>= 20`（推荐 `22`）
- `poppler-utils`（`pdftotext`，用于 PDF 文献解析）与 `ripgrep`（`rg`）

### 本地开发与启动

```bash
# 1. 克隆平台代码仓
git clone https://github.com/Azhi-ss/ai4s-ontology.git
cd ai4s-ontology

# 2. 安装后端虚拟环境、前端及 E2E 依赖
make install

# 3. （可选）若尚未准备数据仓，可从只读材料目录幂等初始化独立数据仓
backend/.venv/bin/python -m workbench.cli bootstrap-data \
  --materials-dir /path/to/materials \
  --data-dir /path/to/ai4s-ontology-data

# 4. 构建前端产物并启动同源全栈服务（本地单人开发默认免登录）
make build
ONTOLOGY_DATA_DIR=/path/to/ai4s-ontology-data \
  backend/.venv/bin/uvicorn workbench.main:app --host 127.0.0.1 --port 8000
```

> **配置文件目录兼容性**：服务端模型配置与检索配置优先读取环境变量 `ONTOLOGY_CONFIG_DIR`，未设置时默认优先查找 `~/.ai4s-ontology/`，若不存在则自动回退读取旧目录 `~/.ontology-workbench/`；默认同级数据目录亦优先查找 `../ai4s-ontology-data` 并平滑兼容旧目录名。

---

## 测试与验收

```bash
# 前端 TypeScript 类型检查与生产构建
npm --prefix frontend run build

# 后端全量单元测试与契约测试
make test
# 或：backend/.venv/bin/python -m pytest backend/tests -v

# Playwright 全链路端到端验收（独立隔离端口，不影响运行中服务）
make e2e
```

---

## Docker 与团队部署（按 Git Tag 发布/回滚）

开启 `WORKBENCH_AUTH_ENABLED=true` 后，平台提供正式克制的团队登录页与内置账号体系（由领域负责人管理成员与权限，服务端模型密钥绝不下发浏览器）。

![AI4S Ontology 正式登录页](./docs/images/formal-login.png)

```bash
# 1. 首次运行：自动生成 .env（含随机管理员密码与签名密钥）
./deploy.sh

# 2. 编辑 .env，配置模型服务地址、密钥以及宿主机数据目录 HOST_DATA_DIR / HOST_CORPUS_DIR
$EDITOR .env

# 3. 按最新 Git Tag 构建镜像、拉起容器并执行 health 与 bwrap 沙箱 fail-closed 自检
./deploy.sh

# 4. 部署指定版本或快速回滚至上一个标签
./deploy.sh v1.1.0
```

完整部署拓扑、HTTPS 自动证书、容器沙箱排障与备份说明请参阅 [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md)。

## 相关文档

- [GLOSSARY.md](./GLOSSARY.md) — 领域词汇表与上下文边界
- [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) — 系统架构与双仓工程规范
- [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md) — 团队 Docker 部署与迁移指南
- [CHANGELOG.md](./CHANGELOG.md) — 版本变更记录
