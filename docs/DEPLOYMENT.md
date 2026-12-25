# 行业本体工作台（Ontology Workbench）内部团队 Docker 部署指南

本文档面向团队内部部署与迁移（支持 **Linux x86_64/arm64** 与 **Apple Silicon Mac mini + OrbStack**），包含一键启动、团队账号体系、数据迁移与日常运维。

---

## 1. 架构概览

- **单机双容器（`docker-compose.yml`）**：
  - `workbench`：FastAPI + 编译后的 Vite 前端静态资源 + `uvicorn --workers 1`（保证 SQLite、本地 Git 治理仓与在线建本体全局锁一致性）。
  - `caddy`：反向代理（默认已关闭响应缓冲 `flush_interval -1`，保障 QA 与建本体 SSE 流式输出不卡顿；支持最大 100MB 文献上传）。
- **容器内沙箱隔离与最小权限**：
  - Linux 容器内自动启用 `bubblewrap (bwrap)` 替代 macOS Seatbelt，使用 `--unshare-net` 断网并通过按会话创建的 Unix Domain Socket 桥接联网检索与文献审校，**无需挂载 `docker.sock`、无需 `privileged`、不禁用默认 `seccomp` / `AppArmor`**。
  - `docker-compose.yml` 采用 `cap_drop: [ALL]` 后仅按最小必要授予 `SYS_ADMIN`（供 `bwrap` 在 Docker 默认 seccomp 下创建 mount/net namespace）与 `DAC_OVERRIDE`（兼容宿主机不同 UID 挂载的 `/data`、`/corpus`）。若在 Ubuntu 24.04+ 等开启严格 AppArmor 策略的 Linux 宿主机上 `deploy.sh` 的 `bwrap` 强制自检失败，请为 `workbench` 配置针对性 AppArmor 规则或在本地覆盖文件中按需放宽。
- **团队认证（1A 轻量内置账号）**：
  - 密码使用 Python 标准库 `scrypt` 加盐哈希存储在 `state.sqlite3` 的 `users` 表中；登录态采用 `HttpOnly` + `SameSite=Lax` 的 HMAC 签名 Cookie（14 天有效），内置 `token_version` 会话撤销机制（登出、改密、重置密码、角色变更或停用账号时旧 Cookie 立即失效返回 `401`），并对登录/注册接口启用滑动窗口限流（防止暴力撞库）。
  - **领域负责人 (`admin`)**：配置全局大模型与密钥、治理缺口/成熟度与审批发版、管理团队成员（建号/启停/改角色）、可查看全部会话。
  - **成员 (`member`)**：使用团队邀请码自助注册；可浏览图谱、开展 QA 问答与在线建本体、提交变更提案/草案；QA 与建本体会话按账号隔离，不可修改全局大模型配置或审批发版。

---

## 2. 一键启动（当前机器或 Linux 服务器）

### 前置依赖
- macOS（含 Mac mini）：安装并启动 [OrbStack](https://orbstack.dev/)（或 Docker Desktop）。
- Linux：安装 Docker Engine 与 `docker compose` 插件。

### 启动步骤

```bash
# 1. 首次运行：自动生成 .env 以及随机管理员密码、团队邀请码与签名密钥
./deploy.sh

# 2. 编辑 .env，填入服务端大模型地址与 API Key，以及数据目录路径
#    WORKBENCH_LLM_BASE_URL=...
#    WORKBENCH_LLM_API_KEY=...
#    HOST_DATA_DIR=/path/to/ontology-workbench-data
#    HOST_CORPUS_DIR=/path/to/corpus
$EDITOR .env

# 3. 再次运行：构建镜像、启动服务并自检 health 与 bwrap 沙箱
./deploy.sh
```

打开浏览器访问 `http://<主机IP>:8080`（默认端口可通过 `.env` 中 `WORKBENCH_HTTP_PORT` 调整）。

---

## 3. 团队成员接入

1. 管理员使用 `.env` 中生成的初始账号（默认 `admin`）登录，点击右上角账号胶囊可随时修改密码，或在「成员管理」中手动建号、启停成员或升降角色。
2. 同事打开同一地址，切换到 **「邀请码注册」**，输入团队邀请码（`.env` 中 `WORKBENCH_INVITE_CODE`）即可自助创建 `member` 账号并登录。
3. **API Key 安全**：大模型密钥只保存在服务器 `.env`（或管理员在后端写入的配置文件）中，不会下发到任何成员浏览器；成员只能正常对话与抽取，无法修改全局密钥。

---

## 4. 迁移到 Apple Silicon Mac mini（OrbStack）

得益于多架构 `Dockerfile`（原生支持 `linux/arm64` 与 `linux/amd64`）和外挂宿主机数据目录，从当前机器迁到 Mac mini 只需 4 步：

1. **在新 Mac mini 安装 OrbStack 并克隆仓库**（保持同一分支或合并后的 `main`）：
   ```bash
   git clone <repo-url> ~/Projects/ontology-workbench
   cd ~/Projects/ontology-workbench
   ```
2. **拷贝数据仓与文献库**（建议停服后拷贝以保证 SQLite 与 Git 仓完整一致）：
   ```bash
   # 在原机器执行（把 <mac-mini> 替换为 Tailscale / 局域网主机名）
   rsync -avz --progress /Users/dp/Projects/ontology-workbench-data/ <mac-mini>:~/Projects/ontology-workbench-data/
   rsync -avz --progress /Users/dp/.orca/bots/ontology-workbench/corpus/ <mac-mini>:~/Projects/ontology-workbench-corpus/
   ```
3. **在 Mac mini 配置 `.env`**：
   将 `HOST_DATA_DIR` 和 `HOST_CORPUS_DIR` 指向上一步拷贝好的目录，并复制原 `.env`（保留同一个 `WORKBENCH_AUTH_SECRET` 可让已有登录 Cookie 无缝延续）。
4. **一键拉起**：
   ```bash
   ./deploy.sh
   ```
   容器镜像会自动按 Apple Silicon `arm64` 原生编译运行，性能接近宿主机。

### 局域网 / Tailscale / HTTPS 访问建议
- **团队内网 / Tailscale**：同事安装 Tailscale 后直接访问 `http://<mac-mini-tailscale-ip>:8080`（保持 `WORKBENCH_SITE_ADDRESS=:80`、`WORKBENCH_COOKIE_SECURE=false`）。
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

- **按标签部署（发布）**：`deploy.sh` 只按 Git 标签构建镜像，不再依赖手工打 bundle。
  ```bash
  ./deploy.sh              # 部署最新 v* 标签
  ./deploy.sh v1.0.0       # 部署指定标签
  ```
  脚本会先 `git fetch --tags`，要求工作区干净，然后 `git checkout --detach <tag>` 再 `docker compose up -d --build`，并在启动前打印当前部署的标签与提交；构建完成后会自动回到原来的分支。
- **回滚**：部署上一个标签即可（同样会重建镜像并做 health / bwrap 自检）：
  ```bash
  ./deploy.sh v0.9.3       # 换成上一个标签
  ```
- **备份数据**：所有状态（本体版本 Git 仓、SQLite 账号与审校记录、QA 会话、建本体会话）全部位于 `HOST_DATA_DIR`，文献原始文件位于 `HOST_CORPUS_DIR`。定期备份这两个目录即可完整恢复。
- **本地开发不受影响**：在宿主机直接运行 `make dev` / `pytest` 时，`WORKBENCH_AUTH_ENABLED` 默认为 `false`，保留原有单人免登录体验与 macOS Seatbelt 沙箱。
