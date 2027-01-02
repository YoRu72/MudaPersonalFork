**MudaFork v6.1.22**

### Added
- **Shop perks are one clear list.** Each perk shows its place, what it gives, its level and, when you choose yourself, arrows and an On/Off switch in the same row.
- **Each alt's shop has its own line** under «Save up» while the alts' shop is on.
- Rolls with `$wb`, `$hb` and `$mb`.

### Changed
- Much less memory on big servers.
- A lost connection is retried with growing pauses, up to 5 minutes, instead of giving up.
- Today's uses of a sphere game are played even while the game waits for its stack.
- Chaos keys are remembered for characters whose key count is hidden.

### Fixed
- After the claim reset, the first round's minimum counts at once, so a fresh claim is not spent on a weak roll.
- A rolls-only key limit pause is no longer taken for a stall.
- Sleep times are saved on Android.
- A bot that starts very quickly no longer stays on «starting» while it is running.
- Portuguese texts for the claim reset, the marriage notice and `$us` are read, and so are harem titles without an apostrophe.

Most of the fixes come from MudaRemote 5.3.18 to 5.3.24.
