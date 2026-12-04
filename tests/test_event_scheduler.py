"""BotEventScheduler 优先级队列与积压事件合并/丢弃测试。"""

import unittest

from core.event_scheduler import BotEventScheduler


class BotEventSchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_drops_backlog_damage_and_low_priority(self) -> None:
        sched = BotEventScheduler(in_flight_timeout_sec=10.0)
        order: list[str] = []

        async def _emit(label: str) -> None:
            order.append(label)

        # 首条 damage 立即派发（0ms）
        r1 = await sched.enqueue("ava1", "damage", lambda: _emit("damage_1"))
        self.assertEqual(r1, "dispatched")
        self.assertEqual(order, ["damage_1"])

        # 回合进行中，连续来了 damage_2、damage_3（自动合并为最新一条）与 join（被高优丢弃）
        r2 = await sched.enqueue("ava1", "damage", lambda: _emit("damage_2"))
        r3 = await sched.enqueue("ava1", "damage", lambda: _emit("damage_3"))
        r4 = await sched.enqueue("ava1", "join", lambda: _emit("join_1"))
        self.assertEqual(r2, "coalesced")
        self.assertEqual(r3, "coalesced")
        self.assertEqual(r4, "dropped_by_higher")
        self.assertEqual(sched.pending_count("ava1"), 1)

        # 此时玩家发出 chat：立刻清空积压的 damage_3，只保留 chat
        r5 = await sched.enqueue("ava1", "chat", lambda: _emit("chat_hello"))
        self.assertEqual(r5, "queued_high")
        self.assertEqual(sched.pending_count("ava1"), 1)

        # chat 等待期间又来了 damage_4，应被直接丢弃（快照已更新）
        r6 = await sched.enqueue("ava1", "damage", lambda: _emit("damage_4"))
        self.assertEqual(r6, "dropped_by_higher")

        # 回合完成：直接放出 chat_hello，跳过所有积压 damage
        dispatched_next = await sched.on_turn_finished("ava1")
        self.assertTrue(dispatched_next)
        self.assertEqual(order, ["damage_1", "chat_hello"])

        # 下一回合完成：队列为空
        dispatched_none = await sched.on_turn_finished("ava1")
        self.assertFalse(dispatched_none)
        sched.shutdown()

    async def test_watchdog_timeout_dispatches_pending_chat_without_self_cancel(self) -> None:
        import asyncio

        sched = BotEventScheduler(in_flight_timeout_sec=0.05)
        # 覆写 _timeout 以测试毫秒级看门狗触发（__init__ 有 1s 下限）
        sched._timeout = 0.05
        order: list[str] = []

        async def _async_emit(label: str) -> None:
            # 模拟 dispatch 内部有异步 await（如 sync_bot_persona），若 watchdog 自取消会在这里被吞掉
            await asyncio.sleep(0.01)
            order.append(label)

        await sched.enqueue("ava1", "chat", lambda: _async_emit("chat_1"))
        await sched.enqueue("ava1", "chat", lambda: _async_emit("chat_2"))
        self.assertEqual(order, ["chat_1"])
        self.assertEqual(sched.pending_count("ava1"), 1)

        # 等待 watchdog 触发并完成异步 dispatch
        await asyncio.sleep(0.12)
        self.assertEqual(order, ["chat_1", "chat_2"])
        self.assertEqual(sched.pending_count("ava1"), 0)
        sched.shutdown()


if __name__ == "__main__":
    unittest.main()
