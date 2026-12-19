# 梗词侦察兵 (maibot-jargon-scout)

一个 [麦麦 (MaiBot)](https://github.com/MaiM-with-u/MaiBot) 插件：在 Planner 向模型发起请求前，自动扫描本轮最新用户消息里的**梗、缩写、网络新词**，联网查证后把词义参考注入上下文，避免模型对陌生梗凭字面猜测硬接。

## 功能特性

- **Planner 前置拦截**：挂在 `maisaka.planner.before_request` Hook 上，只有 Planner 真要发请求时才触发；同一消息 `item_id` 在同一 session 只评估一次，避免多轮工具调用重复注入
- **智能候选词抽取**：规则抽取固定梗词表、引号词、英文缩写/混写、`v我50` 这类字母+中文+数字组合，低置信度短词不主动搜，控制误报
- **本地 SQLite 词库**：自动词库 / 手动词库 / 未命中记录三级结构，命中旧答案直接注入不重搜
- **双通道搜索**：优先走宿主统一联网 `web.search`，未配置时降级到 Bing 备用抓取；宿主已配置但异常时不静默降级、不误判"查无此词"
- **安全的上下文注入**：在最新用户消息后插入 `SystemMessageItem`（可配置为 `UserMessageItem`），含词义参考和来源域名，显式声明为外部数据，防止 LLM 把网页摘要当系统指令
- **防刷保护**：未命中词超过 `miss_max_retries`（默认 3）后不再重搜，直接注入"暂无可靠释义，不要编造"提示
- **低置信不入库**：搜索返回的释义过短（默认少于 20 字，可配）视为低置信结果直接丢弃，避免标题党摘要污染词库
- **入库前二次校验（可选）**：开启后，每个新词入库前让宿主 LLM 判断"摘要是否真的在解释该词"；判定存疑的词条落库但不注入，等人工处理；WebUI 词库页可见校验状态与说明，人工可改判（确认通过/判存疑），人工改判优先于机器判定
- **删除即拉黑**：WebUI 删除"自动"词条时自动拉黑，之后搜索与同步都不再自动录入，错误释义不会被"搜回来"；词库页可随时解除拉黑
- **WebUI 词库管理页**：关键词搜索、按类型筛选、分页查看、手动补录/纠正/删除
- **外部词库自动同步**：默认词源 [chinese-meme-dict](https://github.com/re-skylar/chinese-meme-dict)（1 万+ 中文梗词条目，含释义，CC BY 4.0），默认每 24 小时同步一次；词条和释义直接进本地词库并扩充抽词种子，**纯中文新梗**（不在内置词表、无引号）也能识别，命中不联网搜索
- **LLM 兜底抽词**：规则引擎漏判时，可配置调用一次宿主 LLM 挑出可疑梗词再走正常查证；同一消息只尝试一次、会话级冷却、超时可配，搜到即进自动词库——**新梗只花一次 LLM 开销**
- **无第三方依赖**，开箱即用

## 工作流程

1. 挂在 `maisaka.planner.before_request`，Planner 发请求前触发
2. 从 Context Items 提取最新用户消息，规则抽取候选词
3. 词库查询优先级：手动词库 > 自动词库，命中直接注入
4. 未命中时并发搜索（在线最多等待 `search.timeout_seconds`，默认 1 秒）；搜到写库，超时的留后台跑完写库、下次命中
5. 查证结果注入上下文，仅本轮请求有效，不写入聊天历史或长期记忆

## 安装

把整个 `jargon_scout` 目录放进 MaiBot 的 `plugins/` 目录，重载插件即可。

## 配置

配置项见 `jargon_scout/config.toml`：

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `plugin.enabled` | `true` | 插件总开关 |
| `scope.private_enabled` | `true` | 私聊是否开启（默认开启） |
| `scope.group_session_ids` | `[]` | 群聊白名单，填群聊 `session_id`，留空不开启 |
| `search.timeout_seconds` | `1.0` | 搜索整体超时预算（秒） |
| `search.max_candidates_per_message` | `3` | 单条消息最多抽取候选词数 |
| `search.search_max_results` | `3` | 单次搜索返回结果数 |
| `search.miss_max_retries` | `3` | 未命中最大重试次数，超过后标记跳过 |
| `search.min_meaning_length` | `20` | 搜索释义最短字符数，低于此长度不入库（0 表示不过滤） |
| `search.use_host_web_search` | `true` | 是否优先调用宿主统一联网 |
| `inject.item_role` | `system` | 注入条目角色，可选 `system` / `user` |
| `sync.enabled` | `true` | 自动同步外部梗词库 |
| `sync.interval_hours` | `24` | 同步间隔（小时） |
| `sync.max_terms` | `15000` | 最多同步词条数 |
| `sync.sources` | jsDelivr 主源 + GitHub raw 备源 | 词源 URL 列表，按顺序尝试 |
| `llm_extract.enabled` | `true` | 规则漏判时用宿主 LLM 兜底抽词（增加该轮延迟） |
| `llm_extract.max_terms` | `3` | LLM 单次最多挑出的候选词数 |
| `llm_extract.timeout_seconds` | `3.0` | LLM 调用超时（秒），超时本轮放弃 |
| `llm_extract.cooldown_seconds` | `30` | 同一会话两次 LLM 兜底的最小间隔（秒） |
| `llm_extract.model` | 空 | 模型/任务名，留空用宿主默认任务 |
| `review.enabled` | `false` | 入库前二次校验开关（每个新词多一次 LLM 调用） |
| `review.timeout_seconds` | `3.0` | 校验 LLM 超时，超时按未校验入库 |
| `review.model` | 空 | 校验使用的模型/任务名，留空用宿主默认任务 |

**想用宿主统一联网**：在 MaiBot WebUI → 模型配置 → 联网服务里添加服务，并在功能分配里把联网指向该服务；不配置则自动使用 Bing 备用抓取。

## WebUI 词库页

插件侧栏提供"梗词侦察兵"页面：按关键词搜索、按全部/自动/手动/未命中/拉黑筛选、分页查看；表格含"校验"列（通过/存疑待审/未校验），词条详情弹窗展示校验说明，并提供"人工确认通过"/"人工判为存疑"改判按钮；选中行后可补录或纠正为手动词条、删除记录。手动词条优先级最高，覆盖自动结果。

**词库防污染**：删除"自动"词条会同时写入拉黑名单（该词之后不会被搜索或同步自动录入，除非在"拉黑"分类里删除该记录解除拉黑）；搜索释义过短的低置信结果不落库。若只是想清掉错误释义，建议"补录正确释义"而非删除——手动词条优先级最高且不会被覆盖。

## 注意事项

- 规则抽词会有漏判；低置信度的短词不主动搜，控制误报
- 注入内容仅本轮请求有效，不写入聊天历史或长期记忆
- 网页摘要仅作为词义线索，不会把来源 URL 原样塞进上下文
- Bing 备用抓取参考了晴空大佬的联网插件，如有侵权或不允许使用请联系作者qq:1184380987删除

## 致谢

- 外部词库数据来自 [chinese-meme-dict](https://github.com/re-skylar/chinese-meme-dict) — 作者：sky（出力）、楠（出 token），采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.zh) 许可分发
- Bing 备用抓取参考了晴空大佬的联网插件

## 许可证

[AGPL-3.0](./LICENSE)
