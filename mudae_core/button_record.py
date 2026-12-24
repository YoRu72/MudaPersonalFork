"""Write down what the player's own button presses do, so they can be read and built from the log.

While «Record button presses» is on, the game bot's answers to a command that
one of the running accounts typed by hand ($shop, $op, $mm, …) are written to
the log with their whole build, and every later change of them with what was
different and which button it must have been. Lines start with ``buttons`` and
get the log feature of that name.

A press made in Discord's own app is not announced to this program for sure,
so three things are kept: the interaction events when they arrive, every
answer (edit, new or private message, reaction, deletion) with its time, and
the likely button worked out from the difference before → after.

How it listens: ``Seat`` puts itself in front of the gateway handlers of one
client (``client._connection.parsers``, the table discord.py looks every event
up in) and in front of ``client.http.request`` to know what the app itself
sent. It only reads, hands a copy to one background thread and always calls
the handler behind it. Switched off, both are as if it had never been there.
"""

import copy
import json
import re
import threading
import time
import weakref
from collections import OrderedDict, deque

from .manual_commands import ANSWERS, ROLL, classify_command
from .message_parts import changes, describe, flag_text, guess_button, parts_of, quote, redact_keep_ids, rows, text_field, tree
from .message_parts import Field, Part

SETTING = "record_button_presses"
# The same switch as an entry of «Expert Log Categories», for an app whose pages do not have it yet.
CATEGORY = "buttons"

LINE_CHARS = 900
WATCH_SECONDS = 15 * 60
MAX_CARDS = 20
LINES_PER_HOUR = 2000
# A reply without any link to the command counts as its answer for this long, and for this many messages.
COMMAND_SECONDS = 15.0
COMMAND_REPLIES = 4
# After a press or a change the game bot may answer with a new message that has no link either.
ACT_SECONDS = 8.0
QUEUE_LIMIT = 500
IDLE_SECONDS = 20.0
PRIVATE_FLAG = 1 << 6
CARD_FLAG = 1 << 15   # components v2

INTERACTIONS = ("INTERACTION_CREATE", "INTERACTION_SUCCESS", "INTERACTION_FAILURE", "INTERACTION_MODAL_CREATE")
EVENTS = ("MESSAGE_CREATE", "MESSAGE_UPDATE", "MESSAGE_DELETE", "MESSAGE_DELETE_BULK",
          "MESSAGE_REACTION_ADD", "MESSAGE_REACTION_REMOVE") + INTERACTIONS
_MESSAGE_KEYS = ("id", "channel_id", "guild_id", "author", "content", "timestamp", "edited_timestamp", "flags", "type",
                 "nonce", "message_reference", "interaction", "interaction_metadata", "embeds", "components",
                 "attachments")
_STATE_KEYS = ("content", "embeds", "components", "attachments", "flags")
_ANSWER_RE = re.compile(r"^(?:{}|ok|stop|\$exit|\d[\d.,]{{0,11}})$".format("|".join(ANSWERS)), re.IGNORECASE)
_OTHER_NAME_RE = re.compile(r"^\W{0,3}\*\*([^*\n]{1,40})\*\*\s*[,:]")
_SECRET_KEY_RE = re.compile(r"token|secret|session|auth", re.IGNORECASE)


def wanted(data):
    """Whether a profile's saved settings ask for the recording."""
    data = data or {}
    if data.get(SETTING) is True:
        return True
    names = data.get("debug_log_categories")
    return isinstance(names, (list, tuple)) and CATEGORY in {str(name).strip().casefold() for name in names}


def set_wanted(data, on):
    """Store the switch in a profile's settings; off also ends it when the list turned it on."""
    if on:
        data[SETTING] = True
        return
    data.pop(SETTING, None)
    names = data.get("debug_log_categories")
    if isinstance(names, (list, tuple)):
        data["debug_log_categories"] = [name for name in names if str(name).strip().casefold() != CATEGORY] or ["all"]


def _id(value):
    """An id as text, or "" (also for a missing or broken holder)."""
    if isinstance(value, dict):
        value = value.get("id")
    return str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _dict(value):
    return value if isinstance(value, dict) else {}


def _seconds(value):
    value = max(0.0, value)
    return "{:.1f} s".format(value) if value < 90 else "{} min {:02d} s".format(int(value) // 60, int(value) % 60)


class Command:
    """A command typed by hand. ``seat`` is a weak reference here and below: a closed client must not live on."""

    def __init__(self, number, seat, channel, at):
        self.number = number
        self.seat = weakref.ref(seat)
        self.channel = channel
        self.asked = at
        self.left = COMMAND_REPLIES


class Card:
    def __init__(self, number, seat, channel, command, at):
        self.number = number
        self.seat = weakref.ref(seat)
        self.channel = channel
        self.command = command
        self.at = at          # its last change
        self.alive = at       # the last thing that had to do with it
        self.state = {}
        self.parts = []
        self.edited = ""
        self.press = None     # (at, custom_id) of the app's own last press
        self.unseen = False   # lines about it were left out: the next ones print it whole


class Recorder:
    """What all accounts of this process record together, so a message two of them see is written once."""

    def __init__(self, *, clock=time.monotonic, wall=time.time, threaded=True):
        self.clock = clock
        self.wall = wall
        self.threaded = threaded
        self._ready = threading.Condition()
        self._queue = deque()
        self._thread = None
        self._missed = 0
        self.roster = ()                   # weak references to the seats that are on; replaced, never changed
        self.own_ids = set()
        self.hot_until = 0.0
        self.sent_nonces = OrderedDict()   # what the app sent itself: nonce -> message id a press was for, or ""
        self.sent_texts = deque(maxlen=60)
        # From here on only the background thread touches anything.
        self.names = set()
        self.commands = deque(maxlen=20)
        self.command_ids = OrderedDict()
        self.cards = OrderedDict()
        self.settled = OrderedDict()       # message ids already looked at and not recorded
        self.others = deque(maxlen=20)     # (at, channel, command word) that may explain a reply as well
        self.reacted = OrderedDict()
        self.app_interactions = OrderedDict()
        self.hand = None                   # (at, event, id) of the last interaction that was not the app's
        self.numbers = {"command": 0, "card": 0, "window": 0}
        self.hour_end = 0.0
        self.hour_lines = 0
        self.full = False

    # ---- called on the accounts' event loops: short, and safe to call from several of them

    def heat(self, at=None):
        self.hot_until = max(self.hot_until, (self.clock() if at is None else at) + WATCH_SECONDS)

    def warm(self):
        return self.clock() < self.hot_until

    def seat_on(self, seat, on):
        with self._ready:
            kept = [ref for ref in self.roster if ref() is not None and ref() is not seat]
            self.roster = tuple(kept + [weakref.ref(seat)] if on else kept)

    def seats(self):
        return [seat for seat in (ref() for ref in self.roster) if seat is not None]

    def is_own(self, author):
        if author and author not in self.own_ids:
            self.own_ids.update(seat.user_id() for seat in self.seats())
        return bool(author) and author in self.own_ids

    def note_sent(self, nonce, message_id=""):
        self.sent_nonces[str(nonce)] = str(message_id or "")
        while len(self.sent_nonces) > 300:
            self.sent_nonces.popitem(last=False)

    def put(self, seat, event, data):
        item = (seat, event, data, self.clock())
        if not self.threaded:
            self._work(item)
            return
        with self._ready:
            if len(self._queue) >= QUEUE_LIMIT:
                self._missed += 1
                return
            self._queue.append(item)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="MudaFork-ButtonRecord", daemon=True)
                self._thread.start()
            self._ready.notify()

    def _run(self):
        while True:
            with self._ready:
                if not self._queue and not self._ready.wait_for(lambda: self._queue, IDLE_SECONDS):
                    self._thread = None
                    return
                item = self._queue.popleft()
                missed, self._missed = self._missed, 0
            if missed:
                self.say(item[0], ["buttons: {} events came too fast and are missing here".format(missed)])
            self._work(item)

    def _work(self, item):
        seat, event, data, at = item
        try:
            self._forget_old(at)
            handler = getattr(self, "_on_" + event.lower(), None)
            if handler is not None:
                handler(seat, data, at)
        except Exception as error:   # an odd payload must not end the recording
            self.say(seat, ["buttons: could not read one {} ({}: {})".format(
                event, error.__class__.__name__, redact_keep_ids(quote(str(error)[:200])))])

    # ---- writing

    @staticmethod
    def _log(seat, line):
        try:
            seat.log(line)
        except Exception:
            pass   # a full disk ends the line, not the recording

    def say(self, seat, lines, card=None):
        """Log ``lines`` unless this hour's share is used up (said once). False when they were left out."""
        now = self.clock()
        if now >= self.hour_end:
            self.hour_end = now + 3600.0
            self.hour_lines = 0
            if self.full:
                self.full = False
                self._log(seat, "buttons: recording goes on; a card that changed meanwhile is written out whole at its next change")
        if self.full or self.hour_lines + len(lines) > LINES_PER_HOUR:
            if not self.full:
                self.full = True
                self._log(seat, "buttons: {} lines in one hour are the limit; the next ones are left out until {}".format(
                    LINES_PER_HOUR, time.strftime("%H:%M", time.localtime(self.wall() + self.hour_end - now))))
            if card is not None:
                card.unseen = True
            return False
        self.hour_lines += len(lines)
        for line in lines:
            self._log(seat, line)
        return True

    def entry(self, seat, what, lines, card=None):
        """One entry; its lines are numbered (1/6) when it takes more than one."""
        total = len(lines)
        return self.say(seat, ["buttons {}{} {}".format(what, " ({}/{})".format(index + 1, total) if total > 1 else "", line)
                               for index, line in enumerate(lines)], card)

    def _forget_old(self, at):
        for key in [key for key, card in self.cards.items() if at - card.alive > WATCH_SECONDS]:
            del self.cards[key]

    @staticmethod
    def _keep(table, key, value=True, limit=300):
        table[key] = value
        while len(table) > limit:
            table.popitem(last=False)

    # ---- switched on and off

    def _on_switch(self, seat, on, at):
        if on:
            self.heat(at)   # a card that is open already counts too
        if any(other is not seat and not other.closed() for other in self.seats()):
            return
        if not on:
            self.say(seat, ["buttons: recording is off"])
            return
        self.say(seat, [
            "buttons: recording is on until the switch is turned off. It writes down what the game bot answers to commands "
            "typed by hand; a card is followed for {} min after its last change, {} at once".format(WATCH_SECONDS // 60, MAX_CARDS),
            "buttons: how to read it: [0.2.a] is a place: part 0, in it part 2, its accessory (the button beside a text); "
            "c = plain text, e = embed, f = field, o = menu option, m = picture, x = attached file. Texts are JSON strings"])

    # ---- messages

    def _on_message_create(self, seat, data, at):
        key = _id(data)
        if not key or key in self.cards or key in self.settled or key in self.command_ids:
            return
        author = _id(data.get("author"))
        if author == seat.game_id:
            found = self._answer_to(seat, data, at)
            if found is None:
                self._keep(self.settled, key)
            else:
                self._new_card(found[0] or seat, data, at, found[1], found[2])
            return
        self._typed(seat, key, author, data, at)

    def _typed(self, seat, key, author, data, at):
        content = str(data.get("content") or "")
        channel = _id(data.get("channel_id"))
        kind, word = classify_command(content, seat.prefix(), seat.roll_command())
        own = self.is_own(author)
        if own:
            for name in (data["author"].get("username"), data["author"].get("global_name"), _dict(data.get("member")).get("nick")):
                if name:
                    self.names.add(str(name).casefold())
        if not own or kind == ROLL or self._sent_by_app(author, channel, content, data.get("nonce")):
            self._keep(self.settled, key)
            if word:
                self.others.append((at, channel, seat.prefix() + word if kind != "answer" else word))
            return
        typist = next((other for other in self.seats() if other.user_id() == author), seat)
        if content.startswith(seat.prefix()) and kind != "answer":
            self.numbers["command"] += 1
            command = Command(self.numbers["command"], typist, channel, at)
            self.commands.append(command)
            title = "typed by hand:"
        else:
            command = next((entry for entry in reversed(self.commands) if entry.channel == channel), None)
            if command is None:
                return
            command.asked, command.left = at, COMMAND_REPLIES
            title = "answered by hand:"
        self._keep(self.command_ids, key, command)
        self.heat(at)
        self.entry(command.seat() or seat, "command {}".format(command.number), rows(title, [
            text_field("text", content), Field("message", key), Field("channel", channel),
            Field("guild", _id(data.get("guild_id")) or "none (private chat)")], LINE_CHARS))

    def _sent_by_app(self, author, channel, content, nonce):
        known = nonce is not None and str(nonce) in self.sent_nonces
        for entry in list(self.sent_texts):
            if entry[:3] == (author, channel, content) and self.clock() - entry[3] < 30.0:
                # Another account sees the same message without its nonce.
                self.sent_texts.remove(entry)
                return True
        return known

    def _answer_to(self, seat, data, at):
        """``(seat, command or None, why)`` when this message of the game bot belongs to the player, else None."""
        channel = _id(data.get("channel_id"))
        used = _dict(data.get("interaction_metadata")) or _dict(data.get("interaction"))
        reply_to = _id(_dict(data.get("message_reference")).get("message_id"))
        for target in (_id(used.get("interacted_message_id")), reply_to):
            if target in self.cards:
                card = self.cards[target]
                card.alive = at
                return card.seat(), card.command, "answers a press on card {}".format(card.number)
            if target in self.command_ids:
                command = self.command_ids[target]
                return command.seat(), command, "replies to command {}".format(command.number)
            if target and target in list(self.sent_nonces.values()):
                return None   # the app's own click on a roll
        private = bool((data.get("flags") if isinstance(data.get("flags"), int) else 0) & PRIVATE_FLAG)
        user = _id(used.get("user")) or _id(used.get("user_id"))
        if user or private:
            if (user and not self.is_own(user)) or _id(used) in self.app_interactions:
                return None
            if used.get("name") and classify_command(seat.prefix() + str(used["name"]), seat.prefix(), seat.roll_command())[0] == ROLL:
                return None
            if not user and self.app_interactions and at - next(reversed(self.app_interactions.values())) < ACT_SECONDS:
                return None
            owner = next((other for other in self.seats() if other.user_id() == user), seat)
            command = next((entry for entry in reversed(self.commands)
                            if entry.channel == channel and at - entry.asked < WATCH_SECONDS), None)
            name = " (/{})".format(used["name"]) if used.get("name") else ""
            return owner, command, "answers a press or slash command made by hand" + name
        command = next((entry for entry in reversed(self.commands)
                        if at - entry.asked <= COMMAND_SECONDS and entry.left > 0
                        and (entry.channel == channel or not data.get("guild_id"))), None)
        why = "answers command {}".format(command.number) if command else ""
        if command is None:
            card = next((card for card in reversed(self.cards.values()) if card.channel == channel and card.command
                         and (at - card.at <= ACT_SECONDS or self.hand and at - self.hand[0] <= ACT_SECONDS)), None)
            if card is None:
                return None
            command, why = card.command, "came right after a change of card {}".format(card.number)
        asked = [entry for entry in self.others if entry[1] == channel and at - entry[0] <= 10.0]
        if asked:
            embeds = data.get("embeds")
            if any(isinstance(embed, dict) and embed.get("image") for embed in (embeds if isinstance(embeds, list) else ())):
                return None   # somebody rolled at the same time: this is their card
            other = _OTHER_NAME_RE.match(str(data.get("content") or ""))
            if other and other.group(1).casefold() not in self.names:
                return None
            why += " (not sure: {} was asked here {} before)".format(quote(asked[-1][2]), _seconds(at - asked[-1][0]))
        command.left -= 1
        return command.seat(), command, why

    def _new_card(self, seat, data, at, command, why):
        self.numbers["card"] += 1
        channel = _id(data.get("channel_id"))
        card = Card(self.numbers["card"], seat, channel, command, at)
        card.state = {key: data.get(key) for key in _STATE_KEYS}
        card.parts = parts_of(card.state)
        card.edited = str(data.get("edited_timestamp") or "")
        self.cards[_id(data)] = card
        while len(self.cards) > MAX_CARDS:
            self.cards.popitem(last=False)
        self.heat(at)
        used = _dict(data.get("interaction_metadata")) or _dict(data.get("interaction"))
        fields = [Field("message", _id(data)), Field("channel", channel), Field("guild", _id(data.get("guild_id")) or "none (private message)"),
                  Field("type", str(data.get("type"))), Field("flags", flag_text(data.get("flags")))]
        for key, value in (("reply_to", _id(_dict(data.get("message_reference")).get("message_id"))),
                           ("interaction", _id(used)), ("pressed_on", _id(used.get("interacted_message_id"))),
                           ("written", data.get("timestamp")), ("edited", data.get("edited_timestamp"))):
            if value:
                fields.append(Field(key, redact_keep_ids(quote(value))[1:-1]))
        after = ", {} after it".format(_seconds(at - command.asked)) if command else ""
        self.entry(seat, "card {} new".format(card.number),
                   rows(why + after + ":", fields, LINE_CHARS) + self._whole(card), card)

    def _whole(self, card):
        return tree(card.parts, LINE_CHARS) or ["the message is empty"]

    def _on_message_update(self, seat, data, at):
        card = self.cards.get(_id(data))
        if card is None:
            used = _dict(data.get("interaction_metadata")) or _dict(data.get("interaction"))
            if _id(data) not in self.settled and self.is_own(_id(used.get("user"))) and _id(used) not in self.app_interactions:
                self._new_card(seat, data, at, None, "seen for the first time when it changed; it answers a press or slash command made by hand")
            elif not data.get("components") or _id(data.get("author")) != seat.game_id:
                return
            elif self.hand and at - self.hand[0] <= ACT_SECONDS:
                self._new_card(seat, data, at, None, "seen for the first time when it changed, {} after a press by hand".format(
                    _seconds(at - self.hand[0])))
            elif _id(data) not in self.settled and isinstance(data.get("flags"), int) and data["flags"] & CARD_FLAG:
                self._new_card(seat, data, at, None, "seen for the first time when it changed; not sure that it is yours")
            return
        edited = str(data.get("edited_timestamp") or "")
        if edited and card.edited and edited < card.edited:
            return   # the other account is late with an older state
        state = dict(card.state, **{key: data[key] for key in _STATE_KEYS if key in data})
        parts = parts_of(state)
        lines = changes(card.parts, parts, LINE_CHARS)
        if state.get("flags") != card.state.get("flags"):
            lines.insert(0, "flags: {} → {}".format(flag_text(card.state.get("flags")), flag_text(state.get("flags"))))
        before, since = card.parts, at - card.at
        card.state, card.parts, card.edited = state, parts, edited or card.edited
        if not lines:
            return
        card.at = card.alive = at
        self.cards.move_to_end(_id(data))
        self.heat(at)
        if card.unseen:
            card.unseen = False
            lines = ["changes in between were left out; the whole card now:"] + self._whole(card)
        else:
            lines.insert(0, "{} after the change before: message={}{}".format(
                _seconds(since), _id(data), " edited=" + quote(edited)[1:-1] if edited else ""))
            lines.extend(rows(self._press(card, before, parts, at), (), LINE_CHARS))
        self.entry(card.seat() or seat, "card {} change".format(card.number), lines, card)

    def _press(self, card, before, after, at, deleted=False):
        if card.press and at - card.press[0] <= ACT_SECONDS:
            pressed = next((part for part in before if part.text("custom_id") == card.press[1]), None)
            return "pressed by the app itself, not by hand: {}".format(
                describe(pressed) if pressed else "custom_id=" + quote(card.press[1]))
        line = "likely: " + guess_button(before, after, deleted)
        if self.hand and at - self.hand[0] <= ACT_SECONDS:
            line += "; {} (id {}) came {} before".format(self.hand[1], self.hand[2] or "none", _seconds(at - self.hand[0]))
        return line

    def _on_message_delete(self, seat, data, at):
        key = _id(data)
        card = self.cards.pop(key, None)
        if card is None:
            return
        self._keep(self.settled, key)
        self.entry(card.seat() or seat, "card {} deleted".format(card.number), [
            "{} after the change before: message={}".format(_seconds(at - card.at), key),
            self._press(card, card.parts, [], at, deleted=True)], card)

    def _on_message_delete_bulk(self, seat, data, at):
        ids = data.get("ids")
        for key in ids if isinstance(ids, list) else ():
            self._on_message_delete(seat, {"id": key}, at)

    def _reaction(self, seat, data, at, added):
        key, user = _id(data.get("message_id")), _id(data.get("user_id"))
        emoji = _dict(data.get("emoji"))
        card, command = self.cards.get(key), self.command_ids.get(key)
        if card is None and command is None:
            return
        mark = (key, user, _id(emoji), str(emoji.get("name")))
        if self.reacted.get(mark, False) == added:
            return
        self._keep(self.reacted, mark, added)
        target = "card {}".format(card.number) if card else "command {}".format(command.number)
        since = at - (card.at if card else command.asked)
        who = "the game bot" if user == seat.game_id else "your account"
        fields = [text_field("emoji", emoji.get("name") or "")]
        if emoji.get("id"):
            fields.append(Field("emoji_id", _id(emoji)))
        self.entry((card or command).seat() or seat, target, rows("{} {} a reaction, {} after it:".format(
            who, "added" if added else "took away", _seconds(since)), fields + [Field("message", key)], LINE_CHARS))

    def _on_message_reaction_add(self, seat, data, at):
        self._reaction(seat, data, at, True)

    def _on_message_reaction_remove(self, seat, data, at):
        self._reaction(seat, data, at, False)

    # ---- interactions

    def _interaction(self, seat, event, data, at):
        key, nonce = _id(data), str(data.get("nonce") or "")
        if nonce in self.sent_nonces or (key and key in self.app_interactions):
            if key:
                self._keep(self.app_interactions, key, at)
            card = self.cards.get(self.sent_nonces.get(nonce, ""))
            if card is None:
                return   # the app's own rolls and clicks elsewhere
            who = "for the app's own press on card {}".format(card.number)
        else:
            self.hand = (at, event, key)
            self.heat(at)
            who = "for something pressed or sent by hand"
        fields = [Field(str(name), quote(redact_keep_ids(data[name]))[1:-1]) for name in sorted(data, key=str)
                  if isinstance(data[name], (str, int, float)) and not _SECRET_KEY_RE.search(str(name))]
        self.entry(seat, "event {}".format(event), rows(who + ":", fields, LINE_CHARS))

    def _on_interaction_create(self, seat, data, at):
        self._interaction(seat, "INTERACTION_CREATE", data, at)

    def _on_interaction_success(self, seat, data, at):
        self._interaction(seat, "INTERACTION_SUCCESS", data, at)

    def _on_interaction_failure(self, seat, data, at):
        self._interaction(seat, "INTERACTION_FAILURE", data, at)

    def _on_interaction_modal_create(self, seat, data, at):
        nonce = str(data.get("nonce") or "")
        if nonce in self.sent_nonces and self.sent_nonces[nonce] not in self.cards:
            return
        self.numbers["window"] += 1
        self.heat(at)
        fields = [Field("id", _id(data)), Field("nonce", quote(nonce)[1:-1]), text_field("title", data.get("title") or ""),
                  text_field("custom_id", data.get("custom_id") or "")]
        self.entry(seat, "window {} opened".format(self.numbers["window"]),
                   rows("with these fields to fill in:", fields, LINE_CHARS) + tree(parts_of(data), LINE_CHARS))

    def _on_app_press(self, seat, data, at):
        card = self.cards.get(data["message"])
        if card is None:
            return
        card.press = (at, data["custom_id"])
        pressed = next((part for part in card.parts if part.text("custom_id") == data["custom_id"]), None)
        self.entry(card.seat() or seat, "card {}".format(card.number), rows("the app itself presses {}".format(
            describe(pressed) if pressed else "a button"), [text_field("custom_id", data["custom_id"])] if not pressed else [], LINE_CHARS))


RECORDER = Recorder()


class Seat:
    """One account's place at the recorder. Nothing is attached to its client while it is off."""

    def __init__(self, client, game_id, log, recorder=None):
        self._client = weakref.ref(client)
        self.game_id = str(game_id)
        self.log = log
        self.recorder = recorder or RECORDER
        self.on = False
        self._taps = {}
        self._request = None

    def user_id(self):
        return _id(getattr(getattr(self._client(), "user", None), "id", None))

    def prefix(self):
        return str(getattr(self._client(), "mudae_prefix", "") or "$")

    def roll_command(self):
        return str(getattr(self._client(), "roll_command", "") or "")

    def closed(self):
        client = self._client()
        try:
            return client is None or bool(client.is_closed())
        except Exception:
            return False

    def switch(self, on):
        on = bool(on)
        client = self._client()
        if on == self.on or client is None:
            return
        try:
            if on:
                self._attach(client)
            else:
                self._detach(client)
        except Exception as error:   # another version of the library: the bot itself must not notice
            if on:
                try:
                    self._detach(client)
                except Exception:
                    pass
                self.log("buttons: recording is not possible here ({}: {})".format(error.__class__.__name__, error))
                return
        self.on = on
        self.recorder.seat_on(self, on)
        self.recorder.put(self, "SWITCH", on)

    def _attach(self, client):
        parsers = client._connection.parsers
        for event in EVENTS:
            tap = self._tap(event, parsers.get(event))
            self._taps[event] = (tap, parsers.get(event))
            parsers[event] = tap
        original = client.http.request
        note = self._note_request

        def request(route, *args, **kwargs):
            try:
                note(route, kwargs)
            except Exception:
                pass
            return original(route, *args, **kwargs)

        self._request = (request, client.http.__dict__.get("request"))
        client.http.request = request

    def _detach(self, client):
        parsers = client._connection.parsers
        for event, (tap, original) in self._taps.items():
            if parsers.get(event) is not tap:
                continue
            if original is None:
                del parsers[event]
            else:
                parsers[event] = original
        self._taps = {}
        if self._request is not None and client.http.__dict__.get("request") is self._request[0]:
            if self._request[1] is None:
                del client.http.request
            else:
                client.http.request = self._request[1]
        self._request = None

    def _tap(self, event, original):
        see = self._see

        def tap(data):
            try:
                see(event, data)
            except Exception:
                pass
            if original is not None:
                return original(data)
        return tap

    def _see(self, event, data):
        """On the event loop: is this worth a copy? Most of a busy server's messages end here."""
        if not self.on:
            return
        recorder = self.recorder
        if not isinstance(data, dict):
            return
        if event in INTERACTIONS:
            recorder.put(self, event, copy.deepcopy(data))
            return
        if event.startswith("MESSAGE_DELETE"):
            if recorder.warm():
                recorder.put(self, event, {"id": data.get("id"), "ids": data.get("ids")})
            return
        if event.startswith("MESSAGE_REACTION"):
            if recorder.warm() and (_id(data.get("user_id")) == self.game_id or recorder.is_own(_id(data.get("user_id")))):
                recorder.put(self, event, copy.deepcopy(data))
            return
        author = _id(data.get("author"))
        content = data.get("content") if isinstance(data.get("content"), str) else ""
        if author == self.game_id or (event == "MESSAGE_UPDATE" and not author):
            used = _dict(data.get("interaction_metadata")) or _dict(data.get("interaction"))
            flags = data.get("flags")
            if not (recorder.warm() or recorder.is_own(_id(used.get("user")))
                    or (isinstance(flags, int) and flags & PRIVATE_FLAG)):
                return
        elif event == "MESSAGE_UPDATE":
            return
        elif content.startswith(self.prefix()):
            if recorder.is_own(author) and str(data.get("nonce")) not in recorder.sent_nonces:
                recorder.heat()   # the answer may come before the background thread has read the command
            elif not recorder.warm():
                return
        elif not (recorder.warm() and _ANSWER_RE.match(content.strip()) and recorder.is_own(author)):
            return
        picked = {key: copy.deepcopy(data[key]) for key in _MESSAGE_KEYS if key in data}
        if isinstance(data.get("member"), dict):
            picked["member"] = {"nick": data["member"].get("nick")}
        recorder.put(self, event, picked)

    def _note_request(self, route, options):
        """What the app sends: its own commands and presses are not the player's."""
        path = getattr(route, "path", "")
        if getattr(route, "method", "") != "POST" or not (path == "/interactions" or path.endswith("/messages")):
            return
        body = options.get("json")
        if body is None:
            for item in options.get("form") or ():
                if item.get("name") == "payload_json":
                    body = json.loads(item.get("data") or item.get("value") or "{}")
        if not isinstance(body, dict):
            return
        if path != "/interactions":
            if body.get("nonce") is not None:
                self.recorder.note_sent(body["nonce"])
            self.recorder.sent_texts.append((self.user_id(), _id(route.channel_id), str(body.get("content") or ""), self.recorder.clock()))
            return
        message = _id(body.get("message_id"))
        if body.get("nonce") is not None:
            self.recorder.note_sent(body["nonce"], message)
        custom_id = _dict(body.get("data")).get("custom_id")
        if message and custom_id is not None and self.recorder.warm():
            self.recorder.put(self, "APP_PRESS", {"message": message, "custom_id": str(custom_id)})


def install(client, game_id, log, data=None):
    """Give ``client`` its seat (``client.button_record``) and switch it on when the settings say so."""
    client.button_record = Seat(client, game_id, log)
    client.button_record.switch(wanted(data))
    return client.button_record
