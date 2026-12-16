import socket

import pytest

from app.webhooks.urls import UnsafeURL, check_resolved_host, check_url


@pytest.mark.parametrize(
    "url",
    [
        "https://n8n.example.com/webhook/leadpilot",
        "https://hooks.example.org:8443/x?token=1",
        "https://93.184.215.14/hook",
    ],
)
def test_public_https_urls_are_accepted(url):
    check_url(url, allow_private=False)


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://n8n.example.com/hook", "https"),
        ("ftp://n8n.example.com/hook", "https"),
        ("https:///hook", "host"),
        ("https://user:pass@n8n.example.com/hook", "credentials"),
        ("https://localhost/hook", "this machine"),
        ("https://api.localhost/hook", "this machine"),
        ("https://127.0.0.1/hook", "private"),
        ("https://10.0.0.8/hook", "private"),
        ("https://192.168.1.20/hook", "private"),
        ("https://169.254.169.254/latest/meta-data", "private"),
        ("https://[::1]/hook", "private"),
    ],
)
def test_unsafe_urls_are_refused(url, reason):
    with pytest.raises(UnsafeURL, match=reason):
        check_url(url, allow_private=False)


def test_a_local_n8n_is_allowed_when_private_urls_are():
    check_url("http://localhost:5678/webhook/leadpilot", allow_private=True)
    check_url("http://n8n:5678/webhook/leadpilot", allow_private=True)


def test_credentials_are_refused_even_for_private_urls():
    with pytest.raises(UnsafeURL):
        check_url("http://u:p@localhost:5678/hook", allow_private=True)


def fake_dns(*addresses):
    def resolve(host, port, **_):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses]

    return resolve


def test_a_name_resolving_to_a_public_address_is_accepted(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns("93.184.215.14"))

    check_resolved_host("n8n.example.com", 443, allow_private=False)


def test_a_name_resolving_to_any_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns("93.184.215.14", "10.0.0.5"))

    with pytest.raises(UnsafeURL, match="private"):
        check_resolved_host("rebind.example.com", 443, allow_private=False)


def test_an_unknown_name_is_refused(monkeypatch):
    def fail(*_, **__):
        raise socket.gaierror("no such host")

    monkeypatch.setattr(socket, "getaddrinfo", fail)

    with pytest.raises(UnsafeURL, match="cannot resolve"):
        check_resolved_host("nowhere.example.com", 443, allow_private=False)


def test_resolution_is_skipped_when_private_urls_are_allowed(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns("127.0.0.1"))

    check_resolved_host("localhost", 5678, allow_private=True)
