"""统一的 Minecraft 假人状态主动查询 LLM 工具（query_avatar_state）。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from astrbot.api import FunctionTool
from astrbot.core.agent.run_context import ContextWrapper
from astrbot.core.astr_agent_context import AstrAgentContext

from bridge.action_dispatcher import ActionDispatcher, ActionValidationError


def _query_avatar_state_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "enum": [
                    "pose",
                    "vitals",
                    "runtime",
                    "hands",
                    "hotbar",
                    "inventory",
                    "world_env",
                    "surroundings",
                ],
                "description": "要查询的状态目标类型",
            },
            "radius": {
                "type": "number",
                "minimum": 1.0,
                "maximum": 24.0,
                "description": "仅当 target 为 surroundings 时有效，查询半径（1.0~24.0，默认 8.0）",
            },
        },
        "required": ["target"],
    }


@dataclass
class QueryAvatarStateTool(FunctionTool[AstrAgentContext]):
    """唯一负责向 Minecraft 模组发起主动状态查询的 LLM 工具。"""

    dispatcher: ActionDispatcher | None = None
    timeout_sec: float = 5.0

    name: str = "query_avatar_state"
    description: str = (
        "向当前 Minecraft 假人模组主动查询实时状态。"
        "支持 target: pose / vitals / runtime / hands / hotbar / inventory / world_env / surroundings。"
    )
    parameters: dict[str, Any] = field(default_factory=_query_avatar_state_schema)

    async def call(self, context: ContextWrapper[AstrAgentContext], **kwargs: Any) -> str:
        if self.dispatcher is None:
            return json.dumps({"ok": False, "error": "查询分发器未初始化"}, ensure_ascii=False)

        event = getattr(context.context, "event", None)
        if event is None or event.get_platform_name() != "angelavatar":
            return json.dumps(
                {"ok": False, "error": "query_avatar_state 仅可在 Minecraft 假人会话中调用"},
                ensure_ascii=False,
            )

        astrbot_id = str(
            event.get_extra("angelavatar_bot_id") or event.get_session_id() or ""
        ).strip()
        if not astrbot_id:
            return json.dumps({"ok": False, "error": "无法识别当前假人 astrbot_id"}, ensure_ascii=False)

        target = str(kwargs.get("target") or "").strip()
        params: dict[str, Any] = {}
        if kwargs.get("radius") is not None:
            params["radius"] = kwargs["radius"]

        try:
            result = await self.dispatcher.query_state(
                astrbot_id=astrbot_id,
                target=target,
                params=params,
                timeout_sec=self.timeout_sec,
            )
            return json.dumps(result, ensure_ascii=False)
        except ActionValidationError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        except Exception as exc:
            return json.dumps(
                {"ok": False, "error": f"状态查询失败: {exc}"},
                ensure_ascii=False,
            )
