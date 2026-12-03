**MudaFork v6.1.9**

### New
- **The roll reset minute is found and set by itself.** From the time of Mudae's `$tu` reply and the «rolls reset in … min» it states, the app works out the minute of the hour at which rolls refill, narrows it over the next replies, and saves it into the profile once two readings agree. Each server has its own minute. A value typed by hand is corrected only after three readings disagree with it; the switch «Detect automatically» turns this off.
- **Fast setup also sends `$setfooter` and `$perstogglebutton 2`**, after the settings message. Each command is marked when sent, so an interrupted setup sends only what is missing. Accounts that already finished Fast setup get the two commands with «Send again».
- **Smarter `$oc`.** Before the red sphere is found, each click is chosen from the exact chance of every cell given the colours already shown. After the red, the remaining clicks take orange first, then yellow, then the rest; your own reward order still wins when you set one. One line per game in the log tells the clicks, the colours and whether the red was found.
