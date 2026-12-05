**MudaFork v6.1.12**

### Fixed
- **Memory no longer grows over long runs.** The table of pending button interactions is now capped and old entries are dropped; it used to keep every entry for the whole session.
- **Auto-divorce waits for the game's answer** before moving to the next character, so a slow reply no longer makes it skip or repeat one.
- **More hand-typed commands are noticed from any channel of the bot's server,** so the app does not repeat a command you already sent yourself.

### Added
- **An hourly memory line in the log** (process memory and the size of the main tables), to make a leak easy to spot from an exported log.
