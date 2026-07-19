# 部署方案（x86_64 + arm64）

## 0. 浏览器要不要打进镜像？

### 建议：**分两个镜像，浏览器单独 bake 进 captcha 镜像**

| 镜像 | 是否含 Camoufox | 体积量级 | 用途 |
|------|-----------------|----------|------|
| `rmf-api` | **否** | 小（约 200–400MB 级） | API + worker + UI |
| `rmf-captcha` | **是** | 大（约 1.5–3GB+ 级） | 仅 Turnstile 求解 |

**原因：**

1. API 可水平扩、频繁发版；浏览器很少变，分开可减小推送体积。  
2. amd64 / arm64 浏览器包不同，captcha 镜像必须 **分架构构建**。  
3. 也可用 volume 挂浏览器缓存（镜像更小，但首启慢、易坏）；生产更推荐 bake。

### 三种策略对比

| 策略 | 优点 | 缺点 | 推荐 |
|------|------|------|------|
| A. captcha 镜像 bake 浏览器 | 首启快、可复现 | 镜像大 | **生产默认** |
| B. 空镜像 + 启动时 fetch | 镜像小 | 首启慢、AMO/GitHub 易失败 | 仅开发 |
| C. 主机挂载 cache 卷 | 可跨容器复用 | 运维复杂、权限/路径坑 | 可选加速 |

---

## 1. 推荐拓扑

```text
                    ┌─────────────────┐
  Browser ─────────►│ rmf-api :8788   │
                    │ + admin UI      │
                    └────────┬────────┘
                             │ HTTP
              createTask     │
                    ┌────────▼────────┐
                    │ rmf-captcha     │
                    │ :5072 内网      │
                    │ Camoufox 池     │
                    └─────────────────┘
                             │
                    可选 HTTP 代理出口
```

- `rmf-captcha` **不要**映射公网，仅 compose 内部网络。  
- 协议访问 xAI 建议容器走 HTTP/SOCKS 代理（与本机 10808 同类）。  

---

## 2. 仓库内 Compose 布局（见 `deploy/`）

```text
deploy/
  Dockerfile.api
  Dockerfile.captcha
  docker-compose.yml
  docker-compose.proxy.yml   # 可选：注入代理
  .env.example
```

服务：

- `api`：`rmf-api`，端口 8788，挂载 `./data`  
- `captcha`：`rmf-captcha`，仅 expose 5072，`shm_size: 1gb`，`seccomp:unconfined`（Camoufox 常见需求）

环境要点：

```bash
RMF_CAPTCHA_MODE=inline
RMF_CAPTCHA_URL=http://captcha:5072
RMF_MAIL_MODE=legacy
RMF_PROXY_MODE=static   # 如需
```

---

## 2.1 GitHub Actions 自动构建

**支持。** 详见 [GITHUB_ACTIONS.md](GITHUB_ACTIONS.md)。

- `ci.yml`：测试 + PR 冒烟构建 API  
- `docker-publish.yml`：main/tag/手动 → 推送 GHCR（可选 Docker Hub）  
- API 默认 `linux/amd64,linux/arm64`  
- Captcha 默认 `linux/amd64`（可用 Variable `CAPTCHA_PLATFORMS` 扩展 arm）

## 3. 多架构构建（amd64 + arm64）

### 3.1 前提

- Docker Buildx  
- 能拉基础镜像与 GitHub release（建议构建机挂代理）  
- arm64 上 Camoufox 需确认官方提供对应 zip（无 arm 包时 captcha 仅发 amd64）

### 3.2 命令示例

```bash
cd register-machine

# 创建 builder（一次性）
docker buildx create --name rmf-multi --use || docker buildx use rmf-multi

# API（双架构，体积小）
docker buildx build \
  --platform linux/amd64,linux/arm64 \
  -f deploy/Dockerfile.api \
  -t your-registry/rmf-api:latest \
  --push .

# Captcha（浏览器 bake；按 Camoufox 是否提供 arm 包决定 platforms）
# 若 arm 有包：
docker buildx build \
  --platform linux/amd64,linux/arm64 \
  -f deploy/Dockerfile.captcha \
  -t your-registry/rmf-captcha:latest \
  --push .

# 若 arm 无官方 Camoufox：先只发 amd64
docker buildx build \
  --platform linux/amd64 \
  -f deploy/Dockerfile.captcha \
  -t your-registry/rmf-captcha:latest \
  --push .
```

### 3.3 Dockerfile.captcha 浏览器 bake 逻辑（**始终最新，不固定版本**）

构建阶段：

1. `pip install camoufox`（不 pin，跟 PyPI 兼容最新）  
2. `camoufox sync` + `camoufox fetch`（**当前渠道最新浏览器**）  
3. 下载 AMO **`ublock-origin/latest.xpi`** 解压到 `addons/UBO`  
4. `CACHEBUST` build-arg 每次变化 → bake 层不走旧缓存，保证真的重新拉  

```bash
# 本地强制刷新浏览器
docker build -f deploy/Dockerfile.captcha \
  --build-arg CACHEBUST=$(date +%s) \
  -t rmf-captcha:local .
```

运行阶段：

- `XDG_CACHE_HOME=/opt/browser-cache`（镜像内已 bake）  
- 启动：`python api_solver.py --browser_type camoufox --host 0.0.0.0 --port 5072`

### 3.4 API 镜像依赖

镜像内应包含（不要依赖宿主机路径）：

- `packages/*`、`providers/*`、`web/admin`  
- 协议依赖：`grok-build-auth/`、`moemail.py`、`sso_to_auth_json.py`、`proxy_pool.py`（从上级 Cracker 复制进 build context 或 monorepo 子目录 `vendor/`）  

---

## 4. 本机 Docker Compose 示例流程

```bash
cd register-machine
cp .env.example .env
# 编辑邮件/密钥/代理

docker compose -f deploy/docker-compose.yml up -d
# 管理台 http://127.0.0.1:8788/admin/
```

数据卷：

```text
./data  → /data   # sqlite、outputs
```

浏览器在 captcha 容器内，**不必**再挂 3GB zip，除非走策略 B/C。

---

## 5. 代理建议

| 场景 | 配置 |
|------|------|
| 协议访问 xAI | 任务 input `proxy` 或 `RMF_PROXY_URLS` |
| SSO device flow | 设置 `GROK2API_PROXY` / `GROK2API_XAI_PROXY`（flow 已支持注入） |
| captcha 访问 CF | 视网络；本机 Windows 曾需系统/代理可达外网 |
| 构建 fetch | `docker build --build-arg HTTP_PROXY=...` |

---

## 6. 安全

1. captcha **仅内网**  
2. 强 `RMF_SECRETS_KEY` + `RMF_ADMIN_BOOTSTRAP_PASSWORD`  
3. 生产 `RMF_AUTH_DISABLED=false`  
4. `.env` 不进镜像层（compose env_file / k8s secret）  
5. CPA management_key 仅存 DB 加密/脱敏展示  

---

## 7. 资源建议

| 服务 | CPU | 内存 | 备注 |
|------|-----|------|------|
| api | 1 | 512MB–1GB | worker 同进程可再加 |
| captcha thread=1 | 1–2 | 1–2GB | shm 1gb |
| captcha thread=2–4 | 2–4 | 2–4GB+ | 按并发 |

---

## 8. 与原 groklite 镜像关系

| | puritan3116/groklite8 | 本方案 |
|--|----------------------|--------|
| 形态 | 单体（api+盾+浏览器） | 拆分 api / captcha |
| 浏览器 | bake | captcha 镜像 bake |
| 多架构 | 视对方发布 | 自行 buildx |
| 管理/导出/CPA | 原项目内 | RMF 已覆盖主路径 |

可将 `rmf-captcha` 继续替换为「只跑原 turnstile-solver 的 slim 容器」，API 仍用 RMF。
