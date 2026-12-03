**MudaFork v6.1.6**

### Fixed
- **A wished card is claimed by the account that wished it.** Before, an alt could take the job of claiming the main's wish, and when its click did not land nobody else tried, so the card was lost. Now one account is chosen for each wished card, whoever rolled it: the account that wished it with a free claim, then with its own $rt, then any other account with a free claim, then one whose $rt settings allow it. If a click is not confirmed and the card is still free, the next account tries.
- **A wished card is claimed while the account is in the middle of its rolls.**
- **Cards rolled by other players that several accounts may snipe** are shared the same way, one account at a time, a free claim before $rt.
- **A $rt in one server no longer changes the state of a profile on another server.**
- **The log shows a retry's real value** instead of «0 ka», and says why when no account can claim a wished card.
- **«Access is denied» when saving on Windows.** A save no longer fails because the file was being read at that instant by a running account, an antivirus or a sync program. The app tries again for a moment, unlocks a read-only file, and as a last resort writes your changes straight into the file after keeping the previous version as `presets.json.bak`. This covers presets, tokens, settings and the update record; no backup copy is made of the token store.
- **A save that still cannot be done says why**: the file is open in another program or the folder is protected, with what to do about it. The new interface shows this in place of a raw error.
- **Clearing the log reports a failure** instead of losing it silently.
- **Ordinary words are no longer hidden in the log.** Only values shaped like a real token are removed by exact match; tokens, authorisation headers and webhook addresses are still always removed.
