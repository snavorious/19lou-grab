# 19lou-grab

An ArchiveTeam-style warrior pipeline for [19lou.com](https://www.19lou.com/)
(杭州19楼), a Hangzhou-founded regional lifestyle forum network that
expanded to roughly 40 Chinese cities at its peak before the usual
WeChat-groups/short-video squeeze every forum of this era has faced.

## Why this, why now

Every individual thread page serves a JS redirect stub to any request
that doesn't already carry one specific cookie -- confirmed live, the
cookie's name and value (`_Z3nY0d4C_=37XgPK9h`) are hardcoded in plain
text right in the stub's own `<script>` block, not computed from anything
secret or session-specific:

```html
SetCookie("_Z3nY0d4C_","37XgPK9h",365,"/",domain);
document.location.href=redirectUrl
```

A plain, non-JS crawler like ArchiveBot's wget-lua can never execute that
script or follow the resulting redirect. Confirmed independently via
[archive.fart.website](https://archive.fart.website/) (the ArchiveBot
Viewer): zero jobs exist for this domain under any spelling tried.
Setting that one static cookie on an ordinary GET is enough to see the
real page -- confirmed live against multiple real threads across several
board categories. Board *listing* pages don't even need it.

## A genuine access control, confirmed and left alone

One specific board (a user-questions/moderation-contact board, fid
464778/464900) sits behind a real login wall -- confirmed live, its
thread pages return a "用户登录" (user login) page even with the
bootstrap cookie set. This project does not attempt to get around that;
it's recorded as `requires_login`, a real access control, not a crawler
gap.

## Item shape and outcomes

Items are `thread:<fid>:<tid>`.

| status | meaning |
|---|---|
| `archived` | every page of the thread was fetched |
| `requires_login` | a real access control on that specific board (see above) |
| `not_found` | the thread doesn't exist (deleted, bad id, HTTP 404, or the site's own "404页面" title on a 200) |
| `failed` | a transient issue partway through a multi-page thread |

Multi-page threads are walked to completion: the first page's
`data-maxPage` attribute gives the real page count, and every subsequent
page is fetched in order (confirmed live against a real 2-page thread).

Outbound links found on each page (`lou19core.extract_outlinks()`, with
19lou.com's own domains already excluded) are collected across the whole
batch and, for an operator who configures `LOU19_URLS_BACKFEED_KEY`,
submitted to ArchiveTeam's separate URLs project -- off by default, since
that key is a credential only ArchiveTeam issues once a project is
registered, which this project isn't (see SUBMISSION.md).

## Deployment

`lou19core.py` and `warcutil.py` live at the repo root alongside
`pipeline.py` -- required by `grab-base-df`'s own
`Warrior.install_project()` git-clone path.

```
run-pipeline --concurrent 2 pipeline.py YOURNICKHERE
```

Environment knobs: `LOU19_DELAY` (seconds between requests, default 1.0).

## Legal / etiquette

`robots.txt` is not consulted, per this warrior family's standing
"robots.txt does not bind archival preservation crawling" convention. The
bypassed cookie is not a security boundary -- it is handed out
identically to every anonymous browser visit by the site's own bootstrap
script, confirmed by its hardcoded value being visible in that script's
own source.
