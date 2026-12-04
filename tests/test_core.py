import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
import lou19core as L


class _FakeResp:
    def __init__(self, body, status=200, headers=None):
        self._body = body
        self.status = status
        self._headers = headers or {"Content-Type": "text/html"}

    def read(self):
        return self._body

    def getheaders(self):
        return list(self._headers.items())

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _page(title, max_page=None):
    extra = (' data-maxPage="%d"' % max_page) if max_page else ""
    html = ("<html><head><title>%s</title></head><body>"
           "<div class=\"page-mod\"><strong>1</strong>"
           "<a href=\"x\"%s>2</a></div></body></html>" % (title, extra))
    return html.encode("gb18030")


def test_http_get_sends_bootstrap_cookie(monkeypatch):
    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["cookie"] = req.headers.get("Cookie")
        return _FakeResp(_page("x"))

    monkeypatch.setattr(L.urllib.request, "urlopen", fake_urlopen)
    L.http_get("https://www.19lou.com/forum-1-thread-1-1-1.html")
    assert captured["cookie"] == L.BOOTSTRAP_COOKIE


def test_archive_thread_single_page_success(monkeypatch):
    monkeypatch.setattr(L.urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResp(
                            _page("真实标题-八卦田-杭州19楼")))
    result = L.archive_thread("269", "123", delay=0)
    assert result["status"] == "archived"
    assert result["pages"] == 1
    assert result["title"] == "真实标题-八卦田-杭州19楼"


def test_archive_thread_multi_page_walks_all_pages(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        return _FakeResp(_page("多页标题", max_page=3))

    monkeypatch.setattr(L.urllib.request, "urlopen", fake_urlopen)
    result = L.archive_thread("269", "123", delay=0)
    assert result["status"] == "archived"
    assert result["pages"] == 3
    assert calls == [
        "https://www.19lou.com/forum-269-thread-123-1-1.html",
        "https://www.19lou.com/forum-269-thread-123-2-1.html",
        "https://www.19lou.com/forum-269-thread-123-3-1.html",
    ]


def test_archive_thread_requires_login(monkeypatch):
    monkeypatch.setattr(L.urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResp(_page("用户登录")))
    result = L.archive_thread("464778", "999", delay=0)
    assert result == {"fid": "464778", "tid": "999", "status": "requires_login"}


def test_archive_thread_not_found_via_title(monkeypatch):
    monkeypatch.setattr(L.urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResp(_page("404页面")))
    result = L.archive_thread("1", "999999999", delay=0)
    assert result == {"fid": "1", "tid": "999999999", "status": "not_found"}


def test_archive_thread_not_found_via_http_404(monkeypatch):
    monkeypatch.setattr(L.urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResp(b"", status=404))
    result = L.archive_thread("1", "999999999", delay=0)
    assert result == {"fid": "1", "tid": "999999999", "status": "not_found"}


def test_archive_thread_failed_mid_pagination(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return _FakeResp(_page("标题", max_page=3))
        return _FakeResp(b"", status=503)

    monkeypatch.setattr(L.urllib.request, "urlopen", fake_urlopen)
    result = L.archive_thread("269", "123", delay=0)
    assert result["status"] == "failed"
    assert result["http_status"] == 503
    assert result["pages_fetched"] == 1


def test_archive_thread_max_pages_cap(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        return _FakeResp(_page("标题", max_page=10))

    monkeypatch.setattr(L.urllib.request, "urlopen", fake_urlopen)
    result = L.archive_thread("269", "123", delay=0, max_pages=2)
    assert result["pages"] == 2
    assert len(calls) == 2


def test_discover_forum_ids_extracts_distinct_fids():
    body = (b'<a href="//www.19lou.com/forum-269-thread-111-1-1.html">x</a>'
           b'<a href="//www.19lou.com/forum-125-thread-222-1-1.html">y</a>'
           b'<a href="//www.19lou.com/forum-269-thread-333-1-1.html">z</a>')
    assert L.discover_forum_ids(body) == [125, 269]


def test_discover_thread_ids_filters_by_fid():
    body = (b'<a href="//www.19lou.com/forum-269-thread-111-1-1.html">x</a>'
           b'<a href="//www.19lou.com/forum-125-thread-222-1-1.html">y</a>'
           b'<a href="//www.19lou.com/forum-269-thread-333-1-1.html">z</a>')
    assert L.discover_thread_ids(body, 269) == [111, 333]
    assert L.discover_thread_ids(body, 125) == [222]


def test_http_get_records_warc(monkeypatch):
    monkeypatch.setattr(L.urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResp(_page("x")))

    class FakeWarc:
        def __init__(self):
            self.records = []

        def write_record(self, rtype, target, payload, ctype, **kw):
            self.records.append((rtype, target, ctype))

    warc = FakeWarc()
    url = "https://www.19lou.com/forum-1-thread-1-1-1.html"
    L.http_get(url, warc=warc)
    assert warc.records == [("response", url, "text/html")]
