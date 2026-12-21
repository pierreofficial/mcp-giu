from collections.abc import Iterator

import pytest
from fake_cms import FAKE_PASSWORD, FakeCms
from fake_portal import FakePortal

from giu_cms_mcp.cms.allow_list import check_request
from giu_cms_mcp.cms.nt_hash import md4
from giu_cms_mcp.portal import allow_list as portal_allow_list

# `pytester` runs pytest on generated test folders (tests/unit/test_live_guard.py).
pytest_plugins = ["pytester"]


def fake_nt_hash(password: str) -> bytes:
    return md4(password.encode("utf-16-le"))


@pytest.fixture
def fake_cms() -> Iterator[FakeCms]:
    """The fake CMS, expecting `FAKE_USERNAME` and `FAKE_PASSWORD`.

    At teardown, every request it received must pass the allow-list.
    """
    cms = FakeCms(fake_nt_hash(FAKE_PASSWORD))
    yield cms
    for recorded in cms.requests:
        check_request(
            recorded.method, recorded.url, body=recorded.body, headers=recorded.headers
        )


@pytest.fixture
def fake_portal() -> Iterator[FakePortal]:
    """The fake student portal, expecting `FAKE_USERNAME` and `FAKE_PASSWORD`.

    At teardown, every request it received must pass the portal allow-list.
    """
    portal = FakePortal(fake_nt_hash(FAKE_PASSWORD))
    yield portal
    for index, recorded in enumerate(portal.requests):
        # A dropdown postback passes only against the form the fake served
        # before it (T096); every other request is checked as before.
        portal_allow_list.check_request(
            recorded.method,
            recorded.url,
            body=recorded.body,
            headers=recorded.headers,
            postback=portal.grant_for(index),
        )
