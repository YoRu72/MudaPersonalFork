"""The 6.1 page bridge (mudae_core.ui_bridge) and the 6.1 log line. Fakes and made-up data only."""
import copy
import datetime
import json
import os
import tempfile
import unittest
from collections import OrderedDict

from mudae_core import logs
from mudae_core.ui_bridge import UiBridge, build_schema, LogTail

# Built from parts so secret scanners do not mistake the fixtures for real tokens.
TOKEN_A = ".".join(("ZmFrZWFjY291bnRvbmVmb3J0ZXN0", "AbCdEf", "fakefakefakefakefakefakefakeAAAA"))
TOKEN_B = ".".join(("ZmFrZWFjY291bnR0d29mb3J0ZXN0", "GhIjKl", "fakefakefakefakefakefakefakeBBBB"))
TOKEN_C = ".".join(("ZmFrZWFjY291bnR0aHJlZWZvcnRl", "MnOpQr", "fakefakefakefakefakefakefakeCCCC"))

SCHEMA = {"fields": {
    "token": {"type": "text", "default": "", "section": "Connection", "label": "Token"},
    "tokens": {"type": "json", "default": [], "section": "Main & alts", "label": "Account tokens"},
    "channel_id": {"type": "text", "default": "", "section": "Connection", "label": "Channel"},
    "roll_command": {"type": "text", "default": "wa", "section": "Rolling", "label": "Roll command"},
    "rolling": {"type": "boolean", "default": True, "section": "Rolling", "label": "Rolling"},
    "min_kakera": {"type": "number", "default": 100, "section": "Claiming", "label": "Minimum kakera"},
    "loot_mode": {"type": "text", "default": "off", "section": "Kakera Loot", "label": "Loot",
                  "choices": {"off": "Off", "kl": "$kl", "scrap": "Scrap"}},
    "kl_amount": {"type": "number", "default": 0, "section": "Kakera Loot", "label": "$kl amount",
                  "visible_when": {"field": "loot_mode", "equals": "kl"}},
    "wishlist": {"type": "json", "default": [], "section": "Wishlist and Farming", "label": "Wishlist"},
    "fast_setup": {"type": "boolean", "default": True, "section": "Main & alts", "label": "Fast setup"},
    "fast_setup_round": {"type": "number", "default": 0, "section": "Main & alts", "label": "Send again", "widget": "send_again"},
    "give_kakera_now_round": {"type": "number", "default": 0, "section": "Main & alts", "label": "Give kakera now",
                              "widget": "request_now", "side_only": True},
}}


class FakeStore:
    def __init__(self, profiles=None, tokens=None):
        self.profiles = profiles if profiles is not None else OrderedDict()
        self.tokens = tokens if tokens is not None else {}
        self.saves = 0
        self.broken = False

    def load(self):
        if self.broken:
            raise OSError("unreadable")
        return copy.deepcopy(self.profiles), copy.deepcopy(self.tokens)

    def save(self, profiles, tokens):
        self.saves += 1
        self.profiles = copy.deepcopy(profiles)
        self.tokens = copy.deepcopy(tokens)


class FakeRuntime:
    def __init__(self):
        self.active = {}
        self.service = "STOPPED"
        self.started = []
        self.stopped = []
        self.applied = []

    def start(self, profiles, tokens):
        self.started.append((copy.deepcopy(profiles), copy.deepcopy(tokens)))

    def stop(self, names):
        self.stopped.append(names)

    def apply_live(self, name, data, tokens):
        self.applied.append((name, data, list(tokens)))
        return True

    def snapshot(self):
        return {"service": self.service, "active": dict(self.active)}


def stored_profile(pid, **values):
    data = OrderedDict(profile_id=pid, account_role="main", tokens=[], channel_id="", roll_command="wa")
    data.update(values)
    return data


class BridgeCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ui-bridge-test-")
        self.log_path = os.path.join(self.dir, "mudaremote_android.log")
        self.store = FakeStore(OrderedDict((
            ("Main garden", stored_profile("pMAIN0000000001", min_kakera=250, wishlist=["Rem"], loot_mode="kl", kl_amount=500,
                                           tokens=[TOKEN_B])),
            ("Night shift", stored_profile("pNIGHT000000002")),
        )), {"Main garden": TOKEN_A})
        self.runtime = FakeRuntime()
        self.bridge = UiBridge(self.store, self.runtime, schema=SCHEMA, app_version="6.1.0-test",
                               logs_path=self.log_path, state_dir=self.dir)

    def call(self, method, **params):
        reply = json.loads(self.bridge.call(json.dumps({"v": 1, "id": 7, "method": method, "params": params})))
        self.assertEqual(reply["id"], 7)
        return reply

    def ok(self, method, **params):
        reply = self.call(method, **params)
        self.assertTrue(reply["ok"], reply)
        return reply["result"]

    def everything_the_page_saw(self):
        seen = []
        for method, params in (("profiles.list", {}), ("schema.get", {}), ("runtime.status", {}),
                               ("profile.get", {"id": "pMAIN0000000001"}), ("profile.get", {"id": "pNIGHT000000002"}),
                               ("logs.query", {}), ("profile.export", {"id": "pMAIN0000000001"})):
            seen.append(self.bridge.call(json.dumps({"id": 1, "method": method, "params": params})))
        seen.append(json.dumps(self.bridge.poll()))
        return "\n".join(seen)


class SchemaAndProfileTests(BridgeCase):
    def test_hello_lists_capabilities_and_no_token_getter(self):
        info = self.ok("hello", client="android")
        self.assertEqual(info["api"], 1)
        self.assertIn("profile.save", info["capabilities"])
        self.assertFalse([m for m in info["capabilities"] if m.startswith("secrets.get")])

    def test_schema_drops_token_keys_and_keeps_choice_order_and_visible_when(self):
        schema = self.ok("schema.get")
        self.assertNotIn("token", schema["fields"])
        self.assertNotIn("tokens", schema["fields"])
        self.assertEqual(schema["fields"]["loot_mode"]["choice_order"], ["off", "kl", "scrap"])
        self.assertEqual(schema["fields"]["kl_amount"]["visible_when"], {"field": "loot_mode", "equals": "kl"})
        self.assertEqual(schema["fields"]["min_kakera"]["min"], 0)
        self.assertNotIn("min", schema["fields"]["fast_setup_round"])
        self.assertEqual([s["id"] for s in schema["sections"]][:2], ["connection", "main-and-alts"])

    def test_profiles_list_shows_accounts_with_last4_only(self):
        listed = self.ok("profiles.list")
        main = listed[0]
        self.assertEqual(main["id"], "pMAIN0000000001")
        self.assertEqual(main["role"], "main_with_alts")
        self.assertEqual([a["token"] for a in main["accounts"]], [{"set": True, "last4": "AAAA"}, {"set": True, "last4": "BBBB"}])
        self.assertEqual(listed[1]["accounts"], [{"index": 1, "label": "not signed in", "token": {"set": False, "last4": ""}}])

    def test_no_reply_or_event_ever_contains_a_token(self):
        self.ok("secrets.set", profile_id="pNIGHT000000002", slot="main", token=TOKEN_C)
        text = self.everything_the_page_saw()
        for token in (TOKEN_A, TOKEN_B, TOKEN_C):
            self.assertNotIn(token, text)
            self.assertNotIn(token[:-4], text)

    def test_save_merges_and_keeps_keys_the_page_never_sent(self):
        got = self.ok("profile.get", id="pMAIN0000000001")
        self.assertNotIn("tokens", got["values"])
        self.assertNotIn("profile_id", got["values"])
        result = self.ok("profile.save", id="pMAIN0000000001", revision=got["revision"], patch={"min_kakera": 300}, unset=[])
        self.assertEqual(result["applied"], "stored")
        stored = self.store.profiles["Main garden"]
        self.assertEqual(stored["min_kakera"], 300)
        self.assertEqual(stored["wishlist"], ["Rem"])          # never sent -> kept (map R1)
        self.assertEqual(stored["kl_amount"], 500)
        self.assertEqual(stored["tokens"], [TOKEN_B])          # alt token untouched
        self.assertEqual(self.store.tokens["Main garden"], TOKEN_A)

    def test_unset_returns_a_key_to_its_default(self):
        got = self.ok("profile.get", id="pMAIN0000000001")
        self.ok("profile.save", id="pMAIN0000000001", revision=got["revision"], patch={}, unset=["kl_amount"])
        self.assertNotIn("kl_amount", self.store.profiles["Main garden"])

    def test_stale_revision_is_a_conflict(self):
        got = self.ok("profile.get", id="pMAIN0000000001")
        self.ok("profile.save", id="pMAIN0000000001", revision=got["revision"], patch={"min_kakera": 1}, unset=[])
        reply = self.call("profile.save", id="pMAIN0000000001", revision=got["revision"], patch={"min_kakera": 2}, unset=[])
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["error"]["code"], "conflict")
        self.assertEqual(self.store.profiles["Main garden"]["min_kakera"], 1)

    def test_invalid_values_and_token_keys_are_refused(self):
        rev = self.ok("profile.get", id="pMAIN0000000001")["revision"]
        reply = self.call("profile.save", id="pMAIN0000000001", revision=rev,
                          patch={"min_kakera": "lots", "loot_mode": "nope", "tokens": [TOKEN_C], "bogus": 1}, unset=[])
        self.assertEqual(reply["error"]["code"], "invalid")
        self.assertEqual(set(reply["error"]["fields"]), {"min_kakera", "loot_mode", "tokens", "bogus"})
        self.assertEqual(self.store.saves, 0)

    def test_running_profile_is_applied_live(self):
        self.runtime.active = {"Main garden": 2}
        self.runtime.service = "RUNNING"
        rev = self.ok("profile.get", id="pMAIN0000000001")["revision"]
        result = self.ok("profile.save", id="pMAIN0000000001", revision=rev, patch={"rolling": False}, unset=[])
        self.assertEqual(result["applied"], "live")
        name, data, tokens = self.runtime.applied[-1]
        self.assertEqual(name, "Main garden")
        self.assertNotIn("tokens", data)
        self.assertEqual(tokens, [TOKEN_A, TOKEN_B])

    def test_create_duplicate_rename_delete(self):
        made = self.ok("profile.create", name="Spare")
        self.assertTrue(made["id"].startswith("p"))
        self.assertEqual(self.call("profile.create", name="spare")["error"]["code"], "invalid")
        dup = self.ok("profile.duplicate", id="pMAIN0000000001", name="Main copy")
        self.assertNotEqual(dup["id"], "pMAIN0000000001")
        self.assertEqual(len(dup["accounts"]), 2)                    # tokens copied like the classic screen
        renamed = self.ok("profile.rename", id="pMAIN0000000001", name="Main renamed")
        self.assertEqual(renamed["id"], "pMAIN0000000001")
        self.assertEqual(list(self.store.profiles)[0], "Main renamed")  # order kept
        self.assertEqual(self.store.tokens["Main renamed"], TOKEN_A)
        self.ok("profile.delete", id=made["id"])
        self.assertNotIn("Spare", self.store.profiles)
        self.runtime.active = {"Main renamed": 1}
        self.assertEqual(self.call("profile.delete", id="pMAIN0000000001")["error"]["code"], "busy")

    def test_last_profile_cannot_be_deleted(self):
        self.ok("profile.delete", id="pNIGHT000000002")
        self.assertEqual(self.call("profile.delete", id="pMAIN0000000001")["error"]["code"], "invalid")

    def test_actions_raise_the_counter_and_need_alts_where_the_classic_screen_did(self):
        result = self.ok("profile.action", id="pMAIN0000000001", action="fast_setup_again")
        self.assertTrue(result["queued"])
        self.assertEqual(self.store.profiles["Main garden"]["fast_setup_round"], 1)
        self.assertTrue(self.store.profiles["Main garden"]["fast_setup"])
        self.ok("profile.action", id="pMAIN0000000001", action="give_kakera_now")
        self.assertEqual(self.store.profiles["Main garden"]["give_kakera_now_round"], 1)
        self.assertEqual(self.call("profile.action", id="pNIGHT000000002", action="give_kakera_now")["error"]["code"], "no_alts")

    def test_export_has_no_tokens(self):
        exported = self.ok("profile.export", id="pMAIN0000000001")
        data = json.loads(exported["json"])["Main garden"]
        self.assertNotIn("tokens", data)
        self.assertNotIn(TOKEN_A, exported["json"])

    def test_unreadable_storage_changes_nothing(self):
        self.store.broken = True
        reply = self.call("profile.create", name="Never")
        self.assertEqual(reply["error"]["code"], "storage")
        self.assertEqual(self.store.saves, 0)

    def test_import_presets_moves_tokens_to_the_vault(self):
        text = json.dumps({"Imported": {"roll_command": "ha", "token": TOKEN_C, "min_kakera": 50}})
        result = self.ok("presets.import_text", text=text)
        self.assertEqual(result["imported"], ["Imported"])
        stored = self.store.profiles["Imported"]
        self.assertNotIn("token", stored)
        self.assertEqual(self.store.tokens["Imported"], TOKEN_C)
        self.assertTrue(stored["profile_id"].startswith("p"))
        self.assertEqual(stored["rolling"], True)               # schema defaults filled in


class SecretTests(BridgeCase):
    def test_set_main_add_alt_replace_and_remove(self):
        out = self.ok("secrets.set", profile_id="pNIGHT000000002", slot="main", token=TOKEN_C)
        self.assertEqual(out, {"index": 1, "token": {"set": True, "last4": "CCCC"}, "restart_needed": False})
        self.assertEqual(self.store.tokens["Night shift"], TOKEN_C)
        out = self.ok("secrets.set", profile_id="pNIGHT000000002", slot="alt", token=TOKEN_B)
        self.assertEqual(out["index"], 2)
        self.assertEqual(self.store.profiles["Night shift"]["tokens"], [TOKEN_B])
        dup = self.call("secrets.set", profile_id="pNIGHT000000002", slot="alt", token=TOKEN_C)
        self.assertEqual(dup["error"]["code"], "invalid")
        self.ok("secrets.remove", profile_id="pNIGHT000000002", index=1)
        # The first alt becomes the main.
        self.assertEqual(self.store.tokens["Night shift"], TOKEN_B)
        self.assertEqual(self.store.profiles["Night shift"]["tokens"], [])

    def test_replacing_the_main_drops_the_old_main(self):
        # The bar replaces the main; the old main must not turn into alt 1 (it came back on clear).
        self.ok("secrets.set", profile_id="pMAIN0000000001", slot="main", index=1, token=TOKEN_C)
        self.assertEqual(self.store.tokens["Main garden"], TOKEN_C)
        self.assertEqual(self.store.profiles["Main garden"]["tokens"], [TOKEN_B])
        self.ok("secrets.remove", profile_id="pMAIN0000000001", index=1)
        self.assertEqual(self.store.tokens["Main garden"], TOKEN_B)
        self.assertEqual(self.store.profiles["Main garden"]["tokens"], [])
        self.ok("secrets.remove", profile_id="pMAIN0000000001", index=1)
        self.assertNotIn("Main garden", self.store.tokens)

    def test_not_a_token_is_refused(self):
        for bad in ("short", "has spaces in it that are long enough", "AQAAANCMnd8BFdERjHoAwE" + "x" * 30):
            reply = self.call("secrets.set", profile_id="pNIGHT000000002", slot="main", token=bad)
            self.assertEqual(reply["error"]["code"], "invalid", bad)

    def test_add_alts_appends_in_order_all_or_none(self):
        out = self.ok("secrets.add_alts", profile_id="pMAIN0000000001", text="  {}\n,{} ".format(TOKEN_C, ""))
        self.assertEqual(out["added"], 1)
        self.assertEqual(out["accounts"], 3)
        self.assertEqual(self.store.tokens["Main garden"], TOKEN_A)              # the bar: the main
        self.assertEqual(self.store.profiles["Main garden"]["tokens"], [TOKEN_B, TOKEN_C])  # the list: alts in order
        listed = self.ok("profiles.list")[0]
        self.assertEqual([a["token"]["last4"] for a in listed["accounts"]], ["AAAA", "BBBB", "CCCC"])

    def test_add_alts_refuses_duplicates_and_the_main_with_a_message_and_no_token(self):
        fresh = "Zm" + "q" * 40 + ".abcdef.ghijklmnop"
        cases = (([fresh, fresh], "pasted twice"), ([TOKEN_A], "main token"), ([fresh, TOKEN_B], "Entry 2 is already an alt"),
                 (["short"], "does not look like a token"), ([], "at least one"))
        for tokens, wanted in cases:
            reply = self.call("secrets.add_alts", profile_id="pMAIN0000000001", tokens=tokens)
            self.assertFalse(reply["ok"], tokens)
            self.assertIn(wanted, reply["error"]["message"])
            text = json.dumps(reply)
            for secret in (TOKEN_A, TOKEN_B, fresh):
                self.assertNotIn(secret, text)
        self.assertEqual(self.store.profiles["Main garden"]["tokens"], [TOKEN_B], "nothing added")
        no_main = self.call("secrets.add_alts", profile_id="pNIGHT000000002", tokens=[TOKEN_C])
        self.assertIn("main", no_main["error"]["message"])

    def test_reveal_returns_the_main_only_and_leaks_nowhere_else(self):
        out = self.ok("secrets.reveal", profile_id="pMAIN0000000001")
        self.assertEqual(out, {"index": 1, "token": TOKEN_A})
        self.assertNotIn(TOKEN_B, json.dumps(out))                              # alts are never revealed
        self.assertEqual(self.ok("secrets.reveal", profile_id="pNIGHT000000002"), {"index": 1, "token": ""})
        seen = self.everything_the_page_saw()                                  # events, lists, logs, exports
        self.assertNotIn(TOKEN_A, seen)
        self.assertNotIn(TOKEN_B, seen)
        exported = self.ok("presets.export_text")["text"]
        self.assertNotIn(TOKEN_A, exported)
        if os.path.exists(self.log_path):
            with open(self.log_path, encoding="utf-8") as handle:
                self.assertNotIn(TOKEN_A, handle.read())

    def test_reveal_refuses_an_unknown_profile(self):
        for pid in ("pNOPE", "", None, "Main garden"):
            reply = self.call("secrets.reveal", profile_id=pid)
            self.assertFalse(reply["ok"])
            self.assertEqual(reply["error"]["code"], "not_found")
            self.assertNotIn(TOKEN_A, json.dumps(reply))

    def test_secrets_file_import_answers_counts_only(self):
        text = json.dumps({"profile:pNIGHT000000002": [TOKEN_C], "Main garden": "AQAAANCMnd8BFdER" + "y" * 40})
        reply = self.call("secrets.import_text", text=text)
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["result"], {"imported": 1, "encrypted_skipped": 1, "invalid": 0})
        self.assertEqual(self.store.tokens["Night shift"], TOKEN_C)
        self.assertNotIn(TOKEN_C, json.dumps(reply))


class PresetsTxtTests(BridgeCase):
    """6.1.1: a profile (or all) saved as a .txt presets file, without tokens, reads back with Import."""

    def test_export_one_and_all_as_txt_without_tokens_and_import_it_back(self):
        one = self.ok("presets.export_text", id="pMAIN0000000001")
        self.assertEqual(one["name"], "mudafork-preset-Main garden.txt")
        self.assertEqual(one["count"], 1)
        for secret in (TOKEN_A, TOKEN_B, TOKEN_A[:24], TOKEN_B[-12:]):
            self.assertNotIn(secret, one["text"])
        data = json.loads(one["text"])
        self.assertEqual(list(data), ["Main garden"])
        self.assertNotIn("tokens", data["Main garden"])
        self.assertNotIn("token", data["Main garden"])
        self.assertNotIn("profile_id", data["Main garden"])
        self.assertEqual(data["Main garden"]["min_kakera"], 250)
        every = self.ok("presets.export_text")
        self.assertEqual(every["name"], "mudafork-presets.txt")
        self.assertEqual(list(json.loads(every["text"])), ["Main garden", "Night shift"])
        self.assertNotIn(TOKEN_A, every["text"])
        # the same text, under another name, is a presets file Import accepts (tokens untouched)
        renamed = one["text"].replace('"Main garden"', '"Copy of main"', 1)
        self.assertEqual(self.ok("presets.import_text", text=renamed)["imported"], ["Copy of main"])
        copy_ = [p for p in self.ok("profiles.list") if p["name"] == "Copy of main"][0]
        self.assertEqual(self.ok("profile.get", id=copy_["id"])["values"]["min_kakera"], 250)
        self.assertFalse(copy_["accounts"][0]["token"]["set"])
        main = [p for p in self.ok("profiles.list") if p["name"] == "Main garden"][0]
        self.assertEqual(len(main["accounts"]), 2, "re-importing never drops the tokens it does not carry")
        self.ok("presets.import_text", text=one["text"])
        main = [p for p in self.ok("profiles.list") if p["name"] == "Main garden"][0]
        self.assertEqual([a["token"]["last4"] for a in main["accounts"]], [TOKEN_A[-4:], TOKEN_B[-4:]])

    def test_profile_get_keeps_the_separate_profile_fields(self):
        self.store.profiles["Night shift"]["account_role"] = "side"
        self.store.profiles["Night shift"]["main_profile_id"] = "pMAIN0000000001"
        values = self.ok("profile.get", id="pNIGHT000000002")["values"]
        self.assertEqual(values["account_role"], "side")
        self.assertEqual(values["main_profile_id"], "pMAIN0000000001")


class SettingsParityTests(unittest.TestCase):
    """Everything the classic screen showed from the generated schema reaches the 6.1 settings."""

    def test_every_generated_field_is_in_a_page_section(self):
        import runpy
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = tempfile.mkdtemp(prefix="schema-parity-")
        runpy.run_path(os.path.join(root, "android", "generate_schema.py"))["main"](root, out)
        with open(os.path.join(out, "android_schema.json"), encoding="utf-8") as handle:
            raw = json.load(handle)
        page = build_schema(raw)
        secret = {"token", "tokens", "additional_tokens", "profile_id"}
        self.assertEqual(set(page["fields"]), set(raw["fields"]) - secret)
        titles = {s["title"] for s in page["sections"]}
        for key, field in page["fields"].items():
            self.assertIn(field.get("section") or "Advanced", titles, key)
        for title in ("Connection", "Main & alts", "Rolling", "Claiming", "Character Sniping", "Kakera Reactions",
                      "Kakera Loot", "Wishlist and Farming", "Spheres and Emoji", "Timing and Humanization", "Advanced"):
            self.assertIn(title, titles)
        for key in ("fast_setup_round", "give_kakera_now_round", "give_spheres_now_round", "perk10_now_round", "max_perks_now_round",
                    "shop_now_round"):
            self.assertIn(page["fields"][key].get("widget"), ("send_again", "request_now"), key)
        for key in ("account_role", "main_profile_id", "side_order"):
            self.assertEqual(page["fields"][key]["section"], "Main & alts", key)
        for condition_owner in page["fields"].values():
            vw = condition_owner.get("visible_when")
            for cond in (vw if isinstance(vw, list) else [vw] if vw else []):
                self.assertIn(cond["field"], page["fields"], "a visible_when names a field the page has")


class RuntimeTests(BridgeCase):
    def test_start_sends_clean_profiles_and_tokens_and_skips_tokenless(self):
        result = self.ok("runtime.start", ids=["pMAIN0000000001", "pNIGHT000000002"])
        self.assertEqual(result["accepted"], ["pMAIN0000000001"])
        self.assertEqual(result["skipped"], [{"id": "pNIGHT000000002", "reason": "no_token"}])
        profiles, tokens = self.runtime.started[-1]
        self.assertNotIn("tokens", profiles["Main garden"])
        self.assertEqual(json.loads(tokens["Main garden"]), [TOKEN_A, TOKEN_B])
        self.runtime.service = "STARTING"
        status = self.ok("runtime.status")
        self.assertEqual(status["profiles"]["pMAIN0000000001"]["state"], "starting")
        self.runtime.service, self.runtime.active = "RUNNING", {"Main garden": 2}
        status = self.ok("runtime.status")
        self.assertEqual(status["state"], "running")
        self.assertEqual([a["state"] for a in status["profiles"]["pMAIN0000000001"]["accounts"]], ["running", "running"])
        self.assertEqual(status["profiles"]["pNIGHT000000002"]["accounts"][0]["state"], "no_token")

    def test_stop_one_profile_or_all(self):
        self.runtime.service = "RUNNING"
        self.runtime.active = {"Main garden": 2, "Night shift": 1}
        self.ok("runtime.stop", ids=["pNIGHT000000002"])
        self.assertEqual(self.runtime.stopped[-1], ["Night shift"])
        self.assertEqual(self.ok("runtime.status")["profiles"]["pNIGHT000000002"]["state"], "stopping")
        self.ok("runtime.stop", ids=["pMAIN0000000001", "pNIGHT000000002"])
        self.assertIsNone(self.runtime.stopped[-1])                # every running profile -> full stop
        self.ok("runtime.stop", all=True)
        self.assertIsNone(self.runtime.stopped[-1])

    def test_status_event_only_when_it_changes(self):
        first = [e["event"] for e in self.bridge.poll()]
        self.assertIn("status", first)
        self.assertNotIn("status", [e["event"] for e in self.bridge.poll()])
        self.runtime.service, self.runtime.active = "RUNNING", {"Main garden": 2}
        self.assertIn("status", [e["event"] for e in self.bridge.poll()])

    def test_mutations_emit_a_profiles_event(self):
        self.bridge.poll()
        self.ok("profile.create", name="Spare")
        events = self.bridge.poll()
        self.assertIn("profiles", [e["event"] for e in events])


class LogTests(BridgeCase):
    def write(self, *lines):
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in lines))

    def test_both_line_shapes_become_records_with_feature_and_account(self):
        when = datetime.datetime(2026, 11, 28, 10, 0, 0)
        self.write(
            "\x1b[92m" + logs.build_line(when, "Main garden #2", "INFO", "Harem give: page(s) 1 2 given to the main.") + "\x1b[0m",
            "2026-11-28 10:00:05 | Main garden | CLAIM | Claimed Rem",
            "[WARN] [ANDROID] Live apply skipped while runtime is starting or stopping.",
            logs.build_line(when, "Main garden", "WARN", "Give all kakera: not given — busy. Bot said: «wait»"),
        )
        lines = self.ok("logs.query")["lines"]
        self.assertEqual([(r["profile"], r["account"], r["feature"], r["level"]) for r in lines], [
            ("Main garden", 2, "give.harem", "INFO"),
            ("Main garden", 1, "claim", "INFO"),
            ("ANDROID", 1, "runtime", "WARN"),
            ("Main garden", 1, "give.kakera", "WARN"),
        ])
        self.assertEqual(lines[3]["detail"], "Bot said: «wait»")
        self.assertEqual([r["seq"] for r in lines], [1, 2, 3, 4])

    def test_filters_follow_and_clear(self):
        when = datetime.datetime(2026, 11, 28, 10, 0, 0)
        self.write(logs.build_line(when, "Main garden", "INFO", "Rolling 12 with $wa"),
                   logs.build_line(when, "Main garden #2", "ERROR", "Discord answered 429"))
        self.assertEqual(len(self.ok("logs.query", level="ERROR")["lines"]), 1)
        self.assertEqual(len(self.ok("logs.query", account=2)["lines"]), 1)
        self.assertEqual(len(self.ok("logs.query", feature="roll")["lines"]), 1)
        last = self.ok("logs.query")["last_seq"]
        self.write(logs.build_line(when, "Night shift", "INFO", "Perk 10: upgraded once"))
        events = [e for e in self.bridge.poll() if e["event"] == "log"]
        self.assertEqual([r["feature"] for r in events[0]["data"]["lines"]], ["perk10"])
        self.assertEqual(self.ok("logs.query", after_seq=last)["lines"][0]["profile"], "Night shift")
        exported = self.ok("logs.export_text", profile="Main garden")
        self.assertEqual(exported["count"], 2)
        self.assertIn(" | Main garden #2 | ERROR | connection | Discord answered 429", exported["text"])
        self.ok("logs.clear")
        self.assertEqual(self.ok("logs.query")["lines"], [])
        # The clear survives a new bridge (persisted offset).
        again = UiBridge(self.store, self.runtime, schema=SCHEMA, logs_path=self.log_path, state_dir=self.dir)
        self.assertEqual(json.loads(again.call('{"id":1,"method":"logs.query","params":{}}'))["result"]["lines"], [])

    def test_partial_last_line_waits_for_its_newline(self):
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write("2026-11-28 10:00:00 | Main | INFO | roll | Rolling 3")
        self.assertEqual(self.ok("logs.query")["lines"], [])
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write(" times\n")
        self.assertEqual(self.ok("logs.query")["lines"][0]["msg"], "Rolling 3 times")

    def test_tail_reads_only_the_end_of_a_big_file(self):
        tail = LogTail(self.log_path)
        self.write(*["2026-11-28 10:00:00 | Main | INFO | roll | line {}".format(i) for i in range(50)])
        self.assertEqual(len(tail.read_new()), 50)
        self.assertEqual(tail.read_new(), [])


class LineShapeTests(unittest.TestCase):
    def test_61_line_has_level_and_feature_columns(self):
        line = logs.build_line(datetime.datetime(2026, 11, 28, 9, 5, 7), "Alt One #2", "CLAIM", "Claimed Rem for 450 kakera")
        self.assertEqual(line, "2026-11-28 09:05:07 | Alt One #2 | INFO | claim | Claimed Rem for 450 kakera")
        entry = logs.parse_line(line)
        self.assertEqual((entry.kind, entry.level, entry.feature), ("CLAIM", "INFO", "claim"))

    def test_old_readers_still_split_and_filter(self):
        lines = [
            logs.build_line(datetime.datetime(2026, 11, 28, 9, 0), "Main", "INFO", "Rolling 12 with $wa"),
            "2026-11-28 09:00:01 | Main | CLAIM | Claimed Rem",
            logs.build_line(datetime.datetime(2026, 11, 28, 9, 0), "Main", "ERROR", "Gateway closed"),
        ]
        self.assertEqual(len(logs.filter_lines(lines, kind="ROLL")), 1)
        self.assertEqual(len(logs.filter_lines(lines, kind="CLAIM")), 1)
        self.assertEqual(len(logs.filter_lines(lines, errors_only=True)), 1)
        self.assertEqual(len(logs.filter_lines(lines, feature="claim")), 1)
        self.assertEqual(len(lines[0].split(" | ")), 5)

    def test_every_feature_rule_names_a_known_feature(self):
        cases = {
            "Fast setup: sent once to the main.": "fast_setup",
            "Perk 10: spheres 12,000 -> upgrading 12 character(s).": "perk10",
            "Harem give: page(s) 1 2 given to the main.": "give.harem",
            "Auto-give: gave 5,000 kakera to the main.": "give.kakera",
            "Give all spheres: gave 1,250 spheres to the main.": "give.spheres",
            "Side roll: rolling 10 for the main.": "main_alt",
            "$oh: An unveil landed on the Hidden Ourosphere.": "sphere.oh",
            "Checking $tu... (reason: status-boundary)": "status",
            "Rolling 12 with $wa": "roll",
            "Connected to the gateway": "connection",
            "Kakera click sent: Rem [kakeraP]": "kakera.react",
            "Sniped Rem from the wishlist": "snipe.character",
            "Key limit reached; pausing rolls": "key_limit",
            "Best roll: kept Rem for the claim": "best_roll",
            "Python update v6.1.0 downloaded and staged.": "updater",
        }
        for message, feature in cases.items():
            self.assertEqual(logs.classify_feature(message, "INFO"), feature, message)
            self.assertIn(feature, logs.FEATURES)
        self.assertEqual(logs.classify_feature("anything", "INFO", "UPDATER"), "updater")
        self.assertEqual(logs.classify_feature("anything", "INFO"), "runtime")


if __name__ == "__main__":
    unittest.main()


import sys
import threading
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANDROID_PYTHON_DIR = os.path.join(PROJECT_ROOT, "android", "app", "src", "main", "python")
if ANDROID_PYTHON_DIR not in sys.path:
    sys.path.insert(0, ANDROID_PYTHON_DIR)
import android_bridge  # noqa: E402


class FakeHost:
    """What the Kotlin UiHost answers, in Python."""

    def __init__(self):
        self.vault = {"profiles": json.dumps({"Main": {"profile_id": "pHOST0000000001", "tokens": []}}),
                      "tokens": json.dumps({"Main": TOKEN_A})}
        self.calls = []

    def readVault(self, name):
        return self.vault.get(name)

    def writeVault(self, name, value):
        self.vault[name] = value

    def startRuntime(self, profiles, tokens):
        self.calls.append(("start", json.loads(profiles), json.loads(tokens)))

    def stopRuntime(self):
        self.calls.append(("stop",))

    def stopProfiles(self, names):
        self.calls.append(("stop_profiles", json.loads(names)))

    def applyLive(self, name, profile, tokens):
        return False

    def serviceState(self):
        return "STOPPED"


class AndroidGlueTests(unittest.TestCase):
    def test_ui_init_and_call_use_the_vault_and_the_service(self):
        host = FakeHost()
        temp = tempfile.mkdtemp(prefix="ui-glue-")
        hello = json.loads(android_bridge.ui_init(host, json.dumps(SCHEMA), temp, "6.1.0-test", '["keepalive.state"]'))
        self.assertIn("keepalive.state", hello["capabilities"])
        listed = json.loads(android_bridge.ui_call('{"id":3,"method":"profiles.list","params":{}}'))
        self.assertEqual(listed["result"][0]["accounts"][0]["token"], {"set": True, "last4": "AAAA"})
        self.assertNotIn(TOKEN_A, json.dumps(listed))
        started = json.loads(android_bridge.ui_call('{"id":4,"method":"runtime.start","params":{"ids":["pHOST0000000001"]}}'))
        self.assertEqual(started["result"]["accepted"], ["pHOST0000000001"])
        self.assertEqual(host.calls[-1][0], "start")
        self.assertEqual(json.loads(host.calls[-1][2]["Main"]), [TOKEN_A])
        android_bridge.ui_call('{"id":5,"method":"secrets.set","params":{"profile_id":"pHOST0000000001","slot":"alt","token":"%s"}}' % TOKEN_B)
        self.assertEqual(json.loads(host.vault["profiles"])["Main"]["tokens"], [TOKEN_B])
        self.assertIsInstance(json.loads(android_bridge.ui_poll()), list)

    def test_stop_profiles_closes_only_the_named_profile(self):
        stopped = []

        class FakeEngine:
            @staticmethod
            def stop_mobile_presets(names, timeout):
                stopped.append(list(names))
                done.set()

        done = threading.Event()
        keep = threading.Event()
        worker_a = threading.Thread(target=done.wait, args=(5,), daemon=True)
        worker_b = threading.Thread(target=keep.wait, args=(5,), daemon=True)
        worker_a.start()
        worker_b.start()
        with mock.patch.object(android_bridge, "_running", True), \
                mock.patch.object(android_bridge, "_runtime_module", FakeEngine), \
                mock.patch.dict(android_bridge._profile_threads, {"A": [worker_a], "B": [worker_b]}, clear=True), \
                mock.patch.object(android_bridge, "_log"):
            result = json.loads(android_bridge.stop_profiles('["A"]', 2.0))
            self.assertEqual(stopped, [["A"]])
            self.assertEqual(result["status"], "stopped")
            self.assertEqual(result["active_profiles"], ["B"])
        keep.set()


class EngineProfileStopTests(unittest.TestCase):
    def setUp(self):
        try:
            import mudae_bot
        except Exception as error:  # the discord stub is not on the path
            self.skipTest("mudae_bot unavailable: {}".format(error))
        self.bot = mudae_bot

    def test_only_the_named_profiles_clients_close_and_do_not_reconnect(self):
        bot = self.bot

        class Reload:
            def __init__(self, name):
                self.name = name

        class Client:
            def __init__(self, name):
                self._preset_reload = Reload(name)

            def is_closed(self):
                return False

        a, b = Client("A"), Client("B")

        def close(client):
            with bot._active_clients_lock:
                bot._active_clients.remove(client)
            return None

        with mock.patch.object(bot, "_active_clients", [a, b]), \
                mock.patch.object(bot, "_mobile_stopped_presets", set()), \
                mock.patch.object(bot, "_request_mobile_client_close", side_effect=close):
            self.assertEqual(bot.stop_mobile_presets(["A"], 1.0), 0)
            self.assertEqual(bot._active_clients, [b])
            self.assertTrue(bot._mobile_preset_stopped("A #2", {"_source_preset_name": "A"}))
            self.assertFalse(bot._mobile_preset_stopped("B", {}))
            self.assertTrue(bot._mobile_wait_or_preset_stopped("A", {}, 5))
            with mock.patch.object(bot, "bot_lifecycle_wrapper"), mock.patch.object(bot.threading, "Thread"):
                bot.start_preset_thread("A", {"token": "x"})
            self.assertFalse(bot._mobile_preset_stopped("A", {}))


class FirstRunTests(unittest.TestCase):
    def test_empty_store_gets_one_profile_with_a_stable_id(self):
        store = FakeStore()
        bridge = UiBridge(store, FakeRuntime(), schema=SCHEMA)
        first = json.loads(bridge.call('{"id":1,"method":"profiles.list","params":{}}'))["result"]
        second = json.loads(bridge.call('{"id":2,"method":"profiles.list","params":{}}'))["result"]
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["id"], second[0]["id"])
        self.assertEqual(store.saves, 1)
        self.assertFalse(first[0]["accounts"][0]["token"]["set"])
