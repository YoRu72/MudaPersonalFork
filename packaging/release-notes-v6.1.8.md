**MudaFork v6.1.8**

### Fixed
- **An account no longer goes silent for hours with rolls waiting.** When a roll batch ran across the roll reset and Mudae did not answer `$rolls`, the account waited for a `$tu` that it was itself holding back, and did nothing until someone typed `$tu` by hand. The check is now sent at once.
- **Every wait for `$tu` has a time limit.** A missing reply gives one line in the log («No reply to $tu after …; trying again in …») and the app tries again.
- **Each account watches its own loop.** If an account with rolling on makes no progress for 10 minutes past the time it announced, its loop is restarted alone, with a fresh `$tu`; the other accounts are not touched. Normal quiet waits (waiting for a claim, a set start time, paused, inactive hours) do not count.
