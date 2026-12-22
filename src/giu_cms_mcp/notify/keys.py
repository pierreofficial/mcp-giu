"""The notifier's keyed hashes: `item_key`, `fingerprint` and `event_key` (T113).

Each is HMAC-SHA256 with `notifier-hmac-key` (32 random bytes, read only by the
notifier, D18) of a sequence of length-prefixed fields:

1. a purpose tag with its version (`item:v1`, `fp:v1`, `event:v1`), so the three
   kinds can never equal each other, even for the same input;
2. the student's user ID, so two students who saw the same thing (for example the
   same grade on the same element) get different values (T111 F5);
3. the category (`grades`, `exam_seats`, ...);
4. the item's identity, then, for a fingerprint, what was seen.

The item and what was seen are each a sequence of text parts, packed as one field
of length-prefixed parts, so `("a", "b")` and `("ab",)` or a part moved from the
item to what was seen give different input. Every length is 4 bytes, big-endian.

Without the key a value can't be reversed by hashing guesses, and nothing in the
database says what was seen: a grade value is never stored, only folded into a
fingerprint. Changing what goes into a hash needs a new version in its tag, so old
and new rows never match by accident (a changed fingerprint would otherwise look
like a change to the student).

Only the standard library and `config.Secret` are imported here.
"""

import hashlib
import hmac
from collections.abc import Sequence
from uuid import UUID

from giu_cms_mcp.config import Secret

NOTIFY_HMAC_KEY_BYTES = 32
"""The length of `notifier-hmac-key`."""

ITEM_TAG = b"item:v1"
FINGERPRINT_TAG = b"fp:v1"
EVENT_TAG = b"event:v1"

type Parts = Sequence[str]
"""The text parts that identify an item or an event, or say what was seen."""


def _field(value: bytes) -> bytes:
    return len(value).to_bytes(4, "big") + value


def _parts(parts: Parts) -> bytes:
    if isinstance(parts, str):
        # A bare string would be split into characters; callers pass a tuple.
        raise TypeError("Pass the parts as a sequence of strings, not one string.")
    return b"".join(_field(part.encode()) for part in parts)


class NotifyHasher:
    """Makes `item_key`, `fingerprint` and `event_key` with `notifier-hmac-key`.

    Every value is 32 bytes. Use it only in the notifier, which alone holds the key;
    `web` and the worker never need it.
    """

    __slots__ = ("_key",)

    def __init__(self, key: Secret[bytes]) -> None:
        if len(key.get_secret_value()) != NOTIFY_HMAC_KEY_BYTES:
            raise ValueError(
                f"The notifier HMAC key must be {NOTIFY_HMAC_KEY_BYTES} bytes."
            )
        self._key = key

    def __repr__(self) -> str:
        return "NotifyHasher(***)"

    def item_key(self, user_id: UUID, category: str, item: Parts) -> bytes:
        """`notify_fingerprints.item_key`: which item, for example a course and a
        grade element. Stable while the item exists, whatever is seen in it."""
        return self._digest(ITEM_TAG, user_id, category, _parts(item))

    def fingerprint(
        self, user_id: UUID, category: str, item: Parts, seen: Parts
    ) -> bytes:
        """`notify_fingerprints.fingerprint`: what was seen in the item (for a grade,
        the value too). A different value gives a different fingerprint."""
        return self._digest(
            FINGERPRINT_TAG, user_id, category, _parts(item), _parts(seen)
        )

    def event_key(self, user_id: UUID, category: str, event: Parts) -> bytes:
        """`notify_sent_log.event_key`: one message, so it is never sent twice."""
        return self._digest(EVENT_TAG, user_id, category, _parts(event))

    def _digest(self, tag: bytes, user_id: UUID, category: str, *rest: bytes) -> bytes:
        message = b"".join(
            _field(field) for field in (tag, user_id.bytes, category.encode(), *rest)
        )
        return hmac.new(self._key.get_secret_value(), message, hashlib.sha256).digest()
