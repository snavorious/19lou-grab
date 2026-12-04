"""lou19core.py - archive one thread from 19lou.com (杭州19楼), a Hangzhou-
founded regional lifestyle forum network that expanded to roughly 40
Chinese cities at its peak.

Every individual thread page (`www.19lou.com/forum-<fid>-thread-<tid>-
<page>-1.html`) serves a JS redirect stub to any request that doesn't
already carry one specific cookie -- confirmed live, the cookie's name
and value (`_Z3nY0d4C_=37XgPK9h`) are hardcoded in plain text right in the
stub's own `<script>` block, not computed from anything secret or
session-specific. Setting that one static cookie on an ordinary GET is
enough to see the real page -- confirmed live against multiple real
threads across several of the site's board categories.

One real, deliberate access control DOES exist alongside this: a specific
board (fid 464900/464778, a user-questions/moderation-contact board) sits
behind a real login wall -- confirmed live (its thread pages return a
"用户登录" / "user login" page even with the bootstrap cookie set). This
project does not attempt to get around that; it is recorded as
`requires_login`, a genuine access control, not a crawler gap.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

import warcutil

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
IMG_URL_RE = re.compile(
    rb'(?:src|data-src|data-original)=["\'](https?://[^"\'\s>]+)["\']',
    re.IGNORECASE,
)
_OUTLINK_RE = re.compile(r'https?://[^\s<>"\')\]]+')
_MEDIA_HOST_SUFFIXES = ("19lou.com", "19louimg.com")
_SKIP_IMG_SUBSTRS = ("/static/", "logo", "favicon", "blank.gif", "pixel.gif")


def _is_reserved_ip(ip_str):
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_multicast or addr.is_reserved or addr.is_unspecified)


def _check_public_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Unsupported URL scheme or host: %r" % url)
    host = parsed.hostname
    if host.lower() in ("localhost", "localhost.localdomain") or host.lower().endswith(".local"):
        raise ValueError("Blocked reserved host: %s" % host)
    try:
        ipaddress.ip_address(host)
        if _is_reserved_ip(host):
            raise ValueError("Blocked reserved IP: %s" % host)
        return
    except ValueError as exc:
        if "Blocked reserved" in str(exc):
            raise
    try:
        for res in socket.getaddrinfo(host, None):
            ip = res[4][0]
            if _is_reserved_ip(ip):
                raise ValueError("Blocked reserved IP %s for %s" % (ip, host))
    except socket.gaierror:
        pass


def http_get(url, warc=None, timeout=30, log=print, max_retries=4,
             send_cookie=True):
    _check_public_url(url)
    headers = {"User-Agent": UA, "Accept-Encoding": "identity"}
    if send_cookie:
        headers["Cookie"] = BOOTSTRAP_COOKIE

    parsed = urllib.parse.urlsplit(url)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    request_line = "GET %s HTTP/1.1" % path
    request_headers = (
        [("Host", parsed.netloc)]
        + list(headers.items())
        + [("Connection", "close")]
    )

    tries = 0
    ip = None
    while True:
        tries += 1
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                resp_headers = dict(resp.getheaders())
                body = resp.read()
                try:
                    ip = resp.fp.raw._sock.getpeername()[0]
                except Exception:
                    ip = None
        except urllib.error.HTTPError as exc:
            status = exc.code
            resp_headers = dict(exc.headers or {})
            body = exc.read()
        except (OSError, TimeoutError) as exc:
            if tries >= max_retries:
                raise
            log("  retrying %s after %r (%d/%d)" % (url, exc, tries, max_retries))
            time.sleep(min(2 ** tries, 30))
            continue

        if (status == 429 or status >= 500) and tries < max_retries:
            wait = min(2 ** tries, 30)
            ra = resp_headers.get("Retry-After") or resp_headers.get("retry-after")
            if ra and str(ra).isdigit():
                wait = min(int(ra), 60)
            log("  retrying %s after HTTP %d (%d/%d)" % (url, status, tries, max_retries))
            time.sleep(wait)
            continue
        break

    if warc is not None:
        status_line = "HTTP/1.1 %d %s" % (status, "OK" if status == 200 else "")
        head_lines = [status_line] + ["%s: %s" % (k, v) for k, v in
                                      resp_headers.items()]
        http_head = ("\r\n".join(head_lines) + "\r\n\r\n").encode("utf-8", "replace")
        ctype = resp_headers.get("Content-Type") or \
            resp_headers.get("content-type") or "text/html"
        warc.write_record("response", url, body, ctype, http_head=http_head,
                          ip=ip, request_line=request_line,
                          request_headers=request_headers)
    return status, resp_headers, body


def _decode(body):
    return body.decode("gb18030", "replace")


def _title(body):
    m = TITLE_RE.search(body)
    return m.group(1).decode("gb18030", "replace") if m else None


def _max_page(body):
    m = MAX_PAGE_RE.search(body)
    return int(m.group(1)) if m else 1


def extract_image_urls(body):
    """Extract embedded post/attachment image URLs from a 19lou thread page."""
    seen, out = set(), []
    for raw in IMG_URL_RE.findall(body):
        url = raw.decode("utf-8", "replace").strip()
        low = url.lower()
        try:
            host = (urllib.parse.urlsplit(url).hostname or "").lower()
        except ValueError:
            continue
        if not any(host == d or host.endswith("." + d) for d in _MEDIA_HOST_SUFFIXES):
            continue
        if any(s in low for s in _SKIP_IMG_SUBSTRS):
            continue
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def extract_outlinks(body):
    text = _decode(body)
    seen, out = set(), []
    for url in _OUTLINK_RE.findall(text):
        url = url.rstrip(").,;:!?’\'\"")
        try:
            host = (urllib.parse.urlsplit(url).hostname or "").lower()
        except ValueError:
            continue
        if not host or host == "19lou.com" or host.endswith(".19lou.com"):
            continue
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def fetch_image(url, warc=None, log=print, seen_images=None):
    if seen_images is not None and url in seen_images:
        prior = seen_images[url]
        if warc:
            warc.write_revisit(url, url, prior["date"], prior["digest"])
        return None
    try:
        status, _hdrs, body = http_get(url, warc=None, log=log, send_cookie=False)
    except Exception as exc:
        log("  image %s failed: %r" % (url, exc))
        return None
    if warc is not None and status == 200 and body:
        status_line = "HTTP/1.1 200 OK"
        ctype = _hdrs.get("Content-Type") or _hdrs.get("content-type") or "application/octet-stream"
        head_lines = [status_line] + ["%s: %s" % (k, v) for k, v in _hdrs.items()]
        http_head = ("\r\n".join(head_lines) + "\r\n\r\n").encode("utf-8", "replace")
        parsed = urllib.parse.urlsplit(url)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        date, _ = warc.write_record(
            "response", url, body, ctype, http_head=http_head,
            request_line="GET %s HTTP/1.1" % path,
            request_headers=[("Host", parsed.netloc), ("User-Agent", UA),
                             ("Accept-Encoding", "identity"), ("Connection", "close")],
        )
        if seen_images is not None:
            seen_images[url] = {"date": date, "digest": warcutil.sha1_digest(body)}
    return len(body) if status == 200 else None


def archive_thread(fid, tid, warc=None, delay=0.0, log=print, max_pages=None,
                   seen_images=None):
    """Archive every page of one thread and its embedded post images.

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
    images_archived = 0
    outlinks = list(extract_outlinks(body))
    seen_outlinks = set(outlinks)

    for img_url in extract_image_urls(body):
        if fetch_image(img_url, warc=warc, log=log, seen_images=seen_images):
            images_archived += 1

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
        for img_url in extract_image_urls(pbody):
            if fetch_image(img_url, warc=warc, log=log, seen_images=seen_images):
                images_archived += 1
        for u in extract_outlinks(pbody):
            if u not in seen_outlinks:
                seen_outlinks.add(u)
                outlinks.append(u)

    return {"fid": fid, "tid": tid, "status": "archived", "title": title,
            "pages": pages_fetched, "bytes": total_bytes,
            "images": images_archived, "outlinks": outlinks}


def discover_forum_ids(body):
    """Forum ids (fid) referenced by thread links on a page."""
    return sorted({int(fid) for fid, _tid in THREAD_LINK_RE.findall(body)})


def discover_thread_ids(body, fid):
    """Thread ids referenced on a board listing page, restricted to fid."""
    fid_b = str(fid).encode("ascii")
    return sorted({int(tid) for f, tid in THREAD_LINK_RE.findall(body) if f == fid_b})
