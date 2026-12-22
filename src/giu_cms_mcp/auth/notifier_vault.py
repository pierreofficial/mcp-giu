"""The notifications copy, `web`'s side: wrap only (T114, D18 decision 1).

When a student turns notifications on, `web` seals their username and NT hash
into one copy per student (`notifier_vault`, T113):

- the plaintext is encrypted with AES-256-GCM under a fresh random 32-byte data
  key, with the user ID and the copy's ID as associated data, so a copy moved to
  another student's row doesn't decrypt;
- the data key is wrapped with RSA-OAEP-256 (SHA-256 for OAEP and MGF1, Key
  Vault's `RSA-OAEP-256`) under the **public** part of `notifier-vault-key`, and
  the key version is stored with it.

`web` holds only the public key and its version, as non-secret settings
(`NOTIFIER_PUBLIC_KEY`, `NOTIFIER_KEY_VERSION`); it has no Key Vault permission
on the key (T111 F8). Nothing here can unwrap or decrypt: only the notifier can,
through Key Vault (`giu_cms_mcp.notify.copy_key`). `web` refuses to start when
`NOTIFICATIONS_ENABLED` is on and the key settings are missing or invalid, and
never writes a copy without them.

The store helpers below change the notifications state and the copy together, in
the caller's transaction (D18 decisions 1.3, 1.4 and 2.3). The username, the NT
hash and the data key are never logged, and no error message holds them
(docs/engineering/security.md#notifications-key-d18).
"""

import base64
import binascii
import json
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Connection, delete, select, update

from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import (
    NOTIFIER_KEY_VERSION_VARIABLE,
    NOTIFIER_PUBLIC_KEY_VARIABLE,
    ConfigError,
    load_notifications_enabled,
)
from giu_cms_mcp.store.notifications import (
    NotifierCopy,
    NotifyState,
    Upstream,
    delete_copy,
    delete_link_codes,
    linked_chat,
    record_auth_failure,
    save_copy,
    set_notify_state,
    unlink_chat,
)
from giu_cms_mcp.store.vault import connections, users, vault_entries

DATA_KEY_BYTES = 32
"""AES-256: a fresh data key for every copy."""
COPY_NONCE_BYTES = 12
MIN_RSA_KEY_BITS = 2048
RSA_PUBLIC_EXPONENT = 65537

_AAD_PREFIX = b"giu-notify-v1\x00"
_KEY_VERSION = re.compile(r"[0-9A-Za-z-]{1,64}")


class NotifierCopyError(Exception):
    """A notifications copy can't be sealed or opened.

    Messages never contain a username, an NT hash, a data key or a wrapped key.
    """

    reason = "error"
    """What went wrong, for the `notify_unwrap_failed` log."""


@dataclass(frozen=True, slots=True, eq=False)
class NotifierPublicKey:
    """The public part of one version of `notifier-vault-key`.

    Not a secret: anyone with it can only wrap, never unwrap.
    """

    version: str
    key: RSAPublicKey

    def __repr__(self) -> str:
        return f"NotifierPublicKey(version={self.version!r})"


def copy_associated_data(user_id: UUID, copy_id: UUID) -> bytes:
    """The associated data of a copy: binds it to its student and its row."""
    return _AAD_PREFIX + user_id.bytes + copy_id.bytes


def _oaep() -> padding.OAEP:
    return padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()),
        algorithm=hashes.SHA256(),
        label=None,
    )


def wrap_data_key(data_key: bytes | bytearray, public_key: NotifierPublicKey) -> bytes:
    """Wrap a data key with RSA-OAEP-256 under `public_key`.

    Key Vault's `unwrapKey` with `RSA-OAEP-256` on the same key version reverses it.
    """
    if len(data_key) != DATA_KEY_BYTES:
        raise NotifierCopyError(f"A data key is {DATA_KEY_BYTES} bytes.")
    # RSA encrypt takes only `bytes`: this short-lived copy can't be overwritten,
    # like the plaintext JSON (docs/engineering/security.md).
    return public_key.key.encrypt(bytes(data_key), _oaep())


def seal_copy(
    credentials: CmsCredentials,
    user_id: UUID,
    public_key: NotifierPublicKey,
    now: datetime,
    *,
    copy_id: UUID | None = None,
) -> NotifierCopy:
    """Encrypt a student's username and NT hash as their notifications copy.

    Only the notifier can open it. The data key is overwritten before returning.
    """
    copy_id = uuid4() if copy_id is None else copy_id
    data_key = bytearray(secrets.token_bytes(DATA_KEY_BYTES))
    try:
        nonce = secrets.token_bytes(COPY_NONCE_BYTES)
        plaintext = json.dumps(
            {
                "u": credentials.username.get_secret_value(),
                "h": credentials.nt_hash.get_secret_value(),
            },
            separators=(",", ":"),
        ).encode()
        ciphertext = AESGCM(data_key).encrypt(
            nonce, plaintext, copy_associated_data(user_id, copy_id)
        )
        wrapped_key = wrap_data_key(data_key, public_key)
    finally:
        data_key[:] = bytes(len(data_key))
    return NotifierCopy(
        id=copy_id,
        ciphertext=ciphertext,
        nonce=nonce,
        wrapped_key=wrapped_key,
        key_version=public_key.version,
        created_at=now,
    )


# Settings


def parse_public_key(value: str) -> RSAPublicKey:
    """An RSA public key from a PEM (`-----BEGIN PUBLIC KEY-----`) or from the
    base64 of its DER on one line (handier in a `.env` file).

    Literal `\\n` sequences count as line breaks. Raises `ValueError` unless it is
    RSA, at least 2048 bits, with exponent 65537.
    """
    text = value.strip().replace("\\n", "\n")
    key: object
    try:
        if text.startswith("-----BEGIN"):
            key = serialization.load_pem_public_key(text.encode())
        else:
            der = base64.b64decode("".join(text.split()), validate=True)
            key = serialization.load_der_public_key(der)
    except (ValueError, binascii.Error, TypeError):
        raise ValueError("not a public key in PEM or base64 DER") from None
    rsa_key = key if isinstance(key, RSAPublicKey) else None
    if rsa_key is None:
        raise ValueError("not an RSA key")
    if rsa_key.key_size < MIN_RSA_KEY_BITS:
        raise ValueError(f"RSA keys must be at least {MIN_RSA_KEY_BITS} bits")
    if rsa_key.public_numbers().e != RSA_PUBLIC_EXPONENT:
        raise ValueError(f"the public exponent must be {RSA_PUBLIC_EXPONENT}")
    return rsa_key


def load_notifier_public_key(
    environ: Mapping[str, str],
) -> NotifierPublicKey | None:
    """`NOTIFIER_PUBLIC_KEY` and `NOTIFIER_KEY_VERSION`, or None if neither is set.

    Raises `ConfigError`, naming the variables but never quoting them, if only one
    is set or either is invalid.
    """
    raw_key = environ.get(NOTIFIER_PUBLIC_KEY_VARIABLE, "").strip()
    version = environ.get(NOTIFIER_KEY_VERSION_VARIABLE, "").strip()
    if not raw_key and not version:
        return None
    if not raw_key or not version:
        missing = (
            NOTIFIER_PUBLIC_KEY_VARIABLE
            if not raw_key
            else (NOTIFIER_KEY_VERSION_VARIABLE)
        )
        raise ConfigError(
            f"{NOTIFIER_PUBLIC_KEY_VARIABLE} and {NOTIFIER_KEY_VERSION_VARIABLE} go "
            f"together: {missing} is missing."
        )
    if not _KEY_VERSION.fullmatch(version):
        raise ConfigError(
            f"{NOTIFIER_KEY_VERSION_VARIABLE} must be the Key Vault key version: "
            "1 to 64 letters, digits or hyphens."
        )
    try:
        key = parse_public_key(raw_key)
    except ValueError as exc:
        raise ConfigError(
            f"{NOTIFIER_PUBLIC_KEY_VARIABLE} must be the public part of "
            f"notifier-vault-key: {exc}."
        ) from None
    return NotifierPublicKey(version, key)


def load_web_notifier_key(environ: Mapping[str, str]) -> NotifierPublicKey | None:
    """What `web` needs to write copies: None while `NOTIFICATIONS_ENABLED` is off.

    When it is on, the public key and its version are required (T111 F8): raises
    `ConfigError` if they are missing or invalid, so `web` doesn't start.
    """
    if not load_notifications_enabled(environ):
        return None
    key = load_notifier_public_key(environ)
    if key is None:
        raise ConfigError(
            f"NOTIFICATIONS_ENABLED is on, so {NOTIFIER_PUBLIC_KEY_VARIABLE} and "
            f"{NOTIFIER_KEY_VERSION_VARIABLE} are required."
        )
    return key


# State changes with the copy, in the caller's transaction


def _lock_state(
    connection: Connection, user_id: UUID
) -> tuple[bool, NotifyState | None]:
    """(whether the user exists, their `notify_state`), with the user's row locked."""
    row = connection.execute(
        select(users.c.notify_state).where(users.c.id == user_id).with_for_update()
    ).first()
    if row is None:
        return False, None
    return True, None if row.notify_state is None else NotifyState(row.notify_state)


def write_pending_copy(
    connection: Connection, user_id: UUID, copy: NotifierCopy
) -> bool:
    """The student turned notifications on (T115): store their copy, replacing an
    earlier one, and mark notifications `pending` until they press Start.

    False, and nothing written, if the user doesn't exist.
    """
    exists, _ = _lock_state(connection, user_id)
    if not exists:
        return False
    save_copy(connection, user_id, copy)
    set_notify_state(connection, user_id, NotifyState.PENDING)
    return True


def rearm_copy(
    connection: Connection, user_id: UUID, copy: NotifierCopy, now: datetime
) -> bool:
    """A student whose notifications are `auth_stopped` signed in again (T123): if
    Telegram is still linked, store the new copy, turn notifications back on and
    set `rearmed_at` to `now`, so the notifier says they are back on and sends what
    changed meanwhile as one summary (P13 R20, R25).

    False, and nothing written, in any other state or without a linked chat: `off`
    and `pending` are never turned on here.
    """
    exists, state = _lock_state(connection, user_id)
    if not exists or state is not NotifyState.AUTH_STOPPED:
        return False
    if linked_chat(connection, user_id) is None:
        return False
    save_copy(connection, user_id, copy)
    set_notify_state(connection, user_id, NotifyState.ON)
    connection.execute(
        update(users).where(users.c.id == user_id).values(rearmed_at=now)
    )
    return True


def _turn_off(connection: Connection, user_id: UUID) -> None:
    # Never turned on stays null.
    connection.execute(
        update(users)
        .where(users.c.id == user_id, users.c.notify_state.is_not(None))
        .values(notify_state=NotifyState.OFF)
    )


def stop_notifications(connection: Connection, user_id: UUID) -> bool:
    """The student turned notifications off (AI tool, website or `/stop`): delete
    the copy and mark them `off`. Telegram stays linked. True if a copy existed."""
    deleted = delete_copy(connection, user_id)
    _turn_off(connection, user_id)
    return deleted


def unlink_notifications(connection: Connection, user_id: UUID) -> bool:
    """The student unlinked Telegram: forget the chat and unused link codes, delete
    the copy and mark notifications `off`. True if a copy existed."""
    unlink_chat(connection, user_id)
    delete_link_codes(connection, user_id)
    return stop_notifications(connection, user_id)


def stop_after_auth_failure(
    connection: Connection, user_id: UUID, upstream: Upstream, now: datetime
) -> bool:
    """A 401 from `upstream` for this student (D18 decisions 2.2 and 2.3): record
    it, delete the copy and mark notifications that were `pending` or `on` as
    `auth_stopped`. True if a copy existed."""
    record_auth_failure(connection, user_id, upstream, now)
    deleted = delete_copy(connection, user_id)
    connection.execute(
        update(users)
        .where(
            users.c.id == user_id,
            users.c.notify_state.in_([NotifyState.PENDING, NotifyState.ON]),
        )
        .values(notify_state=NotifyState.AUTH_STOPPED)
    )
    return deleted


def invalidate_connections(connection: Connection, user_id: UUID) -> int:
    """The CMS rejected the student's password: every active connection becomes
    `invalid` and its vault entry is deleted, so the stale hash is never tried again
    (D04). Returns how many connections were invalidated."""
    ids = (
        connection.execute(
            update(connections)
            .where(connections.c.user_id == user_id, connections.c.status == "active")
            .values(status="invalid")
            .returning(connections.c.id)
        )
        .scalars()
        .all()
    )
    if ids:
        connection.execute(
            delete(vault_entries).where(vault_entries.c.connection_id.in_(ids))
        )
    return len(ids)


def refuse_login(
    connection: Connection, user_id: UUID, upstream: Upstream, now: datetime
) -> int:
    """A login for this student got a 401 from `upstream`, in either process (T122,
    D18 decision 2): in the caller's transaction, a CMS 401 ends the connections
    (D04), and either 401 records the flag, deletes the copy and stops
    notifications. Idempotent: a second call changes nothing but keeps the first
    failure time. Returns how many connections were invalidated."""
    count = (
        invalidate_connections(connection, user_id) if upstream is Upstream.CMS else 0
    )
    stop_after_auth_failure(connection, user_id, upstream, now)
    return count
