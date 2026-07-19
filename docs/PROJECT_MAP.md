# 项目结构图

```text
register-machine/
  packages/
    rmf_core/       # 模型、SPI、JobRunner、加密
    rmf_store/      # SQLite
    rmf_captcha/    # Captcha Router 客户端
    rmf_mail/       # 邮箱适配
    rmf_proxy/      # 代理池
    rmf_remote/     # CPA / Grok2API / 导出 / 状态同步
    rmf_api/        # FastAPI + 挂载 /admin
  providers/
    demo/           # 假注册
    xai/            # xAI 真协议（依赖上级 grok-build-auth）
  web/admin/        # 管理台静态 UI
  tests/            # pytest（保留，非临时）
  scripts/          # 运维脚本（solver 重启、live 注册）
  deploy/           # Docker / compose / multiarch
  docs/             # 设计与部署文档
  data/             # 运行时（git 忽略内容）
```

上级 Cracker 仍被引用：

- `grok-build-auth/`
- `moemail.py` / `proxy_pool.py` / `sso_to_auth_json.py`
- `turnstile-solver/`（captcha 镜像源码）
