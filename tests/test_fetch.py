import socket

import httpx

from dr.clean import extract as fetch_module
from dr.clean.extract import fetch


def _public_dns(monkeypatch, address="93.184.216.34"):
    monkeypatch.setattr(
        fetch_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 80))
        ],
    )


def _extracted_text(monkeypatch):
    monkeypatch.setattr(
        fetch_module,
        "extract",
        lambda html, url: ("A sufficiently long extracted source text.", {}),
    )


def test_fetch_rejects_loopback_without_sending_request():
    requests = []
    transport = httpx.MockTransport(lambda request: requests.append(request))
    with httpx.Client(transport=transport) as client:
        result = fetch("http://127.0.0.1/private", client=client)

    assert result.reason.startswith("unsafe-url:")
    assert requests == []


def test_fetch_rejects_host_resolving_to_private_ip(monkeypatch):
    monkeypatch.setattr(
        fetch_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 80))
        ],
    )
    requests = []
    transport = httpx.MockTransport(lambda request: requests.append(request))
    with httpx.Client(transport=transport) as client:
        result = fetch("https://research.example/page", client=client)

    assert result.reason.startswith("unsafe-url:")
    assert requests == []


def test_fetch_revalidates_redirect_destination(monkeypatch):
    _public_dns(monkeypatch)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            302, headers={"location": "http://127.0.0.1/admin"}, request=request
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = fetch("https://research.example/page", client=client)

    assert len(requests) == 1
    assert result.reason.startswith("unsafe-url:")


def test_fetch_stops_reading_when_stream_exceeds_limit(monkeypatch):
    _public_dns(monkeypatch)
    _extracted_text(monkeypatch)
    yielded = []

    class Body(httpx.SyncByteStream):
        def __iter__(self):
            yielded.append(1)
            yield b"a" * 8
            yielded.append(2)
            yield b"b" * 8
            yielded.append(3)
            yield b"c"

        def close(self):
            pass

    def handler(request):
        return httpx.Response(
            200, headers={"content-type": "text/html"}, stream=Body(), request=request
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = fetch("https://research.example/page", max_bytes=10, client=client)

    assert result.reason == "too-large"
    assert yielded == [1, 2]


def test_fetch_extracts_public_html(monkeypatch):
    _public_dns(monkeypatch)
    _extracted_text(monkeypatch)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html>content</html>",
            request=request,
        )
    )
    with httpx.Client(transport=transport) as client:
        result = fetch("https://research.example/page", client=client)

    assert result.ok
    assert result.final_url == "https://research.example/page"
    assert result.text == "A sufficiently long extracted source text."


def _pdf_response(request, body=b"%PDF-1.4 fake bytes"):
    return httpx.Response(
        200, headers={"content-type": "application/pdf"}, content=body, request=request
    )


def test_fetch_extracts_text_from_a_pdf(monkeypatch):
    _public_dns(monkeypatch)
    seen = []

    def fake_pdf(data):
        seen.append(data)
        return "A PDF page about sodium-ion cells and grid storage.", {"pages": 2}

    monkeypatch.setattr(fetch_module, "extract_pdf", fake_pdf)
    with httpx.Client(transport=httpx.MockTransport(_pdf_response)) as client:
        result = fetch("https://research.example/report.pdf", client=client)

    assert result.ok
    assert result.data.startswith(b"%PDF")
    assert "sodium-ion" in result.text
    assert seen == [result.data]


def test_fetch_treats_a_pdf_without_text_as_unreadable(monkeypatch):
    _public_dns(monkeypatch)
    monkeypatch.setattr(fetch_module, "extract_pdf", lambda data: ("", {"pages": 9}))
    with httpx.Client(transport=httpx.MockTransport(_pdf_response)) as client:
        result = fetch("https://research.example/scan.pdf", client=client)

    assert not result.ok
    assert result.reason == "no-text:pdf"


def test_fetch_treats_a_broken_pdf_as_a_result_not_a_crash(monkeypatch):
    _public_dns(monkeypatch)

    def broken(data):
        raise ValueError("unreadable PDF: PdfReadError")

    monkeypatch.setattr(fetch_module, "extract_pdf", broken)
    with httpx.Client(transport=httpx.MockTransport(_pdf_response)) as client:
        result = fetch("https://research.example/broken.pdf", client=client)

    assert not result.ok
    assert result.reason.startswith("pdf-error:")


def test_fetch_still_rejects_a_non_document_type(monkeypatch):
    _public_dns(monkeypatch)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, headers={"content-type": "image/png"}, content=b"\x89PNG", request=request
        )
    )
    with httpx.Client(transport=transport) as client:
        result = fetch("https://research.example/chart.png", client=client)

    assert result.reason == "unsupported-type:image/png"


def test_fetch_accepts_a_pdf_larger_than_the_html_cap(monkeypatch):
    _public_dns(monkeypatch)
    monkeypatch.setattr(fetch_module, "extract_pdf", lambda data: ("big report text", {"pages": 3}))
    body = b"%PDF-1.4 " + b"0" * 5_000_000
    with httpx.Client(transport=httpx.MockTransport(lambda r: _pdf_response(r, body))) as client:
        result = fetch("https://research.example/annual.pdf", client=client)

    assert result.ok
    assert len(result.data) == len(body)


def test_fetch_rejects_a_pdf_over_the_pdf_cap(monkeypatch):
    _public_dns(monkeypatch)
    body = b"%PDF-1.4 " + b"0" * 5_000
    with httpx.Client(transport=httpx.MockTransport(lambda r: _pdf_response(r, body))) as client:
        result = fetch("https://research.example/huge.pdf", max_pdf_bytes=1_000, client=client)

    assert not result.ok
    assert result.reason == "too-large:pdf"


def test_fetch_retries_a_403_with_another_browser_profile(monkeypatch):
    _public_dns(monkeypatch)
    _extracted_text(monkeypatch)
    seen = []

    def handler(request):
        seen.append(request.headers["user-agent"])
        if "Firefox" in request.headers["user-agent"]:
            return httpx.Response(200, headers={"content-type": "text/html"},
                                  content=b"<html>content</html>", request=request)
        return httpx.Response(403, headers={"content-type": "text/html"},
                              content=b"denied", request=request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = fetch("https://research.example/blocked", client=client)

    assert result.ok
    assert len(seen) == 2


def test_fetch_records_a_second_403_as_a_soft_block(monkeypatch):
    _public_dns(monkeypatch)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(403, headers={"content-type": "text/html"},
                              content=b"denied", request=request)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        result = fetch("https://research.example/blocked", client=client)

    assert not result.ok
    assert result.reason == "soft-block:http-403"
    assert result.extra["soft_block"] is True
    assert len(requests) == 2


def test_fetch_does_not_retry_a_404(monkeypatch):
    _public_dns(monkeypatch)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(404, headers={"content-type": "text/html"},
                              content=b"missing", request=request)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        result = fetch("https://research.example/gone", client=client)

    assert result.reason == "http-404"
    assert len(requests) == 1


def test_pdf_text_is_trimmed_not_rejected(monkeypatch):
    _public_dns(monkeypatch)
    monkeypatch.setattr(fetch_module, "MAX_PDF_TEXT_CHARS", 1_000)
    monkeypatch.setattr(fetch_module, "MAX_PDF_PAGE_CHARS", 600)

    class Page:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class Reader:
        def __init__(self, stream):
            self.pages = [Page("a" * 900), Page("b" * 900), Page("c" * 900)]
            self.metadata = {}

    import pypdf

    monkeypatch.setattr(pypdf, "PdfReader", Reader)
    with httpx.Client(transport=httpx.MockTransport(_pdf_response)) as client:
        result = fetch("https://research.example/long.pdf", client=client)

    assert result.ok
    assert result.extra["pdf"]["pages"] == 3
    assert result.extra["pdf"]["pages_trimmed"] == 2
    assert result.extra["pdf"]["pages_skipped"] == 1
    assert len(result.text) <= 1_010
