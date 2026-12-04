# 天使化身兼容插件（Angel Avatar Plugin）

为 Minecraft **26.1.2（NeoForge）** 模组「天使化身」（`angelavatar`）配套的 AstrBot 插件（`astrbot_plugin_angel_avatar`），负责维护与模组间的 WebSocket 长连接、接收游戏状态/事件、接入 AstrBot 人格与「天使之魂」（`astrbot_plugin_angel_memory`）长期记忆体系，并通过统一的 `mc_action` 与 `query_avatar_state` 工具完成动作下发与状态查询。

> **支持版本**：当前仅支持 **Minecraft 26.1.2（NeoForge，客户端与服务端均需安装）**，AstrBot 版本要求 `>=4.24,<5`。本仓库仅包含 AstrBot 插件侧实现，不包含 Minecraft 模组（Java/NeoForge）代码。
>
> **AI 辅助开发声明**：本项目代码与文档在人工架构设计、审查与测试把关下，大量借助 AI 编程助手（LLM）辅助生成与迭代，请按需审阅后再用于生产环境。

---

## 核心特性

1. **WebSocket 长连接与首帧鉴权**
   - 默认监听 `0.0.0.0:6199`，**根路径 `/`**。
   - **首帧 `auth` 鉴权**：不在 HTTP Header 中传递 `Authorization`，而是在建立 WS 后第一帧发送 `type="auth"` JSON 信封校验 `token` 与 `astrbot_id`。
2. **多假人接入与配置面板唯一事实源**
   - 单插件实例支持同时接入多个 Minecraft 假人。
   - 插件在加载与配置保存时自动扫描 AstrBot 可用人格/机器人，生成默认 `astrbot_id` 并输出到配置面板 `available_astrbot_bots` 与 `bots` 列表中。
   - 用户可在插件配置面板自行修改每个假人的 `astrbot_id`、显示名与绑定人格；**配置面板中的 `astrbot_id` 即为插件与模组双方的唯一事实源**，未登记或已停用的 `astrbot_id` 将被拒绝接入。
3. **方案 A 主管道接入 + 天使之魂兼容 + 天使之心隔离**
   - 模组上行的聊天与触发式事件会合成为 `AngelAvatarEvent`（`AstrMessageEvent` 子类）推入 AstrBot 主事件队列，天然触发人格系统提示词与「天使之魂」的记忆检索/反思/笔记工具（`angel_remember`、`angel_recall`、`angel_note_read`、`angel_note_create`）。
   - 同时构造与天使之魂兼容的 `event.angelheart_context`（含 `secretary_decision` 检索线索）并显式设置 `angelheart_prompt_rewritten = False`。
   - **冲突隔离**：使用 `MessageType.OTHER_MESSAGE`（避开天使之心的 `GROUP_MESSAGE | PRIVATE_MESSAGE` 群聊监听），并在处理链 `StarRequestSubStage` 阶段自动将 `astrbot_plugin_angel_heart` 从本合成事件的 `plugins_name` 列表中剔除，防止天使之心的防抖扣押、账本重写或长文转图拦截影响假人控制，从而实现与天使之心安全共存。
4. **33 项动态能力集 + 本地自主本能层 + 统一动作/查询工具**
   - 注册 `mc_action`（动作任务队列）与 `query_avatar_state`（按需主动查询）两个工具，不硬编码动作白名单，按 `astrbot_id` 动态缓存模组上报的 `state_report(kind="capabilities")` 并写入 `system_prompt` 命中前缀缓存。
   - 配套轻量化双端模组（客户端与服务端均需安装）支持 **Fox Model Loader（YSM 3D 模型）→ 2D 皮肤 → 内置皮肤**三级降级，内置 **3D A\* 寻路**、**坐船钓鱼**、**自适应放风筝/跳劈**、**低血量零延迟保命反射**以及 `telemetry.yml` 空闲退避降级，软兼容 TPA Anywhere、WarpUtils、Curios API 等生态模组。
   - **任务队列与运行态感知**：通过 `type="action"`（`s2c`）直接下发 `{"tasks": [...]}` 队列（含 `action`、`args`、可选 MC tick `start_time`/`end_time`），并消费模组集中上报的 `state_report(kind="runtime")`（`running`/`queued`/`done`/`cooldowns`）回灌给 LLM。
   - 支持 **`schedule`**：插件侧相对延时（`delay_sec`）与绝对时间戳（`at_sec`，Unix 秒）定时投递，受 `action_time_window_sec`（可配置，默认 `60` 秒）强制校验。
5. **QQ / IM 跨端状态查询与可选远程动作（带安全白名单）**
   - `cross_platform.enable_im_query`（默认开启）：允许授权 IM 会话通过 `query_avatar_state`（支持 `summary` 缓存摘要及 8 类实时目标）查询假人在 MC 里的实时情况。
   - `cross_platform.enable_im_remote_action`（**默认关闭**）：仅当开启且 `im_remote_action_whitelist` 非空并命中会话 UMO / 用户 ID 时，才允许在 IM 中远程调用 `mc_action`。
   - **安全警告**：远程控制容易引发误操作或越权风险，请**仅对本人/可信管理员私聊**配置 `im_remote_action_whitelist`，切勿在公开群聊开放，以免造成游戏内物品损失或建筑破坏。

---

## 安装与配置

### 1. 安装插件

将本仓库放入 AstrBot 的 `data/plugins/astrbot_plugin_angel_avatar` 目录（或通过 AstrBot 插件管理器安装），确保依赖已安装：

```bash
pip install -r requirements.txt
```

### 2. 插件配置面板说明

在 AstrBot WebUI 中打开本插件配置页：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `ws_host` | `0.0.0.0` | WebSocket 监听地址 |
| `ws_port` | `6199` | WebSocket 监听端口（路径固定 `/`） |
| `ws_token` | `""` | **必填**，与模组配置一致的鉴权密钥，留空会拒绝接入 |
| `action_time_window_sec` | `60` | `mc_action` 允许下发的最大时间窗口（秒） |
| `event_rate_limit_sec` | `1.5` | 非聊天类高频状态触发 LLM 思考的最小冷却秒数 |
| `bypass_angelheart` | `true` | 是否对假人事件隔离天使之心 |
| `forward_llm_reply_as_say` | `false` | 是否把 LLM 额外输出的纯文本回复自动转为 `say` 动作 |
| `auto_discover_bots` | `true` | 是否自动扫描 AstrBot 可用人格并生成默认 `astrbot_id` |
| `available_astrbot_bots` | `[]` | 只读对照 JSON，实时展示检测到的可用机器人及其当前生效的 `astrbot_id` |
| `bots` | `[]` | 假人实例绑定列表（服务器与插件全局唯一 `astrbot_id`，注意：**与假人背包绑定，随意切换会丢失物品**） |

### 3. AstrBot 全局会话白名单注意

如果你的 AstrBot 在 **配置 -> 访问控制 -> 白名单** 中开启了 `enable_id_white_list` 且白名单列表非空，请将配置面板中假人的 `astrbot_id`（或完整 UMO：`angelavatar:OtherMessage:<astrbot_id>`）加入白名单，否则 AstrBot 框架的 `WhitelistCheckStage` 会拦截该假人事件。

### 4. 模组侧对应配置示例

```yaml
astrbot_url: ws://127.0.0.1:6199
astrbot_id: <填写你在插件配置面板 bots 列表中看到的 astrbot_id>
```

---

## 协议摘要（c2s / s2c）

连接地址：`ws://<host>:6199/`，统一 JSON 信封：

```json
{
  "v": 1,
  "id": "uuid-or-seq",
  "dir": "c2s",
  "type": "auth",
  "ts": 1764200000000,
  "payload": {}
}
```

首帧 `auth` 示例（`c2s`）：

```json
{
  "v": 1,
  "id": "auth-1",
  "dir": "c2s",
  "type": "auth",
  "ts": 1764200000000,
  "payload": {
    "astrbot_id": "bot_default_a1b2c3d4",
    "token": "your-secret-token",
    "client": "angel-avatar",
    "player_id": "angel_avatar_001",
    "protocol_min": 1,
    "protocol_max": 1
  }
}
```

`mc_action` 工具调用示例（对齐模组 `args` + `tasks` 队列 + 插件侧相对/绝对定时）：

```json
{
  "actions": [
    {"action": "look_at", "args": {"x": 120.5, "y": 65.0, "z": -310.5}},
    {"action": "move", "args": {"x": 120.5, "y": 64.0, "z": -310.5, "mode": "walk"}, "start_time": 0, "end_time": 0},
    {"action": "say", "args": {"text": "我过来了！"}}
  ],
  "schedule": [
    {"delay_sec": 5, "action": "emote", "args": {"anim": "wave"}},
    {
      "at_sec": 1764200030,
      "actions": [
        {"action": "posture", "args": {"pose": "sneak"}},
        {"action": "say", "args": {"text": "时间到了！"}}
      ]
    }
  ]
}
```

---

## 记忆共享与社区扩展钩子（独立记忆分柜）

当前版本默认采用 **共享记忆模式**：所有通过本插件接入的假人共用 AstrBot 既有人格记忆与「天使之魂」长期记忆（当天使之魂使用 `persona` 模式或公共池时可直接跨群/跨世界共享回忆；同时合成事件设置了 `group_id = astrbot_id`，使知识库自动域配置可按假人 ID 独立生效）。

本插件暂不内置“按假人实例完全隔离长期记忆”的开关，但在 [`core/event_factory.py`](core/event_factory.py) 中保留了扩展钩子 `resolve_memory_scope_hook(bot)`。如需在社区二开中为每个 `astrbot_id` 分配独立记忆空间，可按以下方式扩展：

1. **方式一（零改代码，直接配天使之魂）**：在「天使之魂」中将 `conversation_scope_mode` 设为 `group`，并在 `conversation_scope_map` 中为每个假人 UMO（`angelavatar:OtherMessage:<astrbot_id>`）映射独立的记忆分组名。
2. **方式二（插件侧二次开发）**：完善 `core/event_factory.py` 中的 `resolve_memory_scope_hook(bot)`，并通过事件 extra 或同步调用天使之魂 `plugin_context.resolve_memory_scope()` / 自定义映射逻辑，为不同 `astrbot_id` 注入独立记忆域。

---

## 遇到问题

**模组连不上或鉴权被拒**：确认插件配置了非空 `ws_token` 且与模组 `astrbot_token` 一致；检查模组 `astrbot_id` 是否在插件配置面板 `bots` 列表中且处于启用状态，端口默认 `6199`（根路径 `/`）。

**假人收到游戏聊天但没反应**：如果 AstrBot 开启了「全局会话白名单（`enable_id_white_list`）」，记得把 `astrbot_id` 或 `angelavatar:OtherMessage:<astrbot_id>` 加入白名单。

**动作下发失败**：确认模组已完成建连并上报 `capabilities`，且对应能力在模组侧处于启用状态；定时任务需落在 `action_time_window_sec`（默认 60 秒）内。

**QQ 里远程下发动作被拒**：`cross_platform.enable_im_remote_action` 默认关闭且强制校验白名单，请确认已开启并在 `im_remote_action_whitelist` 中填写了当前私聊 UMO 或用户 ID。

**查看在线状态**：在任意聊天窗口发送 `/avatar` 即可核对已配置假人与实时连接状态。

## 开发与测试

技术调研文档见 [天使之心联动机制调查](docs/天使之心联动机制调查.md)。使用 Python 标准库 `unittest` 运行单元测试：

```bash
python3 -m unittest discover -s tests -v
```

## 许可证

[MIT License](LICENSE)

本插件与第三方插件的联动仅通过 AstrBot 事件契约与工具接口完成，不拷贝、不直接导入第三方插件源码。

## 致谢

- [AstrBot](https://github.com/AstrBotDevs/AstrBot) — 强大而开放的聊天机器人框架
- [天使之魂 (astrbot_plugin_angel_memory)](https://github.com/kawayiYokami/astrbot_plugin_angel_memory) 与 [天使之心 (astrbot_plugin_angel_heart)](https://github.com/kawayiYokami/astrbot_plugin_angel_heart)（作者 `kawayiYokami`）— 赋予 AI 温度与长期记忆的生态标杆
- 所有愿意把 AI 人格带进方块世界一起冒险的人

---

让熟悉的人格，走进同一个方块世界。Angel Avatar Plugin
