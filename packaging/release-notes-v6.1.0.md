**MudaFork v6.1.0**

### New home
- MudaFork now lives at `kawafurina/MudaFork`. Updates, releases and downloads all come from there.
- **Android: reinstall once.** The app is signed with a new key, so 6.0.4 cannot update to 6.1.0 in place. Uninstalling removes your saved profiles, so first use **Export** on each profile. Then uninstall the old app, install `MudaFork-6.1.0.apk` from the new releases page, import your profiles and enter your tokens again (exports never contain tokens). Updates after this one install in place again.

### New
- **A new interface on Android and on PC.** The same screens on both: profiles, settings, logs and updates, with a layout made for each.
- **The PC app has its own window.** `MudaFork.exe` opens the new interface in a window of its own instead of the old editor. If the window cannot open, it opens in your browser. The old editor is still there with `--classic`.
- **Stop one profile.** Each running profile has its own stop button; the others keep running.
- **Logs tagged by feature.** Each log line says which feature wrote it (claiming, kakera, giving, perk 10 and so on), and you can filter by it.
