# AI4S Ontology 团队 Docker 部署指南

本文档面向团队部署与服务器迁移（支持 **Linux x86_64/arm64** 与 **Apple Silicon macOS + OrbStack**），包含一键启动、团队账号体系、数据迁移与日常运维。

---

## 1. 架构概览

- **单机双容器（`docker-compose.yml`）**：
  - `workbench`（容器名 `ai4s-ontology`）：FastAPI + 编译后的 Vite 前端静态资源 + `uvicorn --workers 1`（保证 SQLite、本地 Git 治理仓与在线建本体全局锁一致性）；内置 SSE 感知的 GZip 响应压缩（大体积 JSON/静态文本自动压缩，`text/event-stream` 流式响应零缓冲透传）。
  - `caddy`（容器名 `ai4s-ontology-caddy`）：反向代理，启用 `encode zstd gzip`，默认关闭响应缓冲（`flush_interval -1`）保障 QA 与建本体 SSE 实时输出，支持最大 100MB 文献上传。
- **容器内沙箱隔离与最小权限**：
  - Linux 容器内自动启用 `bubblewrap (bwrap)` 替代 macOS Seatbelt，使用 `--unshare-net` 断网并通过按会话创建的 Unix Domain Socket 桥接联网检索与文献审校，**无需挂载 `docker.sock`、无需 `privileged`、不禁用默认 `seccomp` / `AppArmor`**。
  - `docker-compose.yml` 采用 `cap_drop: [ALL]` 后仅按最小必要授予 `SYS_ADMIN`（供 `bwrap` 在 Docker 默认 seccomp 下创建 mount/net namespace）与 `DAC_OVERRIDE`（兼容宿主机不同 UID 挂载的 `/data`、`/corpus`）。若在 Ubuntu 24.04+ 等开启严格 AppArmor 策略的 Linux 宿主机上 `deploy.sh` 的 `bwrap` 强制自检失败，请为 `workbench` 配置针对性 AppArmor 规则或在本地覆盖文件中按需放宽。
- **单层内置网页认证与安全边界**：
  - 公网/团队部署统一采用单层内置网页认证（`WORKBENCH_AUTH_ENABLED=true`）：密码使用 Python 标准库 `scrypt` 加盐哈希存储在 `state.sqlite3` 的 `users` 表中；登录态采用 `HttpOnly` + `SameSite=Lax` 的 HMAC 签名 Cookie（`wb_session`，14 天有效），内置 `token_version` 会话撤销机制（登出、改密、重置密码、角色变更或停用账号时旧 Cookie 立即失效返回 `401`），并对认证接口启用滑动窗口限流。
  - 开启认证后，服务端默认关闭 `/docs`、`/redoc`、`/openapi.json` 的匿名/公开暴露，匿名访问白名单严格限定为前端静态壳与图标（`/`、`/index.html`、`/favicon.svg`、`/logo.svg`、`/assets/*`）、最小探活 `/api/v1/health`（仅返回 `{"status":"ok","auth_enabled":true}`，不泄露路径或密钥）以及认证接口（`/api/v1/auth/me`、`/login`、`/logout`，以及仅在配置 `WORKBENCH_INVITE_CODE` 时开放的 `/register`）；其余全部 `/api/*` 业务、语料、配置与导出接口在未登录时一律返回 `401`。
  - **边缘静态缓存协同**：默认 `Caddyfile` 不再叠加外层 HTTP `basic_auth` 弹窗，避免浏览器在静态资源请求上附带 `Authorization` 头导致 CDN / Cloudflare 边缘缓存持续 `BYPASS`。缓存策略由 FastAPI 按响应状态码精确下发（对 `200`/`304` 的带内容哈希 `/assets/*` 下发 `Cache-Control: public, max-age=31536000, immutable`，对 `200` 的 `/` 与 `/index.html` 下发 `Cache-Control: no-cache`，对 `200` 的 `/favicon.svg` 与 `/logo.svg` 下发 `Cache-Control: public, max-age=86400`），避免反代层无条件前置写头导致重复头或将 `404`/`502` 异常响应永久缓存。如需额外网关层口令保护，请参考 `Caddyfile` 注释，仅对非静态路径应用匹配器。
  - **领域负责人 (`admin`)**：配置全局大模型与密钥、治理缺口/成熟度与审批发版、管理团队成员（建号/启停/改角色）、可查看全部会话。
  - **成员 (`member`)**：由领域负责人开通账号；可浏览全景与本体图谱、开展 QA 问答与在线建本体、提交变更提案/草案；QA 与建本体会话按账号隔离，不可修改全局大模型配置或审批发版。

---

## 2. 一键启动（Linux 服务器或 macOS 主机）

### 前置依赖
- macOS（含 Apple Silicon 主机）：安装并启动 [OrbStack](https://orbstack.dev/)（或 Docker Desktop）。
- Linux：安装 Docker Engine 与 `docker compose` 插件。

### 启动步骤

```bash
# 1. 首次运行：自动生成 .env 以及随机管理员密码与签名密钥
./deploy.sh

# 2. 编辑 .env，填入服务端大模型地址与 API Key，以及数据目录路径
#    WORKBENCH_LLM_BASE_URL=...
#    WORKBENCH_LLM_API_KEY=...
#    HOST_DATA_DIR=/path/to/ai4s-ontology-data
#    HOST_CORPUS_DIR=/path/to/ai4s-ontology-corpus
$EDITOR .env

# 3. 再次运行：构建镜像、启动服务并自检 health 与 bwrap 沙箱
./deploy.sh
```

打开浏览器访问 `http://<主机IP>:8080`（默认端口可通过 `.env` 中 `WORKBENCH_HTTP_PORT` 调整）。

---

## 3. 团队成员接入

1. 管理员使用 `.env` 中生成的初始账号（默认 `admin`）登录，点击右上角账号胶囊可随时修改密码，或在「成员管理」中手动建号、启停成员或升降角色。
2. 团队成员使用管理员分配的用户名与密码，在 **AI4S Ontology** 登录页直接登录（前台仅提供受控登录入口，不开放公开注册）。
3. **API Key 安全**：大模型密钥只保存在服务器 `.env`（或管理员在后端写入的配置文件）中，不会下发到任何成员浏览器；成员只能正常对话与抽取，无法修改全局密钥。

---

## 4. 跨主机迁移（Linux / Apple Silicon）

得益于多架构 `Dockerfile`（原生支持 `linux/arm64` 与 `linux/amd64`）和外挂宿主机数据目录，将实例迁移至新服务器只需 4 步：

1. **在目标主机安装 Docker / OrbStack 并克隆仓库**：
   ```bash
   git clone https://github.com/Azhi-ss/ai4s-ontology.git ~/projects/ai4s-ontology
   cd ~/projects/ai4s-ontology
   ```
2. **拷贝数据仓与文献库**（建议停服后拷贝以保证 SQLite 与 Git 仓完整一致）：
   ```bash
   # 在原主机执行（将 <target-host> 替换为目标服务器地址）
   rsync -avz --progress /path/to/ai4s-ontology-data/ <target-host>:~/projects/ai4s-ontology-data/
   rsync -avz --progress /path/to/ai4s-ontology-corpus/ <target-host>:~/projects/ai4s-ontology-corpus/
   ```
3. **在目标主机配置 `.env`**：
   将 `HOST_DATA_DIR` 和 `HOST_CORPUS_DIR` 指向上一步拷贝好的目录，并复制原 `.env`（保留同一个 `WORKBENCH_AUTH_SECRET` 可让已有登录 Cookie 无缝延续）。
4. **一键拉起**：
   ```bash
   ./deploy.sh
   ```
   容器镜像会自动按目标主机架构（`arm64` 或 `amd64`）原生编译运行。

### 内网 / VPN / HTTPS 访问建议
- **团队内网 / 虚拟专网**：成员通过内网地址访问 `http://<server-ip>:8080`（保持 `WORKBENCH_SITE_ADDRESS=:80`、`WORKBENCH_COOKIE_SECURE=false`）。
- **自定义域名 + 自动 HTTPS**：在 `.env` 中设置：
  ```dotenv
  WORKBENCH_SITE_ADDRESS=ontology.your-domain.com
  WORKBENCH_HTTP_PORT=80
  WORKBENCH_HTTPS_PORT=443
  WORKBENCH_COOKIE_SECURE=true
  ```
  Caddy 会自动申请并续期 Let's Encrypt 证书。

---

## 5. 日常更新与备份

- **按标签部署（发布）**：`deploy.sh` 只按 Git 标签构建镜像，保障生产环境可追溯、可复现。
  ```bash
  ./deploy.sh              # 部署最新 v* 标签
  ./deploy.sh v1.1.0       # 部署指定标签
  ```
  脚本会先 `git fetch --tags`，要求工作区干净，然后 `git checkout --detach <tag>` 再 `docker compose up -d --build`，并在启动前打印当前部署的标签与提交；构建完成后会自动回到原来的分支。
- **回滚**：部署上一个标签即可（同样会重建镜像并做 health / bwrap 自检）：
  ```bash
  ./deploy.sh v1.0.0       # 换成上一个标签
  ```
- **备份数据**：所有状态（本体版本 Git 仓、SQLite 账号与审校记录、QA 会话、建本体会话）全部位于 `HOST_DATA_DIR`，文献原始文件位于 `HOST_CORPUS_DIR`。定期备份这两个目录即可完整恢复。
- **本地开发不受影响**：在宿主机直接运行本地开发服务或 `pytest` 时，`WORKBENCH_AUTH_ENABLED` 默认为 `false`，保留原有单人免登录体验与 macOS Seatbelt 沙箱。
