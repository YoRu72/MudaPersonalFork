**MudaFork v6.1.6**

### Fixed
- **«Access is denied» when saving on Windows.** A save no longer fails because the file was being read at that instant by a running account, an antivirus or a sync program. The app tries again for a moment, unlocks a read-only file, and as a last resort writes your changes straight into the file after keeping the previous version as `presets.json.bak`. This covers presets, tokens, settings and the update record; no backup copy is made of the token store.
- **A save that still cannot be done says why**: the file is open in another program or the folder is protected, with what to do about it. The new interface shows this in place of a raw error.
- **Clearing the log reports a failure** instead of losing it silently.
- **Ordinary words are no longer hidden in the log.** Only values shaped like a real token are removed by exact match; tokens, authorisation headers and webhook addresses are still always removed.
