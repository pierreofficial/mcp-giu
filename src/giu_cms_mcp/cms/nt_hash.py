"""NT hash of a password, for NTLM login without keeping the password.

The NT hash is MD4 of the UTF-16LE password. MD4 is implemented here because
OpenSSL 3 (and so `hashlib`) usually doesn't offer it.
"""

import re
import struct

from giu_cms_mcp.config import Secret

_MASK = 0xFFFFFFFF
_NT_HASH_PATTERN = re.compile(r"[0-9A-Fa-f]{32}")


def nt_hash_from_password(password: Secret[str]) -> Secret[str]:
    """Return the NT hash of `password` as 32 uppercase hex digits."""
    digest = md4(password.get_secret_value().encode("utf-16-le"))
    return Secret(digest.hex().upper())


def is_nt_hash(value: str) -> bool:
    """Whether `value` has the form of an NT hash (32 hex digits)."""
    return _NT_HASH_PATTERN.fullmatch(value) is not None


def md4(data: bytes) -> bytes:
    """MD4 digest (RFC 1320)."""
    message = bytearray(data)
    bit_length = (8 * len(data)) & 0xFFFFFFFFFFFFFFFF
    message.append(0x80)
    while len(message) % 64 != 56:
        message.append(0)
    message += struct.pack("<Q", bit_length)

    state = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476]
    for offset in range(0, len(message), 64):
        words = struct.unpack("<16I", message[offset : offset + 64])
        a, b, c, d = state
        for i in range(16):
            f = (b & c) | (~b & d)
            a, b, c, d = (
                d,
                _rotl((a + f + words[i]) & _MASK, (3, 7, 11, 19)[i % 4]),
                b,
                c,
            )
        for i in range(16):
            g = (b & c) | (b & d) | (c & d)
            k = (i % 4) * 4 + i // 4
            a, b, c, d = (
                d,
                _rotl((a + g + words[k] + 0x5A827999) & _MASK, (3, 5, 9, 13)[i % 4]),
                b,
                c,
            )
        for i in range(16):
            h = b ^ c ^ d
            k = (0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15)[i]
            a, b, c, d = (
                d,
                _rotl((a + h + words[k] + 0x6ED9EBA1) & _MASK, (3, 9, 11, 15)[i % 4]),
                b,
                c,
            )
        state = [(s + v) & _MASK for s, v in zip(state, (a, b, c, d), strict=True)]
    return struct.pack("<4I", *state)


def _rotl(value: int, shift: int) -> int:
    return ((value << shift) | (value >> (32 - shift))) & _MASK
