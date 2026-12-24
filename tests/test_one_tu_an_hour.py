"""The real bot against a simulated Mudae: one ``$tu`` for each hourly reset, whatever happens.

The released 6.1.15 sends 349 to 358 ``$tu`` in the night below, up to 16 in one hour; the
rolls, claims and kakera it gets out of it are the same (``tests/mudae_sim.py`` can run it).
"""
import contextlib
import os
import unittest

import mudae_bot
from tests import mudae_sim
from tests.mudae_sim import HOUR, MUDAE_ID, START, Sim


@contextlib.contextmanager
def simulation(seed=3, accounts=2, minute=9, stock=None, server=None, **preset):
    with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet), Sim(seed) as sim:
        sim.main = sim.server(minute=minute, **(server or {}))
        sim.main.claimable_every = 17
        for number in range(accounts):
            sim.account(sim.main, f"Alt{number}", profile=f"Profile{number}", stock=stock, **preset)
        yield sim


class SimulatedTest(unittest.TestCase):
    def assertOneAnHour(self, sim, tries=1):
        self.assertEqual(sim.errors, [])
        for name, server, player, _data in sim.accounts:
            hours = dict(sim.windows(player, server))
            self.assertLessEqual(max(hours.values(), default=0), tries, (name, hours))
        self.assertEqual(sim.needless(), 0)

    def assertClock(self, sim, server=None, claims=True):
        """Every account of the server waits for the resets Mudae really has."""
        server = server or sim.main
        off = sim.clock.skew
        for bot in sim.bots:
            if bot.server is not server:
                continue
            mudae_bot.advance_client_reset_anchors(bot) if hasattr(mudae_bot, "advance_client_reset_anchors") else None
            rolls = bot.roll_reset_anchor.next_boundary_at_utc.timestamp() - off
            self.assertAlmostEqual((rolls - server.next_roll_reset()) % HOUR, 0, delta=61, msg=bot.player.name)
            if claims:
                self.assertEqual(bot.claim_interval, server.claim_interval)
                claim = bot.claim_reset_anchor.next_boundary_at_utc.timestamp() - off
                step = server.claim_interval * 60
                away = (claim - server.next_claim_reset()) % step
                self.assertLessEqual(min(away, step - away), 61, bot.player.name)

    def empty_hours(self, sim):
        return [player.stats["empty hours"] for _name, _server, player, _data in sim.accounts]


class NightTests(SimulatedTest):
    def test_a_night_with_faults(self):
        with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet):
            sim = mudae_sim.night(10.0, 3)
        self.addCleanup(sim.__exit__, None, None, None)
        self.assertOneAnHour(sim, tries=2)
        rows = sim.report()
        self.assertLessEqual(sum(row[1] for row in rows), 7 * 13)
        self.assertGreaterEqual(sum(row[4] for row in rows), 720)
        self.assertGreaterEqual(sum(row[6] for row in rows), 21)
        self.assertGreaterEqual(sum(row[10] for row in rows), 40)
        self.assertEqual(sum(row[11] for row in rows), 0)
        self.assertEqual(sim.lines("Deferring"), [])
        self.assertLess(len(sim.lines("Coalesced")), 40)
        self.assertEqual(len(sim.lines("Sending $tu")), sum(row[1] for row in rows))


class RhythmTests(SimulatedTest):
    def test_a_quiet_day_is_one_for_each_reset(self):
        with simulation(accounts=3) as sim:
            sim.start_accounts()
            sim.hours(8)
            self.assertOneAnHour(sim)
            self.assertEqual([len(player.tu_times) for _n, _s, player, _d in sim.accounts], [9, 9, 9])
            for number in range(1, 9):
                moments = sorted(player.tu_times[number] for _n, _s, player, _d in sim.accounts)
                self.assertGreater(moments[1] - moments[0], 1.0)
                self.assertGreater(moments[2] - moments[1], 1.0)

    def test_saved_rolls_and_the_rolls_item_cost_none(self):
        with simulation(stock=dict(us_stock=60, rolls_items=4), auto_us_enabled=True, auto_rolls_enabled=True) as sim:
            sim.main.lose_tick, sim.main.claimable_every = 0.5, 0
            sim.start_accounts()
            sim.hours(6)
            self.assertOneAnHour(sim)
            for _name, _server, player, _data in sim.accounts:
                self.assertEqual((player.stats["us taken"], player.stats["item taken"]), (60, 4))
                self.assertEqual(player.lost_rolls, 0)

    def test_a_restored_claim_is_used_without_the_tick(self):
        """$rt whose ✅ got lost: the next claim tells whether it was given."""
        with simulation() as sim:
            sim.main.lose_tick, sim.main.claimable_every = 1.0, 4
            sim.start_accounts()
            sim.run(9 * 60 + 5 * 60)
            self.assertOneAnHour(sim)
            for _name, _server, player, _data in sim.accounts:
                self.assertEqual(player.stats["rt"], 1)
                self.assertGreaterEqual(player.stats["claims"], 2)
                self.assertEqual(player.stats["claims refused"], 0)

    def test_restarts_and_reconnects_within_the_hour(self):
        with simulation() as sim:
            sim.start_accounts()
            for number in range(8):
                sim.run(0.4 * HOUR)
                if number % 2:
                    sim.restart_app(20)
                else:
                    for bot in sim.bots:
                        sim.reconnect(bot, 5)
            sim.hours(1)
            self.assertOneAnHour(sim)

    def test_a_check_by_hand_serves_the_hour(self):
        with simulation(accounts=1) as sim:
            sim.start_accounts()
            bot = sim.bots[0]  # the person types just after the reset, and once in the middle of an hour
            sim.at(9 * 60 + 2, sim.by_hand, bot, "$tu")
            sim.at(100 * 60, sim.by_hand, bot, "$tu")
            sim.hours(3)
            self.assertOneAnHour(sim)
            self.assertEqual([round((at - START) / 60) for at in bot.player.tu_times], [0, 70, 130])

    def test_the_check_at_once_always_goes_out(self):
        with simulation(accounts=1) as sim:
            sim.start_accounts()
            bot = sim.bots[0]
            sim.at(40 * 60, lambda: bot._request_forced_status_check())
            sim.hours(2)
            times = [round((at - START) / 60) for at in bot.player.tu_times]
            self.assertEqual(len(times), 4, times)
            self.assertIn(40, times)

    def test_slash_goes_through_the_same_ceiling(self):
        for status in (None, 500, 400):
            with self.subTest(status=status), simulation(use_slash_rolls=True) as sim:
                if status is not None:
                    sim.main.slash_fails = [(START + 1.9 * HOUR, START + 3.9 * HOUR, status)]
                sim.start_accounts()
                sim.hours(5)
                self.assertOneAnHour(sim)
                self.assertGreater(sim.accounts[0][2].stats["slash"], 10)


class SilenceTests(SimulatedTest):
    def quiet(self, kind, *window, tries=2, hours=8):
        with simulation() as sim:
            getattr(sim.main, kind).append((START + 2.5 * HOUR, START + 4.5 * HOUR, *window))
            sim.start_accounts()
            sim.hours(hours)
            self.assertOneAnHour(sim, tries)
            for _name, _server, player, _data in sim.accounts:
                after = [start for start in player.tu_windows if start >= START + 5 * HOUR]
                self.assertEqual(len(after), 3)
            return self.empty_hours(sim)

    def test_mudae_is_down(self):
        self.assertLessEqual(max(self.quiet("down")), 2)

    def test_only_tu_goes_unanswered(self):
        self.assertEqual(max(self.quiet("mute_tu")), 0)

    def test_maintenance(self):
        self.assertLessEqual(max(self.quiet("maintenance")), 2)

    def test_a_slow_answer_is_waited_for(self):
        self.assertEqual(max(self.quiet("slow_tu", 14, tries=1)), 0)


class MovedClockTests(SimulatedTest):
    """An admin changes the timers: one reading is enough, and at most that one hour is lost."""

    def moved(self, change, *, at=2.6, hours=8, minute=9, setup=None, empty=1, claims=True, news=None, **preset):
        with simulation(minute=minute, **preset) as sim:
            sim.start_accounts()
            sim.at(at * HOUR, change, sim)
            if setup is not None:
                setup(sim)
            sim.hours(hours)
            self.assertOneAnHour(sim)
            self.assertClock(sim, claims=claims)
            self.assertLessEqual(max(self.empty_hours(sim)), empty)
            for _name, _server, player, _data in sim.accounts:
                self.assertEqual(player.stats["claims refused"], 0)
            lines = sim.lines("Rolls now reset at")
            if news is not None:
                self.assertEqual(lines, news)

    def test_forward(self):
        news = ["Rolls now reset at :42 (was :09)."]
        self.moved(lambda sim: sim.main.change(minute=42), news=news)
        self.moved(lambda sim: sim.main.change("$setinterval 42", minute=42), news=news)

    def test_back(self):
        news = ["Rolls now reset at :09 (was :42)."]
        self.moved(lambda sim: sim.main.change(minute=9), minute=42, news=news)
        self.moved(lambda sim: sim.main.change("$setinterval 9", minute=9), minute=42, news=news)

    def test_over_the_edge_of_the_hour(self):
        self.moved(lambda sim: sim.main.change(minute=2), minute=58, news=["Rolls now reset at :02 (was :58)."])

    def test_while_rolling(self):
        self.moved(lambda sim: sim.main.change("$setinterval 42", minute=42), at=2 + 9.4 / 60)

    def test_while_paused(self):
        def pause(sim):
            sim.at(2.4 * HOUR, lambda: [mudae_bot.set_client_paused(bot, True) for bot in sim.bots])
            sim.at(4.4 * HOUR, lambda: [mudae_bot.set_client_paused(bot, False) for bot in sim.bots])
        self.moved(lambda sim: sim.main.change(minute=42), setup=pause, empty=3)

    def test_while_the_app_was_closed(self):
        with simulation() as sim:
            sim.start_accounts()
            sim.hours(2.5)
            sim.stop_accounts()
            sim.main.change(minute=42)
            sim.restart_app(20 * 60)
            sim.hours(4)
            self.assertOneAnHour(sim)
            self.assertClock(sim)
            self.assertLessEqual(max(self.empty_hours(sim)), 1)

    def test_a_typed_minute_is_corrected_unless_that_is_off(self):
        self.moved(lambda sim: sim.main.change(minute=42), server_reset_minute=9, empty=2, claims=False)
        with simulation(server_reset_minute=9, auto_reset_minute=False) as sim:
            sim.start_accounts()
            sim.at(2.6 * HOUR, lambda: sim.main.change(minute=42))
            sim.hours(8)
            self.assertOneAnHour(sim)
            self.assertEqual([bot.server_reset_minute for bot in sim.bots], [9, 9])

    def test_claims_come_more_often_or_more_rarely(self):
        self.moved(lambda sim: sim.main.change(claim_interval=120))
        self.moved(lambda sim: sim.main.change(claim_interval=600), hours=16)

    def test_the_hour_of_the_claim_reset(self):
        self.moved(lambda sim: sim.main.change(claim_hour=1))
        self.moved(lambda sim: sim.main.change("$shifthour 1", claim_hour=1))

    def test_two_servers_are_kept_apart(self):
        with simulation(accounts=1) as sim:
            other = sim.server(guild_id=2, channel_id=456, minute=33)
            sim.account(other, "Beta", profile="Beta")
            sim.start_accounts()
            sim.at(2.6 * HOUR, lambda: sim.main.change("$setinterval 42", minute=42))
            sim.hours(6)
            self.assertOneAnHour(sim)
            self.assertClock(sim)
            self.assertClock(sim, other)
            self.assertEqual(len(sim.lines("Rolls now reset at", "Beta")), 0)

    def test_a_false_reading_moves_nothing(self):
        with simulation() as sim:
            sim.start_accounts()
            sim.at(2.5 * HOUR, lambda: sim.main.post(
                MUDAE_ID, "Mudae", "**Alt0**, the roulette is limited to 10 uses per hour. **3** min left."))
            sim.hours(5)
            self.assertOneAnHour(sim)
            self.assertClock(sim)
            self.assertEqual(sim.lines("Rolls now reset at"), [])

    def test_a_wrong_phone_clock_does_no_harm(self):
        for skew in (420.0, -3900.0):
            with self.subTest(skew=skew), simulation() as sim:
                sim.clock.skew = skew
                sim.start_accounts()
                sim.hours(5)
                self.assertOneAnHour(sim)
                self.assertClock(sim)
                self.assertEqual(max(self.empty_hours(sim)), 0)


if __name__ == "__main__":
    unittest.main()
