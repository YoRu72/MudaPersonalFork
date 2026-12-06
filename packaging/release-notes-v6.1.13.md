**MudaFork v6.1.13**

### Fixed
- **The main token can be replaced and erased.** Saving a new main token now replaces the old one; before, the old main was kept as the first side account, so clearing the new one brought it back. A token you are typing is no longer wiped while the list refreshes, and erasing a shown main token asks before clearing it.

### Added
- **Accounts named after their Discord username.** After an account's first login, its token chip and account row show its Discord username instead of the last characters of the token. A replaced token drops its old name; the token itself is never shown or logged next to the name.
