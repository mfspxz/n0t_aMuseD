"""Known-answer tests for the stdlib AES/DPAPI helper."""
from __future__ import annotations

import binascii
import sys

import pytest

from muse_drive import _aes


def h(s: str) -> bytes:
    return binascii.unhexlify(s)


def test_aes256_fips197_block():
    cipher = _aes.AES(bytes(range(32)))
    pt = h("00112233445566778899aabbccddeeff")
    ct = cipher.encrypt_block(pt)
    assert ct.hex() == "8ea2b7ca516745bfeafc49904b496089"
    assert cipher.decrypt_block(ct) == pt


def test_aes128_block_roundtrip():
    cipher = _aes.AES(bytes(range(16)))
    pt = h("00112233445566778899aabbccddeeff")
    assert cipher.decrypt_block(cipher.encrypt_block(pt)) == pt


def test_cbc256_sp800_38a_first_block():
    key = bytes(range(32))
    iv = bytes(range(16))
    pt = h("6bc1bee22e409f96e93d7e117393172a")
    ct = _aes.cbc_encrypt(key, iv, pt)
    assert ct.hex() == "e07836277c862d6e5be37b990bd2d641"
    # decrypt with pad (no padding present -> unpad raises), so use unpad=False
    assert _aes.cbc_decrypt(key, iv, ct, unpad=False) == pt


def test_cbc128_sp800_38a_first_block():
    key = h("2b7e151628aed2a6abf7158809cf4f3c")
    iv = h("000102030405060708090a0b0c0d0e0f")
    pt = h("6bc1bee22e409f96e93d7e117393172a")
    assert _aes.cbc_encrypt(key, iv, pt).hex() == "7649abac8119b246cee98e9b12e9197d"


def test_cbc_pkcs7_roundtrip():
    key = b"k" * 16
    iv = b" " * 16
    pt = b"hatch_sess=abc123"
    ct = _aes.cbc_encrypt(key, iv, pt + bytes([16 - len(pt) % 16]) * (16 - len(pt) % 16))
    assert _aes.cbc_decrypt(key, iv, ct) == pt


def test_cbc_rejects_bad_padding():
    key = b"k" * 16
    with pytest.raises(ValueError):
        _aes.cbc_decrypt(key, b" " * 16, bytes(16))


def test_gcm128_known_tag():
    ct = _aes.gcm_encrypt(bytes(16), bytes(12), b"")
    assert ct.hex() == "58e2fccefa7e3061367f1d57a4e7455a"


def test_gcm256_known_tag():
    ct = _aes.gcm_encrypt(bytes(32), bytes(12), b"")
    assert ct.hex() == "530f8afbc74536b9a963b4f1c4cb738b"


def test_gcm_roundtrip_with_aad():
    key = bytes(range(32))
    nonce = bytes(range(12))
    msg = "session=not-a-real-token".encode()
    blob = _aes.gcm_encrypt(key, nonce, msg, aad=b"muse.ai")
    assert _aes.gcm_decrypt(key, nonce, blob, aad=b"muse.ai") == msg


def test_gcm_tag_mismatch():
    key = bytes(range(32))
    blob = _aes.gcm_encrypt(key, bytes(12), b"x")
    with pytest.raises(_aes.InvalidTag):
        _aes.gcm_decrypt(key, bytes(12), blob[:-1] + bytes([blob[-1] ^ 1]))


def test_chromium_v10_helpers():
    key = b"k" * 32
    nonce = b"\x11" * 12
    blob = b"v10" + nonce + _aes.gcm_encrypt(key, nonce, b"hello")
    assert _aes.chromium_decrypt(blob, key) == "hello"
    # CBC (mac/linux) shape: v10 + IV is fixed 16 spaces
    cbc = b"v10" + _aes.cbc_encrypt(b"k" * 16, b" " * 16,
                                    b"hi" + b"\x0e" * 14)
    assert _aes.chromium_decrypt(cbc, b"k" * 16) == "hi"


def test_chromium_v20_refuses_offline():
    with pytest.raises(_aes.InvalidTag, match="CDP"):
        _aes.chromium_decrypt(b"v20whatever", b"k" * 32)


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_dpapi_roundtrip_windows():
    import ctypes
    from ctypes import wintypes

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    secret = b"muse-drive-dpapi-selftest"
    buf = ctypes.create_string_buffer(secret, len(secret))
    bin_ = BLOB(len(secret), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    bout = BLOB()
    assert crypt32.CryptProtectData(ctypes.byref(bin_), None, None, None, None,
                                    0, ctypes.byref(bout))
    try:
        protected = ctypes.string_at(bout.pbData, bout.cbData)
    finally:
        kernel32.LocalFree(bout.pbData)
    assert _aes.dpapi_unprotect(protected) == secret
