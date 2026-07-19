# Captcha 子系统设计

> 本文是 [DESIGN.md](DESIGN.md) 的专项补充，约定 **本机过盾 / 独立 Captcha 机 / 远程打码** 均为一等公民。

---

## 1. 目标

| 目标 | 说明 |
|------|------|
| 统一调用 | Provider/Worker 只调 `CaptchaSolver.solve()` |
| 三模式 | inline（同机）、fleet（独立机可多台）、vendor（远程打码） |
| 可组合 | fleet 优先 + vendor 故障转移；或纯远程；或纯本地 |
| 协议兼容 | 自建服务使用 YesCaptcha 兼容 HTTP，便于替换与调试 |
| 可观测 | 按 backend 统计延迟、失败、inflight |

---

## 2. 三种模式

| 模式 | 代号 | base / 密钥 | 谁跑浏览器 |
|------|------|-------------|------------|
| 同机内嵌 | `inline` | `http://127.0.0.1:5072` | 本机 `rmf-captcha` |
| 独立机集群 | `fleet` | 内网多个 `http://host:5072` | 专用机器 |
| 远程厂商 | `vendor` | YesCaptcha / CapSolver 等 | 厂商 |

```text
Worker ──► CaptchaRouter
              ├─ YesCaptchaHttpBackend × N  (inline 或 fleet)
              └─ VendorBackend × M          (yescaptcha / capsolver / ...)
```

---

## 3. 接口

```python
from dataclasses import dataclass
from typing import Literal, Protocol

CaptchaKind = Literal["turnstile", "recaptcha_v2", "hcaptcha"]

@dataclass(frozen=True)
class CaptchaChallenge:
    kind: CaptchaKind
    website_url: str
    website_key: str
    proxy: str | None = None
    action: str | None = None
    cdata: str | None = None
    metadata: dict | None = None

@dataclass(frozen=True)
class CaptchaToken:
    token: str
    backend_id: str
    elapsed_ms: int
    raw: dict | None = None

@dataclass(frozen=True)
class CaptchaHealth:
    backend_id: str
    ok: bool
    inflight: int
    message: str = ""
    latency_ms: float | None = None

class CaptchaSolver(Protocol):
    id: str
    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken: ...
    async def health(self) -> CaptchaHealth: ...
```

**禁止** Provider 内写死 `http://127.0.0.1:5072` 或厂商 URL。

---

## 4. 后端类型

### 4.1 `yescaptcha_http`（inline + fleet）

| 项 | 说明 |
|----|------|
| 协议 | `POST /createTask`、`POST /getTaskResult`、`GET /health` |
| 可选 | `POST /reclaim`、`POST /resize`、`GET /metrics` |
| clientKey | 自建默认可为 `local`；多租户可校验 |
| 结果存储 | 服务端内存 → **create 与 poll 必须同一 base_url** |

### 4.2 `yescaptcha_vendor` / `capsolver_vendor`

| 项 | 说明 |
|----|------|
| 密钥 | 来自 secrets，不进日志 |
| task type | Turnstile Proxyless / M1 等，按配置 |
| proxy | 默认 `ignore`（厂商出口） |

### 4.3 `fake`

测试固定 token。

---

## 5. CaptchaRouter

### 5.1 职责

1. 按 `kind` 过滤 backend  
2. 按 policy 选择 backend  
3. 每 backend `max_inflight` 信号量  
4. 健康检查 + 熔断  
5. failover 时 **重新 solve**（token 不跨后端复用）  
6. 将 `backend_id`、耗时写入调用方（job_events）  

### 5.2 策略

| policy | 行为 |
|--------|------|
| `priority` | 使用 priority 最小且 healthy 的 |
| `weighted` | 在 healthy 的 http 后端间按 weight 分流 |
| `failover` | 先高优先级（通常 fleet），失败再 vendor |

### 5.3 熔断

```text
连续失败 N 次 → open T 秒
探测成功 → half-open → closed
```

---

## 6. 配置

### 6.1 快捷环境变量

```bash
# inline | fleet | vendor | failover
RMF_CAPTCHA_MODE=failover

# inline / 单 URL
RMF_CAPTCHA_URL=http://127.0.0.1:5072

# fleet 多机（逗号分隔，默认等权）
RMF_CAPTCHA_FLEET_URLS=http://10.0.0.11:5072,http://10.0.0.12:5072
RMF_CAPTCHA_FLEET_MAX_INFLIGHT=4

# vendor
RMF_CAPTCHA_VENDOR=yescaptcha
RMF_CAPTCHA_VENDOR_KEY=
RMF_CAPTCHA_VENDOR_ENDPOINT=https://api.yescaptcha.com
RMF_CAPTCHA_VENDOR_MAX_INFLIGHT=50
```

### 6.2 完整 YAML（复杂调度）

```yaml
captcha:
  policy: failover
  global_max_inflight: 32
  backends:
    - id: fleet-a
      type: yescaptcha_http
      base_url: http://10.0.0.11:5072
      weight: 3
      priority: 10
      max_inflight: 4
      timeout_sec: 120
      proxy_mode: passthrough   # off | passthrough | ignore
      kinds: [turnstile]
      enabled: true

    - id: fleet-b
      type: yescaptcha_http
      base_url: http://10.0.0.12:5072
      weight: 2
      priority: 10
      max_inflight: 4
      proxy_mode: passthrough
      kinds: [turnstile]

    - id: yescaptcha-cloud
      type: yescaptcha_vendor
      base_url: https://api.yescaptcha.com
      api_key_env: RMF_CAPTCHA_VENDOR_KEY
      priority: 100
      max_inflight: 50
      proxy_mode: ignore
      premium: true
      kinds: [turnstile]
```

### 6.3 proxy_mode

| 值 | 含义 |
|----|------|
| `off` | 不传代理 |
| `passthrough` | 将 job 代理写入 createTask（需服务端支持） |
| `ignore` | 丢弃代理（远程 Proxyless 常见） |

是否与协议同出口，由 **Provider 声明 + 运维配置** 决定，框架不写死站点规则。

---

## 7. 部署拓扑

### A. 一体

```text
[api+worker] ──127.0.0.1:5072── [rmf-captcha]
```

### B. Fleet

```text
[worker×N] ──内网── [captcha-1] [captcha-2]
                └──failover── [YesCaptcha]
```

### C. 纯远程

```text
[worker×N] ──► Vendor only（无浏览器镜像）
```

**镜像拆分：**

| 镜像 | 内容 |
|------|------|
| `rmf-app` | api + worker + captcha **客户端**（无浏览器） |
| `rmf-captcha` | 浏览器池服务（体积大） |

---

## 8. 独立机服务要求（rmf-captcha）

| 项 | 要求 |
|----|------|
| 监听 | 默认内网；禁止无鉴权公网暴露 |
| 线程 | `CAPTCHA_THREADS` ≈ 浏览器池大小 |
| Lazy / idle | 空闲回收，省内存 |
| 粘滞 | 单次 solve 的 create+poll 同一进程 |
| 资源 | `shm_size=1gb`；内存随 thread 线性涨 |
| 指标 | `/metrics` 或日志 JSON |

---

## 9. Admin / API

```text
GET  /api/v1/system/captcha           # backends 健康、inflight、延迟
POST /api/v1/system/captcha/reclaim   # 对自建 backend 广播（若支持）
```

Job 事件示例：

```json
{
  "stage": "captcha",
  "message": "solved",
  "data": {
    "backend_id": "fleet-a",
    "elapsed_ms": 8420,
    "kind": "turnstile"
  }
}
```

---

## 10. 失败与安全

| 规则 | 说明 |
|------|------|
| Token 一次性 | failover 必须重新 solve |
| 取消 | 中断 poll，不再 create |
| base_url 允许列表 | 防 SSRF（配置被篡改打内网任意地址） |
| vendor key | 仅 secrets；日志脱敏 |
| Fleet ACL | 安全组 / WireGuard / clientKey |

---

## 11. 容量粗算

```text
可过盾并行 ≈ sum(backend.max_inflight) 且 ≤ 实际浏览器线程之和
注册并发应 ≤ 可过盾并行（再乘流水线系数，通常 ≤ 1）
```

| 后端 | 调参旋钮 |
|------|----------|
| 单机 captcha | THREADS、CPU/RAM |
| Fleet | 加机器 + weight + max_inflight |
| Vendor | max_inflight、预算、premium |

---

## 12. 包划分

```text
packages/
  rmf_captcha/           # Protocol + Router + 熔断
  rmf_captcha_http/      # 兼容协议客户端
  rmf_captcha_vendors/   # 远程厂商
  rmf_captcha_local/     # 仅 captcha 镜像内的服务端
```
