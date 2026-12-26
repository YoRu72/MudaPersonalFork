**MudaFork v6.1.21**

### Added
- **`$us 100`.** Auto `$us` now asks for up to 100 saved rolls in one command instead of 20. Change it under **Saved Rolls per $us Command** (1-100, default 100).
- **Leftovers are used.** When Mudae says «You don't have enough rolls stacked!», the bot sends `$lk`, reads how many are left and uses those.
- **Sphere games can wait for a full stack.** `$oh`, `$oc`, `$oq` and `$ot` each have a switch **Wait Until Enough Uses Are Stacked** and a number (1-25). The game is played once that many are stacked. Off by default.
- **Max perks: Hybrid.** Finishes the upgraded characters first, then spends the rest on characters without any upgrade, in one run.
- **Max perks: Without perk 10.** Reads `$mmz-10`.
- **Max perks: Your own steps.** Write any `$mm…` lists that show spheres, in the order you want, and move them up or down. After a list you can add `| upgraded`, `| new`, `| max 5` (characters) or `| stop` (later steps only if this one finds nobody).

### Changed
- Up to 25 uses of a sphere game go into one command instead of 10. If Mudae shows no board for that, the bot goes back to 10.
- **Max perks: Characters to take** uses Mudae's new list. **Upgraded, not maxed yet** reads `$mmz%-z=` and **Not upgraded at all** reads `$mmz-`. Your saved choice stays.

### Fixed
- An empty `$mmz-` list («(No results)») was taken for a character, so Perk 10 kept sending an `$oi` that Mudae refused.
- The line «Total invested» above a list is no longer read as a character.
- Harem give no longer tries to give page 1 of an empty harem.
- Page counts written with a comma («Page 1 / 1,002») are read whole.

### Good to know
- With no hourly limit set, one `$us` can now bring 100 rolls, so Lurker's panic rolling starts earlier to fit them in.
- A game that waits also counts and plays its stored uses, even with **Daily Uses Only** on.
- Perk 10 does not wait for a game that is still stacking.
