#!/usr/bin/env bash
set -euo pipefail

# 按 Git 标签部署（tag-based deploy）：
#   ./deploy.sh            部署最新 v* 标签
#   ./deploy.sh v1.0.0     部署指定标签
#   回滚 = ./deploy.sh 上一个标签（构建后自动回到原分支）

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if ! command -v docker >/dev/null 2>&1; then
  echo "[error] 未找到 docker 命令。macOS 建议安装 OrbStack，Linux 请安装 Docker Engine。" >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "[error] Docker daemon 未运行。若在 macOS 使用 OrbStack，请先启动 OrbStack 后重试。" >&2
  exit 1
fi

gen_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$1"
  else
    python3 -c "import secrets; print(secrets.token_hex($1))"
  fi
}

if [[ ! -f .env ]]; then
  cp .env.example .env
  chmod 600 .env
  AUTH_SECRET="$(gen_secret 32)"
  INVITE_CODE="ONT-$(gen_secret 4 | tr '[:lower:]' '[:upper:]')"
  ADMIN_PASS="$(gen_secret 9)"

  python3 - "$AUTH_SECRET" "$INVITE_CODE" "$ADMIN_PASS" <<'PY'
import sys
from pathlib import Path

secret, invite, password = sys.argv[1:4]
p = Path(".env")
text = p.read_text(encoding="utf-8")
text = text.replace("WORKBENCH_AUTH_SECRET=", f"WORKBENCH_AUTH_SECRET={secret}", 1)
text = text.replace("WORKBENCH_INVITE_CODE=", f"WORKBENCH_INVITE_CODE={invite}", 1)
text = text.replace("WORKBENCH_ADMIN_PASSWORD=", f"WORKBENCH_ADMIN_PASSWORD={password}", 1)
p.write_text(text, encoding="utf-8")
PY

  echo "============================================================"
  echo "已首次生成 .env（请妥善保存以下初始凭据）："
  echo "  初始管理员账号 : admin"
  echo "  初始管理员密码 : ${ADMIN_PASS}"
  echo "  团队注册邀请码 : ${INVITE_CODE}"
  echo "============================================================"
  echo "请编辑 .env 填入 WORKBENCH_LLM_BASE_URL / WORKBENCH_LLM_API_KEY"
  echo "以及宿主机数据目录 HOST_DATA_DIR / HOST_CORPUS_DIR，然后再次运行："
  echo "  ./deploy.sh"
  exit 0
fi

# Load .env values safely for directory creation & status output
set -a
# shellcheck disable=SC1091
source .env
set +a

# ---- 按 Git 标签部署：检出标签后再构建镜像 ----
TAG="${1:-}"

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "[error] 工作区有未提交的改动，为避免覆盖请先处理：" >&2
  git status --short >&2
  exit 1
fi

echo "[tag] 拉取远端标签..."
git fetch --tags --prune origin >/dev/null 2>&1 || \
  echo "[warn] 拉取远端标签失败，使用本地已有标签。"

if [[ -z "$TAG" ]]; then
  TAG="$(git tag -l 'v*' --sort=-v:refname | head -n 1)"
fi

if [[ -z "$TAG" ]] || ! git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  echo "[error] 未找到可部署标签: ${TAG:-<latest>}" >&2
  echo "        可用标签：" >&2
  git tag -l 'v*' --sort=-v:refname | sed 's/^/          /' >&2
  exit 1
fi

# 构建基于标签源码，但保留在分支上，避免下次运行时用到标签里的旧版 deploy.sh。
PREV_BRANCH="$(git symbolic-ref --short -q HEAD || true)"
restore_head() {
  [[ -n "$PREV_BRANCH" ]] || return 0
  git checkout "$PREV_BRANCH" >/dev/null 2>&1 || true
}
trap restore_head EXIT

git checkout --detach "refs/tags/$TAG"
echo "[tag] 部署标签: $TAG ($(git rev-parse --short HEAD))"
echo "[tag] 回滚方式: ./deploy.sh <上一个标签>；构建后自动回到 ${PREV_BRANCH:-detached HEAD}"

HOST_DATA_DIR="${HOST_DATA_DIR:-./runtime-data}"
HOST_CORPUS_DIR="${HOST_CORPUS_DIR:-./runtime-corpus}"
WORKBENCH_HTTP_PORT="${WORKBENCH_HTTP_PORT:-8080}"

mkdir -p "$HOST_DATA_DIR" "$HOST_CORPUS_DIR"

echo "[1/3] 构建并启动 Ontology Workbench + Caddy..."
docker compose up -d --build

echo "[2/3] 等待服务健康检查通过..."
for i in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${WORKBENCH_HTTP_PORT}/api/v1/health" >/dev/null 2>&1; then
    echo "      健康检查通过。"
    break
  fi
  if [[ "$i" -eq 40 ]]; then
    echo "[error] 服务启动超时，最近日志如下：" >&2
    docker compose logs --tail=60 workbench >&2
    exit 1
  fi
  sleep 1
done

WORKBENCH_SANDBOX="${WORKBENCH_SANDBOX:-bwrap}"
if [[ "$WORKBENCH_SANDBOX" == "bwrap" ]]; then
  echo "[3/3] 校验容器内 Linux bubblewrap (bwrap) 沙箱..."
  if docker compose exec -T workbench bwrap --ro-bind / / --dev /dev --proc /proc --unshare-net -- true >/dev/null 2>&1; then
    echo "      bwrap 沙箱校验通过（QA 与在线建本体均启用容器内隔离）。"
  else
    echo "[error] 容器内 bwrap 沙箱自检失败，已中止部署（fail-closed）！" >&2
    echo "        请确认宿主机允许容器内 mount/net namespaces：" >&2
    echo "        1) macOS 请使用 OrbStack 或启用 Docker Desktop Linux VM 嵌套命名空间；" >&2
    echo "        2) Ubuntu 24.04+ 等开启严格 AppArmor 的 Linux 宿主机，请查看 docs/DEPLOYMENT.md 排查；" >&2
    echo "        3) 可运行 'docker compose exec -T workbench bwrap --ro-bind / / --dev /dev --proc /proc --unshare-net -- true' 查看详细内核错误。" >&2
    exit 1
  fi
else
  echo "[3/3] 跳过 bwrap 自检（当前 WORKBENCH_SANDBOX=${WORKBENCH_SANDBOX}）。"
fi

echo ""
echo "部署完成！"
echo "  本机访问 : http://127.0.0.1:${WORKBENCH_HTTP_PORT}"
echo "  查看日志 : docker compose logs -f workbench"
echo "  停止服务 : docker compose down"
