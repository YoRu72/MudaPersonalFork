**MudaFork v6.1.18**

### Added
- **Auto shop upgrade.** Saves spheres until a shop perk can go to the top, then buys every missing level in `$shop`, one after the other. You choose the perks and their order. It is off until you turn it on under **Main & alts**.
- **Save up and max the perk in one go.** On: it waits until your spheres pay for all missing levels. Off: it buys level by level.
- **Upgrade the shop now** does it once, at a tap.
- **Spheres the shop leaves untouched**, and a switch for your side accounts.
- Home and the Dashboard show how far the saving is, for example «Shop perk 5: level 6 → 10, 84,000 of 136,000 spheres».
- **Page switches in the button record.** A line now names the arrow you pressed and the number in the footer, for example «page 1/3190 → 2/3190», and the right button when the last spheres turn a whole shop grey.

### Fixed
- **Perk 10 reads the names on the next pages** of `$mmz-` also when the footer shows only the number, like «2 / 7».
- **A `$tu` answer is no longer taken for a refusal** when it arrives in the middle of a kakera or sphere give or a shop upgrade.

### Good to know
- While it saves, perk 10 and sphere giving only use what is left over.
- Each level counts as bought only when the shop card itself shows it. If anything looks different from usual, it stops, says why in the logs and tries again later.
- It never opens the shop during rolls, claims or sphere games.
