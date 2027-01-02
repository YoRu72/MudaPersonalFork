"""Engine side of the ``muda-bridge/1`` contract (the 6.1 interface).

Pure logic: no Android, tkinter or discord imports. A host (the Android
WebView activity, later the PC window) passes JSON requests to
``UiBridge.call`` and drains events from ``UiBridge.poll``. The host gives
three small adapters:

* ``store``   - ``load() -> (profiles, tokens)`` and ``save(profiles, tokens)``.
  ``profiles`` is an ordered ``{name: data}`` map (alt tokens live in
  ``data["tokens"]``), ``tokens`` is ``{name: main token}``. On Android this
  is the encrypted vault, on PC the presets file plus the secret store.
* ``runtime`` - ``start(profiles, tokens)``, ``stop(names or None)``,
  ``apply_live(name, data, tokens) -> bool`` and ``snapshot() ->
  {"service": "RUNNING|STARTING|STOPPING|STOPPED", "active": {name: accounts}}``.
  Per-account Run/Stop on Home (optional; the page sees ``runtime.start_account``
  only when the runtime has it): ``stop_accounts(name, indexes)``, ``snapshot()``
  adds ``"accounts": {name: [running account indexes]}`` and a profile given to
  ``start`` may carry ``"_run_accounts": [indexes]`` (absent = every account):
  the runtime makes sure those accounts run and leaves the others as they are.
* ``handlers`` - optional ``{method: fn(params) -> result}`` for what only the
  host can answer (updates, keep running).

Rules the page relies on:

* ``profile.save`` MERGES: stored values + patch - unset. A key the page never
  sent keeps its stored value, so sections that were never opened are safe.
  A stale ``revision`` is refused with ``conflict``.
* Tokens are write-only. ``secrets.set`` / ``secrets.remove`` /
  ``secrets.add_alts`` change them; the page sees «set» and the last 4
  characters only. Token keys never appear in the schema or in values.
  The ONE exception is ``secrets.reveal``: the main token of one profile,
  asked for only when the user taps the eye of the «Account token» bar
  (as the classic screen showed it). It is never logged, emitted, exported
  or put in an error text; alts are never revealed.
* Every log record carries ``profile``, ``account`` (#n), ``level`` and
  ``feature`` (mudae_core.logs).
"""

import copy
import hashlib
import json
import os
import re
import threading
import time
import uuid
from collections import OrderedDict, deque

from . import account_names
from . import button_record
from . import logs as log_tools
from .config import SaveBlockedError, atomic_write_json
from .account_roles import invalid_farm_accounts
from .max_perks import OWN_LIST_RULE, own_lists_problem, stored_list
from .shop_upgrade import LINE_SECTION as SHOP_LINE, STATE_SECTION as SHOP_STATE, bot_chooses, invalid_perks, perk_facts, shop_facts

API_VERSION = 1
SECRET_KEYS = frozenset({"token", "tokens", "additional_tokens", "profile_id"})
# Kept in the stored profile but not settings the page edits.
INTERNAL_KEYS = frozenset({"account_role", "main_profile_id", "main_account_id", "give_kakera_extra"})
# Stored beside a setting by the page, and not a setting with a row of its own: the perks that were switched off when
# the bot took over (see shop_upgrade.chosen_perks).
COMPANION_FIELDS = {
    "shop_perks_off": {"type": "json", "default": [], "picker": "shop_perks"},
    "max_perks_own_lists": {"type": "json", "default": [], "picker": "own_lists"},
}
INHERITED_KAKERA_FIELDS = frozenset({"chaos_emojis", "sphere_perk_emojis", "mk_kakera_emojis", "op5_kakera_emojis"})
PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_.\-]{20,200}$")
DPAPI_PREFIX = "AQAAANCMnd8BFdER"
ANSI_RE = re.compile(r"\x1b\[[;\d]*m")
OLD_BRACKET_RE = re.compile(r"^\[([A-Z]+)\]\s+\[([^\]]*)\]\s*(.*)$")
MAX_LOG_RECORDS = 20000
LOG_READ_BYTES = 4 * 1024 * 1024
PENDING_SECONDS = 90.0

ACTION_FIELDS = OrderedDict((
    ("fast_setup_again", "fast_setup_round"),
    ("give_kakera_now", "give_kakera_now_round"),
    ("give_spheres_now", "give_spheres_now_round"),
    ("perk10_now", "perk10_now_round"),
    ("max_perks_now", "max_perks_now_round"),
    ("shop_now", "shop_now_round"),
))
NEEDS_ALTS = frozenset({"give_kakera_now", "give_spheres_now"})

SECTION_DESCRIPTIONS = OrderedDict((
    ("Connection", "Channel, commands and how the bot connects."),
    ("Main & alts", "The first token is the main; extra tokens are its alts. Set once here, the alts act on it."),
    ("Rolling", "When and how the bot rolls."),
    ("Claiming", "Which characters to claim and when."),
    ("Character Sniping", "Catching wished characters from other rolls."),
    ("Kakera Reactions", "Which kakera to react to."),
    ("Kakera Loot", "Collecting and giving kakera."),
    ("Wishlist and Farming", "Wishes, series and farming rules."),
    ("Spheres and Emoji", "Spheres, perks and the emoji the bot reads."),
    ("Timing and Humanization", "Delays and pacing that look human."),
    ("Advanced", "Everything else. Change with care."),
))


class ClearOffsetSaveError(Exception):
    """The log-clear position could not be saved."""


def _save_failure_message(error, path):
    if isinstance(error, SaveBlockedError):
        return str(error)
    return "{} could not be saved ({}).".format(os.path.basename(path), error.__class__.__name__)


class BridgeError(Exception):
    def __init__(self, code, message, fields=None, extra=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = fields or None
        self.extra = extra or None


# ------------------------------------------------------------------ helpers

def section_id(title):
    text = str(title).lower().replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def build_schema(raw):
    """The page schema from the generator's ``{"fields": …}`` (android/generate_schema.py).

    Token keys are dropped; choices keep the generator's order in ``choice_order``;
    ``visible_when``, ``min``/``max``/``integer``, ``picker``, ``widget`` and
    ``side_only`` pass through unchanged.
    """
    fields = OrderedDict()
    for key, entry in ((raw or {}).get("fields") or {}).items():
        if key in SECRET_KEYS or not isinstance(entry, dict):
            continue
        field = copy.deepcopy(entry)
        if isinstance(field.get("choices"), dict) and "choice_order" not in field:
            field["choice_order"] = list(field["choices"].keys())
        if field.get("type") == "number" and not field.get("widget") and "min" not in field:
            field["min"] = 0
        fields[key] = field
    order = list(SECTION_DESCRIPTIONS)
    titles = []
    for field in fields.values():
        title = field.get("section") or "Advanced"
        if title not in titles:
            titles.append(title)
    titles.sort(key=lambda t: order.index(t) if t in order else len(order))
    sections = [{"id": section_id(t), "title": t, "description": SECTION_DESCRIPTIONS.get(t, ""), "order": i}
                for i, t in enumerate(titles)]
    digest = hashlib.sha1(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    return {"revision": digest, "sections": sections, "fields": fields}


def decode_token_values(raw):
    """A scalar, a JSON-array text or a list -> unique non-empty strings (same as the Kotlin vault code)."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        items = raw
    else:
        text = str(raw).strip()
        if text.startswith("["):
            try:
                items = json.loads(text)
            except ValueError:
                items = []
            if not isinstance(items, list):
                items = []
        else:
            items = [text]
    out = []
    for item in items:
        if not isinstance(item, str):
            continue
        clean = item.strip()
        if clean and clean not in out:
            out.append(clean)
    return out


def _decode_additional(raw):
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)) or (isinstance(raw, str) and raw.strip().startswith("[")):
        return decode_token_values(raw)
    if not isinstance(raw, str):
        return []
    out = []
    for part in re.split(r"[,\s]+", raw):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out


def all_tokens(name, data, tokens):
    """Main first, then the alts, without duplicates."""
    out = []
    for value in (decode_token_values(tokens.get(name)) + decode_token_values((data or {}).get("token"))
                  + decode_token_values((data or {}).get("tokens")) + _decode_additional((data or {}).get("additional_tokens"))):
        if value not in out:
            out.append(value)
    return out


def set_canonical_tokens(name, data, tokens, values):
    """Main token in ``tokens[name]``, alts in ``data["tokens"]`` (the vault layout)."""
    clean = []
    for value in values:
        value = str(value or "").strip()
        if value and value not in clean:
            clean.append(value)
    data.pop("token", None)
    data.pop("additional_tokens", None)
    if clean:
        tokens[name] = clean[0]
        data["tokens"] = clean[1:]
    else:
        tokens.pop(name, None)
        data["tokens"] = []


def token_info(value):
    value = str(value or "")
    return {"set": bool(value), "last4": value[-4:] if len(value) >= 8 else ""}


def new_profile_id(existing=()):
    while True:
        candidate = "p" + uuid.uuid4().hex[:15]
        if candidate not in existing:
            return candidate


def profile_name_error(name, names, ignore=None):
    """Same rules as the app and the desktop editor: trimmed, 1-40 characters, unique ignoring case."""
    if not name:
        return "Profile name cannot be empty."
    if len(name) > 40:
        return "Profile name must be at most 40 characters."
    if any(ord(ch) < 32 for ch in name):
        return "Profile name cannot contain control characters."
    for existing in names:
        if existing.casefold() == name.casefold() and (ignore is None or existing.casefold() != ignore.casefold()):
            return "A profile named '{}' already exists.".format(existing)
    return None


def public_values(data):
    return {k: copy.deepcopy(v) for k, v in (data or {}).items()
            if k not in SECRET_KEYS and k not in (account_names.PROFILE_KEY, button_record.SETTING)}


def values_revision(name, data):
    blob = json.dumps([name, public_values(data)], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:12]


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_value(field, value):
    """None when ``value`` fits ``field``, else a short message."""
    kind = field.get("type")
    if kind == "boolean":
        return None if isinstance(value, bool) else "must be on or off"
    if field.get("picker") == "own_list":  # one of the choices, or a command the player added
        return None if value in field["choices"] or stored_list(value) else OWN_LIST_RULE
    if field.get("choices"):
        return None if value in field["choices"] else "is not one of the choices"
    if kind == "number":
        if not _is_number(value):
            return "must be a number"
        if field.get("integer") and int(value) != value:
            return "must be a whole number"
        if "min" in field and value < field["min"]:
            return "must be at least {}".format(field["min"])
        if "max" in field and value > field["max"]:
            return "must be at most {}".format(field["max"])
        return None
    if field.get("picker") == "accounts":
        # Account indexes of the profile (1 = main, 2 = alt 1, …); empty means the main.
        return None if isinstance(value, list) and not invalid_farm_accounts(value) else "must be a list of accounts"
    if field.get("picker") == "shop_perks":
        # The numbers of the perks, the first to buy first; empty: the automatic order (none, when the player chooses).
        return None if isinstance(value, list) and not invalid_perks(value) else "must be a list of shop perks"
    if field.get("picker") == "own_lists":
        return own_lists_problem(value)
    if kind == "json":
        return None if isinstance(value, (list, dict)) else "must be a list or an object"
    if kind == "text" or field.get("picker"):
        return None if isinstance(value, str) else "must be text"
    return None


def split_bot_reply(message):
    """«… Bot said: «x»» -> («…», «Bot said: «x»») for the page's detail line."""
    text = str(message or "")
    index = text.find(" Bot said: ")
    if index <= 0:
        return text, None
    return text[:index].rstrip(), text[index + 1:]


# ------------------------------------------------------------------ log tail

class LogTail:
    """Reads the host's log file incrementally and keeps the newest records.

    Records: ``{seq, ts, profile, account, level, feature, kind, msg, detail?}``.
    """

    def __init__(self, path, state_path=None):
        self.path = path
        self.state_path = state_path
        self.records = deque(maxlen=MAX_LOG_RECORDS)
        self.seq = 0
        self.offset = None
        self.partial = ""
        self.clear_offset = self._load_clear_offset()
        self.lock = threading.Lock()

    def _load_clear_offset(self):
        if not self.state_path:
            return 0
        try:
            with open(self.state_path, "r", encoding="utf-8") as handle:
                return int(json.load(handle).get("logs_clear_offset", 0))
        except (OSError, ValueError, TypeError, AttributeError):
            return 0

    def _save_clear_offset(self):
        if not self.state_path:
            return
        try:
            data = {}
            if os.path.isfile(self.state_path):
                with open(self.state_path, "r", encoding="utf-8") as handle:
                    loaded = json.load(handle)
                if isinstance(loaded, dict):
                    data = loaded
            data["logs_clear_offset"] = int(self.clear_offset)
            atomic_write_json(self.state_path, data, indent=2, keep_backup=False)
        except (OSError, ValueError) as error:
            raise ClearOffsetSaveError(_save_failure_message(error, self.state_path)) from error

    def _size(self):
        try:
            return os.path.getsize(self.path) if self.path else 0
        except OSError:
            return 0

    def read_new(self):
        """New records since the last read (empty list when nothing changed)."""
        with self.lock:
            if not self.path:
                return []
            size = self._size()
            if self.clear_offset > size:
                self.clear_offset = 0
                try:
                    self._save_clear_offset()
                except ClearOffsetSaveError:
                    pass  # a poll must not fail; the offset is already reset in memory
            if self.offset is None or size < self.offset:
                self.records.clear()
                self.partial = ""
                self.offset = max(self.clear_offset, size - LOG_READ_BYTES)
                skip_first = self.offset > self.clear_offset
            else:
                skip_first = False
            if size <= self.offset:
                return []
            try:
                with open(self.path, "rb") as handle:
                    handle.seek(self.offset)
                    data = handle.read(size - self.offset)
            except OSError:
                return []
            self.offset += len(data)
            text = self.partial + data.decode("utf-8", errors="replace")
            lines = text.split("\n")
            self.partial = lines.pop()
            if skip_first and lines:
                lines.pop(0)
            fresh = []
            for line in lines:
                record = self._record(line)
                if record is not None:
                    self.records.append(record)
                    fresh.append(record)
            return fresh

    def clear(self):
        with self.lock:
            self.clear_offset = self._size()
            self.offset = self.clear_offset
            self.partial = ""
            self.records.clear()
            self._save_clear_offset()

    def _record(self, raw):
        line = ANSI_RE.sub("", raw).replace("\r", "").strip()
        if not line:
            return None
        entry = log_tools.parse_line(line)
        if entry is not None:
            stamp, who, level, feature, message, kind = (entry.stamp, entry.profile, entry.level,
                                                        entry.feature, entry.message, entry.kind)
        else:
            match = OLD_BRACKET_RE.match(line)
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            if match:
                old_level, who, message = match.groups()
            else:
                old_level, who, message = "INFO", "MudaFork", line
            level = log_tools.level_of(old_level)
            feature = log_tools.classify_feature(message, old_level, who)
            kind = log_tools.classify_kind(message, old_level)
            message = log_tools.single_line(log_tools.redact_text(message))
        profile, account = log_tools.split_account(who)
        msg, detail = (message, None) if feature.split(".")[0] == "buttons" else split_bot_reply(message)
        self.seq += 1
        record = {"seq": self.seq, "ts": stamp, "profile": profile, "account": account,
                  "level": level, "feature": feature, "kind": kind, "msg": msg}
        if detail:
            record["detail"] = detail
        return record


def record_matches(record, filters):
    if filters.get("profile") and record["profile"] != filters["profile"]:
        return False
    if filters.get("account"):
        try:
            if record["account"] != int(filters["account"]):
                return False
        except (TypeError, ValueError):
            return False
    feature = filters.get("feature")
    if feature and not (record["feature"] == feature or record["feature"].startswith(feature + ".")):
        return False
    if filters.get("level") and record["level"] != filters["level"]:
        return False
    needle = str(filters.get("search") or "").strip().casefold()
    if needle and needle not in record["msg"].casefold() and needle not in str(record.get("detail") or "").casefold():
        return False
    return True


def record_txt_line(record):
    """One TXT line (same five columns as the engine's own files)."""
    who = record["profile"] if record["account"] <= 1 else "{} #{}".format(record["profile"], record["account"])
    message = record["msg"] + (" — " + record["detail"] if record.get("detail") else "")
    return log_tools.format_entry(record["ts"], who, record["level"], record["feature"], message)


# ------------------------------------------------------------------ the bridge

class UiBridge:
    def __init__(self, store, runtime=None, schema=None, platform="android", app_version="",
                 engine_version="", logs_path=None, state_dir=None, handlers=None,
                 extra_capabilities=(), clock=time.time):
        self.store = store
        self.runtime = runtime
        self.schema = build_schema(schema or {})
        self.platform = platform
        self.app_version = str(app_version or "")
        self.engine_version = str(engine_version or "")
        self.state_dir = state_dir
        self.handlers = dict(handlers or {})
        self.extra_capabilities = list(extra_capabilities or ())
        self.clock = clock
        self.lock = threading.RLock()
        self.events = deque(maxlen=400)
        self.pending = {}          # profile id -> (state, since)
        self.account_pending = {}  # (profile id, account index) -> (state, since)
        self._shop_seen = (None, {})  # (file stamp, account key -> its shop line)
        self.last_status = None
        self._reset_minute_checked = None  # clock() of the last look for detected reset minutes to store
        self._reset_minute_done = set()
        self._names_checked = None  # clock() of the last look for detected Discord usernames
        state_path = os.path.join(state_dir, "ui_bridge_state.json") if state_dir else None
        self.log_tail = LogTail(logs_path, state_path)
        self.methods = {
            "hello": self._hello,
            "schema.get": lambda p: copy.deepcopy(self.schema),
            "profiles.list": self._profiles_list_call,
            "profile.get": self._profile_get,
            "profile.save": self._profile_save,
            "profile.create": self._profile_create,
            "profile.duplicate": self._profile_duplicate,
            "profile.rename": self._profile_rename,
            "profile.delete": self._profile_delete,
            "profile.action": self._profile_action,
            "profile.export": self._profile_export,
            "presets.export_text": self._presets_export_text,
            "presets.import_text": self._presets_import_text,
            "secrets.set": self._secrets_set,
            "secrets.remove": self._secrets_remove,
            "secrets.add_alts": self._secrets_add_alts,
            "secrets.reveal": self._secrets_reveal,
            "secrets.import_text": self._secrets_import_text,
            "runtime.status": lambda p: self._status(),
            "runtime.start": self._runtime_start,
            "runtime.stop": self._runtime_stop,
            "logs.query": self._logs_query,
            "logs.export_text": self._logs_export_text,
            "logs.clear": self._logs_clear,
            "logs.record": self._logs_record,
        }
        if self._per_account():
            self.methods["runtime.start_account"] = self._runtime_start_account
            self.methods["runtime.stop_account"] = self._runtime_stop_account

    # -------------------------------------------------------------- transport

    def call(self, text):
        """JSON request text -> JSON reply text. Never raises."""
        request_id = None
        try:
            request = json.loads(str(text))
            if not isinstance(request, dict):
                raise BridgeError("invalid", "A request is a JSON object.")
            request_id = request.get("id")
            result = self.handle(str(request.get("method") or ""), request.get("params") or {})
            reply = {"v": API_VERSION, "id": request_id, "ok": True, "result": result}
        except BridgeError as error:
            reply = {"v": API_VERSION, "id": request_id, "ok": False, "error": self._error(error)}
        except ValueError as error:
            reply = {"v": API_VERSION, "id": request_id, "ok": False,
                     "error": {"code": "invalid", "message": "Bad request: {}".format(error)}}
        except Exception as error:  # the page always gets an answer
            reply = {"v": API_VERSION, "id": request_id, "ok": False,
                     "error": {"code": "internal", "message": log_tools.redact_text(str(error) or error.__class__.__name__)}}
        return json.dumps(reply, ensure_ascii=False)

    @staticmethod
    def _error(error):
        out = {"code": error.code, "message": error.message}
        if error.fields:
            out["fields"] = error.fields
        if error.extra:
            out.update(error.extra)
        return out

    def handle(self, method, params):
        if not isinstance(params, dict):
            raise BridgeError("invalid", "params must be an object")
        fn = self.methods.get(method)
        if fn is None and method in self.handlers:
            return self.handlers[method](params)
        if fn is None:
            raise BridgeError("unknown_method", method)
        with self.lock:
            return fn(params)

    def capabilities(self):
        return sorted(set(self.methods) | set(self.handlers) | set(self.extra_capabilities))

    def emit(self, event, data):
        self.events.append({"v": API_VERSION, "event": event, "data": data})

    RESET_MINUTE_CHECK_SECONDS = 10.0

    def _store_detected_reset_minutes(self, force=False):
        """Store a roll-reset minute a running account detected (mudae_core.reset_minute).

        The runtime of a push-only host cannot write the profile store, so it
        leaves the request in its state file and the bridge stores it here,
        through the same load/merge/save as ``profile.save``: only
        ``server_reset_minute``, and only while it still holds the value the
        runtime saw (an edit made meanwhile wins). Returns True when saved.
        """
        if not self.state_dir:
            return False
        now = self.clock()
        if not force and self._reset_minute_checked is not None and now - self._reset_minute_checked < self.RESET_MINUTE_CHECK_SECONDS:
            return False
        self._reset_minute_checked = now
        from . import reset_minute
        wanted = [item for item in reset_minute.pending_saves(os.path.join(self.state_dir, "mudafork_account_state.json"))
                  if item not in self._reset_minute_done]
        if not wanted:
            return False
        with self.lock:
            profiles, tokens = self._load()
            changed = False
            for item in wanted:
                self._reset_minute_done.add(item)
                pid, minute, expected = item
                try:
                    name, data = self._find(profiles, pid)
                except BridgeError:
                    continue
                current = reset_minute.normalize_minute(data.get("server_reset_minute"))
                if current == minute or current != expected:
                    continue
                data["server_reset_minute"] = minute
                profiles[name] = data
                changed = True
            if changed:
                self._save(profiles, tokens)
            return changed

    def _store_detected_names(self, force=False):
        """Store the Discord usernames running accounts detected (mudae_core.account_names)."""
        if not self.state_dir:
            return False
        now = self.clock()
        if not force and self._names_checked is not None and now - self._names_checked < self.RESET_MINUTE_CHECK_SECONDS:
            return False
        self._names_checked = now
        found = account_names.detected_names(os.path.join(self.state_dir, "mudafork_account_state.json"))
        if not found:
            return False
        with self.lock:
            profiles, tokens = self._load()
            changed = False
            for name, data in profiles.items():
                if data.get("profile_id") in found and account_names.merge_into(
                        data, found[data.get("profile_id")], all_tokens(name, data, tokens)):
                    changed = True
            if changed:
                self._save(profiles, tokens)
            return changed

    def _profiles_list_call(self, params):
        try:
            self._store_detected_names(force=True)
        except Exception:
            pass
        return self._profiles_list(self._load())

    def poll(self):
        """Events since the last poll: new log lines, a changed status, queued events."""
        try:
            stored_minute = self._store_detected_reset_minutes()
            if self._store_detected_names() or stored_minute:
                self._emit_profiles(self._load())
        except Exception:
            pass
        out = []
        while self.events:
            out.append(self.events.popleft())
        try:
            fresh = self.log_tail.read_new()
        except Exception:
            fresh = []
        if fresh:
            out.append({"v": API_VERSION, "event": "log", "data": {"lines": fresh[-2000:]}})
        try:
            with self.lock:
                status = self._status()
        except Exception:
            status = None
        if status is not None:
            signature = json.dumps(status, sort_keys=True)
            if signature != self.last_status:
                self.last_status = signature
                out.append({"v": API_VERSION, "event": "status", "data": status})
        return out

    def poll_json(self):
        return json.dumps(self.poll(), ensure_ascii=False)

    # -------------------------------------------------------------- storage

    def _load(self):
        try:
            profiles, tokens = self.store.load()
        except Exception as error:
            raise BridgeError("storage", "Secure storage could not be read; nothing was changed. ({})".format(
                error.__class__.__name__))
        profiles = OrderedDict((str(k), dict(v) if isinstance(v, dict) else {}) for k, v in (profiles or {}).items())
        tokens = {str(k): v for k, v in (tokens or {}).items() if isinstance(v, str)}
        changed = False
        if not profiles:
            # First run: one empty profile, as the classic screen makes.
            profiles["MAIN"] = self._new_profile_data(set())
            changed = True
        seen = set()
        for data in profiles.values():
            pid = str(data.get("profile_id") or "").strip()
            if not PROFILE_ID_RE.match(pid) or pid in seen:
                pid = new_profile_id(seen)
                data["profile_id"] = pid
                changed = True
            seen.add(pid)
            if "account_role" not in data:
                data["account_role"] = "side" if str(data.get("main_account_id") or "").strip() else "main"
                changed = True
        if changed:
            # Ids must stay the same between requests, so a repaired store is saved at once.
            self._save(profiles, tokens)
        return profiles, tokens

    def _save(self, profiles, tokens):
        try:
            self.store.save(profiles, tokens)
        except SaveBlockedError as error:
            raise BridgeError("save_blocked", str(error))
        except Exception as error:
            raise BridgeError("storage", "Saving failed: {}".format(error.__class__.__name__))

    def _new_profile_data(self, existing_ids):
        data = OrderedDict()
        for key, field in self.schema["fields"].items():
            if key in INHERITED_KAKERA_FIELDS:
                continue
            data[key] = copy.deepcopy(field.get("default", ""))
        data["channel_id"] = ""
        data["roll_command"] = "wa"
        data["rolling"] = True
        data["profile_id"] = new_profile_id(existing_ids)
        data["account_role"] = "main"
        data["tokens"] = []
        return data

    @staticmethod
    def _find(profiles, pid):
        for name, data in profiles.items():
            if data.get("profile_id") == pid:
                return name, data
        raise BridgeError("not_found", "No such profile.")

    # -------------------------------------------------------------- profiles

    def _hello(self, params):
        return {"api": API_VERSION, "platform": self.platform, "app_version": self.app_version,
                "engine_version": self.engine_version, "capabilities": self.capabilities()}

    def _role(self, name, data, tokens):
        if data.get("account_role") == "side" and str(data.get("main_profile_id") or "").strip():
            return "side"
        return "main_with_alts" if len(all_tokens(name, data, tokens)) > 1 else "main"

    def _public_profile(self, name, data, tokens):
        values = all_tokens(name, data, tokens)
        accounts = []
        for index, value in enumerate(values or [""], 1):
            info = token_info(value)
            discord_name = account_names.name_for(data, value) if value else ""
            label = discord_name or (("…" + info["last4"]) if info["last4"] else ("token set" if info["set"] else "not signed in"))
            account = {"index": index, "label": label, "token": info}
            if discord_name:
                account["name"] = discord_name  # the Discord username, detected at login; never the token
            accounts.append(account)
        return {"id": data["profile_id"], "name": name, "role": self._role(name, data, tokens), "accounts": accounts}

    def _profiles_list(self, loaded):
        profiles, tokens = loaded
        return [self._public_profile(name, data, tokens) for name, data in profiles.items()]

    def _emit_profiles(self, loaded):
        self.emit("profiles", self._profiles_list(loaded))

    def _shop_lines(self):
        """What each account's shop saves for, as the running account keeps it: ``{account key: {text, have, cost}}``."""
        path = os.path.join(self.state_dir or "", "mudafork_account_state.json")
        try:
            info = os.stat(path)
            stamp = (info.st_mtime_ns, info.st_size)
            if self._shop_seen[0] != stamp:
                with open(path, "r", encoding="utf-8") as handle:
                    accounts = json.load(handle).get("accounts") or {}
                self._shop_seen = (stamp, {
                    key: record[SHOP_LINE] for key, record in accounts.items()
                    if isinstance(record, dict) and isinstance(record.get(SHOP_LINE), dict) and record[SHOP_LINE].get("text")})
        except (OSError, ValueError, AttributeError):
            return {}
        return self._shop_seen[1]

    def _notes(self, data):
        """Read-only facts the page shows next to a setting (map R4: Fast setup «sent once»)."""
        notes = {}
        if not self.state_dir:
            return notes
        try:
            from . import reset_minute
            text = reset_minute.note_text(reset_minute.read_record(
                os.path.join(self.state_dir, "mudafork_account_state.json"), data.get("profile_id")))
            if text:
                notes["server_reset_minute"] = text
        except Exception:
            pass
        try:
            with open(os.path.join(self.state_dir, "mudafork_account_state.json"), "r", encoding="utf-8") as handle:
                state = json.load(handle)
            records = (state or {}).get("accounts") or {}
            main = records.get("{}#1".format(data.get("profile_id"))) or {}
            perks = perk_facts(main.get(SHOP_STATE))
            if perks:
                notes["shop_perks"] = perks
            notes["shop"] = shop_facts(main.get(SHOP_STATE))
            alts = {}
            for key, record in records.items():
                profile_id, _, index = key.rpartition("#")
                levels = perk_facts(record.get(SHOP_STATE)) if (
                    profile_id == data.get("profile_id") and index != "1" and isinstance(record, dict)) else None
                if levels:
                    alts[index] = {"shop_perks": levels, "shop": shop_facts(record.get(SHOP_STATE))}
            if alts:
                notes["alt_shops"] = alts
            record = main.get("fast_setup")
            if (isinstance(record, dict) and int(record.get("round", 0) or 0) >= int(data.get("fast_setup_round", 0) or 0)
                    and record.get("state") not in ("sending", "partial")):
                when = str(record.get("at") or "")[:16].replace("T", " ") or "date unknown"
                notes["fast_setup"] = "Sent once ({})".format(when)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        return notes

    def _profile_get(self, params):
        try:
            self._store_detected_reset_minutes(force=True)
        except Exception:
            pass
        profiles, tokens = self._load()
        name, data = self._find(profiles, params.get("id"))
        values = public_values(data)
        # The page shows every schema field with its stored value (the separate-profile fields too);
        # only the replaced 6.0.x switch, which the schema no longer has, stays out.
        values.pop("give_kakera_extra", None)
        if "give_kakera_amount_mode" not in data and "give_kakera_extra" in data:
            values["give_kakera_amount_mode"] = "everything" if data.get("give_kakera_extra", True) else "amount"
        values["shop_auto_pick"] = bot_chooses(data)
        return {"id": data["profile_id"], "name": name, "revision": values_revision(name, data),
                "values": values, "notes": self._notes(data), "uses_alts": self._uses_alts(name, data, tokens)}

    def _uses_alts(self, name, data, tokens):
        return len(all_tokens(name, data, tokens)) > 1 or self._role(name, data, tokens) == "side"

    def _profile_save(self, params):
        patch = params.get("patch") or {}
        unset = params.get("unset") or []
        if not isinstance(patch, dict) or not isinstance(unset, list):
            raise BridgeError("invalid", "patch must be an object and unset a list")
        profiles, tokens = self._load()
        name, data = self._find(profiles, params.get("id"))
        current = values_revision(name, data)
        if params.get("revision") not in (None, current):
            raise BridgeError("conflict", "The profile changed elsewhere; reload it.",
                              extra={"revision": current, "values": public_values(data)})
        fields = {**self.schema["fields"], **COMPANION_FIELDS}
        errors = {}
        for key, value in patch.items():
            if key in SECRET_KEYS:
                errors[key] = "tokens are set with secrets.set"
            elif key not in fields:
                errors[key] = "unknown setting"
            else:
                problem = validate_value(fields[key], value)
                if problem:
                    errors[key] = problem
        for key in unset:
            if key in SECRET_KEYS or key not in fields:
                errors[str(key)] = "cannot be reset"
        if errors:
            raise BridgeError("invalid", "Some values are not valid.", fields=errors)
        if "shop_perks" in patch:
            data.setdefault("shop_auto_pick", bot_chooses(data))  # a new order must not change who chooses
        for key, value in patch.items():
            data[key] = copy.deepcopy(value)
        for key in unset:
            data.pop(key, None)
        if "give_kakera_amount_mode" in patch:
            data.pop("give_kakera_extra", None)
        profiles[name] = data
        self._save(profiles, tokens)
        applied = "stored"
        if self._is_active(name):
            applied = "live" if self._apply_live(name, data, tokens) else "stored"
        return {"revision": values_revision(name, data), "applied": applied, "restart_required": [], "errors": []}

    def _clean_for_runtime(self, data):
        clean = copy.deepcopy(data)
        for key in ("token", "tokens", "additional_tokens", account_names.PROFILE_KEY):
            clean.pop(key, None)
        return clean

    def _apply_live(self, name, data, tokens):
        if self.runtime is None:
            return False
        try:
            return bool(self.runtime.apply_live(name, self._clean_for_runtime(data), all_tokens(name, data, tokens)))
        except Exception:
            return False

    def _clean_name(self, params):
        return str(params.get("name") or "").strip()

    def _profile_create(self, params):
        profiles, tokens = self._load()
        name = self._clean_name(params)
        problem = profile_name_error(name, list(profiles))
        if problem:
            raise BridgeError("invalid", problem, fields={"name": problem})
        recording = any(button_record.wanted(data) for data in profiles.values())
        profiles[name] = self._new_profile_data({d["profile_id"] for d in profiles.values()})
        if recording:
            button_record.set_wanted(profiles[name], True)
        self._save(profiles, tokens)
        self._emit_profiles((profiles, tokens))
        return self._public_profile(name, profiles[name], tokens)

    def _profile_duplicate(self, params):
        profiles, tokens = self._load()
        source_name, source = self._find(profiles, params.get("id"))
        name = self._clean_name(params)
        problem = profile_name_error(name, list(profiles))
        if problem:
            raise BridgeError("invalid", problem, fields={"name": problem})
        clone = copy.deepcopy(source)
        # A copy is a new profile: it never shares the stable id of its source.
        clone["profile_id"] = new_profile_id({d["profile_id"] for d in profiles.values()})
        profiles[name] = clone
        if source_name in tokens:
            tokens[name] = tokens[source_name]
        self._save(profiles, tokens)
        self._emit_profiles((profiles, tokens))
        return self._public_profile(name, clone, tokens)

    def _profile_rename(self, params):
        profiles, tokens = self._load()
        old, data = self._find(profiles, params.get("id"))
        name = self._clean_name(params)
        if name == old:
            return self._public_profile(old, data, tokens)
        problem = profile_name_error(name, list(profiles), ignore=old)
        if problem:
            raise BridgeError("invalid", problem, fields={"name": problem})
        renamed = OrderedDict((name if k == old else k, v) for k, v in profiles.items())
        renamed_tokens = {(name if k == old else k): v for k, v in tokens.items()}
        self._save(renamed, renamed_tokens)
        if self.state_dir:
            folder = log_tools.logs_dir_for(self.state_dir)
            count = max(1, len(all_tokens(name, data, renamed_tokens)))
            log_tools.rename_profile_logs(folder, old, name)
            for index in range(2, count + 1):
                log_tools.rename_profile_logs(folder, "{} #{}".format(old, index), "{} #{}".format(name, index))
        self._emit_profiles((renamed, renamed_tokens))
        result = self._public_profile(name, data, renamed_tokens)
        result["restart_needed"] = self._is_active(old)
        return result

    def _profile_delete(self, params):
        profiles, tokens = self._load()
        name, _data = self._find(profiles, params.get("id"))
        if len(profiles) <= 1:
            raise BridgeError("invalid", "The last profile cannot be deleted.")
        if self._is_active(name):
            raise BridgeError("busy", "Stop '{}' before deleting it.".format(name))
        profiles.pop(name)
        tokens.pop(name, None)
        self._save(profiles, tokens)
        self._emit_profiles((profiles, tokens))
        return {}

    def _profile_action(self, params):
        action = str(params.get("action") or "")
        field_key = ACTION_FIELDS.get(action)
        if field_key is None:
            raise BridgeError("invalid", "Unknown action.")
        profiles, tokens = self._load()
        name, data = self._find(profiles, params.get("id"))
        if action in NEEDS_ALTS and not self._uses_alts(name, data, tokens):
            raise BridgeError("no_alts", log_tools.single_line("Add alt tokens to this profile to use this."))
        # Sent for what spends at once: it must run with the settings the person sees.
        if params.get("revision") not in (None, values_revision(name, data)):
            raise BridgeError("conflict", "The profile changed elsewhere; reload it.")
        try:
            data[field_key] = int(data.get(field_key) or 0) + 1
        except (TypeError, ValueError):
            data[field_key] = 1
        if action == "fast_setup_again":
            data["fast_setup"] = True
        profiles[name] = data
        self._save(profiles, tokens)
        live = self._is_active(name) and self._apply_live(name, data, tokens)
        return {"queued": True, "action": action, "applied": "live" if live else "stored",
                "revision": values_revision(name, data)}

    def _profile_export(self, params):
        profiles, _tokens = self._load()
        name, data = self._find(profiles, params.get("id"))
        clean = self._clean_for_runtime(data)
        return {"name": name, "json": json.dumps({name: clean}, ensure_ascii=False, indent=2)}

    def _presets_export_text(self, params):
        """One profile (``id``) or every profile as presets text for a .txt file; never a token.

        The text is the same named map presets.import_text reads back.
        """
        profiles, _tokens = self._load()
        if params.get("id"):
            name, data = self._find(profiles, params.get("id"))
            chosen = OrderedDict([(name, self._clean_for_runtime(data))])
            stem = re.sub(r"[^A-Za-z0-9 _.-]+", "", name).strip(" .") or "profile"
            file_name = "mudafork-preset-{}.txt".format(stem)
        else:
            chosen = OrderedDict((n, self._clean_for_runtime(d)) for n, d in profiles.items())
            file_name = "mudafork-presets.txt"
        for data in chosen.values():
            data.pop("profile_id", None)
        text = json.dumps(chosen, ensure_ascii=False, indent=2) + "\n"
        return {"text": text, "count": len(chosen), "name": file_name}

    def _presets_import_text(self, params):
        """A presets file (named map, ``{"presets": {…}}`` or one flat preset) -> profiles; tokens go to the vault."""
        try:
            root = json.loads(str(params.get("text") or ""), object_pairs_hook=OrderedDict)
        except ValueError as error:
            raise BridgeError("invalid", "The file is not valid JSON ({}).".format(error))
        if not isinstance(root, dict):
            raise BridgeError("invalid", "The file must hold a JSON object.")
        profiles, tokens = self._load()
        if isinstance(root.get("presets"), dict):
            staged = root["presets"]
        elif any(key in root and not isinstance(root[key], dict) for key in self.schema["fields"]):
            counter = len(profiles) + 1
            while "profile-{}".format(counter) in profiles:
                counter += 1
            staged = {str(params.get("name") or "profile-{}".format(counter)): root}
        else:
            staged = root
        imported = []
        for name, data in staged.items():
            if not isinstance(data, dict):
                raise BridgeError("invalid", "Value for profile '{}' is not a preset object.".format(name))
            name = str(name).strip()
            existing_name = next((k for k in profiles if k.casefold() == name.casefold()), None)
            target = existing_name or name
            problem = None if existing_name else profile_name_error(name, list(profiles))
            if problem:
                raise BridgeError("invalid", problem)
            data = dict(data)
            imported_tokens = (decode_token_values(data.get("token")) + decode_token_values(data.get("tokens"))
                               + _decode_additional(data.get("additional_tokens")))
            previous = all_tokens(target, profiles.get(target) or {}, tokens)
            for key in ("token", "tokens", "additional_tokens"):
                data.pop(key, None)
            data.setdefault("shop_auto_pick", bot_chooses(data))  # before the missing keys get their defaults
            for key, field in self.schema["fields"].items():
                if key not in data and key not in INHERITED_KAKERA_FIELDS:
                    data[key] = copy.deepcopy(field.get("default", ""))
            if existing_name and profiles[existing_name].get("profile_id"):
                data.setdefault("profile_id", profiles[existing_name]["profile_id"])
            profiles[target] = data
            set_canonical_tokens(target, data, tokens, (imported_tokens or []) + previous)
            imported.append(target)
        loaded = self._normalise_ids(profiles, tokens)
        self._save(*loaded)
        self._emit_profiles(loaded)
        return {"imported": imported}

    def _normalise_ids(self, profiles, tokens):
        seen = set()
        for data in profiles.values():
            pid = str(data.get("profile_id") or "")
            if not PROFILE_ID_RE.match(pid) or pid in seen:
                pid = new_profile_id(seen)
                data["profile_id"] = pid
            seen.add(pid)
            data.setdefault("account_role", "side" if str(data.get("main_account_id") or "").strip() else "main")
        return profiles, tokens

    # -------------------------------------------------------------- secrets (write-only)

    def _secrets_set(self, params):
        token = str(params.get("token") or "").strip()
        if not TOKEN_RE.match(token) or token.startswith(DPAPI_PREFIX):
            raise BridgeError("invalid", "That does not look like a token.", fields={"token": "not a token"})
        profiles, tokens = self._load()
        name, data = self._find(profiles, params.get("profile_id"))
        values = all_tokens(name, data, tokens)
        slot = params.get("slot")
        index = params.get("index")
        if slot == "main" or index == 1:
            # The bar REPLACES the main: the old main is dropped, not kept as an alt (it used to be
            # pushed to alt 1, so clearing the new main brought the old one back).
            old_main = values[0] if values else None
            if token in values:
                values.remove(token)
            if old_main is not None and old_main in values:
                values.remove(old_main)
            values.insert(0, token)
            new_index = 1
        elif isinstance(index, int) and 2 <= index <= len(values):
            if token in values and values.index(token) != index - 1:
                raise BridgeError("invalid", "That token is already another account of this profile.", fields={"token": "duplicate"})
            values[index - 1] = token
            new_index = index
        else:
            if token in values:
                raise BridgeError("invalid", "That token is already an account of this profile.", fields={"token": "duplicate"})
            if not values:
                values.append(token)
            else:
                values.append(token)
            new_index = len(values)
        set_canonical_tokens(name, data, tokens, values)
        profiles[name] = data
        self._save(profiles, tokens)
        self._emit_profiles((profiles, tokens))
        return {"index": new_index, "token": token_info(token), "restart_needed": self._is_active(name)}

    def _secrets_remove(self, params):
        profiles, tokens = self._load()
        name, data = self._find(profiles, params.get("profile_id"))
        values = all_tokens(name, data, tokens)
        index = params.get("index")
        if not isinstance(index, int) or not 1 <= index <= len(values):
            raise BridgeError("not_found", "No such account.")
        # Removing the main makes the first alt the main (as the runtime already treated it).
        values.pop(index - 1)
        set_canonical_tokens(name, data, tokens, values)
        profiles[name] = data
        self._save(profiles, tokens)
        self._emit_profiles((profiles, tokens))
        return {"restart_needed": self._is_active(name)}

    def _secrets_add_alts(self, params):
        """«Account Tokens (multi-account)» + Add: one or more alts, appended in order, all or none.

        ``tokens`` is a list, or ``text`` holds tokens separated by spaces, commas or new lines.
        Refused as a whole (with the entry's position, never its text): not a token, given twice,
        already the main or an alt of this profile.
        """
        raw = params.get("tokens")
        if raw is None:
            raw = re.split(r"[\s,]+", str(params.get("text") or ""))
        if not isinstance(raw, list):
            raise BridgeError("invalid", "tokens must be a list.")
        wanted = [str(item or "").strip() for item in raw]
        wanted = [item for item in wanted if item]
        if not wanted:
            raise BridgeError("invalid", "Paste at least one token.", fields={"tokens": "empty"})
        profiles, tokens = self._load()
        name, data = self._find(profiles, params.get("profile_id"))
        values = all_tokens(name, data, tokens)
        seen = set()
        for position, token in enumerate(wanted, 1):
            label = "Entry {}".format(position) if len(wanted) > 1 else "That entry"
            if not TOKEN_RE.match(token) or token.startswith(DPAPI_PREFIX):
                raise BridgeError("invalid", "{} does not look like a token.".format(label), fields={"tokens": "not a token"})
            if token in seen:
                raise BridgeError("invalid", "{} is pasted twice.".format(label), fields={"tokens": "duplicate"})
            if values and token == values[0]:
                raise BridgeError("invalid", "{} is the main token of this profile.".format(label), fields={"tokens": "duplicate"})
            if token in values:
                raise BridgeError("invalid", "{} is already an alt of this profile.".format(label), fields={"tokens": "duplicate"})
            seen.add(token)
        if not values:
            raise BridgeError("invalid", "Set the account token (the main) first.", fields={"tokens": "no main"})
        set_canonical_tokens(name, data, tokens, values + wanted)
        profiles[name] = data
        self._save(profiles, tokens)
        self._emit_profiles((profiles, tokens))
        return {"added": len(wanted), "accounts": len(values) + len(wanted), "restart_needed": self._is_active(name)}

    def _secrets_reveal(self, params):
        """The main token of one profile, for the eye of the «Account token» bar only (user gesture).

        Never cached, logged or emitted here; an unknown profile is refused. Alts are not revealed.
        """
        profiles, tokens = self._load()
        name, data = self._find(profiles, params.get("profile_id"))
        values = all_tokens(name, data, tokens)
        return {"index": 1, "token": values[0] if values else ""}

    def _secrets_import_text(self, params):
        """A .mudae-secrets.json file: {name or "profile:<id>": token or [tokens]}. Answers counts only."""
        try:
            root = json.loads(str(params.get("text") or ""))
        except ValueError as error:
            raise BridgeError("invalid", "The file is not valid JSON ({}).".format(error))
        if not isinstance(root, dict):
            raise BridgeError("invalid", "The file must hold a JSON object.")
        profiles, tokens = self._load()
        imported = encrypted = invalid = 0
        for key, raw in root.items():
            if isinstance(raw, list):
                invalid += sum(1 for item in raw if not isinstance(item, str))
            elif not isinstance(raw, (str, type(None))):
                invalid += 1
            values = decode_token_values(raw)
            portable = [v for v in values if not v.upper().startswith(DPAPI_PREFIX.upper())]
            encrypted += len(values) - len(portable)
            target = str(key)
            if target.startswith("profile:"):
                wanted = target[len("profile:"):]
                target = next((n for n, d in profiles.items() if d.get("profile_id") == wanted), target)
            if not portable:
                continue
            data = profiles.get(target)
            if data is None:
                data = self._new_profile_data({d["profile_id"] for d in profiles.values()})
                profiles[target] = data
            set_canonical_tokens(target, data, tokens, portable)
            imported += len(portable)
        self._save(profiles, tokens)
        self._emit_profiles((profiles, tokens))
        return {"imported": imported, "encrypted_skipped": encrypted, "invalid": invalid}

    # -------------------------------------------------------------- runtime

    def _per_account(self):
        return self.runtime is not None and callable(getattr(self.runtime, "stop_accounts", None))

    def _snapshot(self):
        if self.runtime is None:
            return {"service": "STOPPED", "active": {}, "accounts": None}
        try:
            snap = self.runtime.snapshot() or {}
        except Exception:
            snap = {}
        accounts = snap.get("accounts")
        if isinstance(accounts, dict):
            clean = {}
            for name, indexes in accounts.items():
                try:
                    clean[str(name)] = sorted({int(i) for i in (indexes or ()) if int(i) >= 1})
                except (TypeError, ValueError):
                    continue
            accounts = clean
        else:
            accounts = None  # an older runtime: only a count per profile
        return {"service": str(snap.get("service") or "STOPPED").upper(), "active": dict(snap.get("active") or {}),
                "accounts": accounts}

    def _is_active(self, name):
        return name in self._snapshot()["active"]

    @staticmethod
    def _running_indexes(name, snap, count):
        """The account indexes of ``name`` that run now (1 = the main)."""
        if name not in snap["active"]:
            return set()
        if snap.get("accounts") is not None and name in snap["accounts"]:
            return set(snap["accounts"][name])
        running = int(snap["active"].get(name) or 0)
        return set(range(1, max(running, 1) + 1)) if count else set()

    def _fresh_pending(self, store, key, now):
        pending = store.get(key)
        if pending and now - pending[1] > PENDING_SECONDS:
            store.pop(key, None)
            return None
        return pending

    def _status(self):
        profiles, tokens = self._load()
        snap = self._snapshot()
        now = self.clock()
        out = {"state": "stopped", "service": snap["service"].lower(), "profiles": {}}
        shop_lines = self._shop_lines()
        any_running = False
        for name, data in profiles.items():
            pid = data["profile_id"]
            active = name in snap["active"]
            pending = self._fresh_pending(self.pending, pid, now)
            if active:
                state = "stopping" if (snap["service"] == "STOPPING" or (pending and pending[0] == "stopping")) else "running"
                if pending and pending[0] == "starting":
                    self.pending.pop(pid, None)
            elif pending and pending[0] == "starting" and snap["service"] != "STOPPED":
                state = "starting"
            else:
                state = "stopped"
                if pending and pending[0] == "stopping":
                    self.pending.pop(pid, None)
            values = all_tokens(name, data, tokens)
            running_set = self._running_indexes(name, snap, len(values))
            accounts = []
            for index, value in enumerate(values or [""], 1):
                key = (pid, index)
                mine = self._fresh_pending(self.account_pending, key, now)
                if not value:
                    account_state = "no_token"
                elif index in running_set and state != "starting":
                    if mine and mine[0] == "starting":
                        self.account_pending.pop(key, None)
                        mine = None
                    account_state = "stopping" if (state == "stopping" or (mine and mine[0] == "stopping")) else "running"
                elif mine and mine[0] == "starting" and (snap["service"] != "STOPPED" or now - mine[1] < 5.0):
                    # A first start on Android: the service is still STOPPED for a moment.
                    account_state = "starting"
                elif state == "starting" and (snap["accounts"] is None or not active):
                    account_state = "starting"
                else:
                    if mine and mine[0] == "stopping":
                        self.account_pending.pop(key, None)
                    account_state = "stopped"
                accounts.append({"index": index, "state": account_state, "claim": "unknown", "rolls": None, "next": []})
                shop = shop_lines.get("{}#{}".format(pid, index)) if data.get("auto_shop" if index == 1 else "side_shop") else None
                if shop:
                    accounts[-1]["shop"] = shop
            states = [a["state"] for a in accounts]
            if state == "stopped" and "starting" in states:
                state = "starting"
            elif state == "running" and "running" not in states and "stopping" in states:
                state = "stopping"
            any_running = any_running or state in ("running", "starting")
            out["profiles"][pid] = {"state": state, "accounts": accounts,
                                    "running": states.count("running"),
                                    "total": sum(1 for v in values if v)}
        if any_running:
            out["state"] = "running"
        return out

    def _runtime_start(self, params):
        ids = params.get("ids") or []
        if not isinstance(ids, list):
            raise BridgeError("invalid", "ids must be a list")
        if self.runtime is None:
            raise BridgeError("unavailable", "This host cannot run profiles.")
        profiles, tokens = self._load()
        selected, selected_tokens, accepted, skipped = OrderedDict(), OrderedDict(), [], []
        snap = self._snapshot()
        per_account = self._per_account()
        for pid in ids:
            try:
                name, data = self._find(profiles, pid)
            except BridgeError:
                skipped.append({"id": pid, "reason": "not_found"})
                continue
            values = all_tokens(name, data, tokens)
            if not values:
                skipped.append({"id": pid, "reason": "no_token"})
                continue
            clean = self._clean_for_runtime(data)
            if name in snap["active"]:
                # A profile that runs only some of its accounts: Start (or Start all) adds the others.
                missing = sorted(set(range(1, len(values) + 1)) - self._running_indexes(name, snap, len(values)))
                if not per_account or snap.get("accounts") is None or not missing:
                    skipped.append({"id": pid, "reason": "already_running"})
                    continue
                clean["_run_accounts"] = missing
                for index in missing:
                    self.account_pending[(pid, index)] = ("starting", self.clock())
            selected[name] = clean
            # The service's payload: a JSON-array text per profile (main first).
            selected_tokens[name] = json.dumps(values)
            accepted.append(pid)
        if selected:
            self.runtime.start(selected, selected_tokens)
            for pid in accepted:
                name, _data = self._find(profiles, pid)
                if name not in snap["active"]:
                    self.pending[pid] = ("starting", self.clock())
        return {"accepted": accepted, "skipped": skipped}

    def _runtime_stop(self, params):
        if self.runtime is None:
            raise BridgeError("unavailable", "This host cannot run profiles.")
        profiles, _tokens = self._load()
        if params.get("all"):
            self.runtime.stop(None)
            ids = [d["profile_id"] for d in profiles.values()]
            for pid in ids:
                self.pending[pid] = ("stopping", self.clock())
            return {"accepted": ids, "skipped": []}
        ids = params.get("ids") or []
        if not isinstance(ids, list):
            raise BridgeError("invalid", "ids must be a list")
        active = self._snapshot()["active"]
        names, accepted, skipped = [], [], []
        for pid in ids:
            try:
                name, _data = self._find(profiles, pid)
            except BridgeError:
                skipped.append({"id": pid, "reason": "not_found"})
                continue
            if name not in active:
                self.pending.pop(pid, None)
                skipped.append({"id": pid, "reason": "not_running"})
                continue
            names.append(name)
            accepted.append(pid)
        if names:
            # Stopping every running profile is a full stop (the service tears down too).
            self.runtime.stop(None if set(names) >= set(active) else names)
            for pid in accepted:
                self.pending[pid] = ("stopping", self.clock())
        return {"accepted": accepted, "skipped": skipped}

    def _account_params(self, params):
        index = params.get("index")
        if not isinstance(index, int) or isinstance(index, bool) or index < 1:
            raise BridgeError("invalid", "index must be an account number (1 = the main).")
        profiles, tokens = self._load()
        name, data = self._find(profiles, params.get("id"))
        values = all_tokens(name, data, tokens)
        if index > max(len(values), 1):
            raise BridgeError("not_found", "No such account.")
        return profiles, tokens, name, data, values, index

    def _runtime_start_account(self, params):
        """Home: run ONE account of a profile (the main or one alt); the others keep their state.

        Starts the service when nothing runs. A second tap while it starts or runs changes nothing.
        """
        _profiles, _tokens, name, data, values, index = self._account_params(params)
        pid = data["profile_id"]
        if not values or not values[index - 1]:
            return {"accepted": False, "reason": "no_token", "id": pid, "index": index}
        snap = self._snapshot()
        if index in self._running_indexes(name, snap, len(values)):
            return {"accepted": False, "reason": "already_running", "id": pid, "index": index}
        clean = self._clean_for_runtime(data)
        clean["_run_accounts"] = [index]
        self.runtime.start(OrderedDict([(name, clean)]), OrderedDict([(name, json.dumps(values))]))
        self.account_pending[(pid, index)] = ("starting", self.clock())
        if self.pending.get(pid, ("",))[0] == "stopping":
            self.pending.pop(pid, None)
        return {"accepted": True, "id": pid, "index": index}

    def _runtime_stop_account(self, params):
        """Home: stop ONE account of a profile; the profile's other accounts keep running.

        Stopping the last running account of the profile is the profile's Stop (and the last
        running profile's Stop is the full stop, as ``runtime.stop``).
        """
        _profiles, _tokens, name, data, values, index = self._account_params(params)
        pid = data["profile_id"]
        snap = self._snapshot()
        running = self._running_indexes(name, snap, len(values))
        if index not in running:
            self.account_pending.pop((pid, index), None)
            return {"accepted": False, "reason": "not_running", "id": pid, "index": index}
        if running <= {index}:
            self.runtime.stop(None if set(snap["active"]) <= {name} else [name])
            self.pending[pid] = ("stopping", self.clock())
        else:
            self.runtime.stop_accounts(name, [index])
        self.account_pending[(pid, index)] = ("stopping", self.clock())
        return {"accepted": True, "id": pid, "index": index}

    # -------------------------------------------------------------- logs

    def _filtered(self, params):
        self.log_tail.read_new()
        filters = {k: params.get(k) for k in ("profile", "account", "feature", "level", "search")}
        records = [r for r in self.log_tail.records if record_matches(r, filters)]
        after = params.get("after_seq")
        before = params.get("before_seq")
        if isinstance(after, int):
            records = [r for r in records if r["seq"] > after]
        if isinstance(before, int):
            records = [r for r in records if r["seq"] < before]
        return records

    def _logs_query(self, params):
        try:
            limit = max(1, min(MAX_LOG_RECORDS, int(params.get("limit") or 2000)))
        except (TypeError, ValueError):
            limit = 2000
        records = self._filtered(params)
        return {"lines": [dict(r) for r in records[-limit:]], "last_seq": self.log_tail.seq}

    def _logs_export_text(self, params):
        records = self._filtered(params)
        text = "\n".join(record_txt_line(r) for r in records) + ("\n" if records else "")
        stamp = time.strftime("%Y-%m-%d")
        feature = str(params.get("feature") or "")
        what = feature.replace(".", "-") if feature.split(".")[0] == "buttons" and feature in log_tools.FEATURES else "logs"
        return {"text": text, "count": len(records), "name": "mudafork-{}-{}.txt".format(what, stamp)}

    def _logs_record(self, params):
        """«Record button presses»: one switch for all profiles, since any account may be the one used by hand.

        Without ``on`` it only tells the state. It is stored in every profile, so it is still on after a restart.
        """
        profiles, tokens = self._load()
        on = params.get("on")
        if isinstance(on, bool):
            changed = [name for name, data in profiles.items() if button_record.wanted(data) != on]
            for name in changed:
                button_record.set_wanted(profiles[name], on)
            if changed:
                self._save(profiles, tokens)
            for name in changed:
                if self._is_active(name):
                    self._apply_live(name, profiles[name], tokens)
        return {"on": any(button_record.wanted(data) for data in profiles.values()),
                "running": any(self._is_active(name) for name in profiles)}

    def _logs_clear(self, params):
        try:
            self.log_tail.clear()
        except ClearOffsetSaveError as error:
            # The view is cleared for now; say plainly that the change will not survive a restart.
            raise BridgeError("storage", str(error))
        return {}
