# Changelog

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
