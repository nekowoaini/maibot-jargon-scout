# Changelog

## 0.1.2

### 变更

- 注入提示新增约束：回答时不提及来源域名，不透露词义参考信息的存在，避免麦麦把内部参考格式复述到回复里

## 0.1.1

### 变更

- 插件 ID 由 `jargon-scout.jargon-scout` 更改为 `github.nekowoaini.maibot-jargon-scout`，符合插件中心稳定 ID 规范
- 重写仓库根目录 README，补全功能介绍、安装、配置与使用说明
- 同步内层 `_manifest.json` 与根目录 manifest（许可证 AGPL-3.0、真实仓库地址、`plugin_type: chat`）
- 清理误提交的 `__pycache__` 并添加 `.gitignore`

## 0.1.0

### 主要功能

- 挂 `maisaka.planner.before_request` Hook，在 Planner 发请求前自动检索陌生梗词
- 本地 SQLite 词库（自动词库 / 手动词库 / 未命中记录），命中直接用，不重搜
- 搜索优先走宿主统一联网 `web.search`，未配置时降级到 Bing 备用抓取
- 注入 `SystemMessageItem` 到最新用户消息后，含词义参考和来源域名
- 注入文本显式声明为外部数据，防止 LLM 把网页摘要当系统指令
- 私聊默认开启，群聊按白名单
- 用宿主聊天流 API 判断群聊/私聊，缓存 60s，避免每轮查询
- 同一消息 `item_id` 在同一 session 只评估一次，避免 Planner 多轮工具调用重复注入
- 未命中词超过 `miss_max_retries`（默认 3）后不再重搜，直接注入"暂无可靠释义"提示
- WebUI 词库管理页：关键词搜索、按类型筛选、分页、手动补录/删除
- 单元测试：宿主联网 / Bing 路径 / 超时 / 注入过滤
