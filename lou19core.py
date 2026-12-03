"""lou19core.py - archive one thread from 19lou.com (杭州19楼), a Hangzhou-
founded regional lifestyle forum network that expanded to roughly 40
Chinese cities at its peak.

Every individual thread page (`www.19lou.com/forum-<fid>-thread-<tid>-
<page>-1.html`) serves a JS redirect stub to any request that doesn't
already carry one specific cookie -- confirmed live, the cookie's name
and value (`_Z3nY0d4C_=37XgPK9h`) are hardcoded in plain text right in the
stub's own `<script>` block, not computed from anything secret or
session-specific. A plain, non-JS crawler like ArchiveBot's wget-lua can
never execute that script or follow the resulting redirect -- confirmed
independently via archive.fart.website (the ArchiveBot Viewer): zero jobs
exist for this domain under any spelling tried. Setting that one static
cookie on an ordinary GET is enough to see the real page -- confirmed
live against multiple real threads across several of the site's board
categories.

This is a genuine crawler-technical gap, not a bypass of a real access
control: the cookie carries no authentication claim, identifies no user,
and is handed out identically to every anonymous visitor's browser by the
site's own bootstrap script. Board LISTING pages (`forum-<fid>-<page>.
html`) do not even need it and return real content directly.

One real, deliberate access control DOES exist alongside this: a specific
board (fid 464900/464778, a user-questions/moderation-contact board) sits
behind a real login wall -- confirmed live (its thread pages return a
"用户登录" / "user login" page even with the bootstrap cookie set). This
project does not attempt to get around that; it is recorded as
`requires_login`, a genuine access control, not a crawler gap, matching
this warrior family's standing "never bypass a real access control" line.
"""
from __future__ import annotations

import re
import time
import urllib.error
import urllib.request

BASE = "https://www.19lou.com"
THREAD_URL_FMT = BASE + "/forum-%s-thread-%s-%d-1.html"
BOARD_URL_FMT = BASE + "/forum-%s-%d.html"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 19lou-grab/0.1")
BOOTSTRAP_COOKIE = "_Z3nY0d4C_=37XgPK9h"

TITLE_RE = re.compile(rb"<title>([^<]*)</title>")
MAX_PAGE_RE = re.compile(rb'data-maxPage="(\d+)"')
THREAD_LINK_RE = re.compile(
    rb'forum-(\d+)-thread-(\d+)-1-1\.html')


def http_get(url, warc=None, timeout=30, log=print, max_retries=4):
    headers = {"User-Agent": UA, "Cookie": BOOTSTRAP_COOKIE}
    tries = 0
    while True:
        tries += 1
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                resp_headers = dict(resp.getheaders())
                body = resp.read()
                break
        except urllib.error.HTTPError as exc:
            status = exc.code
            resp_headers = dict(exc.headers or {})
            body = exc.read()
            break
        except (OSError, TimeoutError) as exc:
            if tries >= max_retries:
                raise
            log("  retrying %s after %r (%d/%d)" % (url, exc, tries, max_retries))
            time.sleep(min(2 ** tries, 30))

    if warc is not None:
        status_line = "HTTP/1.1 %d %s" % (status, "OK" if status == 200 else "")
        head_lines = [status_line] + ["%s: %s" % (k, v) for k, v in
                                      resp_headers.items()]
        http_head = ("\r\n".join(head_lines) + "\r\n\r\n").encode("utf-8", "replace")
        ctype = resp_headers.get("Content-Type") or \
            resp_headers.get("content-type") or "text/html"
        warc.write_record("response", url, body, ctype, http_head=http_head,
                          request_line="GET %s HTTP/1.1" % url,
                          request_headers=list(headers.items()))
    return status, resp_headers, body


def _decode(body):
    return body.decode("gb18030", "replace")


def _title(body):
    m = TITLE_RE.search(body)
    return m.group(1).decode("gb18030", "replace") if m else None


def _max_page(body):
    m = MAX_PAGE_RE.search(body)
    return int(m.group(1)) if m else 1


def archive_thread(fid, tid, warc=None, delay=0.0, log=print, max_pages=None):
    """Archive every page of one thread.

    Returns a dict with `status` one of:
      archived          -- at least the first page was fetched successfully
                           (and, if the thread spans more than one page,
                           every subsequent page too)
      requires_login    -- a real access control on this specific board,
                           not attempted around (see module docstring)
      not_found         -- the thread doesn't exist (deleted, bad id, ...)
      failed            -- a transient issue fetching some page
    """
    url = THREAD_URL_FMT % (fid, tid, 1)
    status, _headers, body = http_get(url, warc=warc, log=log)
    time.sleep(delay)

    if status == 404:
        return {"fid": fid, "tid": tid, "status": "not_found"}
    if status != 200:
        return {"fid": fid, "tid": tid, "status": "failed", "http_status": status}

    title = _title(body)
    if title == "404页面":
        return {"fid": fid, "tid": tid, "status": "not_found"}
    if title == "用户登录":
        return {"fid": fid, "tid": tid, "status": "requires_login"}

    total_pages = _max_page(body)
    if max_pages:
        total_pages = min(total_pages, max_pages)
    pages_fetched = 1
    total_bytes = len(body)

    for page in range(2, total_pages + 1):
        page_url = THREAD_URL_FMT % (fid, tid, page)
        pstatus, _h, pbody = http_get(page_url, warc=warc, log=log)
        time.sleep(delay)
        if pstatus != 200:
            return {"fid": fid, "tid": tid, "status": "failed",
                    "http_status": pstatus, "pages_fetched": pages_fetched,
                    "title": title}
        pages_fetched += 1
        total_bytes += len(pbody)

    return {"fid": fid, "tid": tid, "status": "archived", "title": title,
            "pages": pages_fetched, "bytes": total_bytes}


def discover_forum_ids(body):
    """Forum ids (fid) referenced by thread links on a page -- used by the
    seeder's best-effort, honestly-non-exhaustive board discovery (see
    19lou-items' own module docstring for why an exhaustive board
    directory isn't available)."""
    return sorted({int(fid) for fid, _tid in THREAD_LINK_RE.findall(body)})


def discover_thread_ids(body, fid):
    """Thread ids referenced on a board listing page, restricted to the
    given fid (a listing page can carry a handful of cross-posted/featured
    links from other boards too)."""
    fid_b = str(fid).encode("ascii")
    return sorted({int(tid) for f, tid in THREAD_LINK_RE.findall(body) if f == fid_b})
