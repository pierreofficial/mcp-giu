"""The `ocr` job's payload and time limit, without a database."""

import operator
import time
from collections.abc import Callable
from typing import Any, cast

import pytest

from giu_cms_mcp.worker.ocr import (
    ImageRequest,
    OcrChild,
    OcrTimeout,
    images_to_read,
    pages_to_read,
    read_images,
    run_with_timeout,
)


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


def test_payload_images_keep_their_page_order() -> None:
    payload = {
        "images": [
            {"inner_path": "", "page_no": 2, "count": 1},
            {"inner_path": "", "page_no": 5, "count": 3},
            {"inner_path": "lab/slides.pptx", "page_no": 1, "count": 2},
        ]
    }

    assert images_to_read(payload) == [
        ImageRequest("", 2, 1),
        ImageRequest("", 5, 3),
        ImageRequest("lab/slides.pptx", 1, 2),
    ]
    assert images_to_read({"pages": [{"inner_path": "", "page_no": 1}]}) == []


def test_ocr_child_runs_calls_and_raises_their_errors() -> None:
    with OcrChild({}, timeout=60) as child:
        assert child.call(operator.add, 2, 3) == 5
        with pytest.raises(ValueError):
            child.call(int, "not a number")
        assert child.call(operator.mul, 2, 3) == 6


def test_ocr_child_limit_covers_all_its_calls() -> None:
    started = time.monotonic()
    with OcrChild({}, timeout=2) as child:
        with pytest.raises(OcrTimeout):
            child.call(time.sleep, 60)
        # The limit is for the whole file: later calls are not started.
        with pytest.raises(OcrTimeout):
            child.call(operator.add, 2, 3)
    assert time.monotonic() - started < 30


class FakeChild:
    """Answers `calls_allowed` calls, then reaches the time limit."""

    def __init__(self, calls_allowed: int) -> None:
        self.calls_allowed = calls_allowed
        self.calls: list[tuple[Any, ...]] = []

    def call(self, function: Callable[..., Any], *args: Any) -> str:
        if len(self.calls) == self.calls_allowed:
            raise OcrTimeout
        self.calls.append(args)
        inner_path, page_no, index = args
        return f"{inner_path}:{page_no}:{index}"


def test_images_are_read_in_page_order_until_the_limit() -> None:
    child = FakeChild(calls_allowed=3)
    requests = [
        ImageRequest("", 2, 2),
        ImageRequest("", 3, 2),
        ImageRequest("", 6, 1),
    ]

    texts = read_images(cast(OcrChild, child), requests)

    assert child.calls == [("", 2, 0), ("", 2, 1), ("", 3, 0)]
    assert texts == {
        ("", 2): [":2:0", ":2:1"],
        ("", 3): [":3:0", None],
        ("", 6): [None],
    }
