"""Pure-stdlib AES-128/256 (CBC + GCM) and Windows DPAPI.

Only used by the cookie importer, so the sizes are tiny and a byte-oriented
textbook implementation is plenty.  No third-party crypto library is needed at
runtime.  Tests pin NIST/SP800-38A/FIPS-197 vectors in tests/test_aes.py.
"""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import struct
import sys


def _xtime(a: int) -> int:
    a <<= 1
    return (a ^ 0x11B) if a & 0x100 else a


def _gmul(a: int, b: int) -> int:
    p = 0
    while b:
        if b & 1:
            p ^= a
        a = _xtime(a)
        b >>= 1
    return p


def _build_sbox() -> tuple[bytes, bytes]:
    # multiplicative inverse in GF(2^8) then the affine transform
    inv = [0] * 256
    for a in range(1, 256):
        for b in range(1, 256):
            if _gmul(a, b) == 1:
                inv[a] = b
                break
    sbox = []
    for a in range(256):
        x = inv[a]
        s = x ^ 0x63
        for shift in range(1, 5):
            s ^= ((x << shift) | (x >> (8 - shift))) & 0xFF
        sbox.append(s)
    inv_sbox = [0] * 256
    for i, v in enumerate(sbox):
        inv_sbox[v] = i
    return bytes(sbox), bytes(inv_sbox)


SBOX, INV_SBOX = _build_sbox()


class AES:
    """Block cipher; supports 16/24/32-byte keys."""

    def __init__(self, key: bytes) -> None:
        if len(key) not in (16, 24, 32):
            raise ValueError("AES key must be 16, 24 or 32 bytes")
        self._nk = len(key) // 4
        self._nr = self._nk + 6
        words = [list(key[4 * i:4 * i + 4]) for i in range(self._nk)]
        rcon = 1
        for i in range(self._nk, 4 * (self._nr + 1)):
            t = list(words[i - 1])
            if i % self._nk == 0:
                t = t[1:] + t[:1]
                t = [SBOX[b] for b in t]
                t[0] ^= rcon
                rcon = _xtime(rcon)
            elif self._nk > 6 and i % self._nk == 4:
                t = [SBOX[b] for b in t]
            words.append([words[i - self._nk][j] ^ t[j] for j in range(4)])
        self._rk = words

    # --- block primitives -------------------------------------------------
    def _add_round_key(self, s: list[int], rnd: int) -> None:
        for c in range(4):
            for r in range(4):
                s[4 * c + r] ^= self._rk[4 * rnd + c][r]

    def encrypt_block(self, block: bytes) -> bytes:
        s = list(block)
        self._add_round_key(s, 0)
        for rnd in range(1, self._nr):
            s = [SBOX[b] for b in s]
            # ShiftRows (state is column-major: s[4*c+r])
            s = [s[0], s[5], s[10], s[15],
                 s[4], s[9], s[14], s[3],
                 s[8], s[13], s[2], s[7],
                 s[12], s[1], s[6], s[11]]
            mixed = []
            for c in range(4):
                a = s[4 * c:4 * c + 4]
                mixed += [
                    _gmul(a[0], 2) ^ _gmul(a[1], 3) ^ a[2] ^ a[3],
                    a[0] ^ _gmul(a[1], 2) ^ _gmul(a[2], 3) ^ a[3],
                    a[0] ^ a[1] ^ _gmul(a[2], 2) ^ _gmul(a[3], 3),
                    _gmul(a[0], 3) ^ a[1] ^ a[2] ^ _gmul(a[3], 2),
                ]
            s = mixed
            self._add_round_key(s, rnd)
        s = [SBOX[b] for b in s]
        s = [s[0], s[5], s[10], s[15],
             s[4], s[9], s[14], s[3],
             s[8], s[13], s[2], s[7],
             s[12], s[1], s[6], s[11]]
        self._add_round_key(s, self._nr)
        return bytes(s)

    def decrypt_block(self, block: bytes) -> bytes:
        s = list(block)
        self._add_round_key(s, self._nr)
        for rnd in range(self._nr - 1, 0, -1):
            s = [s[0], s[13], s[10], s[7],
                 s[4], s[1], s[14], s[11],
                 s[8], s[5], s[2], s[15],
                 s[12], s[9], s[6], s[3]]
            s = [INV_SBOX[b] for b in s]
            self._add_round_key(s, rnd)
            mixed = []
            for c in range(4):
                a = s[4 * c:4 * c + 4]
                mixed += [
                    _gmul(a[0], 14) ^ _gmul(a[1], 11) ^ _gmul(a[2], 13) ^ _gmul(a[3], 9),
                    _gmul(a[0], 9) ^ _gmul(a[1], 14) ^ _gmul(a[2], 11) ^ _gmul(a[3], 13),
                    _gmul(a[0], 13) ^ _gmul(a[1], 9) ^ _gmul(a[2], 14) ^ _gmul(a[3], 11),
                    _gmul(a[0], 11) ^ _gmul(a[1], 13) ^ _gmul(a[2], 9) ^ _gmul(a[3], 14),
                ]
            s = mixed
        s = [s[0], s[13], s[10], s[7],
             s[4], s[1], s[14], s[11],
             s[8], s[5], s[2], s[15],
             s[12], s[9], s[6], s[3]]
        s = [INV_SBOX[b] for b in s]
        self._add_round_key(s, 0)
        return bytes(s)


# --- CBC -----------------------------------------------------------------

def cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    if len(iv) != 16 or len(data) % 16:
        raise ValueError("bad CBC input sizes")
    aes = AES(key)
    prev = iv
    out = bytearray()
    for off in range(0, len(data), 16):
        block = bytes(a ^ b for a, b in zip(data[off:off + 16], prev))
        prev = aes.encrypt_block(block)
        out += prev
    return bytes(out)


def cbc_decrypt(key: bytes, iv: bytes, data: bytes, unpad: bool = True) -> bytes:
    if len(iv) != 16 or len(data) % 16 or not data:
        raise ValueError("bad CBC input sizes")
    aes = AES(key)
    prev = iv
    out = bytearray()
    for off in range(0, len(data), 16):
        block = data[off:off + 16]
        plain = aes.decrypt_block(block)
        out += bytes(a ^ b for a, b in zip(plain, prev))
        prev = block
    if unpad:
        pad = out[-1]
        if not 1 <= pad <= 16 or out[-pad:] != bytes([pad]) * pad:
            raise ValueError("bad PKCS7 padding")
        del out[-pad:]
    return bytes(out)


# --- GCM (NIST SP 800-38D) ------------------------------------------------

_R = 0xE1 << 120


def _gf128_mul(x: int, y: int) -> int:
    z = 0
    v = y
    for i in range(127, -1, -1):
        if (x >> i) & 1:
            z ^= v
        v = (v >> 1) ^ _R if v & 1 else v >> 1
    return z


class _GHash:
    def __init__(self, h: bytes) -> None:
        self.h = int.from_bytes(h, "big")
        self.y = 0

    def update(self, data: bytes) -> None:
        for off in range(0, len(data), 16):
            block = data[off:off + 16].ljust(16, b"\0")
            self.y = _gf128_mul(self.y ^ int.from_bytes(block, "big"), self.h)

    def digest(self) -> bytes:
        return self.y.to_bytes(16, "big")


def _ghash(h: bytes, aad: bytes, ciphertext: bytes) -> bytes:
    g = _GHash(h)
    g.update(aad + b"\0" * (-len(aad) % 16))
    g.update(ciphertext + b"\0" * (-len(ciphertext) % 16))
    g.update(struct.pack(">QQ", len(aad) * 8, len(ciphertext) * 8))
    return g.digest()


def _gctr(aes: AES, j0: bytes, data: bytes) -> bytes:
    prefix, ctr = j0[:12], int.from_bytes(j0[12:], "big")
    out = bytearray()
    for off in range(0, len(data), 16):
        ctr = (ctr + 1) & 0xFFFFFFFF
        ks = aes.encrypt_block(prefix + ctr.to_bytes(4, "big"))
        chunk = data[off:off + 16]
        out += bytes(a ^ b for a, b in zip(chunk, ks))
    return bytes(out)


def _j0(h: bytes, nonce: bytes, tag_len: int) -> bytes:
    if len(nonce) == 12:
        return nonce + b"\0\0\0\1"
    g = _GHash(h)
    g.update(nonce + b"\0" * (-len(nonce) % 16))
    g.update(struct.pack(">QQ", 0, len(nonce) * 8))
    return g.digest()


class InvalidTag(Exception):
    pass


def gcm_encrypt(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    aes = AES(key)
    h = aes.encrypt_block(bytes(16))
    j0 = _j0(h, nonce, 16)
    ct = _gctr(aes, j0, plaintext)
    tag = bytes(a ^ b for a, b in zip(aes.encrypt_block(j0), _ghash(h, aad, ct)))
    return ct + tag


def gcm_decrypt(key: bytes, nonce: bytes, data: bytes, aad: bytes = b"") -> bytes:
    if len(data) < 16:
        raise InvalidTag("ciphertext shorter than tag")
    ct, tag = data[:-16], data[-16:]
    aes = AES(key)
    h = aes.encrypt_block(bytes(16))
    j0 = _j0(h, nonce, 16)
    expect = bytes(a ^ b for a, b in zip(aes.encrypt_block(j0), _ghash(h, aad, ct)))
    if not hmac.compare_digest(tag, expect):
        raise InvalidTag("GCM tag mismatch")
    return _gctr(aes, j0, ct)


# --- Windows DPAPI --------------------------------------------------------

CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def dpapi_unprotect(data: bytes) -> bytes:
    """Decrypt data encrypted by CryptProtectData for the current Windows user."""
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    from ctypes import wintypes

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


# --- Chromium key handling ------------------------------------------------

def chromium_key_windows(local_state_encrypted_key_b64: str) -> bytes:
    """Local State 'os_crypt.encrypted_key' -> raw AES-256 key."""
    import base64

    raw = base64.b64decode(local_state_encrypted_key_b64)
    if raw.startswith(b"DPAPI"):
        raw = raw[5:]
    return dpapi_unprotect(raw)


def chromium_key_posix(password: bytes, iterations: int) -> bytes:
    import hashlib

    return hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", iterations, 16)


def chromium_decrypt(blob: bytes, key: bytes, host: str | None = None) -> str:
    """Decrypt one Chromium v10/v11 cookie value.

    Windows uses AES-256-GCM with a 12-byte nonce; macOS/Linux use AES-128-CBC
    with a 16-space IV.  On Windows the plaintext starts with
    SHA256(host_key); pass ``host`` so matching prefixes are stripped.
    v20 (app-bound) blobs cannot be decrypted offline and raise a specific
    error; the caller should fall back to CDP.
    """
    if blob.startswith(b"v20"):
        raise InvalidTag("app-bound cookie (v20): use the CDP path")
    if not blob.startswith((b"v10", b"v11")):
        raise ValueError("not a Chromium encrypted value")
    body = blob[3:]
    if len(key) == 32:  # Windows GCM
        raw = gcm_decrypt(key, body[:12], body[12:])
        if host is not None and raw[:32] == hashlib.sha256(host.encode()).digest():
            raw = raw[32:]
        return raw.decode("utf-8")
    return cbc_decrypt(key, b" " * 16, body).decode("utf-8")
