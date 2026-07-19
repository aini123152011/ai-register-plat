# GitHub Actions 自动构建镜像

## 可以吗？

**可以。** 仓库已提供：

| Workflow | 作用 |
|----------|------|
| `.github/workflows/ci.yml` | PR/push：pytest + PR 上 API 镜像冒烟构建（不推送） |
| `.github/workflows/docker-publish.yml` | main/tag/手动：多架构构建并推送 `rmf-api` / `rmf-captcha` |

构建上下文为 **`register-machine` 目录**（含 `vendor/`），不依赖仓库外路径。

---

## 镜像名（默认 GHCR）

假设仓库为 `OWNER/REPO`：

```text
ghcr.io/owner/repo/rmf-api:latest
ghcr.io/owner/repo/rmf-api:v1.0.0
ghcr.io/owner/repo/rmf-api:sha-xxxxxxx

ghcr.io/owner/repo/rmf-captcha:latest
ghcr.io/owner/repo/rmf-captcha:v1.0.0
```

---

## 触发方式

1. **push `main` / `master`** → 测完后推送 `latest` + `sha-xxx`  
2. **push tag `v*`**（如 `v1.2.0`）→ 推送 `v1.2.0` + `latest`  
3. **Actions → docker-publish → Run workflow**  
   - 可关 captcha 构建（省时间）  
   - 可改 `api_platforms` / `captcha_platforms`  
   - `push=false` 时仅适合单架构本地 load（CI 上一般保持 true）

---

## 需要配置的 Secrets / Variables

### 必有（GHCR）

无需额外 Secret：`GITHUB_TOKEN` 自动有 `packages: write`（workflow 已声明 permissions）。

首次拉取私有 GHCR 包需登录：

```bash
echo $CR_PAT | docker login ghcr.io -u USERNAME --password-stdin
```

仓库 **Package settings** 里可将 `rmf-api` / `rmf-captcha` 设为 Public。

### 可选：Docker Hub

| Secret | 说明 |
|--------|------|
| `DOCKERHUB_USERNAME` | Docker Hub 用户名 |
| `DOCKERHUB_TOKEN` | Access Token |

| Variable | 说明 |
|----------|------|
| `DOCKERHUB_REPO_PREFIX` | 如 `myuser` 或 `myorg`，镜像变为 `prefix/rmf-api` |

### 可选：构建代理（captcha 拉 GitHub/AMO）

| Variable 或 Secret | 说明 |
|--------------------|------|
| `BUILD_HTTP_PROXY` | 构建期 HTTP 代理 |
| `BUILD_HTTPS_PROXY` | 构建期 HTTPS 代理 |

### 可选：Captcha 架构

| Variable | 默认 | 说明 |
|----------|------|------|
| `CAPTCHA_PLATFORMS` | `linux/amd64` | 设为 `linux/amd64,linux/arm64` 尝试双架构（需 Camoufox 有 arm 包） |

API 默认 **`linux/amd64,linux/arm64`**。

---

## 本地等价命令

```bash
cd register-machine

# 仅 API 双架构（需 login + buildx）
docker buildx build --platform linux/amd64,linux/arm64 \
  -f deploy/Dockerfile.api -t ghcr.io/OWNER/REPO/rmf-api:dev --push .

# Captcha（大，建议代理）
docker buildx build --platform linux/amd64 \
  -f deploy/Dockerfile.captcha \
  --build-arg HTTP_PROXY=http://127.0.0.1:10808 \
  --build-arg HTTPS_PROXY=http://127.0.0.1:10808 \
  -t ghcr.io/OWNER/REPO/rmf-captcha:dev --push .
```

或使用 `deploy/build-multiarch.sh`。

---

## Camoufox 版本策略（当前：**每次最新**）

- **不 pin** Camoufox / UBO 版本。  
- 构建执行：`camoufox sync` + `camoufox fetch`（库当前渠道最新）+ AMO `ublock-origin/latest.xpi`。  
- Workflow 传入 `CACHEBUST=$GITHUB_SHA-$RUN_ID`，避免 Docker/GHA 层缓存复用旧浏览器。  
- 构建日志中会打印 `camoufox_version` / 路径，便于对照「这次镜像用的是哪一版」。  

本地强制重新拉取：

```bash
docker build -f deploy/Dockerfile.captcha \
  --build-arg CACHEBUST=$(date +%s) \
  --build-arg HTTP_PROXY=http://127.0.0.1:10808 \
  --build-arg HTTPS_PROXY=http://127.0.0.1:10808 \
  -t rmf-captcha:local .
```

## 注意

1. **`rmf-captcha` 构建很慢、很大**（Camoufox + UBO bake），job 超时约 180 分钟。  
2. 若 AMO/GitHub 在 Actions 中失败，配置 `BUILD_HTTP(S)_PROXY` 指向可达代理。  
3. **PR 默认不推镜像**，只跑测试 + API 单架构构建验证 Dockerfile。  
4. 仓库根必须是 **`register-machine` 内容**（含 `vendor/`）。若 monorepo 把本项目放在子目录，需在 workflow 加 `defaults.run.working-directory` 或把 workflow 放到真实 git 根并改 `context`。  
5. Grok2API 可忽略；不影响镜像构建。  
6. 「每次最新」意味着**不同构建之间浏览器可能行为变化**；若线上回归，到构建日志查当次 `camoufox_version`。

---

## 使用构建出的镜像

```yaml
# 示例
services:
  captcha:
    image: ghcr.io/OWNER/REPO/rmf-captcha:latest
    shm_size: "1gb"
    security_opt: ["seccomp:unconfined"]
  api:
    image: ghcr.io/OWNER/REPO/rmf-api:latest
    ports: ["8788:8788"]
    environment:
      RMF_CAPTCHA_URL: http://captcha:5072
      RMF_CAPTCHA_MODE: inline
    volumes:
      - ./data:/data
```

更完整的 compose 见 `deploy/docker-compose.yml`。
