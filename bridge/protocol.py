"""WebSocket 通信协议定义与帧校验。"""

from __future__ import annotations

import hmac
import json
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

PROTOCOL_VERSION = 1

DIR_C2S = "c2s"
DIR_S2C = "s2c"

VALID_DIRS = frozenset({DIR_C2S, DIR_S2C})

MSG_AUTH = "auth"
MSG_AUTH_RESULT = "auth_result"
MSG_HEARTBEAT = "heartbeat"
MSG_ACTION = "action"
MSG_QUERY = "query"
MSG_QUERY_RESULT = "query_result"
MSG_STATE_REPORT = "state_report"
MSG_EVENT = "event"
MSG_ERROR = "error"
MSG_BATCH = "batch"

VALID_TYPES = frozenset(
    {
        MSG_AUTH,
        MSG_AUTH_RESULT,
        MSG_HEARTBEAT,
        MSG_ACTION,
        MSG_QUERY,
        MSG_QUERY_RESULT,
        MSG_STATE_REPORT,
        MSG_EVENT,
        MSG_ERROR,
        MSG_BATCH,
    }
)


class ProtocolError(ValueError):
    """协议解析或校验失败。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(slots=True)
class Envelope:
    """统一 JSON 协议信封。"""

    v: int
    id: str
    dir: str
    type: str
    ts: int
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "v": self.v,
            "id": self.id,
            "dir": self.dir,
            "type": self.type,
            "ts": self.ts,
            "payload": self.payload,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


def now_ms() -> int:
    return int(time.time() * 1000)


def make_envelope(
    msg_type: str,
    payload: dict[str, Any] | None = None,
    *,
    direction: str = DIR_S2C,
    msg_id: str | None = None,
    ts_ms: int | None = None,
) -> Envelope:
    if msg_type not in VALID_TYPES:
        raise ProtocolError("invalid_type", f"不支持的消息类型: {msg_type}")
    if direction not in VALID_DIRS:
        raise ProtocolError("invalid_dir", f"不支持的消息方向: {direction}")
    return Envelope(
        v=PROTOCOL_VERSION,
        id=msg_id or uuid.uuid4().hex,
        dir=direction,
        type=msg_type,
        ts=ts_ms if ts_ms is not None else now_ms(),
        payload=dict(payload or {}),
    )


def parse_envelope(raw: str | bytes) -> Envelope:
    """解析并校验客户端上行信封。"""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("invalid_encoding", f"UTF-8 解码失败: {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProtocolError("invalid_json", f"JSON 解析失败: {exc}") from exc

    if not isinstance(data, dict):
        raise ProtocolError("invalid_envelope", "消息信封必须为 JSON 对象")

    v = data.get("v")
    if v != PROTOCOL_VERSION:
        raise ProtocolError("unsupported_version", f"不支持的协议版本: {v!r}")

    msg_id = str(data.get("id") or "").strip()
    if not msg_id:
        raise ProtocolError("missing_id", "信封缺少非空 id")

    direction = data.get("dir", DIR_C2S)
    if direction not in VALID_DIRS:
        raise ProtocolError("invalid_dir", f"非法方向字段 dir: {direction!r}")

    msg_type = data.get("type")
    if msg_type not in VALID_TYPES:
        raise ProtocolError("invalid_type", f"未知消息类型 type: {msg_type!r}")

    ts_raw = data.get("ts")
    ts = int(ts_raw) if isinstance(ts_raw, (int, float)) else now_ms()

    payload = data.get("payload")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ProtocolError("invalid_payload", "payload 必须为 JSON 对象")

    return Envelope(
        v=v,
        id=msg_id,
        dir=direction,
        type=msg_type,
        ts=ts,
        payload=payload,
    )


def extract_astrbot_id(payload: dict[str, Any]) -> str:
    """从 auth payload 中读取唯一事实源 astrbot_id。"""
    val = payload.get("astrbot_id")
    return val.strip() if isinstance(val, str) and val.strip() else ""


def generate_ws_token() -> str:
    """生成默认的高强度随机鉴权 Token。"""
    return secrets.token_urlsafe(24)


def validate_port(port: Any, default: int = 6199) -> tuple[int, str | None]:
    """校验端口号有效性（1024~65535）；留空或 None 时静默使用默认值。"""
    if port is None or (isinstance(port, str) and not port.strip()):
        return default, None
    try:
        if isinstance(port, bool):
            raise ValueError("bool")
        val = int(port)
    except (TypeError, ValueError):
        return default, f"端口号 {port!r} 不是有效整数，已回退默认端口 {default}"
    if not (1024 <= val <= 65535):
        return default, f"端口号 {val} 超出有效范围 (1024~65535)，已回退默认端口 {default}"
    return val, None


def verify_token(expected_token: str, provided_token: Any) -> bool:
    """恒定时间比较鉴权 Token；服务端未配置 token 时一律拒绝。"""
    expected = (expected_token or "").strip()
    if not expected:
        return False
    if not isinstance(provided_token, str):
        return False
    provided = provided_token.strip()
    if not provided:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))


def check_protocol_range(payload: dict[str, Any]) -> tuple[bool, str]:
    """校验模组声明的协议版本范围是否兼容 v1。"""
    p_min = payload.get("protocol_min", PROTOCOL_VERSION)
    p_max = payload.get("protocol_max", PROTOCOL_VERSION)
    try:
        p_min_i = int(p_min)
        p_max_i = int(p_max)
    except (TypeError, ValueError):
        return False, "protocol_min/protocol_max 必须为整数"
    if p_min_i > p_max_i:
        return False, f"无效的协议范围: [{p_min_i}, {p_max_i}]"
    if not (p_min_i <= PROTOCOL_VERSION <= p_max_i):
        return False, f"协议版本不兼容，需要包含 v{PROTOCOL_VERSION}，收到 [{p_min_i}, {p_max_i}]"
    return True, ""


def build_auth_result(
    *,
    ok: bool,
    astrbot_id: str = "",
    error: str = "",
    server_tick_ms: int = 50,
    plugin_policy: dict[str, Any] | None = None,
) -> Envelope:
    payload: dict[str, Any] = {
        "ok": ok,
        "protocol": PROTOCOL_VERSION,
        "server_tick_ms": server_tick_ms,
    }
    if astrbot_id:
        payload["astrbot_id"] = astrbot_id
    if plugin_policy is not None and ok:
        payload["plugin_policy"] = dict(plugin_policy)
    if error:
        payload["error"] = error
    return make_envelope(MSG_AUTH_RESULT, payload, direction=DIR_S2C)


def build_error(code: str, message: str, *, fatal: bool = False) -> Envelope:
    return make_envelope(
        MSG_ERROR,
        {"code": code, "message": message, "fatal": fatal},
        direction=DIR_S2C,
    )
