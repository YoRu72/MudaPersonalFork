**MudaFork v6.1.11**

### Fixed
- **Alts can upgrade perk 10 while the main does not.** «Auto perk 10» now governs the main account only, and «Let side accounts upgrade too» governs the alts by itself. Before, turning the first one off stopped every account. The minimum spheres and the daily cap stay visible, since alts use them too.
- **Sphere results are counted only from the account's own game.** With several accounts playing in one channel, another account's result could change this account's sphere count.
- **A scheduled `$dk` is sent on time,** also while a roll-count check is waiting, and it is tried again after a `$tu` that showed it on cooldown.
- **A shared roll reset is taken only from the server the bot rolls in.**
- **A `$tu` typed by hand is read from any channel of the bot's server,** so the app does not send a second one.
- **A perk 10 question addressed to another player is never answered.**
- **A running perk 10 pass stops between commands when its switch is turned off.**
- When the emoji artwork folder cannot be written, the app says so once and stops retrying on every roll.
