<div align="center">

<img src="./docs/assets/hero-atlas-desk.svg" alt="AI4S Ontology — Scholarly Atlas Drafting Desk" width="100%" />

<br/>

<img src="./frontend/public/logo.svg" alt="AI4S Ontology Logo" width="56" height="56" />

# AI4S Ontology

**把科学文献与工程规程，编纂成可溯源、可门禁、可发版的活体本体图谱**

[简体中文](./README.md) · [English](./README_EN.md)

`Panorama V1.0 (M1–M8)` · `Scholarly Atlas & AntV G6` · `Seatbelt / bwrap 双断网沙箱` · `双仓物理分离 & Git Tag 发版`

<br/>

<img src="./docs/assets/status-ledger.svg" alt="AI4S Ontology v1.1.0 平台状态台账" width="100%" />

</div>

## 🧭 四大工作区与双仓治理底座

不靠长篇文字堆砌概念，直接按平台真实运行切面看清全貌：

<table>
<tr>
<td width="50%" valign="top">
<a href="./docs/ARCHITECTURE.md"><img src="./docs/assets/card-panorama-m1-m8.svg" alt="Panorama V1.0 M1–M8 正交骨架" width="100%" /></a>
<br/><b>全景本体骨架 · Panorama V1.0</b> <sub><a href="./docs/ARCHITECTURE.md">架构</a> · <a href="./docs/images/panorama-m1-m8.png">实拍</a></sub>
<br/><sub>顶层将客观材料因果链 <code>OnticDomain (M1–M5)</code> 与实验认知观测链 <code>EpistemicDomain (M6–M8)</code> 正交解耦，支持按 <code>(材料领域 × 单模块)</code> 挂载图谱并对标 <code>CHAMEO / SOSA / Pure L0</code>，未建模块诚实保留空态。</sub>
</td>
<td width="50%" valign="top">
<a href="./docs/UI-SPEC.md"><img src="./docs/assets/card-atlas-g6.svg" alt="Scholarly Atlas 与 AntV G6 交互式图谱" width="100%" /></a>
<br/><b>交互式博物图谱 · Scholarly Atlas &amp; AntV G6</b> <sub><a href="./docs/UI-SPEC.md">视觉规范</a> · <a href="./docs/images/ontology-atlas-g6.png">实拍</a></sub>
<br/><sub>基于 AntV G6 5 呈现正交继承谱系树、本类/继承属性卡与关系拓扑；右侧 <code>AtlasTermInspector</code> 聚合建模理由、<code>EMMO</code> 标准对齐、DOI 逐字引句与原版 PDF 阅读抽屉，支持原地追问或提改。</sub>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<a href="./docs/EXTRACTION-SPEC.md"><img src="./docs/assets/card-builder-agent.svg" alt="AGENT 01 文献建本体智能体" width="100%" /></a>
<br/><b>文献建本体智能体 · AGENT 01</b> <sub><a href="./docs/EXTRACTION-SPEC.md">抽取规范</a> · <a href="./docs/images/dual-agent-workspace.png">实拍</a></sub>
<br/><sub>强制锁定单模块会话坐标，按需加载领域建模技能走通 <code>/search → /build → /refine</code> 闭环；内置 <code>G12</code> 模块负边界门禁剥离越界项，经分层结构审阅表确认后产出 <code>TopicDraftBundle</code>。</sub>
</td>
<td width="50%" valign="top">
<a href="./docs/EXTRACTION-SPEC.md"><img src="./docs/assets/card-qa-agent.svg" alt="AGENT 02 循证科学问答智能体" width="100%" /></a>
<br/><b>循证科学问答智能体 · AGENT 02</b> <sub><a href="./docs/EXTRACTION-SPEC.md">问答规范</a> · <a href="./docs/images/dual-agent-workspace.png">实拍</a></sub>
<br/><sub>采用「左阅读流 + 右三切研究画布（证据卡 / 图谱定位 / 原文 PDF）」分栏交互，以隐身 TBox 多跳骨架联动受控学术检索；经 <code>citations.json</code> 确定性核验，无据拒答，跨模块自动触发分流卡。</sub>
</td>
</tr>
<tr>
<td colspan="2" valign="top">
<a href="./docs/DEPLOYMENT.md"><img src="./docs/assets/card-dual-repo-governance.svg" alt="双仓物理分离、确定性门禁与容器部署拓扑" width="100%" /></a>
<br/><b>双仓物理分离、确定性门禁与按 Tag 受控发版</b> <sub><a href="./docs/ARCHITECTURE.md">双仓边界</a> · <a href="./docs/DEPLOYMENT.md">部署指南</a></sub>
<br/><sub>通用平台代码仓（<code>ai4s-ontology</code>）与独立领域资产仓（<code>ai4s-ontology-data</code>）经 <code>ONTOLOGY_DATA_DIR</code> 解耦，新增材料领域零代码改动；支持 <code>subgraph_upsert</code> 增量并表、自动变基与六项核心确定性 <code>StructuralGate</code> 门禁，批准发版自动落盘不可变快照、签发 <code>git tag &lt;domain&gt;/&lt;version&gt;</code> 并支持导出零外链单文件离线 <code>atlas.html</code>。</sub>
</td>
</tr>
</table>

<details>
<summary><b>📸 展开实机高清界面截图（全景骨架 · G6 图谱 · 双智能体广场 · 受控团队登录）</b></summary>
<br/>
<table>
<tr>
<td width="50%" valign="top">
<img src="./docs/images/panorama-m1-m8.png" alt="全景本体骨架实机截图" width="100%" />
<br/><sub><b>全景本体骨架</b> · <code>OnticDomain × EpistemicDomain</code> 正交关系对照</sub>
</td>
<td width="50%" valign="top">
<img src="./docs/images/ontology-atlas-g6.png" alt="交互式本体图谱实机截图" width="100%" />
<br/><sub><b>交互式博物图谱</b> · AntV G6 正交继承树与 <code>AtlasTermInspector</code> 证据锚点</sub>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="./docs/images/dual-agent-workspace.png" alt="双智能体入口广场实机截图" width="100%" />
<br/><sub><b>领域智能体工作台</b> · 建本体与知识问答双核心智能体入口</sub>
</td>
<td width="50%" valign="top">
<img src="./docs/images/formal-login.png" alt="受控团队账号登录页实机截图" width="100%" />
<br/><sub><b>受控团队账号登录</b> · 服务端托管模型密钥，集中管理成员权限</sub>
</td>
</tr>
</table>
</details>

## ⚡ 怎么起、怎么跑

团队服务器或 Mac mini（OrbStack）按 Git Tag 一键双容器部署与回滚：

```bash
./deploy.sh                  # 1. 首次运行自动生成 .env（随机管理员密码与 HMAC 签名密钥）
$EDITOR .env                 # 2. 填入服务端模型密钥以及 HOST_DATA_DIR / HOST_CORPUS_DIR
./deploy.sh                  # 3. 按最新 Git Tag 构建镜像、拉起容器并执行 health 与 bwrap 断网自检
./deploy.sh v1.1.0           # 4. 指定版本发布或一键回滚至历史标签
```

本地单人免登录开发（macOS 自动启用 Seatbelt 断网沙箱）与全链路验收：

```bash
make install                 # 安装 Python 3.12 虚拟环境、前端及 Playwright 依赖
make bootstrap               # （可选）从只读材料目录幂等初始化 ../ai4s-ontology-data
make build && make dev-backend
make test && make e2e        # 运行后端契约测试与独立端口 Playwright 全链路验收
```

- **受控访问与密钥隔离**：开启 `WORKBENCH_AUTH_ENABLED=true` 后采用受控团队账号登录（由领域负责人统一管理成员），服务端大模型与检索密钥绝不下发浏览器。
- **配置与目录平滑兼容**：配置目录优先读取 `ONTOLOGY_CONFIG_DIR` 或 `~/.ai4s-ontology/`（自动回退兼容 `~/.ontology-workbench/`）；同级数据与论文库默认优先查找 `../ai4s-ontology-data` 与 `../ai4s-ontology-corpus`。

<div align="center">
<br/>
<img src="./docs/assets/archival-strip.svg" alt="AI4S Ontology Archival Monograph Emblems" width="92%" />
<br/><br/>
<sub>翻底稿 → <a href="./GLOSSARY.md">领域词汇表 (GLOSSARY)</a> · <a href="./docs/ARCHITECTURE.md">系统架构蓝图</a> · <a href="./docs/EXTRACTION-SPEC.md">抽取与逐字核验规范</a> · <a href="./docs/UI-SPEC.md">前端视觉规范</a> · <a href="./docs/DEPLOYMENT.md">Docker 部署指南</a> · <a href="./docs/adr/">ADR 0001–0016</a> · <a href="./CHANGELOG.md">变更日志 (v1.1.0)</a></sub>
</div>

## 许可证

本**代码仓**（`ai4s-ontology`）自有代码按 **AGPL-3.0-only**（GNU Affero General Public License v3.0）开源，逐字全文见 [`LICENSE`](./LICENSE)；其中第三方组件的原始许可证与未确认再授权的部分见 [`NOTICE`](./NOTICE)。

**本体数据、论文原文与抽取快照不在这份代码许可证之内**：它们不在本仓，随独立的领域资产数据仓（`ai4s-ontology-data`）与 Git 外只读论文库（`ai4s-ontology-corpus`）单独管理与授权。
