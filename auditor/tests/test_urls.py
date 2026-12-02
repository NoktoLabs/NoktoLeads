import pytest

from app.urls import UnsafeURLError, _is_public_ip, normalize_url


@pytest.mark.parametrize("raw, expected", [
    ("nokto.in", "https://nokto.in/"),
    ("  Nokto.IN/services#pricing ", "https://nokto.in/services"),
    ("http://example.com/a?b=1", "http://example.com/a?b=1"),
])
def test_normalize(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize("raw", ["", "ftp://x.com", "file:///etc/passwd", "javascript:alert(1)"])
def test_rejects_bad_schemes(raw):
    with pytest.raises(UnsafeURLError):
        normalize_url(raw)


@pytest.mark.parametrize("ip, public", [
    ("8.8.8.8", True),
    ("127.0.0.1", False),       # loopback
    ("10.0.0.5", False),        # private
    ("192.168.1.1", False),     # private
    ("169.254.169.254", False), # cloud metadata endpoint — the classic SSRF target
    ("::1", False),
])
def test_private_ips_blocked(ip, public):
    assert _is_public_ip(ip) is public
