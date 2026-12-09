"""validate_endpoint_url: the user-supplied AI base URL must be safe to send a key and pages to."""

import pytest

from parsextract.core.exceptions import SecurityError
from parsextract.core.security import is_local_host, url_host, validate_endpoint_url


@pytest.mark.parametrize(
    "url",
    [
        "https://api.groq.com/openai/v1",
        "https://openrouter.ai/api/v1/",
        "  https://api.openai.com/v1  ",
        "https://example.com:8443/v1/chat/completions",
        "https://my-resource.openai.azure.com/openai/deployments/x?api-version=2024-02-01",
        "http://localhost:11434/v1",
        "http://127.0.0.1:8000/v1",
        "http://[::1]:8000/v1",
    ],
)
def test_safe_urls_are_accepted_and_stripped(url):
    assert validate_endpoint_url(url) == url.strip()


@pytest.mark.parametrize(
    ("url", "needle"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("file:///etc/passwd", "scheme"),
        ("ftp://example.com/v1", "scheme"),
        ("api.groq.com/openai/v1", "scheme"),
        ("http://api.openai.com/v1", "plain http"),
        ("http://192.168.1.10:8000/v1", "plain http"),
        ("https://user:s3cretpw@example.com/v1", "user name or password"),
        ("https://s3cretuser@example.com/v1", "user name or password"),
        ("https:///v1", "no host"),
        ("https://exa mple.com/v1", "spaces"),
        ("https://example.com:notaport/v1", "not valid"),
    ],
)
def test_unsafe_urls_are_rejected_without_echoing_them(url, needle):
    with pytest.raises(SecurityError) as exc:
        validate_endpoint_url(url)
    assert needle in str(exc.value)
    assert "s3cret" not in str(exc.value) and "example.com" not in str(exc.value)


def test_url_host_helpers():
    assert url_host("https://user:pw@API.Groq.com:443/x") == "api.groq.com"
    assert url_host("https://[bad") == ""
    assert is_local_host("LOCALHOST") and is_local_host("::1") and not is_local_host("example.com")
