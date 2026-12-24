"""Joins the shop upgrade (``shop_upgrade``) to one running account.

The bot file only calls in: a line where the stock changes, where messages,
edits and reactions arrive, and where other work asks whether the account is
busy. Everything the shop needs from the bot is handed in once.
"""

import asyncio

from .account_roles import ROLE_SIDE, account_role_for, perk10_enabled, side_kind_for
from .component_cards import FLAG_COMPONENTS_V2, RawButtonPress, RawMessages, fetch_raw, raw_of
from .shop_upgrade import ShopSettings, ShopUpgrader, SpheresAboveReserve

SETTING_KEYS = frozenset({"auto_shop", "side_shop", "shop_perks", "shop_save_up", "shop_keep_spheres"})
RUN_WAIT_SECONDS = 180.0
RUN_POLL_SECONDS = 3.0
SETTLE_SECONDS = 4.0
MAKE_WAY_SECONDS = 90.0


class ShopService:
    """``client.shop``: when a run is due, what it may spend, and what the others may spend meanwhile."""

    def __init__(self, client, *, bot_id, store, send, click, delay, log, channel, own_names, games, busy, spent):
        self.client = client
        self.bot_id = int(bot_id)
        self._delay = delay
        self._log = log
        self._channel = channel
        self._own_names = own_names
        self._games = games
        self._others_busy = busy
        self._spent = spent
        self._asking = False
        self._rolls_wait = 0
        self._task = None
        self._last_skip = None
        self._now_round = getattr(client, "shop_now_round", 0)
        self.raw = RawMessages(bot_id)
        self.raw.attach(client)
        self.upgrader = ShopUpgrader(
            key=client._totals_key, store=store, own_id=lambda: str(getattr(client.user, "id", "") or ""),
            send=send, press=lambda channel, data, custom_id: click(RawButtonPress(client, channel, data, custom_id)),
            read=self._read, wait=delay, log=log)
        # The account's totals as perk 10 and sphere giving may use them: without what the shop saves.
        self.spheres_left = SpheresAboveReserve(client.account_totals, self._reserved)
        self.spheres_to_give = SpheresAboveReserve(client.account_totals, lambda: self._reserved(giving=True))

    # -- settings ------------------------------------------------------------
    def _switched_on(self, auto) -> bool:
        client = self.client
        return perk10_enabled(account_role_for(client), side_kind_for(client), auto, bool(getattr(client, "side_shop", False)))

    def settings(self) -> ShopSettings:
        client = self.client
        keep = getattr(client, "shop_keep_spheres", 0)
        if account_role_for(client) == ROLE_SIDE:
            keep = max(keep, getattr(client, "spheres_keep", 0) or 0)
        return ShopSettings.from_preset({
            "auto_shop": self._switched_on(getattr(client, "auto_shop", False)),
            "shop_perks": getattr(client, "shop_perks", ()),
            "shop_save_up": getattr(client, "shop_save_up", True),
            "shop_keep_spheres": keep,
        })

    def _reserved(self, giving=False):
        held = self.upgrader.reserved(self.settings())
        # A give leaves «Spheres to keep on this account» by itself; it is not to be left twice.
        return max(0, held - (getattr(self.client, "spheres_keep", 0) or 0)) if giving and held else held

    def settings_changed(self, changed):
        """After a saved profile was applied: start at once, and see a press of «Upgrade the shop now»."""
        if changed & SETTING_KEYS or "account_role" in changed:
            self.upgrader.end_pause()
            self.refresh()
            self.schedule("settings changed")
        pressed, self._now_round = self._now_round, getattr(self.client, "shop_now_round", 0)
        if self._now_round > pressed:
            self.client.loop.create_task(self.run_now())

    def refresh(self):
        """The line on the account follows every change of the stock."""
        try:
            self.upgrader.show(self.settings(), self.client.account_totals.spheres)
        except OSError as exc:
            self._log("Shop: the account's line could not be saved ({}).".format(type(exc).__name__), "DEBUG")

    # -- who waits for whom ----------------------------------------------------
    @property
    def holds(self) -> bool:
        """The shop is open: rolls, gives and perk 10 wait."""
        return self.upgrader.active and not self._asking

    async def make_way(self) -> bool:
        """Called before a batch of rolls: an open shop stops before its next press. False: it is still open."""
        self._rolls_wait += 1
        try:
            waited = 0.0
            while self.upgrader.active:
                if waited >= MAKE_WAY_SECONDS or not await self._delay(0.5):
                    return False
                waited += 0.5
            return True
        finally:
            self._rolls_wait -= 1

    def _busy(self):
        if self._rolls_wait:
            return "rolls are due"
        # The bot's own answer to «is this account busy» counts the open shop; not for the shop itself.
        self._asking = True
        try:
            return self._others_busy()
        finally:
            self._asking = False

    # -- runs --------------------------------------------------------------------
    def schedule(self, reason):
        if not self.settings().enabled or self.upgrader.active or self._task is not None:
            return
        self._task = self.client.loop.create_task(self.run(reason))

    async def run(self, reason):
        try:
            waited = 0.0
            while self._busy() is not None and waited < RUN_WAIT_SECONDS:
                if not await self._delay(RUN_POLL_SECONDS):
                    return
                waited += RUN_POLL_SECONDS
            if not await self._delay(SETTLE_SECONDS):
                return
            channel = await self._channel()
            if channel is None:
                return
            waited = 0.0
            while self.upgrader.others_shop(channel.id) and waited < RUN_WAIT_SECONDS:
                if not await self._delay(RUN_POLL_SECONDS):
                    return
                waited += RUN_POLL_SECONDS
            outcome = await self.upgrader.maybe_upgrade(channel, self.settings, busy=self._busy, **self._account())
            if outcome.status == "skipped":
                if outcome.reason != self._last_skip:
                    self._last_skip = outcome.reason
                    self._log("Shop waits: {} ({}).".format(outcome.reason, reason), "DEBUG")
                return
            self._last_skip = None
            if outcome.bought:
                self._spent()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._log("Shop error: {}".format(exc), "ERROR")
        finally:
            self._task = None

    async def run_now(self):
        """«Upgrade the shop now»: works with the switch off; an alt needs «Let side accounts upgrade the shop too»."""
        def allowed():
            return None if self._switched_on(True) else (
                "this alt does not use the shop (turn on «Let side accounts upgrade the shop too»)")
        try:
            channel = await self._channel() if allowed() is None else None
            if allowed() is None and channel is None:
                self._log("Shop «Upgrade the shop now»: not run — no command channel.", "WARN")
                return
            outcome = await self.upgrader.upgrade_now(
                channel, self.settings, allowed=allowed, busy=self._busy, **self._account())
            if outcome.status == "ignored":
                self._log("Shop «Upgrade the shop now»: press ignored — {}.".format(outcome.reason), "INFO")
                return
            if outcome.bought:
                self._spent()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._log("Shop error: {}".format(exc), "ERROR")

    def _account(self):
        return {"own_names": [name for name in self._own_names() if name], "totals": self.client.account_totals,
                "prefix": self.client.mudae_prefix, "games": self._games}

    # -- messages ------------------------------------------------------------------
    async def _read(self, message):
        data = self.raw.get(message.id)
        if data is None and getattr(getattr(message, "flags", None), "value", 0) & FLAG_COMPONENTS_V2:
            return await fetch_raw(self.client, message.channel.id, message.id)
        return data if data is not None else raw_of(message)

    def on_message(self, message):
        from_bot = getattr(message.author, "id", None) == self.bot_id
        if self.upgrader.wants(message, from_bot, self.client.mudae_prefix):
            self.client.loop.create_task(self.upgrader.on_message(message))

    def on_raw_edit(self, payload):
        data = getattr(payload, "data", None)
        author = (data.get("author") or {}).get("id") if isinstance(data, dict) else None
        if author is not None and str(author) != str(self.bot_id):
            return
        if self.upgrader.on_edit(getattr(payload, "message_id", None), data, self.client.account_totals):
            self.refresh()
