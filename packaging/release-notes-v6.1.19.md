**MudaFork v6.1.19**

### Added
- **Maximize characters' perks.** Reads `$mmz=` or `$mmz-` (your choice), works out what each character still misses up to 30,000, writes one `$oiall` with as many characters as your spheres reach, and answers `yes`. The first ones are finished, the last one gets the rest. It is off until you turn it on under **Main & alts**.
- **When spheres reach this amount or more.** It starts by itself from this number of free spheres, 30,000 at first.
- **Maximize perks now** does it once, at a tap, with any amount.
- **Spheres to leave untouched**, how many runs a day, and a switch for your side accounts.
- The log says how much each character got and how much is left to go.

### Fixed
- **Pausing or stopping is no longer missed** when it comes at the same moment as an answer during perk 10, a give or the loot commands.
- **Two accounts in one channel take turns** when both upgrade characters, so one never reads the other's question.

### Good to know
- Before it answers `yes` it checks the amount and the names in the question. If something does not fit, it answers `n` and says why in the logs.
- Spheres saved for the shop are never used, and perk 10 comes first when both are due.
- An alt that maximizes its own characters keeps its spheres instead of giving them to the main.
