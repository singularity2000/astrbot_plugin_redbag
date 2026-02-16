# astrbot_plugin_redbag

**AstrBot QQ 自动抢红包插件** — 兼容多种协议端红包消息结构，开箱即用。

> ⚠️ **协议端支持说明**：抢红包功能依赖 QQ 协议端提供的红包处理 API。目前 NapCat Docker 版等主流协议端尚未暴露完整的红包数据结构与 Action 接口。本插件已做好多层兼容，一旦协议端支持即可生效。

## ✨ 功能特性

- **自动识别红包消息**：多层识别策略，兼容各种协议端数据结构
- **自动抢红包**：识别后自动调用 OneBot Action 抢红包
- **作用范围控制**：全局 / 白名单 / 黑名单三种模式，精准控制生效会话
- **关键词过滤**：按红包标题包含/排除关键词，灵活决定是否抢
- **随机延迟**：可配置随机延迟区间，模拟人工操作
- **多 Action 回退**：支持配置多个抢红包 Action 名，按顺序尝试直到成功
- **通知策略**：仅日志 / 群内通知 / 私聊管理员，成功/失败独立开关
- **调试日志系统**：4 个独立开关，全链路 INFO 级别输出，方便排查
- **去重保护**：LRU 机制自动去重，同一红包不会重复抢
- **WebUI 配置**：所有参数均可在 AstrBot WebUI 中可视化修改

## 📦 安装

### 方式一：通过 AstrBot 插件市场（推荐）

在 AstrBot WebUI 的插件市场中搜索 `astrbot_plugin_redbag` 并安装。

### 方式二：手动安装

1. 克隆仓库到 AstrBot 插件目录：

   ```bash
   cd <astrbot目录>/data/plugins/
   git clone https://github.com/singularity2000/astrbot_plugin_redbag.git
   ```

2. 在 AstrBot WebUI 中重载插件。

## ⚙️ 配置说明

安装后在 AstrBot WebUI → 插件管理 → `astrbot_plugin_redbag` → 配置中进行设置。以下为所有配置项：

### 基础开关 (`basic`)

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `enabled` | 布尔 | `true` | 总开关，关闭后不再监听红包消息 |
| `only_admin` | 布尔 | `false` | 开启后仅 AstrBot 管理员触发抢红包 |
| `listen_group` | 布尔 | `true` | 是否监听群聊消息 |
| `listen_private` | 布尔 | `false` | 是否监听私聊消息 |

### 作用范围 (`scope`)

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `mode` | 枚举 | `global` | `global` 全局生效 / `whitelist` 仅名单内 / `blacklist` 排除名单内 |
| `group_ids` | 列表 | `[]` | 群号列表，用于白/黑名单匹配 |
| `user_ids` | 列表 | `[]` | QQ 号列表，用于白/黑名单匹配 |
| `session_ids` | 列表 | `[]` | 会话 ID 列表（如 `napcat:GroupMessage:878566416`） |

### 关键词过滤 (`filter`)

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `include_keywords` | 列表 | `[]` | 红包标题必须包含其中至少一个关键词（空表示不过滤） |
| `exclude_keywords` | 列表 | `[]` | 红包标题命中任意关键词则跳过 |

### 随机延迟 (`delay`)

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `enabled` | 布尔 | `false` | 是否启用随机延迟 |
| `min_ms` | 整数 | `100` | 最小延迟（毫秒） |
| `max_ms` | 整数 | `400` | 最大延迟（毫秒） |

### 抢红包 Action (`grab`)

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `action_names` | 列表 | 见下方 | 抢红包 Action 名称候选列表，按顺序逐一尝试 |
| `timeout_seconds` | 浮点 | `6.0` | 单次 Action 调用超时（秒） |
| `max_retry` | 整数 | `1` | 整体重试次数（每次重新遍历所有 Action 和 payload） |

默认 `action_names`：

```json
["grab_red_bag", "grab_redbag", "grabRedBag", "nodeIKernelMsgService/grabRedBag"]
```

> 不同版本的协议端支持的 Action 名不同。如日志提示 Action 不支持，请根据你所用协议端的文档调整此列表。

### 通知策略 (`notice`)

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `mode` | 枚举 | `log_only` | `log_only` 仅日志 / `group` 群内通知 / `private_admin` 私聊管理员 |
| `notify_on_success` | 布尔 | `false` | 抢红包成功时是否发送通知 |
| `notify_on_fail` | 布尔 | `false` | 抢红包失败时是否发送通知 |

### 调试日志 (`debug`)

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `enable_debug_log` | 布尔 | `false` | 总调试开关。开启后以 INFO 级别输出抢红包全链路日志 |
| `log_raw_event` | 布尔 | `true` | 识别到红包时输出原始事件载荷，方便排查字段差异 |
| `log_unmatched_message` | 布尔 | `false` | 输出"未识别为红包消息"日志（默认关闭，防刷屏） |
| `raw_log_max_chars` | 整数 | `4000` | 原始载荷日志最大字符数，超出截断 |

## 🔍 红包识别机制

本插件采用多层递进识别策略，最大化兼容各种 QQ 协议端的消息格式：

1. **OneBot 标准消息段**：匹配消息段 `type` 为 `redbag` / `qqwallet` / `wallet`
2. **QQNT 内部结构**：匹配 `elementType=9`（walletElement），参考 [LiteLoaderQQNT-Grab-RedBag](https://github.com/WJZ-P/LiteLoaderQQNT-Grab-RedBag) 的实现
3. **红包关键字段递归搜索**：在整个事件载荷中递归搜索 `billNo` / `pcBody` / `wishing` / `redChannel` / `stringIndex` / `walletElement` 等关键字段（含 snake_case 变体）
4. **纯文本兜底**：消息文本中包含 "红包" 关键词

同时支持以下字段的提取：
- `billNo` / `bill_no`（红包单号）
- `pcBody` / `pc_body`（红包数据体）
- `msgSeq` / `msg_seq` / `message_seq`（消息序列号）
- `stringIndex` / `string_index`（索引）
- `redChannel` / `red_channel`（红包渠道，32 = 口令红包）
- `peerUid` / `peer_uid` / `peerUin` / `peer_uin`（目标 UID）
- `chatType` / `chat_type`（会话类型）

## 📋 管理命令

| 命令 | 权限 | 说明 |
|------|------|------|
| `/redbag-status` | 仅管理员 | 查看插件运行状态与核心配置摘要 |

## 🛠 技术细节

- **异步架构**：基于 `asyncio`，所有 I/O 操作均为非阻塞
- **去重保护**：LRU 双结构（`deque` + `set`），容量 2000，O(1) 查重
- **多 payload 回退**：每次抢红包尝试 4 种不同的 payload 结构：
  - 嵌套格式 `{ grabRedBagReq: { ... } }`
  - 扁平 camelCase 格式
  - 扁平 snake_case 格式
  - 关键字段精简格式
- **日志纪律**：所有异常日志最高 WARNING 级别，调试日志统一 INFO 级别
- **配置热更新**：配置通过 AstrBot 框架管理，WebUI 修改后即时生效

## ❓ FAQ

### Q：安装后为什么没有抢到红包？

A：这取决于你使用的 QQ 协议端。本插件依赖协议端将红包的结构化数据（如 `billNo`、`msgSeq` 等）传递给 AstrBot，并提供对应的抢红包 Action 接口。如果协议端未暴露这些数据（比如 NapCat Docker 版目前将红包消息的 `message` 字段传递为空数组），插件会识别消息但无法执行抢红包操作。

**排查步骤**：
1. 开启 `debug.enable_debug_log` 和 `debug.log_raw_event`
2. 在目标群中触发一个红包
3. 查看 AstrBot 日志中 `[astrbot_plugin_redbag][debug]` 开头的输出
4. 如果看到"识别到红包"但 action 全部失败，说明协议端暂不支持

### Q：如何只在特定群生效？

A：将 `scope.mode` 设置为 `whitelist`，然后在 `scope.group_ids` 或 `scope.session_ids` 中添加目标群号 / 会话 ID。

### Q：日志太多怎么办？

A：确保 `debug.log_unmatched_message` 关闭（默认已关闭）。如果不需要调试信息，将 `debug.enable_debug_log` 关闭即可。

## 📄 许可

MIT License

## 🔗 相关项目

- [AstrBot](https://github.com/Soulter/AstrBot) — 多平台 LLM 机器人框架
- [LiteLoaderQQNT-Grab-RedBag](https://github.com/WJZ-P/LiteLoaderQQNT-Grab-RedBag) — 本插件的红包识别逻辑参考来源
