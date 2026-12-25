# RAM v1.2.0 — Session maintenance that no longer fires all at once (and never guesses "expired")

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

The session-expired bug has been gone for several releases — an account is only marked expired on authoritative proof against the exact stored cookie, never on a network error. v1.2.0 deep-audits that whole path once more and fixes what was actually still weak: **timing**. Turning maintenance on (or importing many accounts) used to fire every due account within seconds, failures retried on a flat 15-minute clock, and an inconclusive maintenance hiccup could block a launch that would have worked fine. Now:

- **Maintenance is spread out per account.** First-ever maintenance is staggered deterministically across the 6-hour window by account id, recurring due times carry a small stable offset per account, and the worker spaces accounts with jittered waits — no startup thundering herd, and cohorts stay de-synchronized cycle after cycle.
- **Failures back off sensibly.** Rate-limited (429) → wait 45 minutes; network failure → 30 minutes; other → 15 minutes. The shared retry path now also understands the HTTP-date form of `Retry-After` (not just seconds), honoring it up to 15 s.
- **An inconclusive check never blocks a launch.** If maintenance at launch hits a network blip, 429 or 5xx, RAM now launches with your stored session and lets the ticket flow report any real auth problem. Only a confirmed rejection of your exact cookie stops the launch — and only that same proof ever marks an account "expired". Everything else keeps your last-known status.
- **Less metronome, everywhere.** Launch-queue delays jitter around your setting, and anti-AFK pulses space out with jittered gaps instead of a fixed 50 ms.

To be straight with you: this is about not hammering Roblox's auth endpoints in uniform bursts and not mislabeling network trouble as expiry. It is **not** ban protection — no tool can promise that, RAM never hides or disguises anything it does, and accounts used with any automation always carry some risk. RAM will never mark you logged-out because a proxy hiccuped, though; that's a promise it can keep.

Everything else is unchanged from v1.1.1: settings files are only touched on a real value change, the state-based Input link, and the four release assets (single-file EXE that runs right after download, plus the onedir ZIP, for x64 and ARM64).
