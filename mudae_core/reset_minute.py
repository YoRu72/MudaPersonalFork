"""Roll-reset minute («Server Reset Minute») detected from the app's own ``$tu`` replies.

Rolls refill every hour at the same minute XX. A ``$tu`` reply states
«Next rolls reset in N min»; Mudae shows whole minutes, so one reading only
says that the reset instant lies within one minute after (reply time + N min)
when Mudae truncates, or within one minute before it when it rounds up. The
reset itself falls on a whole minute (the same model as
``status.snap_to_reset_minute``), so one reading gives one or two candidate
minutes and successive readings are intersected.

Which way Mudae rounds is learnt from the readings themselves: a roll timer of
60 min cannot be shown by a truncating clock and a timer of 0 min cannot be
shown by a rounding-up one. Until either is seen the brief's model applies:
truncated.

The claim-reset line is used as a reading too, but only on a server where it
has been seen to share the roll minute (two user-posted Portuguese replies in
tests/test_kakera_cooldown_locale.py show «2h 51»/«51» and «2h 59»/«59»), and
only when the roll line is absent.

Pure: no Discord, no files. ``ResetMinuteDetector`` is the arithmetic;
``ResetMinuteTracker`` adds the account policy (adopt, save once, the manual
value and its 3-reading correction rule) through injected callbacks.
"""

import datetime
import json
import threading

READING_SLACK_SECONDS = 3.0      # Mudae computes the timer a moment before Discord stamps the reply
MANUAL_DISAGREE_READINGS = 3     # a hand-set minute is only questioned after this many readings
SAVE_AFTER_AGREEING_READINGS = 2
STATE_SECTION = "reset_minute"

MODEL_TRUNCATE = "truncate"
MODEL_CEIL = "ceil"


def _minute_instants(start, end):
    """Whole-minute instants in ``[start, end)``."""
    first = start.replace(second=0, microsecond=0)
    if first < start:
        first += datetime.timedelta(minutes=1)
    out = []
    while first < end:
        out.append(first)
        first += datetime.timedelta(minutes=1)
    return out


def reading_candidates(reply_at_utc, minutes, model=MODEL_TRUNCATE, slack_seconds=READING_SLACK_SECONDS):
    """Candidate reset minutes (0-59) for one «reset in N min» seen at ``reply_at_utc``."""
    if reply_at_utc is None or minutes is None:
        return frozenset()
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        return frozenset()
    if minutes < 0:
        return frozenset()
    base = reply_at_utc + datetime.timedelta(minutes=minutes)
    slack = datetime.timedelta(seconds=float(slack_seconds))
    one = datetime.timedelta(minutes=1)
    if model == MODEL_CEIL:
        # Shown N while N-1 < remaining <= N: the reset is in (base - 1 min, base].
        window = (base - one - slack + datetime.timedelta(microseconds=1), base + datetime.timedelta(microseconds=1))
    else:
        # Shown N while N <= remaining < N+1: the reset is in [base, base + 1 min).
        window = (base - slack, base + one)
    return frozenset(instant.minute for instant in _minute_instants(*window))


class ResetMinuteDetector:
    """Narrows the reset minute over successive readings (intersection of candidate minutes)."""

    def __init__(self, state=None):
        state = state if isinstance(state, dict) else {}
        candidates = state.get("candidates")
        self.candidates = (frozenset(int(m) % 60 for m in candidates)
                           if isinstance(candidates, list) and candidates else None)
        self.agree = max(0, int(state.get("agree", 0) or 0))
        self.readings = max(0, int(state.get("readings", 0) or 0))
        self.model = state.get("model") if state.get("model") in (MODEL_TRUNCATE, MODEL_CEIL) else MODEL_TRUNCATE
        self.model_known = bool(state.get("model_known", False))
        shares = state.get("claim_shares")
        self.claim_shares = shares if shares in (True, False) else None
        self._last_detected = self.detected

    @property
    def detected(self):
        if self.candidates is not None and len(self.candidates) == 1:
            return next(iter(self.candidates))
        return None

    @property
    def confirmed(self):
        return self.detected is not None and self.agree >= SAVE_AFTER_AGREEING_READINGS

    def to_state(self):
        return {
            "candidates": sorted(self.candidates) if self.candidates is not None else [],
            "agree": self.agree,
            "readings": self.readings,
            "model": self.model,
            "model_known": self.model_known,
            "claim_shares": self.claim_shares,
            "detected": self.detected,
        }

    def _learn_model(self, roll_minutes):
        if roll_minutes is None or self.model_known:
            return False
        if int(roll_minutes) >= 60:
            changed = self.model != MODEL_CEIL
            self.model, self.model_known = MODEL_CEIL, True
            return changed
        if int(roll_minutes) == 0:
            changed = self.model != MODEL_TRUNCATE
            self.model, self.model_known = MODEL_TRUNCATE, True
            return changed
        return False

    def observe(self, reply_at_utc, roll_minutes=None, claim_minutes=None):
        """Feed one authoritative ``$tu`` reply; returns the reading's candidates (empty when unusable)."""
        if reply_at_utc is None:
            return frozenset()
        if self._learn_model(roll_minutes):
            # Every earlier reading was read with the other model.
            self.candidates, self.agree, self._last_detected = None, 0, None
        roll = reading_candidates(reply_at_utc, roll_minutes, self.model) if roll_minutes is not None else frozenset()
        claim = reading_candidates(reply_at_utc, claim_minutes, self.model) if claim_minutes is not None else frozenset()
        if roll and claim:
            # Same reply: does the claim timer end on the roll minute on this server?
            if roll & claim:
                if self.claim_shares is None:
                    self.claim_shares = True
            else:
                self.claim_shares = False
        reading = roll or (claim if self.claim_shares else frozenset())
        if not reading:
            return frozenset()
        self.readings += 1
        narrowed = reading if self.candidates is None else (self.candidates & reading)
        if not narrowed:
            # The readings disagree (the minute moved, or a clock jumped): start again from this one.
            narrowed, self.agree, self._last_detected = reading, 0, None
        self.candidates = frozenset(narrowed)
        detected = self.detected
        if detected is None:
            self.agree = 0
        elif detected == self._last_detected:
            self.agree = min(self.agree + 1, 99)
        else:
            self.agree = 1
        self._last_detected = detected
        return reading


def format_minute(minute):
    return "XX:{:02d}".format(int(minute))


def detected_line(minute):
    return "Roll reset minute detected: {} past each hour (saved).".format(format_minute(minute))


def normalize_minute(value):
    """A preset's ``server_reset_minute`` as an int 0-59, or None (empty / unset / invalid)."""
    if value is None or (isinstance(value, str) and not value.strip()) or isinstance(value, bool):
        return None
    try:
        minute = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return minute if 0 <= minute <= 59 else None


class ResetMinuteTracker:
    """Account policy around the detector.

    * Preset value empty: the detected minute is adopted at once (``adopt``),
      and saved into the preset once two readings agree (``save``, called
      once; ``detected_line`` is logged).
    * Preset value set by hand: kept. When detection disagrees on
      ``MANUAL_DISAGREE_READINGS`` consecutive readings, one WARN; with
      ``auto_correct`` on the detected minute is adopted and saved in its place.

    ``adopt(minute, correction)`` and ``save(minute, expected)`` are callbacks
    (``correction``: a hand-set minute is being replaced); ``save``
    returns True when it stored ``minute``, ``"already"`` when the preset
    already held it (another account of the profile saved it: no log line),
    ``"pending"`` when a host bridge will store it (kept in the state record
    until then), else False. ``persist(state)``
    stores the detector state, only when it changed.
    """

    def __init__(self, manual_minute, auto_correct=True, state=None, *, adopt=None, save=None,
                 persist=None, log=None, server_id=None):
        state = state if isinstance(state, dict) else {}
        if server_id is not None and state.get("server") not in (None, str(server_id)):
            state = {}  # another server: its minute says nothing about this one
        self.server_id = None if server_id is None else str(server_id)
        self.detector = ResetMinuteDetector(state)
        self.manual_minute = normalize_minute(manual_minute)
        self.auto_correct = bool(auto_correct)
        self.saved_minute = normalize_minute(state.get("saved"))
        self.disagree = 0
        self.warned = False
        self.adopted = None
        self._save_tried = None
        self.pending = state.get("pending") if isinstance(state.get("pending"), dict) else None
        self._adopt = adopt or (lambda minute, correction: None)
        self._save = save or (lambda minute, expected: False)
        self._persist = persist or (lambda state: None)
        self._log = log or (lambda message, level: None)
        self._persisted = self.state()

    def state(self):
        data = self.detector.to_state()
        data["saved"] = self.saved_minute
        data["server"] = self.server_id
        if self.pending is not None:
            data["pending"] = dict(self.pending)
        return data

    def observe(self, reply_at_utc, roll_minutes=None, claim_minutes=None):
        """One authoritative ``$tu`` reply. Returns the minute adopted by this call, or None."""
        before = self.detector.detected
        reading = self.detector.observe(reply_at_utc, roll_minutes, claim_minutes)
        adopted = None
        if reading:
            detected = self.detector.detected
            self._log("Reset minute candidates: {} (reading {}, agree {}).".format(
                ",".join(str(m) for m in sorted(self.detector.candidates or ())) or "-",
                ",".join(str(m) for m in sorted(reading)), self.detector.agree), "DEBUG")
            if self.manual_minute is None:
                adopted = self._observe_unset(detected, before)
            else:
                adopted = self._observe_manual(detected)
        state = self.state()
        if state != self._persisted:
            self._persisted = state
            try:
                self._persist(state)
            except Exception:
                pass
        return adopted

    def _observe_unset(self, detected, before):
        if detected is None:
            return None
        adopted = None
        if detected != self.adopted:
            self._adopt(detected, False)
            self.adopted = adopted = detected
        if self.detector.confirmed and self.saved_minute != detected and self._save_tried != detected:
            self._save_tried = detected  # once per minute value, never on every $tu
            if self._store(detected, self.saved_minute) in (True, "pending"):
                self._log(detected_line(detected), "INFO")
        return adopted

    def _store(self, minute, expected):
        result = self._save(minute, expected)
        if result == "pending":
            # A host bridge saves it (Android / the 6.1 window); until then the record carries it.
            self.pending = {"minute": int(minute), "expected": expected}
        elif not result:
            return False
        self.saved_minute = minute
        return result

    def _observe_manual(self, detected):
        if detected is None or not self.detector.confirmed:
            return None
        if detected == self.manual_minute:
            self.disagree = 0
            self.warned = False
            return None
        self.disagree += 1
        if self.disagree < MANUAL_DISAGREE_READINGS or self.warned:
            return None
        self.warned = True
        if not self.auto_correct:
            self._log("Server Reset Minute is set to {} but the last {} $tu replies say {}; "
                      "keeping your value («Detect automatically» is off).".format(
                          format_minute(self.manual_minute), self.disagree, format_minute(detected)), "WARN")
            return None
        self._log("Server Reset Minute was {} but the last {} $tu replies say {}; corrected to {}.".format(
            format_minute(self.manual_minute), self.disagree, format_minute(detected),
            format_minute(detected)), "WARN")
        previous = self.manual_minute
        self._adopt(detected, True)
        self.adopted = detected
        self.manual_minute = detected
        self.disagree = 0
        self.warned = False
        self._save_tried = detected
        self._store(detected, previous)
        return detected


# ------------------------------------------------------------------ saving

_FILE_LOCK = threading.Lock()


def save_minute_to_presets_file(path, preset_name, minute, expected):
    """Compare-and-set ``server_reset_minute`` of one profile in presets.json.

    Re-reads the file right before writing and changes only this key, and only
    while it still holds ``expected`` (None = empty): a concurrent edit of the
    same key wins and nothing else in the file is touched. True when written,
    ``"already"`` when the profile already held ``minute``, else False.
    """
    from .config import atomic_write_json, read_json_file

    if not path or not preset_name:
        return False
    with _FILE_LOCK:
        try:
            presets = read_json_file(path)
        except (OSError, ValueError):
            return False
        if not isinstance(presets, dict) or not isinstance(presets.get(preset_name), dict):
            return False
        current = normalize_minute(presets[preset_name].get("server_reset_minute"))
        if current == minute:
            return "already"
        if current != normalize_minute(expected):
            return False
        presets[preset_name]["server_reset_minute"] = int(minute)
        try:
            atomic_write_json(path, presets)
        except Exception:
            return False
        return True


def pending_saves(state_path):
    """``[(profile_id, minute, expected)]`` the runtime asked a host bridge to save (push-only hosts)."""
    try:
        with open(state_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    out = []
    for key, entry in ((data or {}).get("accounts") or {}).items():
        record = (entry or {}).get(STATE_SECTION) if isinstance(entry, dict) else None
        pending = (record or {}).get("pending") if isinstance(record, dict) else None
        if not isinstance(pending, dict):
            continue
        minute = normalize_minute(pending.get("minute"))
        if minute is None:
            continue
        out.append((str(key).split("#", 1)[0], minute, normalize_minute(pending.get("expected"))))
    return out


def read_record(state_path, profile_id):
    """The detection record of a profile (its first account that has one), or None."""
    try:
        with open(state_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    accounts = (data or {}).get("accounts") or {}
    keys = sorted((k for k in accounts if str(k).split("#", 1)[0] == str(profile_id)),
                  key=lambda k: (str(k).split("#", 1)[-1] != "1", str(k)))
    for key in keys:
        record = (accounts.get(key) or {}).get(STATE_SECTION)
        if isinstance(record, dict):
            return record
    return None


def note_text(record):
    """The read-only text shown next to the field, or ''."""
    if not isinstance(record, dict):
        return ""
    detected = normalize_minute(record.get("detected"))
    if detected is None:
        candidates = record.get("candidates") or []
        if candidates:
            return "Detecting… ({})".format(" or ".join(format_minute(m) for m in sorted(candidates)[:3]))
        return ""
    saved = normalize_minute(record.get("saved")) == detected
    return "Detected: {} past each hour{}".format(format_minute(detected), " (saved)" if saved else "")


def state_path_for(base_dir=None):
    from .account_state import default_state_path
    return default_state_path(base_dir)


__all__ = [
    "ResetMinuteDetector", "ResetMinuteTracker", "reading_candidates", "detected_line", "format_minute",
    "normalize_minute", "save_minute_to_presets_file", "pending_saves", "read_record", "note_text",
    "state_path_for", "STATE_SECTION", "MODEL_TRUNCATE", "MODEL_CEIL",
]
