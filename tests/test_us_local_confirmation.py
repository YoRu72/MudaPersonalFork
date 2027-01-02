"""Mudae answers `$us N` with a ✅ when it used exactly N stacked rolls, or with a text
("You don't have any/enough rolls stacked!") when it used none. Without either the rolls are
tried: «limited» at the first of them says there were none. No $tu is asked for it."""
import datetime
import unittest
from types import SimpleNamespace
from unittest import mock

import mudae_bot
from mudae_core.status import clear_status_dirty, parse_saved_rolls_left, saved_rolls_refusal, status_dirty_fields, status_refresh_reasons
from tests.test_kakera_snipe_ownership import _create_test_client


def _closure(function):
    return dict(zip(function.__code__.co_freevars, function.__closure__))


def _send_auto_us(bot, acks):
    """Return (send_auto_us, sent_commands) with Discord and Mudae's answers replaced.

    An answer is True (✅), False (refused in words) or None (no word at all).
    """
    check_rolls = _closure(bot._runtime_check_status)['check_rolls_left_tu'].cell_contents
    cells = _closure(check_rolls)['send_auto_us'].cell_contents
    inner = _closure(cells)
    sent = []

    async def send(_channel, content):
        sent.append(content)
        return SimpleNamespace(id=1000 + len(sent))

    answers = iter(acks)
    inner['guarded_send'].cell_contents = send
    inner['stock_answer'].cell_contents = mock.AsyncMock(side_effect=lambda *a, **k: next(answers))
    inner['active_delay'].cell_contents = mock.AsyncMock(return_value=True)
    return cells, sent


class UsLocalConfirmationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot, self.channel = _create_test_client()
        clear_status_dirty(self.bot)
        self.bot.rolling_enabled = True
        self.bot.rolls_left = 0
        self.bot.us_pulled_this_cycle = 0
        self.bot._local_extra_rolls_pending = 0

    async def test_acknowledged_us_is_counted_locally_without_a_tu(self):
        send_auto_us, sent = _send_auto_us(self.bot, [True])
        self.assertTrue(await send_auto_us(10, self.channel))
        bot = self.bot
        self.assertEqual(sent, [bot.mudae_prefix + 'us 10'])
        self.assertEqual((bot.rolls_left, bot._local_extra_rolls_pending, bot.us_pulled_this_cycle), (10, 10, 10))
        self.assertEqual(bot._us_unconfirmed, 0)
        self.assertEqual(status_dirty_fields(bot), set(), status_refresh_reasons(bot))

    def test_panic_lead_leaves_room_for_the_saved_rolls(self):
        bot = self.bot
        lead = _closure(bot._runtime_check_status)['panic_lead_minutes'].cell_contents
        bot.roll_speed = 2.0
        bot.panic_roll_minutes = 1
        bot.claim_right_available = True
        bot.auto_us_enabled = False
        without_saved_rolls = lead()
        bot.auto_us_enabled = True
        bot.auto_us_limit = 100
        self.assertGreater(lead(), without_saved_rolls + 2)
        bot.us_pulled_this_cycle = 100
        self.assertEqual(lead(), without_saved_rolls)

    async def test_us_without_an_answer_is_tried_by_rolling(self):
        send_auto_us, _ = _send_auto_us(self.bot, [None])
        self.assertTrue(await send_auto_us(10, self.channel))
        bot = self.bot
        self.assertEqual((bot.rolls_left, bot._local_extra_rolls_pending, bot.us_pulled_this_cycle), (10, 10, 10))
        self.assertEqual(bot._us_unconfirmed, 10)
        self.assertEqual(status_dirty_fields(bot), set(), status_refresh_reasons(bot))
        # «Limited» at the first of them: nothing was given, and $us rests until the reset.
        await bot.events['on_message'](SimpleNamespace(
            id=9100, channel=self.channel, guild=None, author=SimpleNamespace(id=mudae_bot.TARGET_BOT_ID),
            content=f'**{bot.user.name}**, the roulette is limited to 10 uses per hour. **30** min left.',
            embeds=[], components=[], interaction=None, interaction_metadata=None,
            created_at=datetime.datetime.now(datetime.timezone.utc),
        ))
        self.assertEqual((bot._us_unconfirmed, bot._local_extra_rolls_pending, bot.us_pulled_this_cycle), (0, 0, 0))
        self.assertTrue(bot.us_failed_this_cycle)

    async def test_refused_us_costs_nothing_and_rests_until_the_reset(self):
        send_auto_us, sent = _send_auto_us(self.bot, [False])
        self.bot._stock_refusal_text = "you don't have any rolls stacked!"
        self.assertFalse(await send_auto_us(10, self.channel))
        self.assertEqual(len(sent), 1)  # none at all: nothing to look up
        bot = self.bot
        self.assertEqual((bot.rolls_left, bot._local_extra_rolls_pending, bot.us_pulled_this_cycle), (0, 0, 0))
        self.assertTrue(bot.us_failed_this_cycle)
        self.assertEqual(status_dirty_fields(bot), set(), status_refresh_reasons(bot))

    async def test_bulk_us_is_counted_chunk_by_chunk(self):
        self.bot.us_batch_size = 20
        self.bot.bulk_us_enabled = True
        send_auto_us, sent = _send_auto_us(self.bot, [True, True, True])
        self.assertTrue(await send_auto_us(45, self.channel))
        self.assertEqual([c.rsplit(' ', 1)[1] for c in sent], ['20', '20', '5'])
        self.assertEqual((self.bot.rolls_left, self.bot.us_pulled_this_cycle), (45, 45))

    async def test_a_missing_answer_stops_the_bulk_request_there(self):
        self.bot.us_batch_size = 20
        self.bot.bulk_us_enabled = True
        send_auto_us, sent = _send_auto_us(self.bot, [True, None, True])
        self.assertTrue(await send_auto_us(45, self.channel))
        bot = self.bot
        self.assertEqual(len(sent), 2)
        self.assertEqual((bot.rolls_left, bot.us_pulled_this_cycle, bot._us_unconfirmed), (40, 40, 20))

    async def test_a_hundred_go_into_one_command_by_default(self):
        self.bot.bulk_us_enabled = True
        send_auto_us, sent = _send_auto_us(self.bot, [True, True, True])
        self.assertTrue(await send_auto_us(250, self.channel))
        self.assertEqual([c.rsplit(' ', 1)[1] for c in sent], ['100', '100', '50'])

    def _lk_answers(self, send_auto_us, left):
        _closure(send_auto_us)['ask_saved_rolls_left'].cell_contents = mock.AsyncMock(return_value=left)
        return _closure(send_auto_us)['ask_saved_rolls_left'].cell_contents

    async def test_not_enough_stacked_takes_what_lk_shows(self):
        bot = self.bot
        send_auto_us, sent = _send_auto_us(bot, [False, True])
        ask = self._lk_answers(send_auto_us, 41)
        self.assertTrue(await send_auto_us(100, self.channel))
        self.assertEqual([c.rsplit(' ', 1)[1] for c in sent], ['100', '41'])
        self.assertEqual((bot.rolls_left, bot.us_pulled_this_cycle, bot._us_asked), (41, 41, 0))
        self.assertTrue(bot.us_failed_this_cycle)  # the last ones: no more $us until the reset
        self.assertEqual(ask.await_count, 1)

    async def test_lk_is_asked_once_and_without_an_answer_us_rests(self):
        for left, acks, commands in ((None, [False], 1), (0, [False], 1), (30, [False, False], 2)):
            with self.subTest(left=left):
                send_auto_us, sent = _send_auto_us(self.bot, acks)
                ask = self._lk_answers(send_auto_us, left)
                self.assertFalse(await send_auto_us(100, self.channel))
                self.assertEqual((len(sent), ask.await_count), (commands, 1))
                self.assertTrue(self.bot.us_failed_this_cycle)
                self.assertEqual((self.bot.rolls_left, self.bot.us_pulled_this_cycle), (0, 0))

    async def test_a_tick_after_another_accounts_refusal_counts(self):
        bot = self.bot
        send_auto_us, sent = _send_auto_us(bot, [False])
        self._lk_answers(send_auto_us, 900)
        bot._recent_mudae_command_acks[1001] = 1.0
        self.assertTrue(await send_auto_us(100, self.channel))
        self.assertEqual((len(sent), bot.rolls_left), (1, 100))

    async def test_only_this_accounts_lk_card_is_read(self):
        import asyncio
        bot = self.bot
        send_auto_us, _ = _send_auto_us(bot, [])
        ask = _closure(send_auto_us)['ask_saved_rolls_left'].cell_contents
        asking = asyncio.ensure_future(ask(self.channel))
        await asyncio.sleep(0)
        await asyncio.sleep(0)

        async def card(number, name):
            embed = SimpleNamespace(title=f'{name} - Kakeraloots', description='Rolls stacked: **1,661.7** ($us)', fields=[],
                                    author=None, footer=None, image=None, thumbnail=None, color=None, colour=None, url=None)
            await bot.events['on_message'](SimpleNamespace(
                id=number, channel=self.channel, guild=None, author=SimpleNamespace(id=mudae_bot.TARGET_BOT_ID), content='',
                embeds=[embed], components=[], interaction=None, interaction_metadata=None, reference=None,
                created_at=datetime.datetime.now(datetime.timezone.utc)))

        await card(9200, 'somebody else')
        await asyncio.sleep(0)
        self.assertFalse(asking.done())
        await card(9201, bot.user.name)
        self.assertEqual(await asyncio.wait_for(asking, 2), 1661)
        self.assertIsNone(bot._saved_rolls_waiter)


class SavedRollsTextTests(unittest.TestCase):
    def test_refusals(self):
        self.assertEqual(saved_rolls_refusal("You don't have enough rolls stacked!"), "enough")
        self.assertEqual(saved_rolls_refusal("**me**, you don\u2019t have any rolls stacked!"), "any")
        self.assertIsNone(saved_rolls_refusal("+10,169.4 rolls stacked"))
        self.assertEqual(saved_rolls_refusal("Você não tem stacks suficientes!"), "enough")
        self.assertIsNone(saved_rolls_refusal("Você não tem kakera suficiente!"))

    def test_card_numbers(self):
        for text, whole in (("Rolls stacked: **1,661.7** ($us)", 1661), ("Rolls stacked: **40**", 40), ("Rolls stacked: 0.7", 0),
                            ("Rolls stacked: **1,661** ($us)", 1661), ("Rolls stacked: 12,345.25", 12345), ("nothing", None),
                            ("<:rollstack:633217516461883404> Stacks rolls: **9** ($us)\n<:mudapin:1> Mudapins: **2** ($mp)", 9), ("+10 stacks rolls\n+349 kakera", None)):
            self.assertEqual(parse_saved_rolls_left(text), whole, text)

    def test_the_batch_size_is_checked(self):
        from mudae_core.config import validate_preset
        def errors(value):
            return [line for line in validate_preset({"us_batch_size": value}) if "us_batch_size" in line]
        self.assertEqual((errors(100), errors(1)), ([], []))
        for bad in (0, 101, "x"):
            self.assertTrue(errors(bad), bad)


if __name__ == '__main__':
    unittest.main()


class UsLocalRollingTests(unittest.IsolatedAsyncioTestCase):
    async def test_confirmed_us_rolls_start_without_a_tu(self):
        import asyncio
        from tests.test_roll_window_production import _build_runtime, _Channel

        bot = _build_runtime()
        channel = _Channel()
        bot._main_channel = channel
        bot.command_pacer.minimum_delay = bot.command_pacer.maximum_delay = 0
        bot.rolling_enabled = True
        bot.roll_speed = 0
        bot.rolls_left = 3
        bot._local_extra_rolls_pending = 3
        clear_status_dirty(bot)
        send = channel.send

        async def send_with_picture(content, **kwargs):
            bot._rolls_received += content.startswith('$wa')
            return await send(content, **kwargs)

        channel.send = send_with_picture
        with mock.patch.object(mudae_bot, 'pause_interruptible_sleep', mock.AsyncMock(return_value=True)):
            await asyncio.wait_for(bot._runtime_check_status(bot, channel, '$', proceed_to_rolls=True), 20)
        self.assertNotIn('$tu', channel.sent)
        self.assertEqual(sum(1 for c in channel.sent if c.startswith('$wa')), 3, channel.sent)
        self.assertEqual(bot._local_extra_rolls_pending, 0)
