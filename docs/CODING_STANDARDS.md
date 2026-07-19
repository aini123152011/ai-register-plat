# RMF 代码编写规范

| 项 | 内容 |
|----|------|
| 适用范围 | `register-machine/` 下全部 Python / 前端 / 部署配置 |
| 关联 | [DESIGN.md](DESIGN.md)、[CAPTCHA.md](CAPTCHA.md) |
| 优先级 | **安全与边界** > **正确性** > **可测试** > **性能** > **风格** |

实现与 Review 均以本文为准。与设计文档冲突时：先改文档再改代码，禁止 silent 偏离架构。

---

## 1. 总则

### 1.1 必须

1. **类型完整**：公开 API、端口、领域模型使用类型注解；禁止用类型忽略掩盖错误。  
2. **边界清晰**：Core / Provider / Adapter 依赖单向（见 §3）。  
3. **错误可归因**：业务失败带稳定 `error_code`；禁止空 `except`。  
4. **密钥不落盘明文日志**：password、token、api_key、完整 sso 禁止打印。  
5. **长任务走 Job**：禁止在请求线程里同步跑完整注册流程（超过数秒的操作）。  
6. **配置类型化**：用 pydantic-settings 或等价；禁止散落 `os.environ.get` 无默认无校验（适配器边界除外且需集中）。  
7. **中文注释完整**：模块 / 公开类型与函数 / 非显然逻辑均须有中文说明（见 §17）；标识符仍用英文。  

### 1.2 禁止

| 禁止 | 说明 |
|------|------|
| `as any` / `# type: ignore` 无理由 | 必须注释原因与跟踪项 |
| 空 `except:` / `except Exception: pass` | 至少记录并转换错误 |
| Core 出现站点 URL / sitekey | 如 `accounts.x.ai`、硬编码 `0x4...` |
| Provider 直接起浏览器进程 | 必须经 Captcha 端口 |
| 巨型单文件 | 单模块纯逻辑建议 ≤ **400 行**；超过必须拆分或写明例外 |
| 提交密钥 | `.env`、真实密码、vendor key 不进 git |
| 为过测试删测试或弱化断言 | |
| 未请求的「兼容层 / 兜底魔法」 | 不写推测性兼容路径 |
| 无注释的公共 API / 空模块说明 | 公开符号与模块顶必须有中文 docstring |
| 英文 docstring 作为主文档 | 说明性文字统一中文（标识符、error_code 除外） |

### 1.3 行数与模块粒度

| 类型 | 建议上限 | 超限处理 |
|------|----------|----------|
| 领域/端口模块 | 250–400 行 | 拆文件 |
| FastAPI router 单文件 | 300 行 | 按资源拆 router |
| Provider 编排 `provider.py` | 400 行 | protocol/ 子包 |
| 纯函数工具 | 200 行 | 按主题拆 |

例外：生成代码、长表数据、允许单独标注 `# rmf: large-module reason=...`。

---

## 2. 语言与工具链

### 2.1 Python 版本

- **Python 3.12+**  
- 使用 `list[str]`、`str | None`、`TypeAlias`；不用 `List`/`Optional`（除非兼容第三方签名）。  

### 2.2 包与导入

```text
推荐:
  from rmf_core.ports.captcha import CaptchaSolver
  from rmf_core.jobs.models import JobStatus

禁止:
  from rmf_core.ports.captcha import *   # 禁止 star import
  import rmf_core.ports.captcha as c    # 无必要别名过短
```

- 包内相对导入仅限同包深层模块；跨包 **绝对导入**。  
- 禁止循环导入：用 `TYPE_CHECKING`、协议接口、或依赖注入打破。  

### 2.3 格式化与静态检查（实现阶段落地）

| 工具 | 用途 | 约定 |
|------|------|------|
| **ruff** | lint + import 排序 | CI 必过 |
| **ruff format** 或 **black** | 格式 | 二选一，全仓统一 |
| **basedpyright** 或 **pyright** | 类型 | `basic`→尽快 `standard` |
| **pytest** | 测试 | 见 §10 |

配置文件放仓库根：`ruff.toml` / `pyproject.toml` 工具段。  
**未配置工具前**：仍遵守本文手写规则（类型、命名、边界）。

### 2.4 异步约定

| 场景 | 做法 |
|------|------|
| I/O 密集 | `async def` + async 库优先 |
| 必须同步阻塞（curl_cffi 同步等） | `await asyncio.to_thread(fn, ...)` |
| 禁止 | 在持有事件循环的协程里直接长时间 `time.sleep` / 同步 requests 不包装 |
| 锁 | asyncio 路径用 `asyncio.Lock`；跨线程用 `threading` 并文档说明 |

Captcha / Mail / JobStore 端口的公开方法：**统一 async**（实现内可 to_thread）。

---

## 3. 架构边界与依赖方向

```text
web / rmf_api
    → rmf_worker / rmf_core.runtime
        → providers.*          (仅通过 SPI)
        → rmf_core.ports.*     (Protocol)
            ↑ 实现
        rmf_store, rmf_captcha_*, rmf_mail_*
```

### 3.1 依赖规则

| 包 | 可依赖 | 不可依赖 |
|----|--------|----------|
| `rmf_core` | 标准库、pydantic、typing | FastAPI、SQLAlchemy 引擎细节、camoufox、站点包 |
| `rmf_store` | rmf_core、SQLAlchemy | providers、FastAPI 路由 |
| `rmf_api` | rmf_core、store 接口 | providers 内部 protocol 细节（只调 registry） |
| `rmf_captcha*` | rmf_core captcha 端口 | providers |
| `providers/xai` | rmf_core 端口、自有 protocol | rmf_api、直接 DB session（经 ctx.store） |
| `rmf_captcha_local` | 尽量独立 | 不依赖整个 api/worker |

### 3.2 依赖注入

- 使用 **构造函数注入** 或 `JobContext`；禁止隐藏全局单例乱改状态。  
- 允许模块级「默认 registry」但必须可在测试中替换。  
- **禁止** Provider 内 `get_global_captcha()` 硬编码 URL。  

### 3.3 端口（Protocol）风格

```python
# 好
class CaptchaSolver(Protocol):
    id: str
    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken: ...

# 不推荐：抽象基类 + 一堆钩子未文档化
```

- 端口定义放 `rmf_core/ports/`。  
- 实现类命名：`YesCaptchaHttpBackend`、`SqliteJobStore`（角色清晰）。  

---

## 4. 命名规范

### 4.1 通用

| 对象 | 风格 | 示例 |
|------|------|------|
| 包/模块 | snake_case | `job_store.py` |
| 类 | PascalCase | `JobRuntime` |
| 函数/变量 | snake_case | `claim_next_job` |
| 常量 | UPPER_SNAKE | `MAX_INFLIGHT_JOBS` |
| 协议/端口 | PascalCase + 名词 | `MailProvider`、`JobStore` |
| 枚举 | PascalCase 类 + UPPER 成员 | `JobStatus.QUEUED` |
| pydantic 模型 | PascalCase | `CreateJobRequest` |
| 私有 | 单下划线前缀 | `_encode_body` |

### 4.2 领域用词（统一英文标识符）

| 概念 | 用 | 不用 |
|------|-----|------|
| 任务 | `job` | `task`（保留给 captcha taskId） |
| 过盾 | `captcha` | `solver` 仅指实现 |
| 站点插件 | `provider` | `plugin`（文档可混用，代码统一 provider） |
| 账号 | `account` | `user`（user 留给 admin） |
| 阶段 | `stage` | `step`（日志可写 step，字段用 stage） |

### 4.3 Provider

- `id`：小写短 id，`^[a-z][a-z0-9_]{1,32}$`，如 `xai`、`demo`。  
- 目录名与 `id` 一致：`providers/xai/`。  

### 4.4 Captcha backend

- `backend_id`：稳定字符串，如 `fleet-a`、`yescaptcha-cloud`。  
- 禁止把密钥写进 id。  

---

## 5. 类型、模型与校验

### 5.1 解析不要校验（Parse, don't validate）

- 入口（HTTP、配置、Job input）用 **Pydantic 模型** 一次解析。  
- 领域层收到的是已校验类型，避免满屏 `if not isinstance`。  

### 5.2 枚举与字面量

```python
class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
```

- 存 DB / JSON 用 **稳定字符串值**（小写 snake）。  
- 禁止魔法字符串散落：集中 Enum 或常量模块。  

### 5.3 Optional 与默认

- 「无」用 `None`，不要用 `""` 表示缺省（邮箱等业务字段除外且需文档）。  
- 可变默认禁止：`def f(items: list = [])`；用 `None` + 内建。  

### 5.4 禁止的类型逃逸

```python
# 禁止
data: Any = resp.json()   # 随后到处 data["x"]

# 要求
class CreateTaskResp(BaseModel):
    errorId: int = 0
    taskId: str | None = None
...
parsed = CreateTaskResp.model_validate(resp.json())
```

第三方极乱 JSON：先 `TypedDict` 或窄模型 + 显式字段，并在边界注释。

---

## 6. 错误处理

### 6.1 异常层级（建议）

```text
RmfError(Exception)
  ├── ValidationAppError     # 400 类
  ├── NotFoundError          # 404
  ├── ConflictError          # 409 / 幂等冲突
  ├── CancellationError      # 协作式取消
  └── ProviderError          # 业务失败，带 error_code
        error_code: str
        stage: str | None
        retryable: bool
        detail: str
```

- **可预期业务失败**用 `ProviderError`（或 Result 型），不要当 500。  
- **未知 bug** 才变 500 / `internal`。  

### 6.2 error_code 稳定集

```text
captcha_fail
mail_timeout
protocol_blocked
proxy_dead
cancelled
validation_error
provider_unavailable
internal
```

Provider 可附加 `detail`，**不得**替换稳定 code 为随意英文长句。

### 6.3 捕获规范

```python
# 好
try:
    token = await captcha.solve(challenge)
except CancellationError:
    raise
except CaptchaError as e:
    raise ProviderError("captcha_fail", stage="captcha", detail=str(e), retryable=True) from e

# 禁止
try:
    ...
except Exception:
    return None
```

### 6.4 取消

- 循环 / poll 中调用 `ctx.check_cancel()`。  
- Captcha 进度回调允许抛出取消。  
- 捕获后写 job `cancelled`，不写 `failed`。  

---

## 7. 日志与可观测

### 7.1 字段

每条结构化日志尽量含：

```text
job_id, provider_id, stage, backend_id（若有）, error_code（若有）
```

### 7.2 级别

| 级别 | 用途 |
|------|------|
| DEBUG | 协议细节、请求摘要（脱敏） |
| INFO | 阶段切换、job 完成 |
| WARNING | 重试、熔断、降级 |
| ERROR | 失败终态、意外异常 |

### 7.3 脱敏

禁止输出：

- 密码、邮箱验证码全文（可后四位）  
- Turnstile token 全文（最多前 6 + 后 4）  
- `Authorization`、cookie、vendor key  
- 代理 user:pass  

```python
def redacted_token(t: str) -> str:
    if len(t) <= 12:
        return "***"
    return f"{t[:6]}...{t[-4:]}"
```

### 7.4 job_events

- 阶段变更写 events，不靠人肉翻 stdout。  
- `data_json` 只放可序列化、已脱敏的小对象。  

---

## 8. 并发、性能与资源

### 8.1 必须

- 对 Captcha / 注册并行使用 **Semaphore** 或 Router `max_inflight`。  
- 持有 `ProxyLease` / 浏览器上下文必须用 `try/finally` 或 context manager 释放。  
- HTTP 客户端设 **timeout**；禁止无超时无限等。  

### 8.2 禁止

- 无上限 `asyncio.create_task` 风暴。  
- 在循环内新建连接池却不关闭。  
- 为「快」去掉取消检查或健康检查。  

### 8.3 SQLite

- 短事务；避免长交互中开事务。  
- claim 任务用原子更新。  
- 不在请求路径 `SELECT *` 无 limit 拉全表账号。  

### 8.4 Captcha

- createTask + getTaskResult **同一 backend_url 会话**。  
- failover **重新 solve**，不复用旧 token。  
- 见 [CAPTCHA.md](CAPTCHA.md)。  

---

## 9. API 与 HTTP 层

### 9.1 路由

- 版本前缀：`/api/v1`。  
- Router 按资源拆分：`jobs.py`、`accounts.py`、`system.py`。  
- 路由函数保持薄：校验 → 调 service → 映射响应。  

### 9.2 响应

- 成功：明确模型，不返回任意 `dict`。  
- 错误：统一 envelope，例如：

```json
{
  "error": {
    "code": "validation_error",
    "message": "provider is required",
    "details": {}
  }
}
```

### 9.3 幂等

- `POST /jobs` 支持 `idempotency_key`；冲突返回已存在 job 或 409（二选一写进 API 文档并测）。  

### 9.4 鉴权

- Admin 路由默认需登录；`/health` 可匿名（勿泄露敏感配置）。  

---

## 10. 测试规范

### 10.1 布局

```text
tests/
  core/
  captcha/
  providers/xai/
  providers/demo/
```

### 10.2 要求

| 变更 | 最低测试 |
|------|----------|
| Job 状态机 / claim | 单测 |
| Captcha Router 策略 | 单测 + fake backend |
| 新 error_code 路径 | 单测 |
| Provider scrape | fixture HTML，无外网 |
| API | httpx AsyncClient |

### 10.3 命名

```text
test_<unit>_<behavior>_<condition>
# test_router_failover_when_fleet_down
```

### 10.4 禁止

- 依赖开发者机器已启动的真实 Docker 才作为默认 CI 测试。  
- live 测试必须标记 `@pytest.mark.live` 且默认 skip。  

### 10.5 Fake 端口

- 每个 Port 在测试中提供 Fake 实现（`FakeCaptcha`、`FakeMail`）。  
- 禁止单测里 sleep 超过 1s（除非模拟时钟）。  

---

## 11. Provider 编写规范

### 11.1 目录

```text
providers/<id>/
  README.md           # 站点说明、能力、配置
  provider.py         # SPI 实现入口
  protocol/           # 可选：HTTP/RPC 细节
  export_*.py         # 可选
  pyproject.toml      # 或 workspace 成员声明
```

### 11.2 义务

1. 实现 `RegisterProvider` 声明的 capabilities 对应方法。  
2. 提供合法 `input_schema()`（JSON Schema）。  
3. 只通过 `ctx` 使用 captcha/mail/proxy/store。  
4. 阶段进度：`await ctx.progress(stage, message)`。  
5. 失败抛 `ProviderError` 或返回约定 Result（全仓统一一种风格）。  

### 11.3 站点常量

```python
# providers/xai/constants.py
SIGNUP_URL = "https://accounts.x.ai/sign-up?..."
TURNSTILE_SITEKEY_FALLBACK = "0x4..."  # 仅 fallback，优先 scrape
```

- 用中文注释标明：**易变、需 scrape 优先**、常量来源与失效影响。  
- 禁止复制到 `rmf_core`。  

### 11.4 从旧代码迁移

- 允许短期「包装旧模块」但须隔离在 `providers/xai/_legacy/`。  
- 新逻辑不继续往 legacy 堆；迁出后删除。  
- 禁止为方便把 legacy 改回 import api 层。  

---

## 12. Captcha 客户端/服务端规范

### 12.1 客户端（worker 侧）

- 只依赖 `rmf_captcha` Router 接口。  
- 配置变更不改 Provider 代码。  
- `backend_id` 写入 job_events。  

### 12.2 服务端（rmf_captcha_local）

- 兼容 YesCaptcha 路径命名清晰。  
- 池操作全部 async 安全；idle reclaim 与 in_flight 协调。  
- 结果内存存储则文档写明 **无跨实例 poll**。  

### 12.3 厂商适配

- 一个厂商一个模块；密钥只从 secrets/env 读。  
- 统一映射到 `CaptchaToken`；原始响应可进 `raw`（脱敏后）。  

---

## 13. 数据库与迁移

1. 表结构变更必须 **Alembic 迁移**；禁止只改模型不迁。  
2. 迁移可前进；生产慎用 destructive，需注释。  
3. Repository 方法命名：`get_` / `list_` / `upsert_` / `claim_`。  
4. 不在 API 层拼 SQL。  

---

## 14. 配置与密钥

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RMF_", env_file=".env", extra="ignore")
    data_dir: Path = Path("./data")
    captcha_mode: Literal["inline", "fleet", "vendor", "failover"] = "inline"
```

- 示例配置：`.env.example`（无真实密钥）。  
- 真实 `.env`：gitignore。  
- 功能开关用显式 bool/enum，不用「非空字符串即 true」的隐式魔法。  

---

## 15. 前端规范（web/，实现时生效）

| 项 | 约定 |
|----|------|
| 框架 | Vue3 或 React，全仓一种 |
| 类型 | TypeScript strict |
| API | 集中 `api/` client，不散落 fetch |
| 密钥 | 不进 localStorage 明文密码 |
| 表单 | Provider schema 驱动尽量通用 |
| 禁止 | 提交 `node_modules`、把 API token 写死进仓库 |

UI 文案、注释与组件说明使用**中文**；**代码标识符英文**（见 §17）。

---

## 16. Git 与提交（实现阶段）

### 16.1 提交信息

```text
<type>(<scope>): <summary>

type: feat | fix | refactor | test | docs | chore | perf
scope: core | api | captcha | provider-xai | web | deploy
```

示例：`feat(captcha): add weighted fleet router`

### 16.2 Diff 纪律

- 单 PR / 单逻辑主题；不混「大重构 + 新功能」。  
- 不提交：`__pycache__`、`.venv`、`data/*.sqlite3`、浏览器缓存、日志。  
- 生成物：`web/dist` 默认不提交（镜像内 build）。  

### 16.3 Review 检查清单（作者自检）

- [ ] 无 Core 站点泄漏  
- [ ] 无密钥进日志/仓库  
- [ ] 类型与错误码完整  
- [ ] 中文模块说明与公开 API docstring 完整  
- [ ] 有对应测试或说明为何不需  
- [ ] 资源 try/finally  
- [ ] 超时与取消  

---

## 17. 注释与文档字符串（完整、中文）

本项目**说明性文字统一使用简体中文**。代码标识符、稳定 `error_code`、HTTP 路径、环境变量名保持英文。

### 17.1 语言政策

| 内容 | 语言 |
|------|------|
| 模块 / 类 / 函数 / 方法 docstring | **中文** |
| 行内注释、块注释 | **中文** |
| 用户可见错误 `message`（API/Job） | **中文**（`error_code` 仍为英文稳定码） |
| 日志面向运维的 `message` | **中文**优先；结构化字段名英文 |
| 测试用例 docstring / assert 说明 | **中文** |
| 仓库 docs、Provider README | **中文** |
| 符号名、JSON 字段、枚举值、error_code | **英文** |

禁止：公开 API 仅有英文 docstring、或无任何说明的「裸函数」。

### 17.2 完整程度（必须写到什么粒度）

| 对象 | 必须具备 |
|------|----------|
| **每个 `.py` 模块** | 文件顶部模块 docstring：职责、所属包边界、主要导出、注意事项 |
| **公开类**（含 Protocol、Pydantic 模型、Enum） | 类 docstring：是什么、谁使用、约束 |
| **公开函数/方法** | 完整 docstring：做什么、参数、返回、异常、示例（复杂时） |
| **模块内私有函数** `_foo` | 非显然逻辑须有 docstring 或紧邻中文注释 |
| **字段/属性** | 业务含义非显然时：属性 docstring 或模型 `Field(description="中文")` |
| **常量** | 易变/协议相关常量旁中文注释（来源、是否 fallback） |
| **复杂分支 / 竞态 / 协议坑** | 行内或块注释写清「为什么」 |
| **路由处理函数** | docstring 写清：方法用途、权限、主要副作用 |
| **测试** | 测试函数 docstring 写清：给定 / 当 / 期望 |

允许省略注释的情况（仅限）：

- 一行转发：`return self._inner.solve(challenge)` 且名称已自解释  
- 纯数据类字段名已与 schema 一一对应且模型级已有中文说明  
- 生成代码目录（须在模块顶注明「自动生成，勿手改」）  

**「完整」不等于复述代码**：不要写「给 x 加 1」；要写意图、边界、失败语义、并发假设。

### 17.3 模块顶 docstring 模板（中文）

```python
"""任务存储的 SQLite 实现。

本模块实现 ``JobStore`` 端口，仅负责任务表的持久化与原子抢占，
不包含 Provider 业务逻辑，也不依赖 FastAPI。

主要导出:
    SqliteJobStore: 异步任务仓库。

注意:
    使用 WAL 模式；claim 必须在短事务中完成。
"""
```

### 17.4 函数 / 方法 docstring 风格（中文 Google 风格）

全仓统一 **中文 Google 风格**（章节标题可用中文）。

```python
async def claim_next_job(self, worker_id: str) -> Job | None:
    """原子抢占一条最高优先级的排队任务。

    在并发多 worker 下安全：仅当状态仍为 queued 时更新为 running。

    参数:
        worker_id: 抢占方 worker 标识，写入任务行便于排障。

    返回:
        抢到的任务；队列为空时返回 None。

    异常:
        StoreError: 数据库不可用或事务失败时抛出。

    注意:
        调用方负责后续 stage 更新与完成/失败收尾。
    """
```

类 docstring 示例：

```python
class CaptchaRouter:
    """多后端验证码路由器。

    按策略在 inline / fleet / 远程厂商之间选择后端，负责健康检查、
    熔断与 per-backend 并发闸门。Provider 不得绕过本路由器直连 URL。
    """
```

Pydantic 字段：

```python
class CreateJobRequest(BaseModel):
    """创建任务请求体。"""

    provider: str = Field(description="Provider 标识，如 xai、demo")
    type: str = Field(description="任务类型：register / relogin / alive / export")
    input: dict[str, Any] = Field(default_factory=dict, description="Provider 输入，结构见 input_schema")
    idempotency_key: str | None = Field(default=None, description="幂等键，重复提交返回同一任务")
```

### 17.5 行内注释规范

```python
# 正确：解释「为什么」与约束
# Turnstile token 单次有效；CreateSession 失败后必须重新 solve，禁止复用。
token = await ctx.captcha.solve(challenge)

# 错误：复述代码
# 调用 solve 获取 token
token = await ctx.captcha.solve(challenge)
```

协议 / 安全相关注释必须写清：

- 来源（抓包日期、文档链接可写相对路径）  
- 失效后果  
- 与线程/锁/超时的关系  

### 17.6 区块分隔（可选）

长文件可用中文分隔，避免无意义的装饰线刷屏：

```python
# --- 任务抢占与状态迁移 ---
```

### 17.7 TODO / FIXME / NOTE

统一中文说明 + 可追踪标记：

```python
# TODO(phase2/xai): 将注册页 scrape 从 _legacy 迁出到 protocol/scrape.py
# FIXME: fleet 节点超时未计入熔断失败次数，需在 Router 统一
# NOTE: 与旧 groklite 导出字段名保持兼容，勿随意改 JSON 键
```

禁止：

- 无主、无阶段的 `TODO: fix later`  
- 用 TODO 代替 issue/设计决策长期堆放  

### 17.8 类型忽略与例外的注释

```python
# type: ignore[attr-defined]  # camoufox 存根不完整；上游补类型后删除
```

必须含：**原因 + 删除条件**。

### 17.9 前端注释（web/）

- 组件文件顶、非显然 hooks、API 封装：中文注释/JSDoc。  
- 用户界面文案：中文。  
- 变量名、类型名：英文。  

### 17.10 Review 对注释的判定

| 情况 | 级别 |
|------|------|
| 公开 Port/SPI/API 无中文 docstring | **Major**（必须补） |
| 模块无顶注 | **Major** |
| 复杂协议/并发无「为什么」注释 | **Major** |
| 仅缺次要私有函数说明 | Minor |
| 中文笔误、措辞 | Nit |

---

## 18. 安全编码清单

1. 用户可控 URL：默认 SSRF 防护（禁 link-local/私网除非显式 allow）。  
2. 管理接口：鉴权 + CSRF 策略（cookie session 时注意）。  
3. 上传/导入：大小限制、编码校验。  
4. 模板/前端：默认转义，防 XSS。  
5. 反序列化：不用 `pickle` 加载不可信数据。  
6. 子进程：固定可执行路径，不拼接用户输入进 shell=True。  

---

## 19. 从旧 groklite 迁入时的额外规则

| 旧习惯 | 新要求 |
|--------|--------|
| 数千行单文件 | 拆包，禁止原样再堆 |
| 主进程管浏览器 lifecycle | 下沉 captcha 服务 |
| 多处 sitekey 常量 | 单模块 fallback + scrape |
| print 调试 | 结构化 logger |
| 同步阻塞打满 | to_thread 或异步化 |
| 配置与密钥混 env | Settings + secrets |

包装旧代码时：

```text
providers/xai/_legacy/   # 只读适配，标明 deprecated
```

新功能禁止写入 `_legacy`。

---

## 20. 代码评审严重级别

| 级别 | 示例 | 动作 |
|------|------|------|
| Blocker | 密钥提交、Core 站点耦合、空 except 吞取消 | 必须改 |
| Major | 无超时、无类型、无 error_code、单测缺失、公开 API 无中文文档 | 必须改 |
| Minor | 命名不一致、次要私有符号缺注释 | 建议改 |
| Nit | 中文措辞、纯风格偏好 | 不阻塞 |

---

## 21. 快速对照卡

```text
新代码放哪？
  通用能力 → packages/rmf_*
  站点逻辑 → providers/<id>
  过盾浏览器 → rmf_captcha_local only

怎么拿 token？
  await ctx.captcha.solve(...)  仅此

怎么失败？
  ProviderError(error_code=..., stage=..., detail=...)

怎么日志？
  job_id + stage；token/密码脱敏

怎么测？
  Fake ports；无外网默认 CI

怎么写注释？
  中文；模块顶 + 公开 API 完整 docstring；复杂逻辑写「为什么」
```

---

## 22. 修订记录

| 日期 | 说明 |
|------|------|
| 2026-07-19 | 初版：边界、类型、错误、日志、并发、Provider、Captcha、测试、Git |
| 2026-07-19 | §17 强化：注释/文档字符串必须完整，说明性文字统一中文 |
