"""The shop's settings in the profile, the generated schema, the bridge, and the line on each account."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from mudae_core import bot_config
from mudae_core.config import validate_preset
from mudae_core.shop_upgrade import PERK_NAMES, SHOP_DEFAULTS, ShopSettings, bot_chooses, settle_perks
from mudae_core.ui_bridge import UiBridge, build_schema, validate_value
from tests.test_ui_bridge import SCHEMA, BridgeCase

try:
    import mudae_preset_editor as editor
except ModuleNotFoundError as error:   # a machine without Tk
    if error.name != "tkinter":
        raise
    editor = None

ROOT = Path(__file__).resolve().parents[1]
KEYS = ("auto_shop", "shop_save_up", "shop_keep_spheres", "shop_auto_pick", "shop_perks", "side_shop")
ALL = list(range(1, 11))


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
        self.assertIn("Perk 10, max perks and giving use only what is left over", self.fields["auto_shop"]["description"])

    def test_the_order_on_the_page(self):
        def places(*keys):
            order = [self.fields[key]["order"] for key in keys]
            self.assertEqual(order, list(range(order[0], order[0] + len(keys))), keys)
        places(*KEYS, "shop_now_round")
        places("auto_perk10", "perk10_min_spheres")
        places("auto_give_spheres", "spheres_keep")
        self.assertNotIn("shop_min_spheres", self.fields)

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
        widgets = {"auto_shop": _Value(True), "side_shop": _Value(False), "shop_save_up": _Value(False), "shop_auto_pick": _Value(False),
                   "shop_keep_spheres": _Value("2,000")}
        data = {}
        self.assertEqual(editor.collect_mudafork_fields(widgets, data, {"shop_now_round": 4}), [])
        self.assertEqual((data["auto_shop"], data["side_shop"], data["shop_save_up"], data["shop_keep_spheres"],
                          data["shop_auto_pick"], data["shop_now_round"]), (True, False, False, 2000, False, 4))
        self.assertTrue(editor.collect_mudafork_fields({"shop_keep_spheres": _Value("lots")}, {}, {}))

    @unittest.skipIf(editor is None, "needs Tk")
    def test_the_editor_shows_who_chooses_by_the_one_rule(self):
        for data, chooses in (({}, True), ({"shop_perks": [5, 3]}, False), ({"shop_perks": ALL}, True),
                              ({"shop_perks": [5], "shop_auto_pick": True}, True)):
            box = mock.Mock()
            page = mock.Mock(widgets={"shop_auto_pick": box})
            editor.PresetEditor._populate_mudafork_fields(page, "Main", data)
            box.set.assert_called_once_with(chooses)

    def test_who_chooses_in_a_profile_from_before(self):
        for data, chooses in (({}, True), ({"shop_perks": []}, True), ({"shop_perks": [5]}, False), ({"shop_perks": [5, 3, 7]}, False),
                              ({"shop_perks": ALL[1:]}, False), ({"shop_perks": ALL[::-1]}, True), ({"shop_perks": "5, 3"}, False),
                              ({"shop_perks": [5], "shop_auto_pick": True}, True), ({"shop_perks": [], "shop_auto_pick": False}, False)):
            self.assertEqual((bot_chooses(data), ShopSettings.from_preset(data).auto_pick), (chooses, chooses), data)
        self.assertEqual(ShopSettings.from_preset({"shop_perks": ALL[::-1]}).perks, tuple(ALL[::-1]))   # still the priority

    def test_perks_left_out_before_the_bot_chose_are_not_bought_when_it_stops(self):
        off = [1, 2, 4, 6, 7, 8, 9, 10]
        order = [10, 5, 3, 2, 7, 9, 1, 8, 4, 6]
        for perks, auto, wanted in ((order, True, order), (order, False, [5, 3]), ([], True, []), ([], False, [3, 5]),
                                    ([7, 5], False, [7, 5])):   # a list the player typed himself is what he wants
            data = {"shop_perks": perks, "shop_perks_off": off, "shop_auto_pick": auto}
            self.assertEqual(ShopSettings.from_preset(data).perks, tuple(wanted), data)
        self.assertEqual(ShopSettings.from_preset({"shop_perks": order, "shop_perks_off": [], "shop_auto_pick": False}).perks, tuple(order))
        self.assertEqual(ShopSettings.from_preset({"shop_perks": order, "shop_perks_off": ALL, "shop_auto_pick": False}).perks, ())

    def test_the_editors_form_keeps_and_uses_up_what_was_left_out(self):
        off = [1, 2, 4, 6, 7, 8, 9, 10]
        before = {"shop_perks": ALL, "shop_perks_off": off, "shop_auto_pick": True}
        data = {"shop_perks": ALL[::-1], "shop_auto_pick": True}
        self.assertEqual((settle_perks(data, before), data["shop_perks_off"]), (False, off))
        data = {"shop_perks": list(ALL), "shop_auto_pick": False}
        self.assertEqual((settle_perks(data, before), data), (True, {"shop_perks": [3, 5], "shop_auto_pick": False}))
        for typed, previous in (([7, 5], before), (ALL, {**before, "shop_auto_pick": False}), (ALL, {})):
            data = {"shop_perks": typed, "shop_auto_pick": False}
            self.assertEqual((settle_perks(data, previous), data["shop_perks"], "shop_perks_off" in data), (False, typed, False))

    @unittest.skipIf(editor is None, "needs Tk")
    def test_the_editor_saves_and_shows_the_perks_that_were_on(self):
        page = mock.Mock(spec=editor.PresetEditor)
        page.current_preset = "example"
        page.presets = {"example": {"shop_perks": ALL, "shop_perks_off": ALL[5:], "shop_auto_pick": True}}
        perks = mock.Mock(get=lambda: "1, 2, 3, 4, 5, 6, 7, 8, 9, 10")
        page.widgets = {"shop_perks": perks, "shop_auto_pick": _Value(False), "inactive_hours": _Value(""),
                        "reactive_kakera_delay_min": _Value("0.3"), "reactive_kakera_delay_max": _Value("1.0")}
        page._persist_preset_data.return_value = True
        self.assertTrue(editor.PresetEditor.save_current_preset(page, show_success=False))
        self.assertEqual(page._persist_preset_data.call_args.args[0]["shop_perks"], [1, 2, 3, 4, 5])
        perks.insert.assert_called_once_with(0, "1, 2, 3, 4, 5")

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
                         {"4": {"level": 10, "next": 0, "left": 0}, "5": {"level": 6, "next": 28_000, "left": 136_000}})
        self.write_state(pMAIN0000000001_1={"shop": "broken"})
        self.assertNotIn("shop_perks", self.ok("profile.get", id="pMAIN0000000001")["notes"])

    def test_settings_page_gets_each_alt_with_its_own_levels_and_stock(self):
        levels = {"1": {"levels": {"5": 6}}, "2": {"levels": {"5": 1}, "stock": 9200}, "3": {}}
        Path(self.dir, "mudafork_account_state.json").write_text(json.dumps({"version": 1, "accounts": {
            **{"pMAIN0000000001#" + index: {"shop": state} for index, state in levels.items()},
            "pOTHER#2": {"shop": {"levels": {"5": 3}}}}}), encoding="utf-8")
        notes = self.ok("profile.get", id="pMAIN0000000001")["notes"]
        self.assertEqual(notes["shop_perks"]["5"]["level"], 6)
        self.assertEqual(list(notes["alt_shops"]), ["2"])
        self.assertEqual((notes["alt_shops"]["2"]["shop_perks"]["5"]["level"], notes["alt_shops"]["2"]["shop"]["stock"]), (1, 9200))

    def add_the_shop_to_the_schema(self):
        fields = {**SCHEMA["fields"],
                  "shop_auto_pick": {"type": "boolean", "default": True, "section": "Main & alts", "label": "Bot"},
                  "shop_perks": {"type": "json", "default": [], "section": "Main & alts", "label": "Perks", "picker": "shop_perks"}}
        self.bridge = UiBridge(self.store, self.runtime, schema={**SCHEMA, "fields": fields}, app_version="6.1.0-test",
                               logs_path=self.log_path, state_dir=self.dir)

    def test_the_page_gets_the_automatic_order_and_the_stock(self):
        levels = {"1": 5, "2": 1, "3": 1, "4": 10, "5": 1, "6": 10, "7": 2, "8": 2, "9": 3, "10": 10}
        self.write_state(pMAIN0000000001_1={"shop": {"levels": levels, "unread": [7], "stock": 13_050}})
        notes = self.ok("profile.get", id="pMAIN0000000001")["notes"]
        self.assertEqual(notes["shop"], {"order": [1, 9, 7, 8, 2, 3, 5, 4, 6, 10], "stock": 13_050})
        self.assertEqual([perk for perk, at in notes["shop_perks"].items() if at.get("unread")], ["7"])

    def test_who_chooses_is_the_same_on_the_page_and_stays_after_a_save(self):
        self.add_the_shop_to_the_schema()
        profile = self.store.profiles["Main garden"]
        for stored, order, chooses in (([5, 3], [5], False), ([5, 3], [], False), ([], [5, 3], True), (ALL, ALL[:3], True)):
            profile.pop("shop_auto_pick", None)
            profile["shop_perks"] = stored
            seen = self.ok("profile.get", id="pMAIN0000000001")
            self.assertIs(seen["values"]["shop_auto_pick"], chooses)
            self.ok("profile.save", id="pMAIN0000000001", revision=seen["revision"], patch={"shop_perks": order}, unset=[])
            after = self.store.profiles["Main garden"]
            self.assertEqual((after["shop_auto_pick"], after["shop_perks"]), (chooses, order))
            profile = after

    def test_the_page_stores_what_was_left_out_beside_the_order(self):
        self.add_the_shop_to_the_schema()
        seen = self.ok("profile.get", id="pMAIN0000000001")
        bad = self.call("profile.save", id="pMAIN0000000001", revision=seen["revision"], patch={"shop_perks_off": [12]}, unset=[])
        self.assertIn("shop_perks_off", bad["error"]["fields"])
        self.ok("profile.save", id="pMAIN0000000001", revision=seen["revision"], patch={"shop_perks": ALL, "shop_perks_off": [1, 2]}, unset=[])
        self.assertEqual(self.ok("profile.get", id="pMAIN0000000001")["values"]["shop_perks_off"], [1, 2])

    def test_an_imported_profile_keeps_what_the_player_left_out(self):
        self.add_the_shop_to_the_schema()
        for perks, chooses in (([5, 3], False), ([], True)):
            text = json.dumps({"Shared": {"prefix": "!", "channel_id": 123456789012345678, "shop_perks": perks}})
            name = self.ok("presets.import_text", text=text)["imported"][0]
            self.assertIs(self.store.profiles[name]["shop_auto_pick"], chooses)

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
