# Submission notes: 19lou-grab

## 0. Why this, why now

Found while broadening this session's "large, at-risk Chinese forums"
search beyond the two original branching-off points (gamer.com.tw,
geminight.com -- both already being attempted by ArchiveBot per the
user's own instruction, so neither got a project). Several other
well-known candidates from that broader search (MIT BBS, Xici Hutong,
MOP, Kaidi, Tiexue) were checked one by one and each ruled out for a
specific, confirmed reason: Tiexue already has a real, large ArchiveBot
crawl (~50GB, confirmed via archive.fart.website); Xici relaunched at a
new domain with its historical data confirmed absent by multiple news
sources; MOP's and Kaidi's domains have been repurposed to unrelated
sites; MIT BBS fully ceased operations in 2022 with no successor holding
the original data. 19lou.com was the one candidate that turned out to be
live, reachable, large, confirmed never touched by ArchiveBot, AND
blocked by a real (if trivial) crawler-technical gap rather than already
lost or already covered.

## 1. The gate, confirmed by direct testing

A plain fetch of any thread page returns a ~1.4KB stub containing:

```javascript
SetCookie("_Z3nY0d4C_","37XgPK9h",365,"/",domain);
document.location.href=redirectUrl
```

This is a static, hardcoded cookie name/value -- not a session token, not
computed from a challenge, not tied to any user. Confirmed live:
```
$ curl -H "Cookie: _Z3nY0d4C_=37XgPK9h" https://www.19lou.com/forum-125-thread-88411722588333015-1-1.html
# -> real 131KB page, real title, real content
$ curl https://www.19lou.com/forum-125-thread-88411722588333015-1-1.html
# -> the 1.4KB JS bounce stub only
```
Board *listing* pages (`forum-<fid>-<page>.html`) return real content
without any cookie at all -- only individual thread pages are gated this
way.

Confirmed independently via archive.fart.website (ArchiveBot Viewer):
`/archivebot/viewer/domain/www.19lou.com`, `/19lou.com`, and several
subdomain spellings all return 404 (no job ever run), consistent with
this being an unreached crawler-technical gap rather than a site
ArchiveBot already tried and gave up on.

## 2. What this project is, in brief

Two repositories, the same two-stage shape every project in this warrior
family uses:

* `19lou-items` (seeder): a best-effort, **honestly non-exhaustive**
  seeder -- 19lou has no single authoritative board directory (the
  closest thing, `/board/list`, is a rotating "trending circles" sample,
  confirmed live), and forum ids span two incompatible numbering eras
  (small ids like 44/125/269 from the mid-2000s; large ids like
  464778/464900 from a later system). Forum ids are discovered from a
  handful of known entry pages (the main site plus its home/ent/love
  topic-subdomain homepages); each discovered forum's own thread listing
  is then walked to full completion, which IS exhaustive once a forum id
  is known at all.
* `19lou-grab` (this repo): consumes `thread:<fid>:<tid>` items and
  archives every page of each thread via the cookie-bypass chain above.

## 3. Test status

```
$ python3 -m pytest tests/   # 19lou-grab: 18 tests, all pass
                             #   (11 lou19core, 7 pipeline)
$ python3 -m pytest tests/   # 19lou-items: 8 tests, all pass
```

All offline (mocked HTTP responses, stubbed seesaw); pass on a fresh
clone.

**Live-verified against the real site, not just unit-tested**:
`archive_thread()` was run directly against a real open thread (fid 125,
a real entertainment-board post) -- correctly walked both of its 2 real
pages (182,227 bytes total). Also run against the real login-walled board
(fid 464778) -- correctly classified `requires_login` without attempting
anything further. Also run against a deliberately invalid thread id --
correctly classified `not_found`. All three outcomes' WARC output (9
records total across the three test calls) confirmed readable via
`warcio`'s own `ArchiveIterator`.

A real bug was caught live during `19lou-items` development, not just
left to a mock: `lou19core.http_get()` returns a 3-tuple
`(status, headers, body)`, but the seeder's first draft unpacked it as a
2-tuple everywhere, which would have crashed on every single fetch (never
caught by the unit tests, since those mock `http_get` directly at the
2-tuple shape the buggy code expected). Found immediately on the first
live run (`too many values to unpack`) and fixed before this submission,
with the test mocks corrected to match the real signature.

Live-run `19lou-items --survey` (against real forum ids discovered from
real seed pages) correctly found 7 forum ids from the 4 seed pages and
began walking forum 44's real board listing, correctly identifying
genuinely-new vs. already-seen thread ids page over page (87 listed per
page, ~40 new each time -- consistent with a real, large, active board
whose listing mixes a stable set of pinned/featured threads with
page-specific new ones) before being stopped for time, not because of any
error. Forum 4 (also discovered live) correctly returned zero threads --
confirmed by hand that its listing page genuinely contains no
`forum-4-thread-...` links (a non-thread-listing board type), handled as
a clean empty result, not a crash.

## 3b. `run-warrior3`-equivalent validation: done

The actual, unmodified `run-pipeline3` (seesaw-kit 0.10.3, the same engine
`run-warrior3` uses) was run against this project, live, end to end --
the same standard this warrior family's earlier projects' (kci-grab,
scienceon-grab, bibbase-grab) SUBMISSION.md documents. Only ArchiveTeam-
infrastructure endpoints were mocked (a local HTTP server standing in for
the tracker, a local `rsync --daemon`); the live 19lou.com site was left
completely untouched -- `ArchiveItem` still made real requests to the
real site.

Two real items run back to back in one pipeline process:

* `thread:125:88411722588333015` (the real open ent-board thread) --
  fetched both of its 2 real pages from the live site, correctly
  recorded `archived`, produced a 5-record WARC (warcinfo + 2
  request/response pairs), uploaded it via a real rsync transfer to the
  mock target under the correct `<prefix>-<hash>-<timestamp>.<project>.
  <dict_id>.warc.gz` naming convention, and got a real tracker `done`
  confirmation.
* `thread:464778:23191796197562258` (the real login-walled thread) --
  correctly recorded `requires_login` (not a failure -- `archived: 0,
  requires_login: 1` in the manifest), produced a 3-record WARC (the
  login-wall response is itself preserved as evidence of the gate),
  uploaded and confirmed the same way.

Both WARCs confirmed readable via `warcio`'s own `ArchiveIterator`
afterward. The manifest's own `archiver` field correctly reads
`19lou-grab/0.1 (warcio/1.8.2)` from the very first run.

One real plumbing bug surfaced and was fixed during this validation
pass, not in the project's own code: the first mock tracker implementation
matched request paths with `str.startswith("/request")`, but seesaw's
real tracker client calls `<tracker_url>/<project>/multi=<N>/request`
(the project/multi prefix comes first) -- the mock needed
`str.endswith(...)` instead. This is a test-harness bug, not a
19lou-grab bug, but worth noting since it means the first attempt at this
validation silently looked like "no items available" rather than a clean
pass or a clear error.

## 4. Still open

* **No real tracker, channel, or project id.**
* **Seeder coverage is an honest sample, not a claim of completeness** --
  see `19lou-items`' own README for why no authoritative board directory
  exists to walk instead. An operator who knows more forum ids by hand
  can add them directly via `--boards`.
* **Scale per forum varies hugely** and some (like fid 44, seen live)
  appear to be very large, long-running, still-active boards that would
  take substantial real operator time to walk to completion -- this
  pass's job was to confirm the pipeline is correct, not to run the full
  sweep.
* **`requires_login` boards are a real, deliberate access control** and
  are recorded as skipped, not attempted with any workaround, matching
  this family's standing "never bypass a real access control" line.
