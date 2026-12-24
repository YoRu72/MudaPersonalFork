**MudaFork v6.1.20**

### Added
- **Auto shop upgrade chooses by itself.** It reads `$shop`, sees which perks are at their maximum (their button changes to the MAX emoji), skips them and raises all the others. There is nothing to turn on perk by perk.
- **Your priority stays.** Under **Shop perk priority** the top one is bought first; move perks with the arrows. If you never move one, the perk with the fewest spheres left to its maximum comes first.
- **What it is saving for** stands right under **Save up and max the perk in one go**: the next perk, how many spheres you have and how many are still to go.
- Only want certain perks? Turn off **Let the bot choose the perks** and pick them yourself. If you had picked only some of the ten before, your choice is kept.

### Changed
- **Save up and max the perk in one go** is now right under **Auto shop upgrade**.
- The amount for perk 10 is right under its own switch, and **Spheres to keep** is right under **Alts give spheres**.
- `$shop` is read a few seconds after you turn the switch on and save, without waiting for spheres.

### Good to know
- A perk the bot cannot read is skipped and never bought; the shop is looked at again later.
- When every perk is at its maximum, the shop holds no spheres back any more.
