**MudaFork v6.1.3**

### Fixed
- **A better roll is no longer passed over.** Within one batch, the most valuable free roll gets the first available claim, whichever of your accounts rolled it. A later, weaker roll can no longer take the claim while a better one from the same batch is still claimable, and when both accounts have a claim both are used.
- **The last hour before the claim reset no longer holds good rolls back.** A roll that meets your minimum is claimed at once in that hour too; only rolls below the minimum wait for the end of the batch, and a roll whose 45 seconds have passed is skipped with a note.
- **A roll handed to another account is not lost.** If that account cannot take it at that moment, it is offered again while it can still be claimed.
- **Every roll that is not claimed says why** in the log, in one plain line.

### New
- **Use $rt for a valuable roll.** Off by default. When your claim is used and a free roll worth at least the value you set (300 ka by default) appears, the account uses $rt and claims it, once per $rt.

### Changed
- **MudaFork lives at YoRu72/MudaPersonalFork again.** Updates and downloads come from there.
