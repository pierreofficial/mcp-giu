"""The load test's own parts (T102): its plan, network guard, fake CMS delays and
results file. The 3-student run itself is tests/integration/test_load_benchmark.py."""

import socket
from pathlib import Path

import pytest
from benchmark import load
from benchmark.load_scenario import (
    Sizes,
    make_plan,
    nt_hash_for,
    password_for,
    username_for,
)
from fake_cms import FakeCms

from giu_cms_mcp.cms.allow_list import CMS_HOST
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.config import Secret

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


def test_plan_is_the_same_for_the_same_seed_and_half_cached() -> None:
    plan = make_plan(Sizes())

    assert plan == make_plan(Sizes())
    assert plan != make_plan(Sizes(seed=Sizes().seed + 1))
    reads = [c.read for s in plan.students for c in s.calls if c.tool == "read_file"]
    assert len(reads) == 60
    assert reads.count("cached") == reads.count("first") == 30
    assert sum(item.kind == "scanned" for item in plan.files) == 2 * 4


def test_guard_refuses_other_machines_and_records_it(tmp_path: Path) -> None:
    record = tmp_path / "left.txt"
    uninstall = load.install_guard(record, "driver")
    try:
        with pytest.raises(load.BlockedConnectionError):
            socket.getaddrinfo(CMS_HOST, 443)
        with pytest.raises(load.BlockedConnectionError):
            socket.create_connection(("192.0.2.1", 443))
        assert socket.getaddrinfo("127.0.0.1", 80)
    finally:
        uninstall()

    assert load.guard_counts(record) == {"driver": 2, "web": 0, "worker": 0}


def test_fake_cms_takes_the_login_and_response_delays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    cms = FakeCms(nt_hash_for(1), username_for(1), response_delay=0.3, login_delay=2.3)
    client = CmsClient.from_password(
        Secret(username_for(1)), Secret(password_for(1)), transport=cms
    )

    client.get("/")
    client.get("/")

    # The login answers with a redirect home; the handshake's 401s are instant.
    assert sleeps == [2.3, 0.3, 0.3, 0.3]
    assert cms.logins == 1


def test_results_go_in_the_t102_section_newest_first(tmp_path: Path) -> None:
    results = tmp_path / "reading-benchmark.md"
    t083 = (
        "<!-- T083:begin -->\n## Reading benchmark (T083)\n\nT083.\n<!-- T083:end -->"
    )
    results.write_text(f"# Benchmark results\n\n{t083}\n")

    load.write_results("### First run\n", results)
    load.write_results("### Second run\n", results)

    content = results.read_text()
    assert t083 in content
    assert content.index(t083) < content.index(load.BEGIN)
    assert content.count(load.BEGIN) == content.count(load.RUNS_MARKER) == 1
    assert (
        content.index(load.RUNS_MARKER)
        < content.index("### Second run")
        < content.index("### First run")
        < content.index(load.END)
    )
    assert content.endswith(f"### First run\n\n{load.END}\n")
