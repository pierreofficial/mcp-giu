"""The `ocr` job's payload and time limit, without a database."""

import operator
import time

import pytest

from giu_cms_mcp.worker.ocr import OcrTimeout, pages_to_read, run_with_timeout


def test_child_result_is_returned() -> None:
    assert run_with_timeout(operator.add, (2, 3), timeout=60) == 5


def test_child_error_is_raised() -> None:
    with pytest.raises(ValueError):
        run_with_timeout(int, ("not a number",), timeout=60)


def test_child_running_past_the_limit_is_stopped() -> None:
    started = time.monotonic()
    with pytest.raises(OcrTimeout):
        run_with_timeout(time.sleep, (60,), timeout=1)
    assert time.monotonic() - started < 30


def test_payload_pages_are_grouped_by_inner_path() -> None:
    payload = {
        "pages": [
            {"inner_path": "", "page_no": 2},
            {"inner_path": "lab/scan.pdf", "page_no": 1},
            {"inner_path": "", "page_no": 4},
            {"inner_path": "lab/scan.pdf", "page_no": 3},
        ]
    }

    assert pages_to_read(payload) == {"": [2, 4], "lab/scan.pdf": [1, 3]}
