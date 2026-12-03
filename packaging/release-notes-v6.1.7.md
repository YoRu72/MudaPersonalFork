**MudaFork v6.1.7**

### Fixed
- **«Claim the best roll when nothing meets the minimum» decides in time.** It used to wait for the end of the rolls, and with a long batch the best roll had already expired, so a weaker one was taken or none. It now holds the best roll, replaces it when a better one comes, and at the roll's last moment claims it unless more rolls are still to come than it has already beaten.
- **The last round is recognised more surely.** A later batch must be certain to finish before the claim reset to count; extra rolls from $rolls or $us are counted; and when the reset time is not known the app asks for it with $tu instead of giving up. In the last hour the claim is used rather than lost.
- **Every account with a claim takes a roll in the last round.** After the first claim, each other account of the profile that still has a claim takes the next best roll; no card is taken twice. A free claim always goes before $rt.
- **Key mode no longer cancels the round** when the account that rolled a good card could not claim it; another account takes it.
- **One line per round in the log**: what was claimed and why, or why nothing was, with the reason.
