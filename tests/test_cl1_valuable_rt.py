"""CL1 part 2: «Use $rt for a valuable roll» + «Worth at least».

The owner's request: «RT when a character of a minimum value appears — the
user adjusts the value; works only if enabled.» Off by default (300 ka); when
on it is THE $rt rule. Absent (older presets) = off, so «Use $rt
Automatically» + «Minimum Value for $rt» keep working exactly as before.
Fakes only (made-up names and values); nothing talks to Discord.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudae_core import claiming
from mudae_core.bot_config import LIVE_CONFIG_ATTRIBUTES, configure_client
from mudae_core.claiming import can_spend_restore_on_character, restore_rule, restore_skip_reason
from mudae_core.config import validate_preset

ROOT = Path(__file__).resolve().parents[1]
OPTIONS = {"bot_name": "MudaRemote", "claim_emojis": ["c"], "kakera_emojis": ["k"],
           "sphere_emojis": ["s"], "slash_available": True}


def configured(**preset):
    client = SimpleNamespace(command_prefix="!", hourly_tu_refresh=False, preset_name="P")
    configure_client(client, "P", {"token": "made-up", "channel_id": 1, **preset}, **OPTIONS)
    return client


class Settings(unittest.TestCase):
    def test_defaults_and_migration(self):
        client = configured()
        self.assertFalse(client.rt_valuable_roll_enabled)
        self.assertEqual(client.rt_valuable_roll_min_kakera, 300)
        old = configured(rt_min_kakera=500, auto_rt_enabled=True)
        self.assertFalse(old.rt_valuable_roll_enabled, "an older preset keeps its $rt rule")
        self.assertEqual(restore_rule(auto_rt_enabled=old.auto_rt_enabled, rt_min_kakera=old.rt_min_kakera,
                                      valuable_on=old.rt_valuable_roll_enabled,
                                      valuable_min=old.rt_valuable_roll_min_kakera), (True, 500))
        new = configured(rt_valuable_roll_enabled=True, rt_valuable_roll_min_kakera=250)
        self.assertTrue(new.rt_valuable_roll_enabled)
        self.assertEqual(new.rt_valuable_roll_min_kakera, 250)
        for key in (claiming.VALUABLE_RT_SETTING, claiming.VALUABLE_RT_MIN_SETTING):
            self.assertIn(key, LIVE_CONFIG_ATTRIBUTES)

    def test_validation(self):
        self.assertEqual(claiming.validate_valuable_rt_settings({}), [])
        self.assertEqual(claiming.validate_valuable_rt_settings(
            {"rt_valuable_roll_enabled": True, "rt_valuable_roll_min_kakera": 0}), [])
        self.assertTrue(claiming.validate_valuable_rt_settings({"rt_valuable_roll_min_kakera": -1}))
        self.assertTrue(claiming.validate_valuable_rt_settings({"rt_valuable_roll_min_kakera": "300"}))
        self.assertTrue(claiming.validate_valuable_rt_settings({"rt_valuable_roll_enabled": "yes"}))
        errors = validate_preset({"rt_valuable_roll_min_kakera": -5}, require_runtime=False)
        self.assertTrue(any("Worth at least" in str(error) for error in errors))

    def test_rule_table(self):
        # (auto, rt_min, valuable_on, valuable_min) -> (automatic, explicit minimum)
        table = [
            ((True, 0, False, 300), (True, 0)),      # default: auto $rt from «Minimum Value to Claim»
            ((False, 0, False, 300), (False, 0)),    # auto off: the player sends $rt
            ((True, 500, False, 300), (True, 500)),  # old explicit $rt minimum
            ((False, 0, True, 300), (True, 300)),    # the new switch works with auto off
            ((True, 150, True, 400), (True, 400)),   # the new switch is THE rule when on
        ]
        for (auto, rt_min, on, minimum), expected in table:
            with self.subTest(auto=auto, rt_min=rt_min, on=on, minimum=minimum):
                self.assertEqual(restore_rule(auto_rt_enabled=auto, rt_min_kakera=rt_min,
                                              valuable_on=on, valuable_min=minimum), expected)

    def test_reasons_and_line(self):
        self.assertEqual(restore_skip_reason(auto_rt_enabled=False, rt_available=True, kakera_value=400,
                                             restore_minimum=300, valuable_rt=True), None)
        self.assertEqual(restore_skip_reason(auto_rt_enabled=True, rt_available=True, kakera_value=251,
                                             restore_minimum=300, valuable_rt=True),
                         "below «Worth at least» 300 ka of «Use $rt for a valuable roll»")
        self.assertEqual(restore_skip_reason(auto_rt_enabled=True, rt_available=False, kakera_value=900,
                                             restore_minimum=300, valuable_rt=True), "no $rt available")
        self.assertEqual(restore_skip_reason(auto_rt_enabled=False, rt_available=True, kakera_value=900,
                                             restore_minimum=300), "«Use $rt Automatically» is off")
        self.assertEqual(claiming.valuable_rt_line("Rem", 420, 300),
                         "Using $rt for Rem (420 ka): the claim is used and it is worth at least 300 ka "
                         "(«Use $rt for a valuable roll»).")


class Flow(unittest.TestCase):
    """The claim decision for an account whose claim is used, one roll at a time (fake rolls)."""

    def run_rolls(self, rolls, *, auto=True, rt_min=0, valuable_on=False, valuable_min=300, min_kakera=150,
                  rt_available=True, key_mode=False):
        automatic, explicit = restore_rule(auto_rt_enabled=auto, rt_min_kakera=rt_min,
                                           valuable_on=valuable_on, valuable_min=valuable_min)
        minimum = explicit or min_kakera
        rt = rt_available
        sent = []
        for name, value, free in rolls:
            kakera_only = key_mode and not rt  # key mode with no claim and no $rt
            wanted = value >= min_kakera or (valuable_on and rt and value >= explicit)
            if not free or not wanted or kakera_only or not rt or not automatic:
                continue
            if not can_spend_restore_on_character(value, minimum, False, False):
                continue
            rt = False  # $rt goes on cooldown: once per $rt
            sent.append(name)
        return sent

    ROLLS = [("Rui", 251, True), ("Canute", 96, False), ("Taken", 900, False), ("Big", 420, True), ("Bigger", 500, True)]

    def test_switch_on_takes_the_first_free_roll_worth_it_once(self):
        self.assertEqual(self.run_rolls(self.ROLLS, valuable_on=True), ["Big"])

    def test_switch_on_below_min_kakera_value(self):
        self.assertEqual(self.run_rolls([("Mid", 120, True)], valuable_on=True, valuable_min=100), ["Mid"])

    def test_switch_on_with_auto_off(self):
        self.assertEqual(self.run_rolls(self.ROLLS, auto=False, valuable_on=True), ["Big"])

    def test_switch_off_keeps_the_old_behaviour(self):
        self.assertEqual(self.run_rolls(self.ROLLS), ["Rui"], "old: auto $rt from the claim minimum")
        self.assertEqual(self.run_rolls(self.ROLLS, rt_min=450), ["Bigger"])
        self.assertEqual(self.run_rolls(self.ROLLS, auto=False), [])

    def test_never_on_cooldown(self):
        self.assertEqual(self.run_rolls(self.ROLLS, valuable_on=True, rt_available=False), [])
        self.assertEqual(self.run_rolls(self.ROLLS, valuable_on=True, rt_available=False, key_mode=True), [])


class Surfaces(unittest.TestCase):
    def test_editor(self):
        source = (ROOT / "mudae_preset_editor.py").read_text(encoding="utf-8")
        self.assertIn('"rt_valuable_roll_enabled": False,', source)
        self.assertIn('"rt_valuable_roll_min_kakera": 300,', source)
        self.assertIn('self.create_subframe(char_snipe_frame.content, valuable_rt_var, "rt_valuable_roll_enabled")', source)

    def test_android_schema_and_fixture(self):
        with tempfile.TemporaryDirectory() as out:
            subprocess.run([sys.executable, str(ROOT / "android" / "generate_schema.py"), str(ROOT), out],
                           check=True, capture_output=True)
            with open(os.path.join(out, "android_schema.json"), encoding="utf-8") as handle:
                fields = json.load(handle)["fields"]
        self.assertEqual(fields["rt_valuable_roll_enabled"]["type"], "boolean")
        self.assertIs(fields["rt_valuable_roll_enabled"]["default"], False)
        self.assertEqual(fields["rt_valuable_roll_min_kakera"]["default"], 300)
        self.assertEqual(fields["rt_valuable_roll_min_kakera"]["visible_when"],
                         {"field": "rt_valuable_roll_enabled", "equals": True})
        for key in ("rt_valuable_roll_enabled", "rt_valuable_roll_min_kakera"):
            self.assertEqual(fields[key]["section"], "Claiming")
        fixture = (ROOT / "ui" / "shared" / "fixture.schema.js").read_text(encoding="utf-8")
        self.assertIn('"rt_valuable_roll_enabled": {', fixture)
        self.assertIn('"rt_valuable_roll_min_kakera": {', fixture)

    def test_bot_wiring(self):
        source = (ROOT / "mudae_bot.py").read_text(encoding="utf-8")
        may = source[source.index("def bot_may_use_rt()"):][:400]
        self.assertIn("_restore_rule(client)[0]", may)
        self.assertIn("return _restore_rule(client)[1] or client.min_kakera", source)
        self.assertIn("valuable_rt_line(char_name, rt_value, restore_min_kakera())", source)
        self.assertIn("or valuable_rt_wants(k_val)", source)
        self.assertIn("valuable_rt_after_pending_claim(message, embed.author.name.strip(), k_val)", source)
        self.assertNotIn("client.auto_rt_enabled and can_spend_restore_on_character(", source)


if __name__ == "__main__":
    unittest.main()
