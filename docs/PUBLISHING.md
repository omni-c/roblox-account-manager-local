# Publishing checklist

Everything the repository itself can carry is already in it. The rest are
settings on github.com that need an owner account with admin rights — the
Arena integration token is read/write on code and releases but **not** on
repository settings (`HTTP 403: Resource not accessible by integration`).

## 1. Make the repository public

`Settings → General → Danger Zone → Change repository visibility → Public`,
then confirm. Nothing in the tree is a secret: no cookies, keys, tokens or
binaries are committed (the secret-pattern step in CI enforces that on every
push), and `accounts.json` lives in `%LOCALAPPDATA%` on the user's machine.

Check before flipping the switch:

- `git status` is clean and `main`/the working branch hold no `.env` or
  `image-search/` folder.
- The release page has exactly one release (`v1.0.0`) with four assets.

## 2. Repository description (copy/paste)

> Free open-source Roblox account manager for Windows: encrypted cookies
> (DPAPI), session checker, multi-account launcher, VPN-stable re-login and a
> running-sessions view. Unofficial; not affiliated with Roblox.

## 3. Topics (copy/paste — 17 of GitHub's 20)

```
roblox-account-manager  roblox  roblox-cookie  roblox-multi-account
roblox-launcher  account-manager  cookie-manager  session-manager
multi-instance  dpapi  python  tkinter  desktop-app  windows  gaming-tools
security-tools  opensource
```

## 4. Social preview

`Settings → General → Social preview → Upload an image`. A 1280×640 PNG of the
dashboard on the glass-blue backdrop is enough; images are not stored in this
repository (the design is drawn by Tk, and a screenshot is a screenshot, not an
asset the app loads).

## 5. Optional, in this order of value

1. **GitHub Pages** for `README.md`-adjacent docs: `Settings → Pages → Deploy
   from branch → main / docs`. A rendered page is indexable by search engines;
   a repository README is not, beyond the repo page itself.
2. **Pin the repository** on the profile and link it from any profile README.
3. **Release notes keywords.** The assets keep `Roblox Account Manager` and the
   version in the filename, which is how release download pages get indexed.
4. **Do not** buy stars, spam issues or duplicate the repository — GitHub
   demotes that, and it is the fastest way to lose the account.

## What not to promise

Ranking is not controllable from inside a repository. On-page work (name,
description, topics, keyword-rich README, one coherent release) helps a
repository be *found* by GitHub search and by search engines crawling it; it
cannot guarantee a first-place result for "Roblox account manager", a query
dominated by established sites. Anyone promising that is guessing.
