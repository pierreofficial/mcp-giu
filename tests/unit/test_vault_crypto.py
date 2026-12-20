"""The vault's keyed hashes and encryption (T054), without a database."""

from uuid import uuid4

import pytest

from giu_cms_mcp.auth.oauth import new_connection_key
from giu_cms_mcp.auth.vault import (
    KeyedHasher,
    VaultKeyMismatch,
    normalize_username,
    seal,
    unseal,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret

HMAC_KEY = Secret(b"unit-test-hmac-key-" * 2)
CREDENTIALS = CmsCredentials(
    username=Secret("Jane.Doe"), nt_hash=Secret("8846f7eaee8fb117ad06bdd830b7586c")
)


def test_usernames_are_hashed_case_insensitively() -> None:
    hasher = KeyedHasher(HMAC_KEY)

    assert normalize_username("  JANE.Doe ") == "jane.doe"
    assert hasher.username_key(Secret("Jane.Doe")) == hasher.username_key(
        Secret(" jane.doe")
    )
    assert hasher.username_key(Secret("jane.doe")) != hasher.username_key(
        Secret("john.doe")
    )
    assert len(hasher.username_key(Secret("jane.doe"))) == 32


def test_the_hash_depends_on_the_server_key_and_the_kind_of_value() -> None:
    hasher = KeyedHasher(HMAC_KEY)
    other = KeyedHasher(Secret(b"another-test-hmac-key-" * 2))

    assert hasher.username_key(Secret("10.0.0.1")) != hasher.ip_key("10.0.0.1")
    assert hasher.username_key(Secret("jane.doe")) != other.username_key(
        Secret("jane.doe")
    )


def test_the_hasher_refuses_a_short_key_and_hides_it() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        KeyedHasher(Secret(b"short"))
    assert "unit-test" not in repr(KeyedHasher(HMAC_KEY))


def test_an_entry_opens_with_its_key_and_row_only() -> None:
    key = new_connection_key()
    connection_id, user_id = uuid4(), uuid4()
    nonce, ciphertext = seal(
        CREDENTIALS, key, connection_id=connection_id, user_id=user_id
    )

    opened = unseal(
        nonce, ciphertext, key, connection_id=connection_id, user_id=user_id
    )
    assert opened.username.get_secret_value() == "Jane.Doe"
    assert opened.nt_hash.get_secret_value() == CREDENTIALS.nt_hash.get_secret_value()
    assert b"Jane" not in ciphertext and b"8846" not in ciphertext

    for wrong_key, wrong_connection, wrong_user in [
        (new_connection_key(), connection_id, user_id),
        (Secret(b"short"), connection_id, user_id),
        (key, uuid4(), user_id),
        (key, connection_id, uuid4()),
    ]:
        with pytest.raises(VaultKeyMismatch):
            unseal(
                nonce,
                ciphertext,
                wrong_key,
                connection_id=wrong_connection,
                user_id=wrong_user,
            )


def test_each_seal_uses_a_new_nonce() -> None:
    key = new_connection_key()
    connection_id, user_id = uuid4(), uuid4()

    first = seal(CREDENTIALS, key, connection_id=connection_id, user_id=user_id)
    second = seal(CREDENTIALS, key, connection_id=connection_id, user_id=user_id)

    assert first[0] != second[0]
    assert first[1] != second[1]
