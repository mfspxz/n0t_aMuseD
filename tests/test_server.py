"""Bind policy: the anonymous WebDAV provider must stay on loopback."""
import pytest

from muse_drive.server import require_loopback


def test_non_loopback_bind_rejected():
    for bad in ("0.0.0.0", "192.168.1.5", "::", "example.com", "", "  "):
        with pytest.raises(ValueError):
            require_loopback(bad)


def test_loopback_bind_accepted():
    for ok in ("127.0.0.1", "::1", "localhost", " LocalHost "):
        assert require_loopback(ok) in ("127.0.0.1", "::1", "localhost")
