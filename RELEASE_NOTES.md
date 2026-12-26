# RAM v1.3.3 — learned from other Roblox account managers

RAM was compared against the other public Roblox account managers — the original **ic3w0lf22 RAM**, **RoALT**, and **Evanovar RAM** — and the most sensible ideas were adopted:

- **Multi-instance is now OFF by default** on new installs. The original RAM also made this choice after a Byfron anti-cheat developer warned that multiple clients can be treated as malicious behaviour. If you had already turned it on, your saved choice is untouched — check Settings → Advanced.
- **MAIN account protection:** mark your main account in its details panel ("Mark as main account") and the bulk **Select visible** button will skip it, so a batch launch/check can never grab it by accident. You can still click it manually. (RoALT's safeguard.)
- **Age dots:** accounts not launched or checked for 20+ days show a yellow dot, 40+ days red — a nudge to re-check long-idle sessions before trusting them. (From the original RAM.)
- **Discord alerts (optional, off by default):** get a ping in your own Discord channel when a session is confirmed expired or a launch fails. Settings → Discord alerts. Only the event text and account name are sent — never cookies, and the webhook URL never leaves your PC's settings file.
- **Encrypted vault backup:** Export/Import vault backup buttons write/read a DPAPI-encrypted backup of your accounts (usable only on the same PC and Windows user). Import merges and skips duplicates — it never overwrites an existing cookie silently. If DPAPI is unavailable, export is refused rather than writing readable data.

Honest limits, unchanged: this release cannot unban any account, and no account manager can promise ban immunity — multi-instance use, automation features, shared public proxy exits, and many-accounts-one-machine patterns carry their own risk with Roblox regardless of tool. What v1.3.3 does is narrow RAM's own footprint further (launches write no Roblox files since v1.3.2, multi-instance now opt-in) and add the guardrails the community's tools converged on. For accounts you care about, prefer your own private VPN/proxy over the public Singapore auto pool.
