"""协议解析、token 鉴权与版本范围校验测试。"""

import unittest

from bridge.protocol import (
    DIR_C2S,
    MSG_AUTH,
    ProtocolError,
    build_auth_result,
    check_protocol_range,
    extract_astrbot_id,
    generate_ws_token,
    make_envelope,
    parse_envelope,
    validate_port,
    verify_token,
)


class ProtocolTests(unittest.TestCase):
    def test_parse_valid_auth_envelope(self) -> None:
        env = make_envelope(
            MSG_AUTH,
            {"astrbot_id": "bot_001", "token": "secret123"},
            direction=DIR_C2S,
            msg_id="m1",
            ts_ms=1700000000000,
        )
        parsed = parse_envelope(env.to_json())
        self.assertEqual(parsed.v, 1)
        self.assertEqual(parsed.id, "m1")
        self.assertEqual(parsed.type, MSG_AUTH)
        self.assertEqual(extract_astrbot_id(parsed.payload), "bot_001")

    def test_extract_astrbot_id_strict(self) -> None:
        self.assertEqual(extract_astrbot_id({"instance_id": "legacy_01"}), "")
        self.assertEqual(extract_astrbot_id({"astrbot_id": "primary_01"}), "primary_01")

    def test_parse_invalid_cases(self) -> None:
        with self.assertRaises(ProtocolError) as ctx:
            parse_envelope("{not json")
        self.assertEqual(ctx.exception.code, "invalid_json")

        with self.assertRaises(ProtocolError) as ctx2:
            parse_envelope('{"v": 2, "id": "1", "type": "auth", "payload": {}}')
        self.assertEqual(ctx2.exception.code, "unsupported_version")

        with self.assertRaises(ProtocolError) as ctx3:
            parse_envelope('{"v": 1, "id": "1", "type": "unknown", "payload": {}}')
        self.assertEqual(ctx3.exception.code, "invalid_type")

    def test_verify_token(self) -> None:
        self.assertFalse(verify_token("", "anything"))
        self.assertFalse(verify_token("abc", ""))
        self.assertFalse(verify_token("abc", "abd"))
        self.assertTrue(verify_token("abc123", "abc123"))

    def test_generate_token_and_validate_port(self) -> None:
        t1 = generate_ws_token()
        t2 = generate_ws_token()
        self.assertGreaterEqual(len(t1), 24)
        self.assertNotEqual(t1, t2)

        self.assertEqual(validate_port(6199), (6199, None))
        self.assertEqual(validate_port("8080"), (8080, None))
        self.assertEqual(validate_port(""), (6199, None))
        self.assertEqual(validate_port(None), (6199, None))
        p_low, err_low = validate_port(1023)
        self.assertEqual(p_low, 6199)
        self.assertIsNotNone(err_low)
        p_high, err_high = validate_port(70000)
        self.assertEqual(p_high, 6199)
        self.assertIsNotNone(err_high)
        p_bool, err_bool = validate_port(True)
        self.assertEqual(p_bool, 6199)
        self.assertIsNotNone(err_bool)

    def test_protocol_range_and_auth_result(self) -> None:
        self.assertEqual(check_protocol_range({"protocol_min": 1, "protocol_max": 2}), (True, ""))
        ok, _ = check_protocol_range({"protocol_min": 2, "protocol_max": 3})
        self.assertFalse(ok)
        res = build_auth_result(ok=True, astrbot_id="bot_1")
        self.assertTrue(res.payload["ok"])
        self.assertEqual(res.payload["astrbot_id"], "bot_1")


if __name__ == "__main__":
    unittest.main()
