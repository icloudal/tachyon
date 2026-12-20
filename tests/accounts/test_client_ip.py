from django.test import RequestFactory, override_settings

from accounts.client_ip import client_ip

rf = RequestFactory()


def test_without_trusted_proxy_uses_remote_addr_and_ignores_header():
    r = rf.get("/", REMOTE_ADDR="203.0.113.5", HTTP_X_FORWARDED_FOR="1.2.3.4")
    assert client_ip(r) == "203.0.113.5"


@override_settings(TACHYON_TRUSTED_PROXIES=["10.42.0.0/16"])
def test_trusted_proxy_uses_last_untrusted_hop():
    r = rf.get("/", REMOTE_ADDR="10.42.0.7", HTTP_X_FORWARDED_FOR="6.6.6.6, 198.51.100.9")
    assert client_ip(r) == "198.51.100.9"


@override_settings(TACHYON_TRUSTED_PROXIES=["10.42.0.0/16"])
def test_untrusted_sender_cannot_spoof():
    r = rf.get("/", REMOTE_ADDR="203.0.113.5", HTTP_X_FORWARDED_FOR="10.42.0.1")
    assert client_ip(r) == "203.0.113.5"


@override_settings(TACHYON_TRUSTED_PROXIES=["10.42.0.0/16"])
def test_garbage_header_falls_back():
    r = rf.get("/", REMOTE_ADDR="10.42.0.7", HTTP_X_FORWARDED_FOR="nonsense")
    assert client_ip(r) == "10.42.0.7"
