# RAM v1.3.9 — risky-settings audit + one-click safe settings

Prompted by a config audit of a settings.json that had multi-instance, anti-AFK, the 773 fix and raised CPU priority all switched ON. Those options are OFF by default in RAM — they had been enabled manually, the way old tutorials instruct — but RAM honored them silently. Now:

- **Audit at startup and on every save:** any risky option still enabled produces a plain-language warning in the Activity log saying what the risk is.
- **Apply safe settings** (Settings → Advanced, and in the Windows section): one click turns OFF multi-instance, anti-AFK, input mirroring and the 773 fix and resets CPU priority to normal. Your Singapore route is deliberately left unchanged — in Vietnam roblox.com is IP-blocked, so there is no bare-IP path; instead the custom proxy panel now warns that shared/datacenter exits can link every account using them, and recommends a stable SG exit you control (your own VPS or a reputable VPN Singapore server), never toggled mid-session.

Two clarifications from that same audit, since they are easy to confuse: `Downloads\Roblox.Account.Manager.3.7.2\RAMSettings.ini` belongs to the old third-party RAM 3.7.2, not this app — this app never reads it. And third-party DLLs such as `Frost-Module.dll` are executor/injection modules that RAM never loads; running them on accounts you care about is by far the largest ban risk in that picture, and no account-manager setting can offset it.
