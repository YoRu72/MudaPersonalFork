**MudaFork v6.1.16**

### Added
- **Record button presses, a switch on the Logs page.** It writes to the log what buttons do. Off until you turn it on; nothing extra is sent to Discord and tokens are hidden.
- **How:** Logs → turn on «Record button presses» → keep the account running → type a command like `$shop` in Discord yourself (a card opened before does not count) → press its buttons one by one, a few seconds apart → Logs → export from the same box («Export mine» leaves out what the bot pressed).
- **Your own presses:** the whole card with every button, each later change of it, the replies, and which button it was.
- **Every other press, the bot's own included:** one line with the account, the character or card, the button, and how it ended: accepted, refused with Mudae's words, failed or no answer, with the time it took. «Export all» has these too.
- Only took the code update, without the new app? Settings → Advanced → Expert Log Categories, add `buttons` (and take it out before «Restore bundled»).
