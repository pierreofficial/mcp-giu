"""The notifications copy, the notifier's side: unwrap and open (T114, D18).

Only the notifier imports this module; `web` has no path to it (a test checks).
In production the notifier unwraps a copy's data key through Key Vault's
`unwrapKey` (`RSA-OAEP-256`) on `notifier-vault-key`, as its own managed identity
(`AZURE_CLIENT_ID`), the only identity with that permission. In dev mode a local
RSA private key file stands in (`NOTIFIER_DEV_KEY_FILE`).

Once per check round (one student's due categories, T117) `open_round`:

- unwraps the data key with **no cache** (D18 decision 1.6), holds it in a
  `bytearray` and overwrites it as soon as the copy is decrypted;
- returns the student's username and NT hash in `Secret`s, which the caller drops
  when the round ends.

An unwrap failure is logged as `notify_unwrap_failed` with a reason and nothing
else (T126 alerts on it). A temporary one (Key Vault unreachable, throttled, or the
notifier's identity refused) keeps the copy for the next round. A permanent one
(the key version is gone, or the copy doesn't decrypt) deletes the copy, turns
notifications off and sends the student one message saying how to turn them back
on.

Key rotation re-wraps instead of dropping copies (T111 F9): `rewrap_copies`
unwraps each data key with its old version and wraps it with the new public key.
The old version can be disabled once `copy_key_versions` no longer lists it.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

from azure.core.credentials import TokenCredential
from azure.core.exceptions import (
    AzureError,
    ClientAuthenticationError,
    HttpResponseError,
)
from azure.identity import ManagedIdentityCredential
from azure.keyvault.keys import KeyClient
from azure.keyvault.keys.crypto import CryptographyClient, KeyWrapAlgorithm
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.rsa import (
    RSAPrivateKey,
    RSAPublicNumbers,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Engine, update

from giu_cms_mcp.auth.notifier_vault import (
    DATA_KEY_BYTES,
    NotifierCopyError,
    NotifierPublicKey,
    copy_associated_data,
    load_notifier_public_key,
    wrap_data_key,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import (
    AZURE_CLIENT_ID_VARIABLE,
    NOTIFIER_DEV_KEY_FILE_VARIABLE,
    NOTIFIER_KEY_VERSION_VARIABLE,
    NOTIFIER_PUBLIC_KEY_VARIABLE,
    NOTIFIER_VAULT_KEY_ID_VARIABLE,
    ConfigError,
    Secret,
)
from giu_cms_mcp.store.notifications import (
    NotifierCopy,
    NotifyState,
    copies_to_rewrap,
    count_copies_by_version,
    delete_copy,
    linked_chat,
    load_copy,
    update_wrapped_key,
)
from giu_cms_mcp.store.vault import users

logger = logging.getLogger(__name__)

REWRAP_BATCH = 50

UNWRAP_FAILED_MESSAGE = (
    "GIU notifications have stopped: your saved sign-in for notifications "
    "couldn't be opened, so no more checks will run. To turn them back on, ask "
    "your AI app to link Telegram again (telegram_link), or tick \u201cNotify me on "
    "Telegram\u201d the next time you sign in."
)
"""The one message a student gets when their copy can't be opened (T111 F9)."""

SendMessage = Callable[[int, str], Awaitable[object]]
"""Sends `text` to a Telegram chat ID (the notifier's bot client, T117)."""


class UnwrapError(NotifierCopyError):
    """A data key can't be unwrapped. The message holds no key material."""


class UnwrapUnavailable(UnwrapError):
    """Temporary: Key Vault can't be reached, throttles, or refuses the identity.
    The copy is kept for the next round."""

    reason = "unavailable"


class UnwrapRefused(UnwrapError):
    """Permanent: the key version is gone or rejects this wrapped key."""

    reason = "refused"


class CopyDoesNotOpen(NotifierCopyError):
    """Permanent: the data key doesn't decrypt the copy (altered, or moved to
    another student's row)."""

    reason = "corrupt"


class KeyUnwrapper(Protocol):
    """Unwraps data keys with the private part of `notifier-vault-key`."""

    def unwrap(self, version: str, wrapped_key: bytes) -> bytearray:
        """The data key `wrapped_key` wraps under key version `version`, in a buffer
        the caller overwrites after use. Raises `UnwrapUnavailable` or
        `UnwrapRefused`."""
        ...

    def public_numbers(self, version: str) -> RSAPublicNumbers:
        """The public numbers of key version `version`, to check the deployed
        `NOTIFIER_PUBLIC_KEY` against."""
        ...


def _oaep() -> padding.OAEP:
    return padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()),
        algorithm=hashes.SHA256(),
        label=None,
    )


def _zero(buffer: bytearray) -> None:
    buffer[:] = bytes(len(buffer))


class LocalKeyUnwrapper:
    """Dev mode and tests: local RSA private keys, by key version."""

    def __init__(self, keys: Mapping[str, RSAPrivateKey]) -> None:
        self._keys = dict(keys)

    def __repr__(self) -> str:
        return f"LocalKeyUnwrapper(versions={sorted(self._keys)!r})"

    def unwrap(self, version: str, wrapped_key: bytes) -> bytearray:
        key = self._keys.get(version)
        if key is None:
            raise UnwrapRefused("No local key has this version.")
        try:
            return bytearray(key.decrypt(wrapped_key, _oaep()))
        except ValueError:
            raise UnwrapRefused("The local key doesn't unwrap this key.") from None

    def public_numbers(self, version: str) -> RSAPublicNumbers:
        key = self._keys.get(version)
        if key is None:
            raise ConfigError("The local notifications key has another version.")
        return key.public_key().public_numbers()


_TEMPORARY_STATUS = frozenset({408, 429})


class KeyVaultUnwrapper:
    """Production: `unwrapKey` on `notifier-vault-key` in Key Vault, as the
    notifier's identity. Each call asks Key Vault again: nothing is cached."""

    def __init__(self, key_id: str, credential: TokenCredential) -> None:
        self._key_id = key_id.rstrip("/")
        self._credential = credential

    def __repr__(self) -> str:
        return f"KeyVaultUnwrapper({self._key_id!r})"

    def unwrap(self, version: str, wrapped_key: bytes) -> bytearray:
        client = CryptographyClient(f"{self._key_id}/{version}", self._credential)
        try:
            result = client.unwrap_key(KeyWrapAlgorithm.rsa_oaep_256, wrapped_key)
        except ClientAuthenticationError:
            raise UnwrapUnavailable("The notifier's identity was refused.") from None
        except HttpResponseError as exc:
            # 404: the version is gone; 400: it rejects this wrapped key. A 403
            # (role removed, key disabled) is the operator's to fix: keep copies.
            status = exc.status_code or 0
            if status in (400, 404):
                raise UnwrapRefused(
                    f"Key Vault refused the unwrap ({status})."
                ) from None
            raise UnwrapUnavailable(
                f"Key Vault failed the unwrap ({status})."
            ) from None
        except AzureError:
            raise UnwrapUnavailable("Key Vault couldn't be reached.") from None
        return bytearray(result.key)

    def public_numbers(self, version: str) -> RSAPublicNumbers:
        url = urlsplit(self._key_id)
        name = url.path.rsplit("/", 1)[-1]
        client = KeyClient(f"{url.scheme}://{url.netloc}", self._credential)
        jwk = client.get_key(name, version=version).key
        # JsonWebKey sets its fields in __init__ without declaring them.
        n: bytes | None = getattr(jwk, "n", None)
        e: bytes | None = getattr(jwk, "e", None)
        if n is None or e is None:
            raise ConfigError("notifier-vault-key isn't an RSA key.")
        return RSAPublicNumbers(int.from_bytes(e, "big"), int.from_bytes(n, "big"))


@dataclass(frozen=True, slots=True)
class NotifierKeys:
    """What the notifier needs: an unwrapper, and the current public key, which
    `web` wraps new copies with and re-wraps target."""

    unwrapper: KeyUnwrapper
    current: NotifierPublicKey


def _check_key_id(key_id: str) -> str:
    url = urlsplit(key_id.rstrip("/"))
    parts = url.path.strip("/").split("/")
    if url.scheme != "https" or not url.netloc or len(parts) != 2 or parts[0] != "keys":
        raise ConfigError(
            f"{NOTIFIER_VAULT_KEY_ID_VARIABLE} must be the key's URI without a "
            "version, like https://<vault>.vault.azure.net/keys/notifier-vault-key."
        )
    return f"https://{url.netloc}/keys/{parts[1]}"


def _load_dev_key(path: str) -> RSAPrivateKey:
    try:
        key = serialization.load_pem_private_key(Path(path).read_bytes(), None)
    except (OSError, ValueError, TypeError):
        raise ConfigError(
            f"{NOTIFIER_DEV_KEY_FILE_VARIABLE} must name an unencrypted RSA private "
            "key in PEM."
        ) from None
    if not isinstance(key, RSAPrivateKey):
        raise ConfigError(f"{NOTIFIER_DEV_KEY_FILE_VARIABLE} isn't an RSA key.")
    return key


def load_notifier_keys(environ: Mapping[str, str]) -> NotifierKeys:
    """The notifier's key settings. Raises `ConfigError`, naming variables only.

    `NOTIFIER_PUBLIC_KEY` and `NOTIFIER_KEY_VERSION` are required, and exactly one
    of `NOTIFIER_VAULT_KEY_ID` (with `AZURE_CLIENT_ID`) or `NOTIFIER_DEV_KEY_FILE`.
    A dev key file must hold the private part of `NOTIFIER_PUBLIC_KEY`; for Key
    Vault, call `check_deployed_key` once at start-up.
    """
    current = load_notifier_public_key(environ)
    if current is None:
        raise ConfigError(
            f"The notifier needs {NOTIFIER_PUBLIC_KEY_VARIABLE} and "
            f"{NOTIFIER_KEY_VERSION_VARIABLE}."
        )
    key_id = environ.get(NOTIFIER_VAULT_KEY_ID_VARIABLE, "").strip()
    dev_file = environ.get(NOTIFIER_DEV_KEY_FILE_VARIABLE, "").strip()
    if bool(key_id) == bool(dev_file):
        raise ConfigError(
            f"Set exactly one of {NOTIFIER_VAULT_KEY_ID_VARIABLE} (Key Vault) and "
            f"{NOTIFIER_DEV_KEY_FILE_VARIABLE} (dev mode)."
        )
    if dev_file:
        private = _load_dev_key(dev_file)
        unwrapper: KeyUnwrapper = LocalKeyUnwrapper({current.version: private})
        check_deployed_key(unwrapper, current)
        return NotifierKeys(unwrapper, current)
    client_id = environ.get(AZURE_CLIENT_ID_VARIABLE, "").strip()
    if not client_id:
        raise ConfigError(
            f"{NOTIFIER_VAULT_KEY_ID_VARIABLE} needs {AZURE_CLIENT_ID_VARIABLE}, the "
            "notifier's managed identity."
        )
    credential = ManagedIdentityCredential(client_id=client_id)
    return NotifierKeys(KeyVaultUnwrapper(_check_key_id(key_id), credential), current)


def check_deployed_key(unwrapper: KeyUnwrapper, current: NotifierPublicKey) -> None:
    """Raise `ConfigError` unless `NOTIFIER_PUBLIC_KEY` is the public part of key
    version `NOTIFIER_KEY_VERSION` (T111 F8): otherwise `web` would write copies
    nobody can open."""
    try:
        deployed = unwrapper.public_numbers(current.version)
    except AzureError as exc:
        raise ConfigError(
            "Key Vault didn't give notifier-vault-key version "
            f"{NOTIFIER_KEY_VERSION_VARIABLE} ({type(exc).__name__})."
        ) from None
    if deployed != current.key.public_numbers():
        raise ConfigError(
            f"{NOTIFIER_PUBLIC_KEY_VARIABLE} isn't the public part of "
            f"notifier-vault-key version {NOTIFIER_KEY_VERSION_VARIABLE}."
        )


def open_copy(
    copy: NotifierCopy, user_id: UUID, unwrapper: KeyUnwrapper
) -> CmsCredentials:
    """Unwrap the data key, decrypt the copy and overwrite the key at once.

    Raises `UnwrapUnavailable`, `UnwrapRefused` or `CopyDoesNotOpen`.
    """
    data_key = unwrapper.unwrap(copy.key_version, copy.wrapped_key)
    try:
        if len(data_key) != DATA_KEY_BYTES:
            raise CopyDoesNotOpen(f"A data key is {DATA_KEY_BYTES} bytes.")
        plaintext = AESGCM(data_key).decrypt(
            copy.nonce, copy.ciphertext, copy_associated_data(user_id, copy.id)
        )
    except InvalidTag:
        raise CopyDoesNotOpen("The data key doesn't open this copy.") from None
    finally:
        _zero(data_key)
    values = _parse_plaintext(plaintext)
    return CmsCredentials(username=Secret(values[0]), nt_hash=Secret(values[1]))


def _parse_plaintext(plaintext: bytes) -> tuple[str, str]:
    try:
        values = json.loads(plaintext)
        return str(values["u"]), str(values["h"])
    except (ValueError, KeyError, TypeError):
        raise CopyDoesNotOpen("The copy isn't a username and NT hash.") from None


async def open_round(
    engine: Engine,
    user_id: UUID,
    unwrapper: KeyUnwrapper,
    send: SendMessage,
) -> CmsCredentials | None:
    """The student's credentials for one check round, or None if there are none.

    Unwraps once, with no cache; drop the result when the round ends. On a
    permanent failure the copy is deleted and notifications turned off in one
    transaction, and the student gets `UNWRAP_FAILED_MESSAGE` once.
    """

    def load() -> NotifierCopy | None:
        with engine.connect() as connection:
            return load_copy(connection, user_id)

    copy = await asyncio.to_thread(load)
    if copy is None:
        return None
    try:
        return await asyncio.to_thread(open_copy, copy, user_id, unwrapper)
    except UnwrapUnavailable as exc:
        logger.warning("notify_unwrap_failed", extra={"reason": exc.reason})
        return None
    except (UnwrapRefused, CopyDoesNotOpen) as exc:
        logger.error("notify_unwrap_failed", extra={"reason": exc.reason})
    chat_id = await asyncio.to_thread(_stop_unopenable, engine, user_id, copy.id)
    if chat_id is not None:
        try:
            await send(chat_id, UNWRAP_FAILED_MESSAGE)
        except Exception as exc:  # noqa: BLE001 - the copy is already gone
            logger.warning(
                "notify_unwrap_message_failed", extra={"error": type(exc).__name__}
            )
    return None


def _stop_unopenable(engine: Engine, user_id: UUID, copy_id: UUID) -> int | None:
    """Delete copy `copy_id` and turn notifications off; the chat to tell, or None
    if the copy was already replaced or gone (someone else handled it)."""
    with engine.begin() as connection:
        if not delete_copy(connection, user_id, copy_id=copy_id):
            return None
        connection.execute(
            update(users)
            .where(
                users.c.id == user_id,
                users.c.notify_state.in_([NotifyState.PENDING, NotifyState.ON]),
            )
            .values(notify_state=NotifyState.OFF)
        )
        return linked_chat(connection, user_id)


@dataclass(frozen=True, slots=True)
class RewrapResult:
    rewrapped: int
    failed: int


def _rewrap(
    copy: NotifierCopy, unwrapper: KeyUnwrapper, target: NotifierPublicKey
) -> bytes:
    data_key = unwrapper.unwrap(copy.key_version, copy.wrapped_key)
    try:
        return wrap_data_key(data_key, target)
    finally:
        _zero(data_key)


def rewrap_copies(
    engine: Engine,
    unwrapper: KeyUnwrapper,
    target: NotifierPublicKey,
    *,
    batch: int = REWRAP_BATCH,
) -> RewrapResult:
    """Re-wrap every copy whose key version isn't `target`'s (key rotation, T111
    F9). The ciphertext is unchanged; only the wrapped data key and its version
    are. A copy that can't be unwrapped is logged (`notify_rewrap_failed`) and
    left as it is, for its next round to handle."""
    rewrapped = failed = 0
    after: UUID | None = None
    while True:
        with engine.begin() as connection:
            rows = copies_to_rewrap(connection, target.version, batch, after=after)
            for user_id, copy in rows:
                try:
                    wrapped = _rewrap(copy, unwrapper, target)
                except NotifierCopyError as exc:
                    logger.warning("notify_rewrap_failed", extra={"reason": exc.reason})
                    failed += 1
                    continue
                update_wrapped_key(
                    connection, user_id, copy.id, wrapped, target.version
                )
                rewrapped += 1
        if len(rows) < batch:
            break
        after = rows[-1][0]
    logger.info(
        "notify_rewrap_done",
        extra={"rewrapped": rewrapped, "failed": failed, "version": target.version},
    )
    return RewrapResult(rewrapped, failed)


def copy_key_versions(engine: Engine) -> dict[str, int]:
    """How many copies each key version wraps: disable an old version only once it
    is gone from here."""
    with engine.connect() as connection:
        return count_copies_by_version(connection)
