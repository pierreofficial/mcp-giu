"""The notifications key (T114): wrapping in `web`, unwrapping in the notifier."""

import base64
import dataclasses
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from azure.core.exceptions import (
    ClientAuthenticationError,
    HttpResponseError,
    ServiceRequestError,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from giu_cms_mcp.auth import notifier_vault
from giu_cms_mcp.auth.notifier_vault import (
    DATA_KEY_BYTES,
    NotifierPublicKey,
    load_notifier_public_key,
    load_web_notifier_key,
    parse_public_key,
    seal_copy,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import ConfigError, Secret, load_notifications_enabled
from giu_cms_mcp.notify import copy_key
from giu_cms_mcp.notify.copy_key import (
    CopyDoesNotOpen,
    KeyVaultUnwrapper,
    LocalKeyUnwrapper,
    UnwrapRefused,
    UnwrapUnavailable,
    check_deployed_key,
    load_notifier_keys,
    open_copy,
)

USERNAME = "Jane.Doe-T114"
NT_HASH = "0123456789abcdef0123456789abcdef"
VERSION = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
NOW = datetime(2026, 9, 1, 12, tzinfo=UTC)
KEY_ID = "https://kv-unimcp-prod-kdjza.vault.azure.net/keys/notifier-vault-key"


def new_key(bits: int = 2048, exponent: int = 65537) -> RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=exponent, key_size=bits)


KEY = new_key()


def pem(key: RSAPrivateKey) -> str:
    return (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )


def der_base64(key: RSAPrivateKey) -> str:
    der = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return base64.b64encode(der).decode()


def public(key: RSAPrivateKey = KEY, version: str = VERSION) -> NotifierPublicKey:
    return NotifierPublicKey(version, key.public_key())


def credentials() -> CmsCredentials:
    return CmsCredentials(Secret(USERNAME), Secret(NT_HASH))


class TrackingUnwrapper(LocalKeyUnwrapper):
    """Keeps the buffers it hands out, to check they are overwritten."""

    def __init__(self, keys: dict[str, RSAPrivateKey]) -> None:
        super().__init__(keys)
        self.buffers: list[bytearray] = []

    def unwrap(self, version: str, wrapped_key: bytes) -> bytearray:
        buffer = super().unwrap(version, wrapped_key)
        self.buffers.append(buffer)
        return buffer


# Wrap and open


def test_a_copy_opens_with_the_private_key_and_its_student_only() -> None:
    user_id = uuid4()
    copy = seal_copy(credentials(), user_id, public(), NOW)

    opened = open_copy(copy, user_id, LocalKeyUnwrapper({VERSION: KEY}))
    assert opened.username.get_secret_value() == USERNAME
    assert opened.nt_hash.get_secret_value() == NT_HASH
    assert copy.key_version == VERSION
    assert copy.created_at == NOW

    unwrapper = LocalKeyUnwrapper({VERSION: KEY})
    with pytest.raises(CopyDoesNotOpen):
        open_copy(copy, uuid4(), unwrapper)
    with pytest.raises(CopyDoesNotOpen):
        open_copy(dataclasses.replace(copy, id=uuid4()), user_id, unwrapper)
    altered = bytes([copy.ciphertext[0] ^ 1]) + copy.ciphertext[1:]
    with pytest.raises(CopyDoesNotOpen):
        open_copy(dataclasses.replace(copy, ciphertext=altered), user_id, unwrapper)


def test_a_copy_holds_neither_credential_in_the_clear() -> None:
    copy = seal_copy(credentials(), uuid4(), public(), NOW)
    stored = copy.ciphertext + copy.nonce + copy.wrapped_key
    for value in (USERNAME, NT_HASH):
        assert value.encode() not in stored
    assert bytes.fromhex(NT_HASH) not in stored
    assert USERNAME not in repr(copy) and NT_HASH not in repr(copy)


def test_each_copy_gets_a_new_data_key_and_nonce() -> None:
    user_id = uuid4()
    first = seal_copy(credentials(), user_id, public(), NOW)
    second = seal_copy(credentials(), user_id, public(), NOW)
    assert first.id != second.id
    assert first.nonce != second.nonce
    unwrapper = LocalKeyUnwrapper({VERSION: KEY})
    keys = [unwrapper.unwrap(VERSION, c.wrapped_key) for c in (first, second)]
    assert len(keys[0]) == DATA_KEY_BYTES
    assert keys[0] != keys[1]


def test_the_data_key_is_overwritten_after_sealing_and_after_opening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sealing_keys: list[Any] = []
    real_aesgcm = AESGCM

    def tracking_aesgcm(key: Any) -> Any:
        sealing_keys.append(key)
        return real_aesgcm(key)

    monkeypatch.setattr(notifier_vault, "AESGCM", tracking_aesgcm)
    user_id = uuid4()
    copy = seal_copy(credentials(), user_id, public(), NOW)
    [sealing_key] = sealing_keys
    assert isinstance(sealing_key, bytearray)
    assert sealing_key == bytearray(DATA_KEY_BYTES)

    unwrapper = TrackingUnwrapper({VERSION: KEY})
    open_copy(copy, user_id, unwrapper)
    with pytest.raises(CopyDoesNotOpen):
        open_copy(copy, uuid4(), unwrapper)
    assert len(unwrapper.buffers) == 2
    assert all(b == bytearray(DATA_KEY_BYTES) for b in unwrapper.buffers)


def test_an_unknown_version_or_another_key_is_refused() -> None:
    user_id = uuid4()
    copy = seal_copy(credentials(), user_id, public(), NOW)
    with pytest.raises(UnwrapRefused):
        open_copy(copy, user_id, LocalKeyUnwrapper({"other": KEY}))
    with pytest.raises(UnwrapRefused):
        open_copy(copy, user_id, LocalKeyUnwrapper({VERSION: new_key()}))


def test_reprs_hold_no_key_material() -> None:
    assert repr(public()) == f"NotifierPublicKey(version={VERSION!r})"
    assert "PRIVATE" not in repr(LocalKeyUnwrapper({VERSION: KEY}))


# Public key settings


def test_the_public_key_is_read_as_pem_or_one_line_base64() -> None:
    expected = KEY.public_key().public_numbers()
    for value in (pem(KEY), pem(KEY).replace("\n", "\\n"), der_base64(KEY)):
        assert parse_public_key(value).public_numbers() == expected


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(lambda: pem(new_key(bits=1024)), id="short"),
        pytest.param(lambda: pem(new_key(exponent=3)), id="exponent"),
        pytest.param(lambda: "not a key", id="garbage"),
        pytest.param(
            lambda: (
                ec.generate_private_key(ec.SECP256R1())
                .public_key()
                .public_bytes(
                    serialization.Encoding.PEM,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                .decode()
            ),
            id="ec",
        ),
    ],
)
def test_a_weak_or_foreign_public_key_is_refused(value: Any) -> None:
    with pytest.raises(ValueError):
        parse_public_key(value())


def test_the_key_settings_go_together_and_errors_never_quote_them() -> None:
    assert load_notifier_public_key({}) is None
    key = load_notifier_public_key(
        {"NOTIFIER_PUBLIC_KEY": der_base64(KEY), "NOTIFIER_KEY_VERSION": VERSION}
    )
    assert key is not None and key.version == VERSION

    bad = der_base64(KEY)[:-12] + "AAAAAAAAAAAA"
    cases = [
        ({"NOTIFIER_PUBLIC_KEY": pem(KEY)}, "NOTIFIER_KEY_VERSION"),
        ({"NOTIFIER_KEY_VERSION": VERSION}, "NOTIFIER_PUBLIC_KEY"),
        (
            {"NOTIFIER_PUBLIC_KEY": pem(KEY), "NOTIFIER_KEY_VERSION": "v1/../x"},
            "NOTIFIER_KEY_VERSION",
        ),
        (
            {"NOTIFIER_PUBLIC_KEY": bad, "NOTIFIER_KEY_VERSION": VERSION},
            "NOTIFIER_PUBLIC_KEY",
        ),
    ]
    for environ, name in cases:
        with pytest.raises(ConfigError) as excinfo:
            load_notifier_public_key(environ)
        message = str(excinfo.value)
        assert name in message
        assert all(v not in message for v in environ.values())


def test_web_needs_the_key_only_when_notifications_are_enabled() -> None:
    assert load_notifications_enabled({}) is False
    assert load_web_notifier_key({}) is None
    assert load_web_notifier_key({"NOTIFIER_PUBLIC_KEY": "ignored"}) is None
    with pytest.raises(ConfigError, match="NOTIFICATIONS_ENABLED"):
        load_web_notifier_key({"NOTIFICATIONS_ENABLED": "true"})
    with pytest.raises(ConfigError, match="NOTIFIER_PUBLIC_KEY"):
        load_web_notifier_key(
            {"NOTIFICATIONS_ENABLED": "1", "NOTIFIER_PUBLIC_KEY": "not a key"}
            | {"NOTIFIER_KEY_VERSION": VERSION}
        )
    key = load_web_notifier_key(
        {
            "NOTIFICATIONS_ENABLED": "true",
            "NOTIFIER_PUBLIC_KEY": pem(KEY),
            "NOTIFIER_KEY_VERSION": VERSION,
        }
    )
    assert key is not None and key.version == VERSION


# The notifier's settings


def dev_key_file(tmp_path: Path, key: RSAPrivateKey = KEY) -> str:
    path = tmp_path / "notifier-dev-key.pem"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return str(path)


def key_settings(**extra: str) -> dict[str, str]:
    return {"NOTIFIER_PUBLIC_KEY": pem(KEY), "NOTIFIER_KEY_VERSION": VERSION, **extra}


def test_dev_mode_unwraps_with_a_local_key_matching_the_public_key(
    tmp_path: Path,
) -> None:
    keys = load_notifier_keys(
        key_settings(NOTIFIER_DEV_KEY_FILE=dev_key_file(tmp_path))
    )
    assert isinstance(keys.unwrapper, LocalKeyUnwrapper)
    assert keys.current.version == VERSION
    user_id = uuid4()
    copy = seal_copy(credentials(), user_id, keys.current, NOW)
    assert open_copy(copy, user_id, keys.unwrapper).username.get_secret_value() == (
        USERNAME
    )

    other = dev_key_file(tmp_path, new_key())
    with pytest.raises(ConfigError, match="NOTIFIER_PUBLIC_KEY"):
        load_notifier_keys(key_settings(NOTIFIER_DEV_KEY_FILE=other))


def test_key_vault_mode_needs_a_versionless_key_id_and_the_identity() -> None:
    keys = load_notifier_keys(
        key_settings(NOTIFIER_VAULT_KEY_ID=KEY_ID + "/", AZURE_CLIENT_ID=str(uuid4()))
    )
    assert isinstance(keys.unwrapper, KeyVaultUnwrapper)
    assert repr(keys.unwrapper) == f"KeyVaultUnwrapper({KEY_ID!r})"

    with pytest.raises(ConfigError, match="AZURE_CLIENT_ID"):
        load_notifier_keys(key_settings(NOTIFIER_VAULT_KEY_ID=KEY_ID))
    for key_id in (f"{KEY_ID}/{VERSION}", "http://kv.vault.azure.net/keys/k"):
        with pytest.raises(ConfigError, match="NOTIFIER_VAULT_KEY_ID"):
            load_notifier_keys(
                key_settings(NOTIFIER_VAULT_KEY_ID=key_id, AZURE_CLIENT_ID="id")
            )


def test_the_notifier_needs_exactly_one_key_source_and_the_public_key(
    tmp_path: Path,
) -> None:
    with pytest.raises(ConfigError, match="exactly one"):
        load_notifier_keys(key_settings())
    with pytest.raises(ConfigError, match="exactly one"):
        load_notifier_keys(
            key_settings(
                NOTIFIER_VAULT_KEY_ID=KEY_ID,
                AZURE_CLIENT_ID="id",
                NOTIFIER_DEV_KEY_FILE=dev_key_file(tmp_path),
            )
        )
    with pytest.raises(ConfigError, match="NOTIFIER_PUBLIC_KEY"):
        load_notifier_keys({"NOTIFIER_DEV_KEY_FILE": dev_key_file(tmp_path)})
    with pytest.raises(ConfigError, match="NOTIFIER_DEV_KEY_FILE"):
        load_notifier_keys(key_settings(NOTIFIER_DEV_KEY_FILE=str(tmp_path / "none")))


# Key Vault


class FakeResult:
    def __init__(self, key: bytes) -> None:
        self.key = key


def fake_client(outcome: Exception | bytes, calls: list[str]) -> Any:
    class FakeCryptographyClient:
        def __init__(self, key_id: str, credential: object) -> None:
            calls.append(key_id)

        def unwrap_key(self, algorithm: object, wrapped: bytes) -> FakeResult:
            assert str(algorithm) in ("RSA-OAEP-256", "KeyWrapAlgorithm.rsa_oaep_256")
            if isinstance(outcome, Exception):
                raise outcome
            return FakeResult(outcome)

    return FakeCryptographyClient


def http_error(status: int) -> HttpResponseError:
    error = HttpResponseError(message=f"status {status}")
    error.status_code = status
    return error


def test_key_vault_unwraps_with_the_copys_key_version_each_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    data_key = bytes(range(DATA_KEY_BYTES))
    monkeypatch.setattr(copy_key, "CryptographyClient", fake_client(data_key, calls))
    unwrapper = KeyVaultUnwrapper(KEY_ID, credential=object())  # type: ignore[arg-type]

    for _ in range(2):
        result = unwrapper.unwrap(VERSION, b"wrapped")
        assert isinstance(result, bytearray) and result == data_key
    assert calls == [f"{KEY_ID}/{VERSION}"] * 2


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (http_error(404), UnwrapRefused),
        (http_error(400), UnwrapRefused),
        (http_error(403), UnwrapUnavailable),
        (http_error(429), UnwrapUnavailable),
        (http_error(500), UnwrapUnavailable),
        (ClientAuthenticationError("no token"), UnwrapUnavailable),
        (ServiceRequestError("unreachable"), UnwrapUnavailable),
    ],
)
def test_key_vault_errors_are_temporary_except_a_gone_or_rejecting_key(
    monkeypatch: pytest.MonkeyPatch, error: Exception, expected: type[Exception]
) -> None:
    monkeypatch.setattr(copy_key, "CryptographyClient", fake_client(error, []))
    unwrapper = KeyVaultUnwrapper(KEY_ID, credential=object())  # type: ignore[arg-type]
    with pytest.raises(expected) as excinfo:
        unwrapper.unwrap(VERSION, b"wrapped")
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__


def test_start_up_refuses_a_public_key_of_another_key_version() -> None:
    unwrapper = LocalKeyUnwrapper({VERSION: KEY})
    check_deployed_key(unwrapper, public())
    with pytest.raises(ConfigError, match="NOTIFIER_PUBLIC_KEY"):
        check_deployed_key(unwrapper, public(new_key()))
    with pytest.raises(ConfigError):
        check_deployed_key(unwrapper, public(version="another"))


def test_copy_ids_bind_the_associated_data() -> None:
    a, b = UUID(int=1), UUID(int=2)
    assert notifier_vault.copy_associated_data(a, b) != (
        notifier_vault.copy_associated_data(b, a)
    )
