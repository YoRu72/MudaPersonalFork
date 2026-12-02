"""The PC host (mudae_core.pc_host): loopback server, key and Host checks, static files, the
desktop store. Loopback only, a fake runtime and a fake secret store; never Discord."""
import copy
import http.client
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
from collections import OrderedDict

from mudae_core import pc_host
from mudae_core.config import profile_id_of
from mudae_core.pc_host import PcHost, PcRuntime, PcServer, PcUpdates, PresetsStore

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Built from parts so secret scanners do not mistake the fixtures for real tokens.
TOKEN_A = ".".join(("ZmFrZWFjY291bnRvbmVmb3J0ZXN0", "AbCdEf", "fakefakefakefakefakefakefakeAAAA"))
TOKEN_B = ".".join(("ZmFrZWFjY291bnR0d29mb3J0ZXN0", "GhIjKl", "fakefakefakefakefakefakefakeBBBB"))
SCHEMA = {"fields": {
    "channel_id": {"type": "text", "default": "", "section": "Connection", "label": "Channel"},
    "min_kakera": {"type": "number", "default": 100, "section": "Claiming", "label": "Minimum kakera"},
}}


class FakeSecrets:
    """The SecretStore calls PresetsStore uses, in memory."""

    def __init__(self):
        self.values = {}
        self.writes = 0

    @staticmethod
    def profile_key(name, data=None):
        pid = profile_id_of(data or {})
        return "profile:{}".format(pid) if pid else name

    def get_profile_tokens(self, name, data=None, legacy=None):
        for key in (self.profile_key(name, data), name):
            if self.values.get(key):
                return list(self.values[key])
        return list(legacy or [])

    def set_profile_tokens(self, name, data, tokens):
        self.writes += 1
        self.set_tokens(self.profile_key(name, data), tokens)
        if self.profile_key(name, data) != name:
            self.values.pop(name, None)

    def set_tokens(self, key, tokens):
        if tokens:
            self.values[key] = list(tokens)
        else:
            self.values.pop(key, None)


class FakeRuntime:
    def __init__(self):
        self.active, self.service = {}, "STOPPED"
        self.started, self.stopped = [], []
        self.shut = False

    def start(self, profiles, tokens):
        self.started.append((copy.deepcopy(profiles), dict(tokens)))

    def stop(self, names):
        self.stopped.append(names)

    def apply_live(self, name, data, tokens):
        return False

    def snapshot(self):
        return {"service": self.service, "active": dict(self.active)}

    def shutdown(self):
        self.shut = True


class FakeManager:
    """RuntimeManager stand-in for PcRuntime."""

    def __init__(self):
        self.states, self.applied, self.removed, self.single = {}, [], [], []

    def start_instances_from_preset(self, name, data, credentials, block=False):
        ids = ["{}-{}".format(data["profile_id"], i) for i in range(1, len(credentials["tokens"]) + 1)]
        for iid in ids:
            self.states[iid] = "running"
        return ids

    def start_instance(self, preset_name, preset_data, credentials, instance_id=None, block=False):
        self.single.append((preset_name, preset_data, credentials, instance_id))
        self.states[instance_id] = "running"
        return instance_id

    def remove_instance(self, iid):
        if self.states.get(iid) in ("starting", "running", "stopping"):
            return False
        self.removed.append(iid)
        self.states.pop(iid, None)
        return True

    def stop_instance(self, iid, timeout=12.0):
        self.states[iid] = "stopped"
        return True

    def get_status(self, iid):
        return {"state": self.states[iid], "active_preset": {"persistent_stagger_seconds": 7}}

    def get_all_statuses(self):
        return {iid: {"state": s} for iid, s in self.states.items()}

    def apply_preset(self, iid, data):
        self.applied.append((iid, data))
        return {"status": "queued"}

    def shutdown_all(self, timeout=12.0):
        for iid in self.states:
            self.states[iid] = "stopped"


class PcHostCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pc-host-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.presets_path = os.path.join(self.dir, "presets.json")
        with open(self.presets_path, "w", encoding="utf-8") as handle:
            json.dump({"Main garden": {"profile_id": "pMAIN0000000001", "account_role": "main", "min_kakera": 250,
                                       "channel_id": ""}}, handle)
        self.secrets = FakeSecrets()
        self.secrets.values["profile:pMAIN0000000001"] = [TOKEN_A]
        self.store = PresetsStore(self.presets_path, self.secrets)
        self.runtime = FakeRuntime()
        self.opened, self.copied, self.classic = [], [], []
        self.exits = threading.Event()
        self.host = PcHost(self.store, self.runtime, self.dir, schema=SCHEMA,
                           logs_path=os.path.join(self.dir, "mudafork_pc.log"), updates=PcUpdates(self.dir),
                           clipboard=self.copied.append, open_url=lambda u: self.opened.append(u) or True,
                           launch_classic=lambda: self.classic.append(True))
        self.host.exit_callback = self.exits.set
        self.server = PcServer(self.host, root=ROOT).start()
        self.addCleanup(self.close_server)
        self.netloc = "127.0.0.1:{}".format(self.server.port)

    def close_server(self):
        if not self.server.stopping.is_set():
            self.server.close()

    def request(self, method, path, body=None, key=True, host=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        all_headers = {"Host": host or self.netloc}
        if key:
            all_headers["X-Muda-Key"] = self.server.key if key is True else key
        if body is not None:
            all_headers["Content-Type"] = "application/json"
        all_headers.update(headers or {})
        conn.request(method, path, body=body, headers=all_headers)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response, data

    def call(self, method, **params):
        response, data = self.request("POST", "/api/call", json.dumps({"v": 1, "id": 3, "method": method, "params": params}))
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
        reply = json.loads(data)
        self.assertEqual(reply["id"], 3)
        return reply

    def ok(self, method, **params):
        reply = self.call(method, **params)
        self.assertTrue(reply["ok"], reply)
        return reply["result"]

    # ---------------------------------------------------------------- guards

    def test_key_is_required_and_checked(self):
        body = json.dumps({"v": 1, "id": 1, "method": "hello", "params": {}})
        self.assertEqual(self.request("POST", "/api/call", body, key=False)[0].status, 401)
        self.assertEqual(self.request("POST", "/api/call", body, key="wrong-key")[0].status, 403)
        self.assertEqual(self.request("GET", "/api/events", key=False)[0].status, 401)
        self.assertEqual(self.request("GET", "/api/events", key="wrong-key")[0].status, 403)
        self.assertGreaterEqual(len(self.server.key), 32)

    def test_wrong_host_or_origin_is_refused(self):
        body = json.dumps({"v": 1, "id": 1, "method": "hello", "params": {}})
        for host in ("evil.example:{}".format(self.server.port), "127.0.0.1", "127.0.0.1:1"):
            self.assertEqual(self.request("POST", "/api/call", body, host=host)[0].status, 403, host)
            self.assertEqual(self.request("GET", "/ui/pc/index.html", host=host)[0].status, 403, host)
        self.assertEqual(self.request("POST", "/api/call", body, host="localhost:{}".format(self.server.port))[0].status, 200)
        response, _ = self.request("POST", "/api/call", body, headers={"Origin": "http://evil.example"})
        self.assertEqual(response.status, 403)

    def test_oversized_body_is_refused_without_reading_it(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        conn.putrequest("POST", "/api/call", skip_host=True)
        conn.putheader("Host", self.netloc)
        conn.putheader("X-Muda-Key", self.server.key)
        conn.putheader("Content-Length", str(pc_host.MAX_BODY_BYTES + 1))
        conn.endheaders()
        response = conn.getresponse()
        self.assertEqual(response.status, 413)
        conn.close()

    def test_only_json_and_post_on_the_api(self):
        response, data = self.request("GET", "/api/call")
        self.assertEqual(response.status, 405)
        self.assertTrue(response.getheader("Content-Type").startswith("application/json"))
        self.assertFalse(json.loads(data)["ok"])
        self.assertEqual(self.request("PUT", "/api/call", "{}")[0].status, 405)

    # ---------------------------------------------------------------- static files

    def test_static_files_are_served_with_types_and_no_store(self):
        response, data = self.request("GET", "/ui/pc/index.html", key=False)
        self.assertEqual(response.status, 200)
        self.assertTrue(response.getheader("Content-Type").startswith("text/html"))
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy"))
        self.assertIn(b"<title>MudaFork</title>", data)
        response, _ = self.request("GET", "/ui/shared/bridge.js", key=False)
        self.assertEqual((response.status, response.getheader("Content-Type").split(";")[0]), (200, "text/javascript"))

    def test_traversal_and_other_folders_are_refused(self):
        for path in ("/ui/pc/../../mudae_bot.py", "/ui/pc/%2e%2e/%2e%2e/mudae_bot.py", "/ui/pc/..%2f..%2fmudae_bot.py",
                     "/ui/pc/%2E%2E%2F%2E%2E%2Fmudae_bot.py", "/ui/pc/..%5c..%5cmudae_bot.py", "/ui/pc/%252e%252e/x.js",
                     "/ui/tools/test.cjs", "/ui/tools/serve.cjs", "/ui/../mudae_bot.py", "/mudae_bot.py", "/",
                     "/ui/pc//index.html", "/ui/pc/./index.html", "/ui/shared/bridge.fake.js",
                     "/ui/shared/fixture.schema.js", "/ui/pc/C:%5cWindows%5cwin.ini", "/ui/pc/index.html%00.js"):
            response, data = self.request("GET", path, key=False)
            self.assertEqual(response.status, 404, path)
            self.assertNotIn(b"import", data, path)

    # ---------------------------------------------------------------- the bridge through HTTP

    def test_calls_round_trip_through_the_bridge(self):
        hello = self.ok("hello", client="pc")
        self.assertEqual(hello["platform"], "pc")
        for name in ("app.exit", "logs.export", "presets.import", "secrets.import", "updates.state", "clipboard.write"):
            self.assertIn(name, hello["capabilities"])
        self.assertFalse(any(c.startswith("keepalive.") for c in hello["capabilities"]))
        self.assertIn("min_kakera", self.ok("schema.get")["fields"])
        created = self.ok("profile.create", name="Night shift")
        got = self.ok("profile.get", id=created["id"])
        saved = self.ok("profile.save", id=created["id"], revision=got["revision"], patch={"min_kakera": 321})
        self.assertIn("revision", saved)
        with open(self.presets_path, encoding="utf-8") as handle:
            on_disk = json.load(handle)
        self.assertEqual(on_disk["Night shift"]["min_kakera"], 321)
        self.assertEqual(self.call("no.such.method")["error"]["code"], "unknown_method")

    def test_tokens_live_in_the_secret_store_never_in_presets_or_replies(self):
        main = self.ok("profiles.list")[0]
        self.assertEqual(main["accounts"][0]["token"]["last4"], TOKEN_A[-4:])
        self.ok("secrets.set", profile_id=main["id"], token=TOKEN_B)
        self.assertEqual(self.secrets.values["profile:pMAIN0000000001"], [TOKEN_A, TOKEN_B])
        with open(self.presets_path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn(TOKEN_A, text)
        self.assertNotIn(TOKEN_B, text)
        self.assertNotIn('"tokens"', text)
        replies = json.dumps([self.ok("profiles.list"), self.ok("profile.get", id=main["id"]),
                              self.ok("profile.export", id=main["id"])])
        self.assertNotIn(TOKEN_A, replies)
        self.assertNotIn(TOKEN_B, replies)
        # An unchanged save does not rewrite the secret store; a deleted profile's tokens go.
        writes = self.secrets.writes
        self.ok("profile.save", id=main["id"], patch={"min_kakera": 5})
        self.assertEqual(self.secrets.writes, writes)
        other = self.ok("profile.create", name="Spare")
        self.ok("profile.delete", id=main["id"])
        self.assertNotIn("profile:pMAIN0000000001", self.secrets.values)
        self.assertIn(other["id"], [p["id"] for p in self.ok("profiles.list")])

    def test_token_bar_and_alt_list_use_the_desktop_secret_store(self):
        main = self.ok("profiles.list")[0]
        # The eye of the «Account token» bar reads the main from the desktop store; nothing else does.
        self.assertEqual(self.ok("secrets.reveal", profile_id=main["id"]), {"index": 1, "token": TOKEN_A})
        self.assertEqual(self.call("secrets.reveal", profile_id="pUNKNOWN")["error"]["code"], "not_found")
        # «Account Tokens (multi-account)» + Add: appended in order after the main.
        self.ok("secrets.add_alts", profile_id=main["id"], tokens=[TOKEN_B])
        self.assertEqual(self.secrets.values["profile:pMAIN0000000001"], [TOKEN_A, TOKEN_B])
        dup = self.call("secrets.add_alts", profile_id=main["id"], tokens=[TOKEN_A])
        self.assertIn("main token", dup["error"]["message"])
        self.assertNotIn(TOKEN_A, json.dumps(dup))
        with open(self.presets_path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn(TOKEN_A, text)
        self.assertNotIn(TOKEN_B, text)

    def test_legacy_plaintext_tokens_move_to_the_secret_store(self):
        with open(self.presets_path, "w", encoding="utf-8") as handle:
            json.dump({"Old": {"token": TOKEN_B, "min_kakera": 1}, "_note": "kept"}, handle)
        self.secrets.values.clear()
        listed = self.ok("profiles.list")
        self.assertEqual(listed[0]["accounts"][0]["token"]["last4"], TOKEN_B[-4:])
        with open(self.presets_path, encoding="utf-8") as handle:
            on_disk = json.load(handle)
        self.assertNotIn(TOKEN_B, json.dumps(on_disk))
        self.assertEqual(on_disk["_note"], "kept")
        self.assertEqual(list(self.secrets.values.values()), [[TOKEN_B]])

    def test_import_and_export_names_are_mapped(self):
        text = json.dumps({"Imported": {"min_kakera": 42, "channel_id": ""}})
        result = self.ok("presets.import", text=text)
        self.assertIsInstance(result, dict)
        self.assertIn("Imported", [p["name"] for p in self.ok("profiles.list")])
        pid = [p["id"] for p in self.ok("profiles.list") if p["name"] == "Imported"][0]
        self.ok("secrets.import", text=json.dumps({"profile:" + pid: TOKEN_B}))
        self.assertEqual(self.secrets.values["profile:" + pid], [TOKEN_B])
        # Without text and without a window there is no file dialog: a clear error, no crash.
        self.assertEqual(self.call("presets.import")["error"]["code"], "unsupported")
        self.host.pick_file = lambda: None
        self.assertEqual(self.ok("presets.import"), {"cancelled": True})
        with open(os.path.join(self.dir, "mudafork_pc.log"), "a", encoding="utf-8") as handle:
            handle.write("[2026-11-29 10:00:00] [Main garden] INFO | system | hello there\n")
        exported = self.ok("logs.export")
        self.assertEqual(exported["saved"], True)
        self.assertGreaterEqual(exported["count"], 1)
        path = os.path.join(self.dir, "logs", exported["name"])
        self.assertTrue(os.path.isfile(path))
        self.assertNotEqual(self.ok("logs.export")["name"], exported["name"], "never overwrites")

    def test_presets_save_as_txt_without_tokens(self):
        # no window: written beside the presets, never over an earlier file
        saved = self.ok("presets.export", id="pMAIN0000000001")
        self.assertTrue(saved["saved"])
        self.assertTrue(saved["name"].endswith(".txt"))
        path = os.path.join(self.dir, "exports", saved["name"])
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn(TOKEN_A, text)
        self.assertIn("Main garden", json.loads(text))
        self.assertNotEqual(self.ok("presets.export", id="pMAIN0000000001")["name"], saved["name"])
        # with a window: its save dialog; cancelling writes nothing
        chosen = os.path.join(self.dir, "chosen.txt")
        self.host.save_file = lambda suggested: chosen
        self.assertEqual(self.ok("presets.export")["count"], len(self.ok("profiles.list")))
        with open(chosen, encoding="utf-8") as handle:
            self.assertNotIn(TOKEN_A, handle.read())
        self.host.save_file = lambda suggested: None
        self.assertEqual(self.ok("presets.export"), {"saved": False, "count": 0})
        # and Import reads the .txt back
        self.host.pick_file = lambda: chosen
        self.assertIn("Main garden", self.ok("presets.import")["imported"])

    def test_native_methods(self):
        self.assertEqual(self.ok("clipboard.write", text="hi"), {"copied": True})
        self.assertEqual(self.copied, ["hi"])
        self.ok("app.open_url", url="https://example.invalid/page")
        self.assertEqual(self.opened, ["https://example.invalid/page"])
        for url in ("file:///etc/passwd", "javascript:alert(1)", "ftp://x", "https://"):
            self.assertEqual(self.call("app.open_url", url=url)["error"]["code"], "invalid", url)
        self.assertEqual(self.ok("app.theme", dark=False), {})
        reply = self.call("keepalive.state")
        self.assertEqual(reply["error"]["code"], "unsupported")
        self.assertIn("not on this platform", reply["error"]["message"])
        state = self.ok("updates.state")["app"]
        self.assertIn("installed", state)
        self.ok("updates.set", app_auto_check=False)
        self.assertFalse(self.ok("updates.state")["app"]["auto_check"])
        self.assertEqual(self.call("updates.install")["error"]["code"], "invalid")
        self.ok("app.classic")
        self.assertEqual(self.classic, [True])
        self.assertTrue(self.exits.wait(5))

    def test_runtime_calls_reach_the_host_runtime(self):
        main = self.ok("profiles.list")[0]
        self.assertEqual(self.ok("runtime.start", ids=[main["id"]])["accepted"], [main["id"]])
        profiles, tokens = self.runtime.started[0]
        self.assertEqual(json.loads(tokens["Main garden"]), [TOKEN_A])
        self.assertNotIn("tokens", profiles["Main garden"])
        self.ok("runtime.stop", all=True)
        self.assertEqual(self.runtime.stopped, [None])

    # ---------------------------------------------------------------- events and shutdown

    def test_events_stream_delivers_status_and_logs(self):
        sock = socket.create_connection(("127.0.0.1", self.server.port), timeout=10)
        sock.sendall("GET /api/events HTTP/1.1\r\nHost: {}\r\nX-Muda-Key: {}\r\n\r\n".format(
            self.netloc, self.server.key).encode())
        reader = sock.makefile("rb")
        self.assertIn(b"200", reader.readline())
        headers = {}
        while True:
            line = reader.readline().strip()
            if not line:
                break
            k, _, v = line.decode().partition(":")
            headers[k.lower()] = v.strip()
        self.assertTrue(headers["content-type"].startswith("application/x-ndjson"))
        first = json.loads(reader.readline())
        self.assertEqual(first["event"], "status")
        self.assertIn("profiles", first["data"])
        with open(os.path.join(self.dir, "mudafork_pc.log"), "a", encoding="utf-8") as handle:
            handle.write("[2026-11-29 10:00:00] [Main garden] INFO | system | streamed line\n")
        seen = []
        deadline = time.time() + 5
        while time.time() < deadline:
            event = json.loads(reader.readline() or b"{}")
            seen.append(event.get("event"))
            if event.get("event") == "log":
                self.assertIn("streamed line", json.dumps(event["data"]))
                break
        self.assertIn("log", seen)
        # A second page can listen at the same time.
        sock2 = socket.create_connection(("127.0.0.1", self.server.port), timeout=10)
        sock2.sendall("GET /api/events HTTP/1.1\r\nHost: {}\r\nX-Muda-Key: {}\r\n\r\n".format(
            self.netloc, self.server.key).encode())
        reader2 = sock2.makefile("rb")
        self.assertIn(b"200", reader2.readline())
        while reader2.readline().strip():
            pass
        self.assertEqual(json.loads(reader2.readline())["event"], "status")
        # Shutdown ends the streams and frees the port.
        started = time.time()
        self.server.close()
        self.assertLess(time.time() - started, 5)
        for stream in (reader, reader2):
            for line in stream.read().splitlines():  # returns at once: the stream ended
                self.assertIn(json.loads(line)["event"], ("status", "log", "profiles"))
        reader.close(), reader2.close(), sock.close(), sock2.close()
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", self.server.port), timeout=1).close()


class PcRuntimeTests(unittest.TestCase):
    def test_start_snapshot_apply_and_stop_through_the_manager(self):
        manager = FakeManager()
        runtime = PcRuntime(manager=manager)
        data = {"profile_id": "pMAIN0000000001", "min_kakera": 1}
        runtime.start({"Main garden": data}, {"Main garden": json.dumps([TOKEN_A, TOKEN_B])})
        self.assertEqual(runtime.snapshot(), {"service": "RUNNING", "active": {"Main garden": 2},
                                              "accounts": {"Main garden": [1, 2]}})
        self.assertTrue(runtime.apply_live("Main garden", data, [TOKEN_A, TOKEN_B]))
        self.assertEqual([d["_account_index"] for _, d in manager.applied], [1, 2])
        self.assertEqual(manager.applied[0][1]["persistent_stagger_seconds"], 7)
        self.assertNotIn("token", manager.applied[0][1])
        self.assertFalse(runtime.apply_live("Main garden", data, [TOKEN_A]), "a token change needs a start")
        runtime.stop(["Main garden"])
        runtime.shutdown()
        self.assertEqual(runtime.snapshot(), {"service": "STOPPED", "active": {}, "accounts": {}})
        runtime.start({"Main garden": data}, {"Main garden": json.dumps([TOKEN_A])})
        self.assertEqual(manager.removed, ["pMAIN0000000001-1", "pMAIN0000000001-2"])

    def test_log_lines_use_the_engine_shape_and_no_token(self):
        folder = tempfile.mkdtemp(prefix="pc-runtime-")
        self.addCleanup(shutil.rmtree, folder, True)
        runtime = PcRuntime(log_path=os.path.join(folder, "pc.log"), manager=FakeManager())

        class Event:
            event_type, instance_id, data = "log", "x-1", {"preset_name": "Main garden", "level": "INFO", "message": "ready"}
        runtime._on_event(Event())
        with open(os.path.join(folder, "pc.log"), encoding="utf-8") as handle:
            line = handle.read()
        self.assertIn("Main garden", line)
        self.assertIn("ready", line)


class EntryTests(unittest.TestCase):
    def test_static_root_and_schema(self):
        self.assertTrue(os.path.isfile(os.path.join(pc_host.resource_root(), "ui", "pc", "index.html")))
        schema = pc_host.load_schema(ROOT)
        self.assertIn("min_kakera", schema.get("fields", {}))

    def test_spec_packs_the_interface_and_uses_the_new_entry(self):
        with open(os.path.join(ROOT, "MudaFork.spec"), encoding="utf-8") as handle:
            spec = handle.read()
        self.assertIn("mudae_app.py", spec)
        self.assertIn("'shared', 'pc'", spec)
        self.assertIn("'ui_schema'", spec)
        with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as handle:
            self.assertRegex(handle.read(), r"(?m)^pywebview==\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
