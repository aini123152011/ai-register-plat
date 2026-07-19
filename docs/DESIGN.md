# Register Machine Framework (RMF) — 完整设计方案

| 项 | 内容 |
|----|------|
| 项目路径 | `E:\LinuxDo\Cracker\register-machine` |
| 技术栈 | Python 3.12 |
| 状态 | 设计定稿，待 Phase 0 实现 |
| 关联 | 旧 groklite 解包代码位于上级目录，**不混写**；xAI 能力以 Provider 形式迁入 |
| 专项 | [CAPTCHA.md](CAPTCHA.md)（inline / fleet / vendor） |
| 规范 | [CODING_STANDARDS.md](CODING_STANDARDS.md)（实现与 Review 必读） |

---

## 0. 背景与动机

现有 `puritan3116/groklite8`（解包于上级目录）验证了：

- 协议注册 + 本地 Camoufox Turnstile + SQLite 管理台可行  
- 痛点：单体过大、站点逻辑与壳耦合、过盾启停散落主进程、难复用到第二站点  

本项目目标：

1. **通用注册机框架**（账号 / 任务 / 代理 / 邮箱 / 过盾 / 导出 / Admin）  
2. **站点 = Provider 插件**（第一个：xAI / Grok）  
3. **Captcha 三模式一等公民**：同机、独立机、远程打码  
4. **性能与扩展**：限流、池化、可观测；单机 SQLite 起步，接口按可分布式设计  

---

## 1. 设计目标与非目标

### 1.1 目标

| ID | 目标 | 验收直觉 |
|----|------|----------|
| G1 | Core 零站点知识 | core 源码搜不到 `accounts.x.ai` |
| G2 | 新站点可插拔 | 新增 `providers/foo` 无需改 API 路由核心 |
| G3 | Captcha 可切换 | 仅改配置即可 inline ↔ fleet ↔ vendor ↔ failover |
| G4 | 长任务异步化 | 注册返回 `job_id`，不阻塞 HTTP 数分钟 |
| G5 | 单机可跑 | 一个 compose 起 api(+worker)+可选 captcha |
| G6 | 可观测 | job_events + 指标（过盾耗时、失败码） |
| G7 | 可迁移 | Store 接口不绑死 SQLite |

### 1.2 非目标（第一版不做）

- 多租户 SaaS 计费  
- 微服务拆成十余服务  
- 自研反检测浏览器内核  
- 完美领域驱动的过度抽象  

### 1.3 设计宪法

1. Core 不包含任何具体网站 URL / sitekey / RPC 路径  
2. 副作用在边界（浏览器、子进程、文件系统仅 adapter）  
3. 长任务全是 Job  
4. 过盾与协议解耦（token 是字符串）  
5. 失败可归因（`error_code` + `stage` + events）  
6. 默认单机，接口按分布式长  
7. 性能靠限流与池，禁止盲加并发  
8. Provider 通过注册表加载，热插拔优先（至少进程启动时发现）  

---

## 2. 逻辑架构

```text
┌─────────────────────────────────────────────────────────────┐
│  Admin SPA (Vite + Vue3/React)                              │
└────────────────────────────┬────────────────────────────────┘
                             │ REST + SSE（可选）
┌────────────────────────────▼────────────────────────────────┐
│  rmf-api  (FastAPI)                                         │
│  auth · accounts · jobs · settings · exports · system       │
└───────────────┬─────────────────────────────┬───────────────┘
                │                             │
        ┌───────▼────────┐            ┌───────▼────────┐
        │  Job Runtime   │            │  Control Plane │
        │  workers       │            │  captcha health│
        │  rate limits   │            │  proxy report  │
        └───────┬────────┘            └────────────────┘
                │
        ┌───────▼────────────────────────────────────────┐
        │  Provider SPI                                   │
        │  register / relogin / probe / export_profiles   │
        └───────┬───────────────────┬────────────────────┘
                │                   │
     ┌──────────▼────────┐   ┌──────▼──────────────────┐
     │ Shared Ports      │   │ Infrastructure          │
     │ Captcha Mail Proxy│   │ Store Queue Config Log  │
     └───────────────────┘   └─────────────────────────┘
```

### 2.1 进程模型

| 进程 | 包/入口 | 职责 |
|------|---------|------|
| `rmf-api` | `rmf_api` | HTTP、鉴权、入队、查询 |
| `rmf-worker` | `rmf_worker` | 抢任务、调 Provider、写状态（可与 api 同进程） |
| `rmf-captcha` | `rmf_captcha_local` | 可选；本地/独立机浏览器过盾 |

```text
开发/一体:   api 内嵌 worker + 本机 captcha
生产扩缩:   api ×1 · worker ×N · captcha ×M · 或纯 vendor 无 captcha
```

---

## 3. 技术栈

| 层 | 选型 | 说明 |
|----|------|------|
| 语言 | Python 3.12+ | 与协议/Camoufox 生态一致 |
| 包管理 | uv + pyproject workspace | 锁文件、单仓多包 |
| API | FastAPI + Pydantic v2 + uvicorn | OpenAPI、异步 |
| 配置 | pydantic-settings | 类型化环境变量 |
| DB | SQLAlchemy 2 async + aiosqlite | 可换 asyncpg |
| 迁移 | Alembic | 表结构版本化 |
| 任务（默认） | DB 队列 + asyncio workers | 零外部依赖 |
| 任务（扩展） | ARQ / Dramatiq + Redis | 同一 Job 端口切换实现 |
| 协议 HTTP | curl_cffi / httpx（仅 Provider 内） | 指纹需求不出 Core |
| Captcha 服务 | Quart 或 FastAPI | YesCaptcha 兼容 |
| 浏览器 | Camoufox + patchright/playwright | 仅 captcha 镜像 |
| 前端 | Vite + Vue3（推荐）或 React | 通用后台 |
| 日志 | structlog 或 logging JSON | 带 job_id / provider |
| 指标 | prometheus_client（可选） | histogram + counter |
| 测试 | pytest + pytest-asyncio | fixture / fake ports |
| 容器 | multi-stage + compose profiles | app / captcha 分镜像 |

**刻意不用：** Celery（偏重）、Django（API 形态不优先）、Core 内直接起浏览器。

---

## 4. 仓库目录结构

```text
register-machine/
  README.md
  docs/
    DESIGN.md                 # 本文
    CAPTCHA.md                # Captcha 专项
  pyproject.toml              # workspace root（实现阶段添加）
  packages/
    rmf_core/                 # SPI、Job runtime、模型、配置
    rmf_store/                # SQLAlchemy 实现
    rmf_api/                  # FastAPI
    rmf_worker/               # Worker 入口
    rmf_captcha/              # Captcha Protocol + Router
    rmf_captcha_http/         # YesCaptcha 兼容客户端
    rmf_captcha_vendors/      # 远程厂商适配
    rmf_captcha_local/        # 浏览器池服务端（独立镜像）
    rmf_mail_moemail/         # 可选邮件适配（或放 adapters）
  providers/
    _template/                # 新站点脚手架
    xai/                      # 第一站点（自旧项目迁移）
    demo/                     # 假 Provider，测框架
  web/                        # Admin SPA
  deploy/
    Dockerfile.app
    Dockerfile.captcha
    docker-compose.yml
    docker-compose.fleet.yml  # 多 captcha 示例
  tests/
    core/
    captcha/
    providers/
  scripts/
    new_provider.py
```

上级旧代码路径（只读迁移源，不在本仓修改业务）：

```text
E:\LinuxDo\Cracker\
  register_lite_app.py
  grok_build_adapter.py
  turnstile-solver/
  grok-build-auth/
  ...
```

---

## 5. Provider SPI（可复用核心）

### 5.1 协议

```python
# rmf_core/provider.py（示意）
from typing import Protocol, Any
from rmf_core.types import JobContext, RegisterResult, ProbeResult, AccountDraft

class RegisterProvider(Protocol):
    id: str
    display_name: str
    capabilities: set[str]
    # e.g. {"register", "relogin", "oauth_export", "alive_check"}

    def input_schema(self) -> dict[str, Any]:
        """JSON Schema：Admin 动态渲染注册表单。"""
        ...

    async def probe(self, ctx: JobContext) -> ProbeResult:
        """可达性：页面、sitekey、依赖是否就绪。"""
        ...

    async def register(self, ctx: JobContext) -> RegisterResult:
        ...

    async def relogin(self, ctx: JobContext, account: AccountDraft) -> RegisterResult:
        ...

    async def check_alive(self, ctx: JobContext, account: AccountDraft) -> ProbeResult:
        ...

    def export_profiles(self) -> list[str]:
        """e.g. ["grok2api_auth", "sso_raw", "cpa"]"""
        ...
```

### 5.2 JobContext（依赖注入）

```python
@dataclass
class JobContext:
    job_id: str
    provider_id: str
    input: dict
    captcha: CaptchaSolver          # 实际为 Router
    mail: MailProvider
    proxy: ProxyPool
    store: AccountStore
    progress: Callable[[str, str], Awaitable[None]]  # stage, message
    check_cancel: Callable[[], None]
    secrets: Mapping[str, str]
    logger: Any
```

### 5.3 规则

| 允许 | 禁止 |
|------|------|
| 使用 ctx.* 端口 | 直接 subprocess 起 Camoufox |
| 站点常量放 `providers/<id>/` | 改全局 `os.environ` 影响其它 job |
| 记录站点 error_detail | import FastAPI 路由 |
| 使用 curl_cffi | 在 core 写死 URL |

### 5.4 发现机制

```text
entry_points 组: rmf.providers
# 或
providers/*/provider.py 约定 + 启动扫描
```

`GET /api/v1/providers` 列出已加载插件与 capabilities。

---

## 6. 共享端口（Ports）

### 6.1 Captcha

见 [CAPTCHA.md](CAPTCHA.md)。摘要：

```text
CaptchaRouter
  ├─ yescaptcha_http  (inline / fleet，可多 URL)
  ├─ yescaptcha_vendor / capsolver_vendor
  └─ fake
policy: priority | weighted | failover
```

### 6.2 Mail

```python
class MailProvider(Protocol):
    async def create_inbox(self, **kwargs) -> Inbox: ...
    async def wait_code(self, inbox: Inbox, *, pattern: str, timeout: float) -> str: ...
    async def close(self, inbox: Inbox) -> None: ...
```

实现：MoeMail、其它 HTTP 邮箱、后续 IMAP。配置为 `mail_profile`。

### 6.3 Proxy

```python
class ProxyPool(Protocol):
    async def acquire(self, *, sticky_key: str | None = None) -> ProxyLease: ...
    async def report(self, lease: ProxyLease, *, ok: bool, reason: str = "") -> None: ...
```

- 粘性：`sticky_key=job_id` 保证同 job 出口稳定  
- 坏代理降权 / 隔离  
- 策略：round_robin / random / least_errors  

### 6.4 Store

`AccountStore` + `JobStore` + `SettingsStore`；SQLAlchemy 实现放 `rmf_store`。

---

## 7. 数据模型

### 7.1 原则

- 通用列固定；**站点专有字段进 `profile_json` / `secret_blob`**  
- 密钥类字段加密存储（`SECRETS_FERNET_KEY` 或等价）  

### 7.2 表

**accounts**

| 列 | 说明 |
|----|------|
| id | UUID |
| provider_id | 如 `xai` |
| email | |
| status | 见状态机 |
| tags | JSON 数组 |
| secret_blob | 加密：password、sso、refresh… |
| profile_json | 站点扩展 |
| last_ok_at / last_error | |
| created_at / updated_at | |

**jobs**

| 列 | 说明 |
|----|------|
| id | UUID |
| provider_id | |
| type | register / relogin / alive / export |
| status | queued / running / succeeded / failed / cancelled |
| stage | probe / captcha / mail / protocol / export / … |
| message | 人类可读 |
| priority | |
| attempt / max_attempts | |
| input_json / result_json | |
| idempotency_key | 唯一，防重复提交 |
| worker_id | |
| cancel_requested | bool |
| created_at / started_at / finished_at | |

**job_events**

| 列 | 说明 |
|----|------|
| id | |
| job_id | |
| ts | |
| stage | |
| level | info / warn / error |
| message | |
| data_json | backend_id、elapsed_ms 等 |

**其它**

- `settings`：非密钥配置  
- `secrets`：加密配置项  
- `proxy_endpoints`  
- `mail_profiles`  
- `export_batches`  

### 7.3 状态机

**Account**

```text
new → registering → active ⇄ need_relogin → dead
                 ↘ failed
```

**Job**

```text
queued → running → succeeded
                 → failed
                 → cancelled
```

`running` 时 `stage` 细分进度。

### 7.4 SQLite 性能

```sql
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;
PRAGMA synchronous=NORMAL;
```

- 短事务；claim 用原子 `UPDATE ... WHERE status='queued'`  
- 写压力大时换 Postgres，**不改业务代码**（换 store 实现）  

---

## 8. Job Runtime 与性能

### 8.1 瓶颈排序

| 资源 | 策略 |
|------|------|
| 过盾浏览器 | 独立进程/机器；Router max_inflight；lazy pool |
| 站点风控 | Provider 级限流 + 代理质量 |
| 邮箱等待 | 异步 wait，不占满 worker 槽可不必要地 sleep 死循环 |
| SQLite 写 | WAL + 少写大 JSON 频繁更新可合并 |

### 8.2 并发旋钮

```text
global:
  max_inflight_jobs
per provider:
  max_parallel_register
  captcha_concurrency     # 建议 ≤ fleet 可过盾并行
  mail_concurrency
  min_interval_ms         # 抖动
captcha router:
  per-backend max_inflight
  global_max_inflight
```

### 8.3 关键实现点

1. Worker：asyncio；同步库 `asyncio.to_thread`  
2. Captcha 闸门与浏览器线程对齐  
3. **Token 临界区**：solve 成功后立即消费（CreateSession/注册），避免排队老化  
4. 取消：`cancel_requested`；captcha poll 可中断  
5. 背压：队列上限；超限拒绝或降级  
6. 熔断：Provider `probe` 连续失败则暂停接新注册  

### 8.4 指标

```text
jobs_inflight{provider,type}
jobs_completed{provider,type,result}
job_stage_seconds{provider,stage}
captcha_solve_seconds{backend}
captcha_fail_total{backend,reason}
proxy_bad_total
```

### 8.5 容量直觉

| 档位 | 建议 |
|------|------|
| 轻量 | captcha thread=1，jobs=2 |
| 中等 | captcha 2–4 或小 fleet，jobs=4–8，内存 4–8GB+ |
| 高 | captcha 独立扩 / 远程 vendor；worker 多进程；Postgres |

---

## 9. HTTP API（v1）

前缀：`/api/v1`。Admin 鉴权（session cookie + 密码 hash）。

### 9.1 Jobs

```text
POST   /jobs
  body: { provider, type, input, idempotency_key?, priority? }
  → { id, status }

GET    /jobs/{id}
GET    /jobs/{id}/events
GET    /jobs/{id}/stream          # SSE 可选
POST   /jobs/{id}/cancel
GET    /jobs?status=&provider=&limit=
```

### 9.2 Accounts / Export

```text
GET    /accounts?provider=
POST   /accounts/import
PATCH  /accounts/{id}
DELETE /accounts/{id}
POST   /exports
  body: { provider, profile, account_ids? | filter? }
```

### 9.3 Providers / System

```text
GET    /providers
GET    /providers/{id}/schema
GET    /system/health
GET    /system/captcha
POST   /system/captcha/reclaim
GET    /metrics                   # 可选 Prometheus
```

### 9.4 错误码（业务）

通用 `error_code`：

```text
captcha_fail | mail_timeout | protocol_blocked | proxy_dead
cancelled | validation_error | provider_unavailable | internal
```

---

## 10. Captcha 三模式（摘要）

完整见 [CAPTCHA.md](CAPTCHA.md)。

| 模式 | 配置要点 |
|------|----------|
| inline | `RMF_CAPTCHA_MODE=inline`，本机起 `rmf-captcha` |
| fleet | `FLEET_URLS=http://h1:5072,http://h2:5072`，加权/粘滞 create+poll |
| vendor | `VENDOR=yescaptcha` + key |
| failover | fleet 优先，失败转 vendor |

**镜像：**

- `rmf-app`：无浏览器  
- `rmf-captcha`：仅过盾服务  

**安全：** fleet 仅内网；vendor key 进 secrets；base_url 允许列表防 SSRF。

---

## 11. 前端 Admin

### 11.1 原则

- 与站点解耦：注册表单由 `providers/{id}/schema` 驱动  
- 第一版页面：登录、账号表、任务表、任务详情（events）、Captcha 状态、基础设置  

### 11.2 技术

- Vite + Vue3 + 轻量 UI 库  
- 或 React；不嵌入 20 万行单 HTML  

### 11.3 部署

- 构建产物由 `rmf-api` `StaticFiles` 挂载，或独立 nginx  

---

## 12. 配置体系

### 12.1 分层

| 前缀 | 范围 |
|------|------|
| `RMF_*` | 框架：端口、DB、并发、captcha 模式 |
| `PROVIDER_<ID>_*` | 站点专用（可选） |
| secrets 表 / 文件 | 密钥 |

### 12.2 关键 RMF 变量（草案）

```bash
RMF_HOST=0.0.0.0
RMF_PORT=8788
RMF_DATA_DIR=./data
RMF_DATABASE_URL=sqlite+aiosqlite:///./data/rmf.db
RMF_ADMIN_BOOTSTRAP_PASSWORD=
RMF_SECRETS_KEY=

RMF_MAX_INFLIGHT_JOBS=8
RMF_WORKER_EMBEDDED=1          # api 进程内嵌 worker

RMF_CAPTCHA_MODE=failover
RMF_CAPTCHA_URL=http://127.0.0.1:5072
RMF_CAPTCHA_FLEET_URLS=
RMF_CAPTCHA_VENDOR=yescaptcha
RMF_CAPTCHA_VENDOR_KEY=
```

---

## 13. 安全

| 项 | 要求 |
|----|------|
| 管理密码 | argon2/bcrypt hash |
| secret_blob | 应用层加密 |
| Captcha | 默认 127.0.0.1 或内网 |
| SSRF | 用户可控 URL 默认禁私网；captcha base 允许列表 |
| 日志 | 禁止打印 password、完整 sso、vendor key、完整 token |
| 容器 | 非 root；data 卷可写；captcha 需 shm  

---

## 14. 可观测与运维

- 结构化日志字段：`job_id, provider, stage, error_code, backend_id`  
- `rmf backup`：复制 DB + outputs  
- Health：API 活、DB 可写、captcha backends 摘要、最近失败率  
- 优雅关闭：停接新 job → 等待 inflight 超时 → 退出  

---

## 15. 测试策略

| 层 | 内容 |
|----|------|
| Core | Job 状态机、claim 并发、取消、信号量 |
| Captcha Router | fake backends、failover、熔断 |
| Provider 契约 | schema 合法、demo register 成功 |
| xAI 单测 | HTML fixture 测 sitekey scrape（无外网） |
| live | `@pytest.mark.live` 真网（CI 默认跳过） |

新 Provider 清单：

1. 实现 SPI  
2. `input_schema`  
3. demo/fake 路径或录制 fixture  
4. 一页 `providers/<id>/README.md`  

---

## 16. xAI Provider 迁移映射

| 旧模块（上级目录） | 新位置 |
|--------------------|--------|
| `grok-build-auth/xconsole_client/*` | `providers/xai/protocol/` |
| `grok_build_adapter.py` 注册/重登编排 | `providers/xai/provider.py`（变薄） |
| `moemail.py` / `proxy_pool.py` | 通用 adapters 包 |
| `turnstile-solver/` | `packages/rmf_captcha_local` |
| `register_lite_store.py` | `rmf_store` + profile_json |
| `register_lite_app.py` 路由 | `rmf_api` 通用 API |
| 导出 JSON 格式 | `providers/xai/export_*.py` **保持兼容** |

迁移原则：**先 adapter 包一层旧代码跑通，再逐步内聚重写协议文件**，避免大爆炸。

sitekey/url 规则（迁入 Provider 文档）：

- sitekey：注册页 scrape → fallback 常量  
- url：sign-up / sign-in 由 Provider 指定，不进 Core  

---

## 17. 部署

### 17.1 一体 compose（示意）

```yaml
services:
  rmf:
    image: rmf-app:latest
    ports: ["8788:8788"]
    env_file: [.env]
    environment:
      RMF_CAPTCHA_MODE: inline
      RMF_CAPTCHA_URL: http://127.0.0.1:5072
    volumes: ["./data:/data"]
    shm_size: "1gb"          # 若同容器跑 captcha
    # 或 depends_on captcha 且 CAPTCHA_URL 指向服务名

  captcha:
    image: rmf-captcha:latest
    # 仅内网
    expose: ["5072"]
    environment:
      CAPTCHA_THREADS: 2
    shm_size: "1gb"
    profiles: ["captcha"]
```

### 17.2 Fleet 示意

```text
worker 机器: RMF_CAPTCHA_MODE=failover
             RMF_CAPTCHA_FLEET_URLS=http://captcha-a:5072,http://captcha-b:5072
             RMF_CAPTCHA_VENDOR_KEY=...
captcha 机器: 只跑 rmf-captcha 镜像 ×2
```

---

## 18. 分期落地

### Phase 0 — 骨架（约 1 周）

- monorepo、rmf_core 模型与 SPI  
- SQLite JobStore + 内嵌 worker  
- demo Provider（假注册）  
- API：`POST/GET jobs`、health  
- **验收：** 本地提交 job → succeeded + events  

### Phase 1 — 共享能力（约 1–2 周）

- Captcha：HttpBackend + 一个 Vendor + Router（含 failover）  
- `rmf_captcha_local` 最小可跑（可先迁旧 solver）  
- Mail / Proxy 端口 + 至少一种实现  
- Admin 最小：任务列表  
- **验收：** 配置切换 inline/vendor；metrics 或日志可见 backend_id  

### Phase 2 — xAI Provider（约 2 周）

- 迁协议与导出  
- register / relogin  
- Docker 一体  
- **验收：** 与旧导出格式兼容的一次成功注册（测试环境）  

### Phase 3 — 硬化与复用（约 1 周）

- `new_provider.py` 模板  
- fleet compose 文档  
- 限流档位、备份命令  
- Provider 开发文档  
- **验收：** demo + xai 并存；第二站点模板可生成空壳  

### Phase 4 — 收尾

- 删除对旧巨型模块的运行时依赖  
- 性能基线记录  

---

## 19. 风险与缓解

| 风险 | 缓解 |
|------|------|
| xAI 改版导致协议失效 | scrape + fixture 测试；协议仅 Provider 内 |
| 本地过盾成功率波动 | fleet 扩容；vendor failover |
| SQLite 锁 | WAL；少大事务；预留 Postgres |
| 抽象过度延误交付 | Phase 0 必须跑通 demo；禁止一期多厂商堆满 |
| 旧代码迁移范围失控 | 先包后拆；导出格式兼容优先 |

---

## 20. 成功标准（项目级）

1. 无 xAI 依赖下，demo Provider 全链路可演示框架  
2. 同一 Worker 代码，配置即可使用 inline / fleet / vendor  
3. 新增站点只需 `providers/<id>` + 依赖声明  
4. 单机 compose 可部署；文档含 fleet 拓扑  
5. 关键路径有测试；live 测试可选  

---

## 21. 文档索引与下一步

| 文档 | 内容 |
|------|------|
| 本文 DESIGN.md | 总架构与分期 |
| CAPTCHA.md | 过盾三模式细节 |
| CODING_STANDARDS.md | 代码编写规范（边界/类型/错误/测试） |
| README.md | 项目入口 |

**下一步（实现，需你另行确认开工）：**

1. 初始化 uv workspace 与 `packages/rmf_core`  
2. 实现 Job 状态机 + demo Provider  
3. 接入 CaptchaRouter 与配置  
4. 再迁 xAI  

---

## 22. 修订记录

| 日期 | 说明 |
|------|------|
| 2026-07-19 | 初稿：Python RMF、Provider SPI、Captcha 三模式、性能与分期 |
