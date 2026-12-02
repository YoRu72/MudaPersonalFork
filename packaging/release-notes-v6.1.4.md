**MudaFork v6.1.4**

### Fixed
- **The kakera wait is read correctly from a Portuguese or French $tu.** The wait is taken from its own line, so the app no longer reads a later line by mistake.
- **A command you send by hand in the preset's command channel is seen from the start**, before the app has finished finding that channel.

### New
- **Start or stop one account by itself.** On Home, every account of a profile (the main and each alt) has its own button, so one account can run or rest while the others keep their state. The profile shows how many of its accounts are running, for example «1 of 3 running». «Start all», «Stop all» and the profile's own Start and Stop work as before.
- **When the main is stopped and its alts keep running**, the log says once what waits until the main runs again.
