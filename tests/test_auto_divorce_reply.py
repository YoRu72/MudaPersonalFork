"""Auto-divorce catches Mudae's answers as they arrive (BORROW2 B, adapted from the original project)."""
import asyncio
import datetime
import unittest
from types import SimpleNamespace
from unittest import mock

import mudae_bot
from tests.test_kakera_snipe_ownership import _create_test_client


class AutoDivorceReplyTests(unittest.IsolatedAsyncioTestCase):
    """Other players rolling in the channel must not make an auto-divorce give up."""

    def setUp(self):
        log_patch = mock.patch.object(mudae_bot.BotLogger, "log")
        self.log = log_patch.start()
        self.addCleanup(log_patch.stop)
        for patch in (
            mock.patch.object(mudae_bot, "pause_interruptible_sleep", new=mock.AsyncMock(return_value=True)),
            mock.patch.object(mudae_bot, "DIVORCE_REPLY_SECONDS", 0.3),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.bot, self.channel = _create_test_client()
        self.next_id = 20000
        self.history = []

        async def history(limit=12, before=None):
            for message in list(reversed(self.history))[:limit]:
                yield message

        self.channel.history = history

    def mudae_message(self, content, reference_id=None):
        self.next_id += 1
        return SimpleNamespace(
            id=self.next_id, channel=self.channel, author=SimpleNamespace(id=mudae_bot.TARGET_BOT_ID),
            content=content, created_at=datetime.datetime.now(datetime.timezone.utc), guild=None,
            embeds=[], components=[], interaction=None,
            reference=SimpleNamespace(message_id=reference_id) if reference_id else None,
        )

    def answer_with(self, replies, noise=0, deliver=True):
        """Reply to each send as Mudae would, with other players' rolls in between."""
        pending = list(replies)

        async def send(content, **kwargs):
            self.channel.sent.append(content)
            self.next_id += 1
            sent = SimpleNamespace(id=self.next_id, created_at=datetime.datetime.now(datetime.timezone.utc))
            reply = pending.pop(0) if pending else None

            async def answer():
                await asyncio.sleep(0)
                for index in range(noise):
                    roll = self.mudae_message(f"Some Character {index}\nSome Series")
                    self.history.append(roll)
                    await self.bot.events["on_message"](roll)
                if reply is not None:
                    message = self.mudae_message(reply)
                    self.history.append(message)
                    if deliver:
                        await self.bot.events["on_message"](message)

            asyncio.get_running_loop().create_task(answer())
            return sent

        self.channel.send = send

    def prompt(self, name="Satella", player=None):
        return f"**{player or self.bot.user.name}**, do you really want to divorce **{name}**? (y/n/yes/no)"

    def result(self, name="Satella"):
        return f"**{self.bot.user.name}** and **{name}** are now divorced. (+120 <:kakera:1>)"

    async def divorce(self):
        return await self.bot._runtime_execute_auto_divorce(self.bot, self.channel, "Satella")

    async def test_divorce_goes_through_while_others_roll(self):
        self.answer_with([self.prompt(), self.result()], noise=12)
        self.assertTrue(await self.divorce())
        self.assertEqual(self.channel.sent, ["$divorce Satella", "y"])
        self.assertIsNone(self.bot._divorce_reply_waiter)

    async def test_missing_question_is_logged_and_no_yes_is_sent(self):
        self.answer_with([None])
        self.assertFalse(await self.divorce())
        self.assertEqual(self.channel.sent, ["$divorce Satella"])
        self.assertTrue(any("did not ask to confirm" in str(call) for call in self.log.call_args_list))
        self.assertIsNone(self.bot._divorce_reply_waiter)

    async def test_question_for_another_character_is_not_answered(self):
        self.answer_with([self.prompt("Emilia")])
        self.assertFalse(await self.divorce())
        self.assertEqual(self.channel.sent, ["$divorce Satella"])

    async def test_question_addressed_to_another_player_is_never_answered(self):
        self.answer_with([self.prompt(player="SomeoneElse")])
        self.assertFalse(await self.divorce())
        self.assertEqual(self.channel.sent, ["$divorce Satella"])

    async def test_question_is_not_taken_for_the_result(self):
        self.answer_with([self.prompt(), self.prompt()])
        self.assertFalse(await self.divorce())
        self.assertEqual(self.channel.sent, ["$divorce Satella", "y"])
        self.assertTrue(any("Could not confirm the divorce" in str(call) for call in self.log.call_args_list))

    async def test_history_is_the_fallback_for_a_missed_event(self):
        self.answer_with([self.prompt(), self.result()], noise=12, deliver=False)
        self.assertTrue(await self.divorce())
        self.assertEqual(self.channel.sent, ["$divorce Satella", "y"])


if __name__ == "__main__":
    unittest.main()
