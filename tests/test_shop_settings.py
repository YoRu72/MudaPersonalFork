"""The shop's settings in the profile, the generated schema, the bridge, and the line on each account."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from mudae_core import bot_config
from mudae_core.config import validate_preset
from mudae_core.shop_upgrade import PERK_NAMES, SHOP_DEFAULTS
from mudae_core.ui_bridge import build_schema, validate_value
from tests.test_ui_bridge import BridgeCase

try:
    import mudae_preset_editor as editor
except ModuleNotFoundError as error:   # a machine without Tk
    if error.name != "tkinter":
        raise
    editor = None

ROOT = Path(__file__).resolve().parents[1]
KEYS = ("auto_shop", "side_shop", "shop_perks", "shop_save_up", "shop_keep_spheres")


class _Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class SchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as out:
            subprocess.run([sys.executable, "-I", str(ROOT / "android" / "generate_schema.py"), str(ROOT), out], check=True)
            cls.fields = build_schema(json.loads(Path(out, "android_schema.json").read_text(encoding="utf-8")))["fields"]

    def test_generated_fields(self):
        for key in KEYS:
            self.assertEqual(self.fields[key]["default"], SHOP_DEFAULTS[key], key)
            self.assertEqual(self.fields[key]["section"], "Main & alts", key)
            self.assertNotIn("visible_when", self.fields[key], key)   # the alts' switch and the button read them too
        self.assertEqual([item["id"] for item in self.fields["shop_perks"]["items"]], list(PERK_NAMES))
        self.assertIn("«Upgrade perk 10 automatically» and sphere giving use only what is above the amount needed", self.fields["auto_shop"]["description"])

    def test_the_fixture_is_the_generators(self):
        fixture = (ROOT / "ui" / "shared" / "fixture.schema.js").read_text(encoding="utf-8")
        data = json.loads(fixture[fixture.index("{"):fixture.rindex("}") + 1])["fields"]
        for key in KEYS + ("shop_now_round",):
            for name in ("label", "description", "default", "items", "order"):
                self.assertEqual(data[key].get(name), self.fields[key].get(name), (key, name))

    def test_what_the_page_may_save(self):
        field = self.fields["shop_perks"]
        for good in ([], [5], [5, 3, 10]):
            self.assertIsNone(validate_value(field, good), good)
        for bad in ([5, 5], [0], [11], ["x"], "5", {"5": True}):
            self.assertIsNotNone(validate_value(field, bad), bad)


class ProfileTests(unittest.TestCase):
    @unittest.skipIf(editor is None, "needs Tk")
    def test_the_editor_keeps_the_request_counter_and_reads_the_fields(self):
        widgets = {"auto_shop": _Value(True), "side_shop": _Value(False), "shop_save_up": _Value(False),
                   "shop_keep_spheres": _Value("2,000")}
        data = {}
        self.assertEqual(editor.collect_mudafork_fields(widgets, data, {"shop_now_round": 4}), [])
        self.assertEqual((data["auto_shop"], data["side_shop"], data["shop_save_up"], data["shop_keep_spheres"],
                          data["shop_now_round"]), (True, False, False, 2000, 4))
        self.assertTrue(editor.collect_mudafork_fields({"shop_keep_spheres": _Value("lots")}, {}, {}))

    def test_a_profile_with_a_wrong_perk_says_so(self):
        errors = "\n".join(validate_preset({"shop_perks": [12]}, require_runtime=False))
        self.assertIn("perk", errors.casefold())

    def test_every_setting_is_applied_to_a_running_account(self):
        for key in KEYS + ("shop_now_round",):
            self.assertIn(key, bot_config.LIVE_CONFIG_ATTRIBUTES)


class AccountLineTests(BridgeCase):
    LINE = {"text": "Shop perk 5: level 6 → 10, 84,000 of 136,000 spheres.", "have": 84_000, "cost": 136_000}

    def write_state(self, **records):
        with open(os.path.join(self.dir, "mudafork_account_state.json"), "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "accounts": {key.replace("_", "#"): value for key, value in records.items()}}, handle)

    def accounts(self):
        return self.ok("runtime.status")["profiles"]["pMAIN0000000001"]["accounts"]

    def test_each_account_shows_what_its_shop_saves_for(self):
        profile = self.store.profiles["Main garden"]
        self.write_state(pMAIN0000000001_1={"shop_line": self.LINE}, pMAIN0000000001_2={"shop_line": self.LINE})
        self.assertEqual([item.get("shop") for item in self.accounts()], [None, None])   # both switches are off
        profile["auto_shop"] = True
        self.assertEqual([item.get("shop") for item in self.accounts()], [self.LINE, None])
        profile["side_shop"] = True
        self.assertEqual([item.get("shop") for item in self.accounts()], [self.LINE, self.LINE])
        self.write_state(pMAIN0000000001_1={"shop_line": {**self.LINE, "text": "changed", "more": 1}})
        self.assertEqual([(item.get("shop") or {}).get("text") for item in self.accounts()], ["changed", None])

    def test_the_page_gets_the_levels_of_the_main(self):
        self.assertNotIn("shop_perks", self.ok("profile.get", id="pMAIN0000000001")["notes"])
        self.write_state(pMAIN0000000001_1={"shop": {"levels": {"5": 6, "4": 10, "12": 3, "x": 1, "7": "2"}}},
                         pMAIN0000000001_2={"shop": {"levels": {"5": 1}}})
        self.assertEqual(self.ok("profile.get", id="pMAIN0000000001")["notes"]["shop_perks"],
                         {"4": {"level": 10, "left": 0}, "5": {"level": 6, "left": 136_000}})
        self.write_state(pMAIN0000000001_1={"shop": "broken"})
        self.assertNotIn("shop_perks", self.ok("profile.get", id="pMAIN0000000001")["notes"])

    def test_a_request_for_settings_that_are_not_the_stored_ones_is_refused(self):
        seen = self.ok("profile.get", id="pMAIN0000000001")["revision"]
        self.store.profiles["Main garden"]["shop_perks"] = [3]   # saved by somebody else meanwhile
        refused = self.call("profile.action", id="pMAIN0000000001", action="shop_now", revision=seen)
        self.assertEqual(refused["error"]["code"], "conflict")
        self.assertFalse(self.store.profiles["Main garden"].get("shop_now_round"))
        now = self.ok("profile.get", id="pMAIN0000000001")["revision"]
        answer = self.ok("profile.action", id="pMAIN0000000001", action="shop_now", revision=now)
        self.assertEqual(self.store.profiles["Main garden"]["shop_now_round"], 1)
        self.ok("profile.save", id="pMAIN0000000001", revision=answer["revision"], patch={}, unset=[])

    def test_a_missing_or_broken_file_shows_nothing(self):
        self.store.profiles["Main garden"]["auto_shop"] = True
        self.assertNotIn("shop", self.accounts()[0])
        Path(self.dir, "mudafork_account_state.json").write_text("{", encoding="utf-8")
        self.assertNotIn("shop", self.accounts()[0])


if __name__ == "__main__":
    unittest.main()
