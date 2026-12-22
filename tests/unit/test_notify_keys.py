"""The notifier's keyed hashes (T113, T111 F5)."""

import uuid

import pytest

from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify.keys import NotifyHasher

KEY = Secret(b"k" * 32)
HASHER = NotifyHasher(KEY)
ALICE, BOB = uuid.uuid4(), uuid.uuid4()
ITEM = ("CSEN 401", "Quiz 1")
SEEN = ("8.5/10",)


def test_two_students_with_the_same_grade_get_different_fingerprints() -> None:
    assert HASHER.fingerprint(ALICE, "grades", ITEM, SEEN) != HASHER.fingerprint(
        BOB, "grades", ITEM, SEEN
    )
    assert HASHER.item_key(ALICE, "grades", ITEM) != HASHER.item_key(
        BOB, "grades", ITEM
    )


def test_item_key_fingerprint_and_event_key_differ_for_the_same_input() -> None:
    values = {
        HASHER.item_key(ALICE, "grades", ITEM),
        HASHER.fingerprint(ALICE, "grades", ITEM, ()),
        HASHER.event_key(ALICE, "grades", ITEM),
    }
    assert len(values) == 3
    assert all(len(value) == 32 for value in values)


def test_the_same_input_gives_the_same_value_and_a_new_grade_a_new_one() -> None:
    first = HASHER.fingerprint(ALICE, "grades", ITEM, SEEN)
    assert NotifyHasher(KEY).fingerprint(ALICE, "grades", ITEM, SEEN) == first
    assert HASHER.fingerprint(ALICE, "grades", ITEM, ("9/10",)) != first
    assert HASHER.fingerprint(ALICE, "exam_seats", ITEM, SEEN) != first
    other_key = NotifyHasher(Secret(b"o" * 32))
    assert other_key.fingerprint(ALICE, "grades", ITEM, SEEN) != first


@pytest.mark.parametrize(
    ("item", "seen", "other_item", "other_seen"),
    [
        (("a", "b"), (), ("ab",), ()),
        (("a", "b"), (), ("a", "b", ""), ()),
        (("a",), ("b",), ("a", "b"), ()),
        (("a",), ("b",), (), ("a", "b")),
    ],
)
def test_field_boundaries_are_part_of_the_input(
    item: tuple[str, ...],
    seen: tuple[str, ...],
    other_item: tuple[str, ...],
    other_seen: tuple[str, ...],
) -> None:
    assert HASHER.fingerprint(ALICE, "grades", item, seen) != HASHER.fingerprint(
        ALICE, "grades", other_item, other_seen
    )


def test_a_bare_string_is_refused() -> None:
    with pytest.raises(TypeError):
        HASHER.item_key(ALICE, "grades", "CSEN 401")


@pytest.mark.parametrize("length", [0, 16, 31, 33, 64])
def test_the_key_must_be_32_bytes(length: int) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        NotifyHasher(Secret(b"k" * length))


def test_the_key_is_not_in_the_repr() -> None:
    assert repr(HASHER) == "NotifyHasher(***)"
    assert "kkkk" not in repr(HASHER)
