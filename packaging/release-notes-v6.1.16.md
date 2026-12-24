**MudaFork v6.1.16**

### Added
- **Record button presses.** After a command you type yourself (`$shop`, `$op`, …) the log writes down the whole card with every button, each later change of it, the replies, and which button was probably pressed. Nothing is sent, and it is off until you turn it on.
- **Turn it on:** Settings → at the top pick the profile whose account you use in Discord → Advanced → Expert Log Categories, add `buttons`, save. Leave the account running.
- **Then press:** type `$shop` in Discord (a card opened before does not count) and press its buttons one by one, a few seconds apart.
- **Send it:** Logs → search `buttons` → export. Tokens are hidden. A switch for this on the Logs page comes with the next app version.
- **Before «Restore bundled»** take `buttons` out of the list again: older engines do not know the word and refuse the profile.
