# Changelog

## 0.1.2

### 新增

- 低置信不入库：搜索返回的释义过短（默认少于 20 字，`search.min_meaning_length` 可配）时视为低置信结果，不入库，避免标题党/垃圾摘要污染词库
- 删除即拉黑：在 WebUI 删除"自动"词条时自动写入拉黑名单，之后联网搜索与外部词库同步都不会再自动录入该词，堵住"删了又被搜回来"的循环；词库页新增"拉黑"分类，删除拉黑词条即解除拉黑
- 外部词库自动同步：默认词源 chinese-meme-dict（1 万+ 中文梗词条目，含释义，CC BY 4.0），jsDelivr 主源 + GitHub raw 备源，默认每 24 小时同步一次，失败自动退避重试
- 同步词条 + 释义直接进本地自动词库，并作为候选词抽取的扩充种子，纯中文新梗（不在内置词表、无引号）也能识别；命中不联网搜索
- 新增 `[sync]` 配置节：`enabled` / `interval_hours` / `max_terms` / `sources`
- LLM 兜底抽词（可配置）：规则引擎没抽出候选词时，调用一次宿主 LLM 挑出可疑梗词再走正常查证流程；同一消息只尝试一次、同一会话带冷却间隔、超时可配，搜到即进自动词库实现"新梗只花一次 LLM 开销"。新增 `[llm_extract]` 配置节：`enabled` / `max_terms` / `timeout_seconds` / `cooldown_seconds` / `model`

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
