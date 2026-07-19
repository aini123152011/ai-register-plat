# RMF Admin Design System

## 1. Product
- 内部注册机控制台：登录、任务、账号、系统状态
- 受众：运维/开发；信息密度优先，少装饰

## 2. Visual direction
- 深色控制台（Linear / Vercel 运维后台气质）
- 清晰层级：侧栏导航 + 主内容表格式数据
- 无渐变炫光、无 emoji 图标

## 3. Color tokens
| Token | Value | Use |
|-------|-------|-----|
| `--bg` | `#0b0d10` | 页面底 |
| `--bg-elevated` | `#12161c` | 卡片/侧栏 |
| `--bg-muted` | `#1a2029` | 表头/输入底 |
| `--border` | `#2a3340` | 分割线 |
| `--text` | `#e8eef6` | 主文字 |
| `--text-muted` | `#8b9bb0` | 次要文字 |
| `--accent` | `#5b9dff` | 主操作 |
| `--accent-hover` | `#7ab0ff` | hover |
| `--success` | `#3ecf8e` | 成功状态 |
| `--warning` | `#f0b429` | 排队/进行中 |
| `--danger` | `#f07178` | 失败/危险 |
| `--focus` | `#5b9dff66` | focus ring |

## 4. Typography
- UI: `"IBM Plex Sans", "Segoe UI", system-ui, sans-serif`
- Mono: `"IBM Plex Mono", ui-monospace, Consolas, monospace`
- 字号: 12 / 13 / 14 / 16 / 20 / 24（仅此阶梯）
- 字重: 400 / 500 / 600

## 5. Spacing & radius
- 4px 网格：4 / 8 / 12 / 16 / 24 / 32
- 圆角：6px 控件、10px 卡片
- 侧栏宽：220px

## 6. Components
- 按钮：primary / ghost / danger；高度 34px
- 输入：深底 + 细边；focus 描边 accent
- 表格：斑马弱对比；行 hover 微亮
- 徽章：status 色点 + 文字
- 模态：居中遮罩 0.55 黑

## 7. Motion
- 仅 opacity / transform；150–200ms
- 禁止布局属性动画
