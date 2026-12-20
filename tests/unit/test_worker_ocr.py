"""The `ocr` job's payload and time limit, without a database."""

import operator
import time

import pytest

from giu_cms_mcp.worker.errors import JobError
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


def test_payload_page_inside_a_zip_is_refused() -> None:
    with pytest.raises(JobError, match="inside a ZIP"):
        pages_to_read({"pages": [{"inner_path": "lab/scan.pdf", "page_no": 1}]})
