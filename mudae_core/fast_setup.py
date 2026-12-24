"""«Fast setup»: send the setup commands (``$ta …``, ``$setfooter``, ``$perstogglebutton 2``) once per account.

The setting ``fast_setup`` (per profile, main and side) asks for it. The done
mark lives in the account state file under the account's stable key, so it
survives restarts, renames, config reloads and live apply on Android; the
setting itself then reads as off. «Send again» re-arms it on purpose: it
raises ``fast_setup_round`` (a counter in the preset) and switches the setting
on, and a round that has no done mark is due once more.

Since 6.1.9 the setup is three commands, the personal settings in this order:
the ``$ta …`` message, ``$setfooter`` and ``$perstogglebutton 2`` (the
owner's words: «($setfooter) & ($perstogglebutton 2) will be included on fast
setup»; ``$setfooter`` is sent bare, as written, since nothing in the repo
shows an argument for it). Each command has its own done mark inside the
round's record, so a run cut short sends only what is still missing, and a
command is never sent twice in one round. A record written before 6.1.9 (no
step marks) counts as a finished round.
"""

import asyncio
import datetime

# The owner's exact message (arranges $tu so kakerastock and spherestock appear).
FAST_SETUP_MESSAGE = (
    "$ta claim rolls daily jump kakerareact kakerapower kakerainfo kakerastock "
    "jump rt dk vote jump oh spherestock perk9b perk8 perk8b perk9 omegakeys shop6"
)

# (step id, command after the prefix): the personal-settings commands, in the order they are sent.
FAST_SETUP_STEPS = (
    ("ta", None),  # None: the $ta message above
    ("setfooter", "setfooter"),
    ("perstogglebutton", "perstogglebutton 2"),
)
FAST_SETUP_STEP_DELAY_SECONDS = 2.5

FAST_SETUP_SECTION = "fast_setup"
FAST_SETUP_DEFAULTS = {"fast_setup": False, "fast_setup_round": 0, "fast_setup_message": ""}
FAST_SETUP_MESSAGE_LIMIT = 1900


def fast_setup_message(prefix="$", message=""):
    """The $ta message (the player's own ``message`` when set) with the account's Mudae prefix."""
    text = str(message or "").strip() or FAST_SETUP_MESSAGE
    return str(prefix or "$") + text[1:] if text.startswith("$") else text


def fast_setup_commands(prefix="$", message=""):
    """``[(step id, text)]`` of every Fast setup command with the account's Mudae prefix."""
    prefix = str(prefix or "$")
    return [(step, fast_setup_message(prefix, message) if command is None else prefix + command)
            for step, command in FAST_SETUP_STEPS]


def setup_round(value) -> int:
    try:
        if isinstance(value, bool):
            return 0
        return max(0, int(str(value).strip()))
    except (TypeError, ValueError):
        return 0


def validate_fast_setup_settings(data):
    data = data or {}
    errors = []
    value = data.get("fast_setup_round", 0)
    if isinstance(value, bool):
        errors.append("Fast setup round must be a whole number of 0 or more.")
    else:
        try:
            if int(str(value).strip()) < 0:
                raise ValueError
        except (TypeError, ValueError):
            errors.append("Fast setup round must be a whole number of 0 or more.")
    message = data.get("fast_setup_message", "")
    if message is not None and not isinstance(message, str):
        errors.append("Fast setup message must be text.")
    elif message and message.strip():
        if len(message.strip().splitlines()) != 1 or len(message.strip()) > FAST_SETUP_MESSAGE_LIMIT:
            errors.append("Fast setup message must be one line of at most {} characters.".format(FAST_SETUP_MESSAGE_LIMIT))
        if not message.strip().startswith(("$ta ", "$tuarrange ")):
            errors.append("Fast setup message must start with $ta or $tuarrange followed by a space.")
    return errors


class FastSetup:
    """Decides and records the one-time send for one account."""

    def __init__(self, store, key):
        self.store = store
        self.key = key
        self._running = None

    def record(self):
        return self.store.get(self.key, FAST_SETUP_SECTION)

    def _round_steps(self, record, round_number):
        """Step marks of ``round_number`` in ``record`` (None: a pre-6.1.9 record, the round is done)."""
        if not record or setup_round(record.get("round")) < setup_round(round_number):
            return {}
        steps = record.get("steps")
        if not isinstance(steps, dict):
            return None
        return dict(steps)

    def is_done(self, round_number) -> bool:
        record = self.record()
        if not record or setup_round(record.get("round")) < setup_round(round_number):
            return False
        if record.get("state") == "uncertain":
            return True  # an unknown outcome is never risked twice; «Send again» starts a new round
        steps = self._round_steps(record, round_number)
        return steps is None or all(step in steps for step, _ in FAST_SETUP_STEPS)

    def is_due(self, enabled, round_number) -> bool:
        return bool(enabled) and not self.is_done(round_number)

    def effective_enabled(self, enabled, round_number) -> bool:
        """What the setting shows: off once this round was sent."""
        return self.is_due(enabled, round_number)

    def mark(self, round_number, state="sent", when=None, steps=None):
        when = when or datetime.datetime.now(datetime.timezone.utc)
        record = {"round": setup_round(round_number), "state": state, "at": when.isoformat()}
        if steps is not None:
            record["steps"] = dict(steps)
        self.store.put(self.key, FAST_SETUP_SECTION, record)

    def clear(self):
        self.store.put(self.key, FAST_SETUP_SECTION, None)

    async def run(self, enabled, round_number, send, channel, prefix="$", log=None, wait=None, message=""):
        """Send every command of the round that is still due. ``send`` returns truthy when it was sent.

        Each command is marked BEFORE it is sent, so a crash mid-send can never
        send it twice; a send that definitely did not happen (``send`` returned
        False) removes that mark again so it is tried later. ``wait(seconds)``
        (optional) paces the commands and returns False to stop. Returns True
        when the round is complete. A run asked for while another is still
        sending waits for it, so two runs can never send the same command.
        """
        while self._running is not None:
            await asyncio.shield(self._running)
        self._running = finished = asyncio.get_running_loop().create_future()
        try:
            return await self._run(enabled, round_number, send, channel, prefix, log, wait, message)
        finally:
            self._running = None
            finished.set_result(None)

    async def _run(self, enabled, round_number, send, channel, prefix, log, wait, message):
        if not self.is_due(enabled, round_number):
            return False
        previous = self.record()
        steps = self._round_steps(previous, round_number) or {}
        commands = [(step, text) for step, text in fast_setup_commands(prefix, message) if step not in steps]
        sent_now = 0
        for index, (step, text) in enumerate(commands):
            if index and wait is not None and not await wait(FAST_SETUP_STEP_DELAY_SECONDS):
                return False
            before = dict(steps)
            steps[step] = "sending"
            self.mark(round_number, state="sending", steps=steps)
            try:
                sent = await send(channel, text)
            except Exception as exc:  # outcome unknown: never risk sending twice
                steps[step] = "uncertain"
                self.mark(round_number, state="uncertain", steps=steps)
                if log:
                    log("Fast setup: sending {} failed ({}); it will not be sent again automatically. "
                        "Use «Send again» if it did not arrive.".format(text.split(" ", 1)[0], type(exc).__name__),
                        "WARN")
                return False
            if not sent:
                if before:
                    self.mark(round_number, state="partial", steps=before)
                elif previous is None:
                    self.clear()
                else:
                    self.store.put(self.key, FAST_SETUP_SECTION, previous)
                if log:
                    log("Fast setup: not sent now (paused, inactive hours or channel unavailable); will try later.", "INFO")
                return False
            steps[step] = "sent"
            sent_now += 1
            self.mark(round_number, state="sent" if len(steps) == len(FAST_SETUP_STEPS) else "partial", steps=steps)
        if log:
            log("Fast setup sent once in the command channel ({} command{}); the setting is now off.".format(
                sent_now, "" if sent_now == 1 else "s"), "INFO")
        return True


def rearm(preset_data):
    """«Send again»: switch the setting on with a new round (mutates and returns the preset)."""
    preset_data["fast_setup_round"] = setup_round(preset_data.get("fast_setup_round", 0)) + 1
    preset_data["fast_setup"] = True
    return preset_data
