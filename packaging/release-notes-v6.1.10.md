**MudaFork v6.1.10**

### Fixed
- **Perk 10 now upgrades on small accounts.** A `$mmz-` list that fits on one page has no page line at its foot, and the app took it for no list at all: the account sent `$mmz-`, waited, then gave up with «no $mmz- list of this account arrived in time». Such a list is now read as a single page, so the `$oic` upgrade follows. This is what stopped «Let side accounts upgrade too» on alts.
- A list that arrives as a reply to the account's own `$mmz-`, or that Mudae fills in a moment later, is taken as well. Another member's list is still never used.
- A whole upgrade run can no longer hold the account longer than 15 minutes.

### Improved
- **The log tells each step of the upgrade:** `$mmz-` sent, the list taken with its count, each `$oic` sent. When a list is seen but not taken, one line says why.
