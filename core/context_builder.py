"""将 MC 上行状态/事件转为 Prompt、压缩上下文与天使之魂兼容的 angelheart_context。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

try:
    from ..bridge.instance_registry import BotEntry, WorldSnapshot
    from ..bridge.protocol import MSG_EVENT, MSG_STATE_REPORT, Envelope
except ImportError:
    from bridge.instance_registry import BotEntry, WorldSnapshot
    from bridge.protocol import MSG_EVENT, MSG_STATE_REPORT, Envelope


HIGH_PRIORITY_EVENTS = frozenset({"chat", "damage", "death"})


@dataclass(slots=True)
class ParsedGameInput:
    """规范化后的上行游戏消息。"""

    prompt_text: str
    sender_id: str
    sender_name: str
    event_name: str
    is_chat: bool
    should_trigger: bool

    @property
    def is_high_priority(self) -> bool:
        return self.is_chat or self.event_name in HIGH_PRIORITY_EVENTS


def _is_self_sender(bot: BotEntry, sender_id: str, sender_name: str, player_id: str = "") -> bool:
    candidates = {
        v.strip().lower()
        for v in (bot.astrbot_id, bot.display_name, player_id)
        if isinstance(v, str) and v.strip()
    }
    if sender_id and sender_id.strip().lower() in candidates:
        return True
    if sender_name and sender_name.strip().lower() in candidates:
        return True
    return False


def parse_incoming_envelope(
    bot: BotEntry,
    envelope: Envelope,
    snapshot: WorldSnapshot,
    *,
    bot_player_id: str = "",
    trigger_on_sight_player: bool = False,
) -> ParsedGameInput:
    """解析 mod 上报的 event / state_report 并更新快照。"""
    payload = envelope.payload

    if envelope.type == MSG_STATE_REPORT:
        kind = str(payload.get("kind") or "custom").strip()
        seq_raw = payload.get("seq")
        seq = int(seq_raw) if isinstance(seq_raw, (int, float)) else None
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {"value": data}
        accepted = snapshot.apply_state_report(kind, data_dict, seq=seq)
        reason = str(payload.get("reason") or "periodic").strip().lower()
        should_trigger = bool(accepted and reason == "triggered")
        prompt_text = f"[MC状态触发:{kind}] {json.dumps(data_dict, ensure_ascii=False)}"
        return ParsedGameInput(
            prompt_text=prompt_text,
            sender_id=f"mc_world:{bot.astrbot_id}",
            sender_name="Minecraft世界",
            event_name=f"state_{kind}",
            is_chat=False,
            should_trigger=should_trigger,
        )

    if envelope.type == MSG_EVENT:
        event_name = str(payload.get("event") or "unknown").strip().lower()
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {"raw": data}
        snapshot.record_event(event_name, data_dict)

        if event_name == "chat":
            sender_name = str(
                data_dict.get("sender_name")
                or data_dict.get("sender")
                or data_dict.get("player_name")
                or "玩家"
            ).strip()
            sender_id = str(
                data_dict.get("sender_id")
                or data_dict.get("uuid")
                or sender_name
            ).strip()
            text = str(data_dict.get("text") or data_dict.get("message") or "").strip()
            channel = str(data_dict.get("channel") or "global").strip()
            if not text or _is_self_sender(bot, sender_id, sender_name, bot_player_id):
                return ParsedGameInput(
                    prompt_text="",
                    sender_id=sender_id or "mc_player",
                    sender_name=sender_name,
                    event_name="chat",
                    is_chat=True,
                    should_trigger=False,
                )
            prefix = f"[MC聊天/{channel}]" if channel and channel != "global" else "[MC聊天]"
            return ParsedGameInput(
                prompt_text=f"{prefix} {sender_name}: {text}",
                sender_id=sender_id or sender_name,
                sender_name=sender_name,
                event_name="chat",
                is_chat=True,
                should_trigger=True,
            )

        sender_name = str(
            data_dict.get("player_name")
            or data_dict.get("attacker")
            or data_dict.get("source")
            or "Minecraft世界"
        ).strip()
        sender_id = str(data_dict.get("sender_id") or f"mc_event:{event_name}").strip()
        summary = _format_non_chat_event(event_name, data_dict)
        should_trigger = True
        if event_name == "sight_player" and not trigger_on_sight_player:
            should_trigger = False
        return ParsedGameInput(
            prompt_text=summary,
            sender_id=sender_id,
            sender_name=sender_name,
            event_name=event_name,
            is_chat=False,
            should_trigger=should_trigger,
        )

    return ParsedGameInput(
        prompt_text="",
        sender_id="mc_system",
        sender_name="Minecraft",
        event_name=envelope.type,
        is_chat=False,
        should_trigger=False,
    )


def _format_non_chat_event(event_name: str, data: dict[str, Any]) -> str:
    if event_name == "damage":
        src = data.get("source") or data.get("attacker") or "未知来源"
        amount = data.get("amount", "?")
        hp = data.get("health_after", data.get("health", "?"))
        return f"[MC事件:受击] 受到来自 {src} 的 {amount} 点伤害，当前生命 {hp}"
    if event_name == "death":
        cause = data.get("message") or data.get("source") or "未知原因"
        return f"[MC事件:死亡] 假人已死亡（{cause}）"
    if event_name == "join":
        player = data.get("player_name") or data.get("sender") or "玩家"
        return f"[MC事件:加入] 玩家 {player} 加入了游戏"
    if event_name == "leave":
        player = data.get("player_name") or data.get("sender") or "玩家"
        return f"[MC事件:离开] 玩家 {player} 离开了游戏"
    if event_name == "advancement":
        player = data.get("player_name") or ""
        adv = data.get("advancement") or data.get("title") or ""
        return f"[MC事件:成就] {player} 达成成就 {adv}".strip()
    if event_name == "dimension_change":
        dim = data.get("to") or data.get("dimension") or ""
        return f"[MC事件:切换维度] 当前进入 {dim}".strip()
    if event_name == "sight_player":
        players = data.get("players")
        if isinstance(players, list) and players:
            return f"[MC事件:视野玩家变化] 16格视野内玩家: {', '.join(str(p) for p in players)}"
        return "[MC事件:视野玩家变化] 16格视野内暂无其他玩家"
    return f"[MC事件:{event_name}] {json.dumps(data, ensure_ascii=False)}"


def build_angelheart_context_json(
    bot: BotEntry,
    parsed: ParsedGameInput,
    snapshot: WorldSnapshot,
    *,
    ts_sec: float | None = None,
) -> str:
    """生成与天使之魂兼容的 event.angelheart_context JSON 字符串。"""
    now = ts_sec if ts_sec is not None else time.time()
    entities: list[str] = [bot.display_name]
    if parsed.sender_name and parsed.sender_name not in entities:
        entities.append(parsed.sender_name)
    dim = snapshot.pose.get("dim")
    if isinstance(dim, str) and dim:
        entities.append(dim)

    keywords = [parsed.event_name, "Minecraft"]
    for tok in parsed.prompt_text.replace(":", " ").split():
        cleaned = tok.strip("[](),.!?，。！？")
        if 2 <= len(cleaned) <= 24 and cleaned not in keywords:
            keywords.append(cleaned)
        if len(keywords) >= 6:
            break

    # 非聊天/纯世界状态事件不把原始坐标/数值 JSON 塞进 chat_records 或 facts，避免污染天使之魂长期记忆库
    if parsed.event_name.startswith("state_"):
        context_obj = {
            "chat_records": [],
            "secretary_decision": {
                "should_reply": True,
                "is_questioned": False,
                "is_interesting": False,
                "topic": "Minecraft:游戏状态",
                "reply_target": "",
                "entities": [bot.display_name],
                "facts": [],
                "keywords": ["Minecraft"],
                "reply_strategy": "仅结合当前临时游戏状态决定动作，不记录环境数值到长期记忆",
            },
        }
        return json.dumps(context_obj, ensure_ascii=False)

    context_obj = {
        "chat_records": [
            {
                "role": "user",
                "content": [{"type": "text", "text": parsed.prompt_text}],
                "sender_id": parsed.sender_id,
                "sender_name": parsed.sender_name,
                "sender_role": "群友",
                "timestamp": now,
            }
        ],
        "secretary_decision": {
            "should_reply": True,
            "is_questioned": parsed.is_chat,
            "is_interesting": True,
            "topic": f"Minecraft:{parsed.event_name}",
            "reply_target": parsed.sender_name,
            "entities": entities[:8],
            "facts": [parsed.prompt_text[:120]],
            "keywords": keywords[:6],
            "reply_strategy": "结合长期记忆与当前游戏世界状态，通过 mc_action 工具做出自然反应与动作决策",
        },
    }
    return json.dumps(context_obj, ensure_ascii=False)


def format_temp_world_context(snapshot: WorldSnapshot, bot: BotEntry) -> str:
    """生成写入 extra_user_content_parts 的临时动态游戏环境与运行态上下文（不含稳定能力集，保护前缀缓存）。"""
    parts = [f"[化身身份] astrbot_id={bot.astrbot_id} 名称={bot.display_name}"]
    parts.append(snapshot.format_compact_summary())
    if snapshot.recent_events:
        recent_lines = []
        for ev in list(snapshot.recent_events)[-4:]:
            recent_lines.append(f"  - {ev['event']}: {json.dumps(ev['data'], ensure_ascii=False)}")
        parts.append("[近期游戏事件]\n" + "\n".join(recent_lines))
    return "\n".join(parts)


def format_avatar_system_instruction(
    bot: BotEntry,
    max_window_sec: int,
    capabilities_text: str = "",
) -> str:
    """注入 system_prompt 的稳定假人控制规范与模组能力集（利于命中 LLM 前缀缓存）。"""
    base = (
        f"\n# Minecraft 天使化身控制说明 ({bot.display_name} / {bot.astrbot_id})\n"
        "- 你当前正作为一名 Minecraft 游戏内假人实体与玩家共处同一世界。\n"
        "- 如需执行任何游戏内动作或发言，必须调用唯一工具 `mc_action`，且只能使用下方 `[当前假人已启用能力]` 中列出的能力名与 `args` 参数结构。\n"
        "- 如需主动获取最新位置、血量、双手物品、快捷栏、背包、环境或周围实体，可调用 `query_avatar_state` 工具。\n"
        "- `mc_action` 支持两种模式（可在同一次调用中同时提供）：\n"
        "  1. `actions`：立即整批投递给模组任务队列的动作列表（预输入），每项包含 `action`、`args`，可选 MC `gameTime` tick 级的 `start_time` / `end_time`（0 表示不限）。\n"
        "  2. `schedule`：插件侧定时任务列表，支持相对延时 `delay_sec` 或绝对 Unix 秒级时间戳 `at_sec`，单条定时项也支持嵌套 `actions` 列表。\n"
        f"- 时间窗口上限：插件侧定时任务的相对延时与绝对时间偏移均不得超过 {max_window_sec} 秒。\n"
        "- 请留意 `[当前游戏状态]` 中的 `动作运行态` 与 `最近完成任务`（如 `failed` 及原因），据此调整下一步决策；不需要行动时可不调用工具。\n"
    )
    if capabilities_text:
        return f"{base}\n{capabilities_text}\n"
    return base
