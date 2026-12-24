**MudaFork v6.1.17**

### Fixed
- **One `$tu` an hour.** Each account sends one `$tu` after the hourly rolls reset and counts the rest of the hour itself: rolls, `$us`, `$rolls`, claims, kakera power, `$dk`. No second one after a batch, a reconnect or an app restart. Only when Mudae did not answer at all is it tried once more. Your own check by hand always goes out.
- **`$us` and `$rolls` without a tick.** When Mudae's ✅ does not show, the rolls are simply tried, instead of asking `$tu` and starting over. When there is nothing left to use, it waits a few hours before the next try.
- **`$rt` without a tick no longer loses the character.** The claim is tried, and Mudae's answer tells.
- **A quieter log.** One line says why a `$tu` goes out, and one a day says how many were sent.

### Added
- **The reset is followed when a server changes it.** After `$setinterval`, `$shifthour`, `$setclaim` or `$setrolls` the new times are learnt from Mudae's own words, without extra `$tu`. The log says it once: «Rolls now reset at :42 (was :09).»
- **From the original, up to 5.3.17:** every account clicks the free event cards, not only one of them; a scheduled `$dk` goes out on time by your own clock; Light and Dark Kakera are read in every language of Mudae and wishes in Brazilian Portuguese; sphere colours you turned off stay off; the log says which setting held `$rolls` back; a delay range for the chat message after a snipe.
