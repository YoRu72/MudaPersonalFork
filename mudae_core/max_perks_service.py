"""Joins «Max perks» (``max_perks``) to one running account, the way ``shop_service`` does it for the shop."""

from .max_perks import MaxPerksSettings, MaxPerksUpgrader
from .shop_service import UpgradeService

SETTING_KEYS = frozenset({
    "auto_max_perks", "side_max_perks", "max_perks_min_spheres", "max_perks_list", "max_perks_steps",
    "max_perks_keep_spheres",
    "max_perks_daily_cap", "account_role",
})


class MaxPerksService(UpgradeService):
    """``client.max_perks``. ``perk10_first()`` says whether perk 10 is about to run: it goes first."""

    LABEL = "Max perks"
    BUTTON = "Maximize perks now"
    SIDE_SWITCH = "side_max_perks"
    NOT_FOR_SIDES = "this alt does not maximize perks (turn on «Let side accounts maximize perks too»)"

    def __init__(self, client, *, store, send, click, perk10_first, **joints):
        super().__init__(client, **joints)
        self._perk10_first = perk10_first
        self._now_round = getattr(client, "max_perks_now_round", 0)
        self.upgrader = MaxPerksUpgrader(key=client._totals_key, store=store, send=send, click=click,
                                         wait=self._delay, log=self._log)

    def settings(self) -> MaxPerksSettings:
        client = self.client
        return MaxPerksSettings.from_preset({
            "auto_max_perks": self._switched_on(getattr(client, "auto_max_perks", False)),
            "max_perks_min_spheres": getattr(client, "max_perks_min_spheres", None),
            "max_perks_list": getattr(client, "max_perks_list", None),
            "max_perks_steps": getattr(client, "max_perks_steps", None),
            "max_perks_keep_spheres": getattr(client, "max_perks_keep_spheres", None),
            "max_perks_daily_cap": getattr(client, "max_perks_daily_cap", None),
        })

    def settings_changed(self, changed):
        """After a saved profile was applied: look at once, and see a press of «Maximize perks now»."""
        if changed & SETTING_KEYS:
            self.upgrader.settings_changed()
            self.schedule("settings changed")
        pressed, self._now_round = self._now_round, getattr(self.client, "max_perks_now_round", 0)
        if self._now_round > pressed:
            self.client.loop.create_task(self.run_now())

    def _wait_to_start(self):
        return self._busy() or ("perk 10 goes first" if self._perk10_first() else None)

    def _by_itself(self, channel):
        return self._run(self.upgrader.maybe_upgrade, channel)

    def _by_hand(self, channel, allowed):
        return self._run(self.upgrader.upgrade_now, channel, allowed_reason=allowed)

    def _run(self, start, channel, **more):
        started = []

        def settings():
            started.append(self.settings())
            return started[-1]

        def busy():
            # A run keeps to the settings it started with; other ones end it before the next step.
            # A press that still waits has none yet: it takes those of the moment it starts.
            return self._busy() or ("the settings changed" if started and self.settings() != started[-1] else None)
        return start(channel, settings, own_id=str(getattr(self.client.user, "id", "") or ""),
                     totals=self.client.shop.spheres_left, busy=busy, **more, **self._account())

    @staticmethod
    def _bought(outcome):
        return outcome.status == "upgraded"

    def on_message(self, message, text):
        if self.upgrader.active or self.upgrader.reader.active:
            self.upgrader.on_message(message, text)
