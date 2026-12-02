**MudaFork v6.1.5**

### Fixed
- **A good roll of one alt is claimed by another alt that has a claim.** This now works in every mode, not only Smart: when the roller and the main cannot claim, the other alts are asked. It also works when the main is not running or rolls in another channel, and with only «Alts claim good rolls made by the main» turned on.
- **Key mode with the last-hour rule no longer blocks a hand-off.** An account that was holding low rolls for the end of its batch refused every roll offered to it until the 45 seconds were over. It now refuses only when it holds a roll worth at least as much.
- **A free claim is always used before $rt.** No account spends $rt on a roll while another account of the profile still has a claim for it.
- **$rt works between all accounts.** When nobody has a claim, one account whose own $rt settings allow that card uses $rt and claims it: an alt for another alt, an alt for the main, or the main for an alt. Only one account ever acts on one card. «$rt only on own rolls» still keeps an account's $rt for its own rolls.
- **One plain line when nobody can take a good roll**, with each account's reason, instead of several scattered lines.

### Changed
- **The two older modes say what they now do**: another alt takes what nobody else can.
- Sharing between accounts needs at least one of «Main claims good rolls made by its alts» / «Alts claim good rolls made by the main» turned on.
