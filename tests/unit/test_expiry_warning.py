"""The connection-expiry warning rule (T115, P13 R34)."""

from datetime import UTC, datetime, timedelta

import pytest

from giu_cms_mcp.notify.expiry import expiry_warning
from giu_cms_mcp.store.vault import UNUSED_CONNECTION_LIFETIME

USED = datetime(2026, 9, 1, 12, tzinfo=UTC)
EXPIRES = USED + UNUSED_CONNECTION_LIFETIME


@pytest.mark.parametrize(
    ("left", "days"),
    [
        (timedelta(days=8), None),
        (timedelta(days=7, seconds=1), None),
        (timedelta(days=7), 7),
        (timedelta(days=2), 7),
        (timedelta(days=1), 1),
        (timedelta(minutes=1), 1),
        (timedelta(0), None),
        (-timedelta(days=1), None),
    ],
)
def test_the_most_specific_warning_is_due(left: timedelta, days: int | None) -> None:
    warning = expiry_warning(USED, EXPIRES - left)
    assert (warning and warning.days) == days
    if warning is not None:
        assert warning.expires_at == EXPIRES
        assert f"about {'1 day' if days == 1 else '7 days'}" in warning.text


def test_no_warning_without_an_active_connection() -> None:
    assert expiry_warning(None, EXPIRES) is None
