**MudaFork v6.1.21**

### Added
- **`$us 100`.** Auto `$us` now asks for up to 100 saved rolls in one command instead of 20. Change it under **Saved Rolls per $us Command** (1-100, default 100).
- **Leftovers are used.** When Mudae says «You don't have enough rolls stacked!», the bot sends `$lk`, reads how many are left and uses those.
- **Sphere games can wait for a full stack.** `$oh`, `$oc`, `$oq` and `$ot` each have a switch **Wait Until Enough Uses Are Stacked** and a number (1-25). The game is played once that many are stacked. Off by default.
- **Max perks: Hybrid.** Finishes the upgraded characters first, then spends the rest on characters without any upgrade, in one run.
- **Max perks: Without perk 10.** Reads `$mmz-10`.
- **Max perks: add your own.** Type any `$mm…` list that shows spheres; it joins the choices, so you can pick or remove it.

### Android app
- **Home** starts with how many profiles run and **Stop all** / **Start all**. Each card has buttons for its settings and its own logs, and rolls, claim and next refresh are easier to read.
- **Settings** starts with the search and the sections. Tokens are one line, **Accounts and tokens**; tap it to open them.
- **Long sections are in groups**, such as Give kakera, Perk 10 and Shop, with a bar on top to jump between them. Long explanations show three lines and **Show more**.
- **Logs** show more lines at once. **Record button presses** is the round button on top. The list stays where you scrolled; **Follow new lines** brings you back.
- Back returns to the place you left, not to the top.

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
