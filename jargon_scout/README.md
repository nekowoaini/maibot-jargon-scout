# 梗词侦察兵（qq:1184380987）

此插件的目的是解决你在跟llm玩梗时它却没意识到自己不懂直接硬接。插件会在 Planner 向模型发起请求前，扫描当前这轮最新一条用户消息里的梗、缩写、网络新词，把词义检索结果注入上下文，避免模型按字面猜测。
 Bing 抓取参考了晴空大佬的联网插件作为宿主联网不可用时的备用方案，如有侵权请联系我删除。
## 工作流程

1. 挂在 `maisaka.planner.before_request`，只有 Planner 真要发请求时才触发；同一消息 `item_id` 在同一 session 只评估一次。
2. 从 Context Items 提取最新用户消息，用规则抽候选词（固定梗词表、引号词、英文缩写/混写、`v我50` 这类字母+中文+数字）。
3. 词库查询优先级：手动词库 > 自动词库。命中旧答案直接注入，不再搜索。
4. 未命中时并发搜索，在线最多等待 `search.timeout_seconds`（默认 1 秒）。搜到就写库；超时的留后台跑完写库，下次命中；确实无结果计入未命中，达到 `miss_max_retries` 后不再重搜，直接注入“暂无可靠释义，不要编造”的提示。
5. 搜索优先走宿主统一联网 `web.search`；只有宿主明确未启用或未配置时才降级到 Bing 抓取。宿主已配置但网络异常/超时，不静默改用 Bing，也不当作“查无此词”。
6. 有结果就在最新用户消息后插入一条 `SystemMessageItem`（可配置为 `UserMessageItem`），格式为“词义参考”+来源域名。

## 安装与配置

把整个 `jargon_scout` 目录放进 MaiBot 的 `plugins/`，重载插件即可。无第三方依赖。

- 默认只在私聊开启；群聊需要在配置的 `group_session_ids` 里填群聊 `session_id` 白名单。
- 如果想用宿主统一联网：在 MaiBot WebUI → 模型配置 → 联网服务里添加服务，并在功能分配里把联网指向该服务。不配则自动使用 Bing 备用。
- `inject.item_role` 可选 `system`（默认）或 `user`。

配置项见 `config.toml`（`plugin.enabled`、`scope.private_enabled`、`scope.group_session_ids`、`search.timeout_seconds`、`search.max_candidates_per_message`、`search.search_max_results`、`search.miss_max_retries`、`search.use_host_web_search`、`inject.item_role`）。

## WebUI 词库页

插件侧栏提供“梗词侦察兵”页面：可按关键词搜索、按全部/自动/手动/未命中筛选、分页查看；点击选中行后可补录或纠正为手动词条、删除记录。手动词条优先级最高，覆盖自动结果。

## 外部词库同步

0.1.2 起插件会自动同步外部梗词库 [chinese-meme-dict](https://github.com/re-skylar/chinese-meme-dict)（1 万+ 词条，含释义，CC BY 4.0）：jsDelivr 主源 + GitHub raw 备源，默认每 24 小时一次，失败自动退避重试。同步的词条与释义直接进本地自动词库，并扩充候选词种子，纯中文新梗（不在内置词表、无引号包裹）也能识别；命中不联网搜索。配置见 `config.toml` 的 `[sync]` 节。

## LLM 兜底抽词

规则引擎（词表/引号/缩写模式）都可能漏判。0.1.2 起默认开启 LLM 兜底：规则没抽出候选词时，调用一次宿主 LLM 挑出消息里的可疑梗词，再走正常查证流程。约束：同一消息只尝试一次；同一会话有冷却间隔（默认 30 秒）；调用超时默认 3 秒，超时本轮放弃；抽出的词搜到后进自动词库，之后命中零 LLM 开销。该功能会增加触发轮的回复延迟，可在 `[llm_extract]` 配置节关闭或调参。

## 注意事项

- 规则抽词会有漏判；低置信度的短词不主动搜，控制误报。
- 注入内容仅本轮请求有效，不写入聊天历史或长期记忆。
- 网页摘要仅作为词义线索，不会把来源 URL 原样塞进上下文。
