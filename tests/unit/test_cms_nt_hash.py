import pytest

from giu_cms_mcp.cms.nt_hash import is_nt_hash, md4, nt_hash_from_password
from giu_cms_mcp.config import Secret


@pytest.mark.parametrize(
    ("data", "digest"),
    [
        (b"", "31d6cfe0d16ae931b73c59d7e0c089c0"),
        (b"a", "bde52cb31de33e46245e05fbdbd6fb24"),
        (b"abc", "a448017aaf21d8525fc10ae87aa6729d"),
        (b"message digest", "d9130a8164549fe818874806e1c7014b"),
        (b"abcdefghijklmnopqrstuvwxyz", "d79e1c308aa5bbcdeea8ed63df412da9"),
        (b"1234567890" * 8, "e33b4ddc9c38f2199c3e7b164fcc0536"),
    ],
)
def test_md4_matches_rfc_1320(data: bytes, digest: str) -> None:
    assert md4(data).hex() == digest


def test_nt_hash_from_password() -> None:
    nt_hash = nt_hash_from_password(Secret("password"))

    assert nt_hash.get_secret_value() == "8846F7EAEE8FB117AD06BDD830B7586C"
    assert repr(nt_hash) == "***"


def test_is_nt_hash() -> None:
    assert is_nt_hash("8846f7eaee8fb117ad06bdd830b7586c")
    assert not is_nt_hash("password")
    assert not is_nt_hash("8846F7EAEE8FB117AD06BDD830B7586C:")
